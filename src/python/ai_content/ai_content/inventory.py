"""List each item of an archive that can run code, grant access, or instruct an agent.

For a plugin source, the inventory covers the complete archive. It does not depend on hosts or
selections, so an overlay can change those without a new lock. For a skill or agent source, it covers
each declared skill or agent, also when it is not enabled.
"""

from __future__ import annotations

import hashlib
import json
import posixpath
import re
from typing import Any, Dict, Iterable, Iterator, Mapping

from ai_content.marketplace import CLAUDE_INDEX, CODEX_INDEX, CURSOR_INDEX, read_json
from ai_content.tree import ContentError, Directory, Entry, File, Link, is_within, resolve

# Item key -> kind and a digest or the declared value.
Inventory = Dict[str, Mapping[str, Any]]

_FILE_KINDS = {
    ".app.json": "app",
    ".lsp.json": "lsp-server",
    ".mcp.json": "mcp-server",
    "auth.json": "auth",
    "hooks.json": "hook",
    "mcp.json": "mcp-server",
    "mcp_config.json": "mcp-server",
    "settings.json": "settings",
}
_FOLDER_KINDS = {
    "agents": "agent",
    "bin": "executable",
    "commands": "command",
    "hooks": "hook",
    "monitors": "monitor",
    "output-styles": "output-style",
    "rules": "rule",
    "sidecars": "sidecar",
    "workflows": "workflow",
}
# A file of these kinds can start a file that has no other sign that it runs.
_STARTING_KINDS = {"app", "hook", "lsp-server", "mcp-server", "monitor", "settings", "sidecar"}
_TEXT_SUFFIXES = (".markdown", ".md", ".mdc", ".txt")
_TOKEN = re.compile(r"[^\s\"'`=;|&()<>{}$,:\\]+")
_BUNDLE_SUFFIXES = {".dxt", ".mcpb"}
_SCRIPT_SUFFIXES = {
    ".applescript",
    ".awk",
    ".bash",
    ".bat",
    ".cjs",
    ".cmd",
    ".command",
    ".cts",
    ".dll",
    ".dylib",
    ".exe",
    ".fish",
    ".go",
    ".jar",
    ".java",
    ".js",
    ".jsx",
    ".lua",
    ".mjs",
    ".mts",
    ".node",
    ".php",
    ".pl",
    ".ps1",
    ".psm1",
    ".py",
    ".pyc",
    ".pyw",
    ".pyz",
    ".rb",
    ".rs",
    ".scpt",
    ".sh",
    ".so",
    ".ts",
    ".tsx",
    ".vbs",
    ".wasm",
    ".zsh",
}

_MANIFESTS = (
    ".antigravity-plugin/plugin.json",
    ".claude-plugin/plugin.json",
    ".codex-plugin/plugin.json",
    ".cursor-plugin/plugin.json",
    ".plugin/plugin.json",
    "plugin.json",
)
_INDEXES = (CLAUDE_INDEX, CODEX_INDEX, CURSOR_INDEX)

# A key that is in no list fails the build, so a new host feature cannot pass without a review.
# Claude Code: https://code.claude.com/docs/en/plugins/manifest-reference.md
# Codex: https://developers.openai.com/codex/plugins/build
# Antigravity: https://antigravity.google/schemas/v1/plugin.json
# Cursor: https://cursor.com/docs/reference/plugins.md
_DESCRIPTIVE_KEYS = {
    "$schema",
    "author",
    "category",
    "description",
    "displayName",
    "display_name",
    "documentationUrl",
    "engines",
    "homepage",
    "icon",
    "interface",
    "keywords",
    "license",
    "logo",
    "metadata",
    "name",
    "privacyPolicyUrl",
    "repository",
    "suggestedPrompts",
    "suggested_prompts",
    "supportUrl",
    "tags",
    "termsOfServiceUrl",
    "types",
    "version",
}
_RECORDED_KEYS = {
    "agents",
    "apps",
    "channels",
    "commands",
    "defaultEnabled",
    "dependencies",
    "disabled",
    "experimental",
    "hooks",
    "lspServers",
    "mcpServers",
    "monitors",
    "network",
    "outputStyles",
    "rules",
    "skills",
    "themes",
    "userConfig",
    "variables",
    "workflows",
}
_ENTRY_KEYS = {
    "headers",
    "headersHelper",
    "policy",
    "relevance",
    "source",
    "strict",
}
_INDEX_DESCRIPTIVE_KEYS = {
    "$schema",
    "description",
    "interface",
    "metadata",
    "name",
    "owner",
    "plugins",
    "version",
}
_INDEX_RECORDED_KEYS = {
    "allowCrossMarketplaceDependenciesOn",
    "forceRemoveDeletedPlugins",
    "renames",
}
_OPENAI = "com.openai"
_OPENAI_DESCRIPTIVE_KEYS = {
    "interface",
    "publication",
    "requires_local_executor",
    "review",
}
_OPENAI_RECORDED_KEYS = {
    "apps",
    "hooks",
    "mcpServers",
    "skills",
}

_SKILL_DESCRIPTIVE_KEYS = {"compatibility", "description", "license", "metadata", "name"}
_FRONTMATTER_KEY = re.compile(r"([A-Za-z][A-Za-z0-9_-]*)[ \t]*:(?:[ \t]|$)")
# These follow the parser of Claude Code: a fence can start anywhere, a command can have more than one
# line, and the first "---" ends the frontmatter. Other hosts need "---" on its own line.
_SKILL_COMMAND = re.compile(r"```!.*?```|(?:^|(?<=\s))!`[^`]+`", re.S)
_FRONTMATTER = (
    re.compile(r"---[^\S\n]*\n(.*?)^---[^\S\n]*$", re.M | re.S),
    re.compile(r"---[^\S\n]*\n(.*?)---", re.S),
)
# YAML anchors and extra line separators can move a value to a different key.
_INDIRECT_YAML = re.compile(r"(?:^|[\s\[{,])&[^\s&]|<<|[\x0b\x0c\x85\u2028\u2029]", re.M)


def _file_kind(path: str, file: File) -> str | None:
    """Classify by name without case, because macOS finds ``.MCP.json`` as ``.mcp.json``."""
    *folders, name = path.casefold().split("/")
    if name in _FILE_KINDS:
        return _FILE_KINDS[name]
    folder = next((_FOLDER_KINDS[part] for part in folders if part in _FOLDER_KINDS), None)
    if folder is not None:
        return folder
    suffix = posixpath.splitext(name)[1]
    if suffix in _BUNDLE_SUFFIXES:
        return "mcp-server"
    if file.executable or file.data.startswith(b"#!") or suffix in _SCRIPT_SUFFIXES:
        return "script"
    return None


def _file_item(kind: str, file: File) -> Mapping[str, Any]:
    return {"kind": kind, "sha256": hashlib.sha256(file.data).hexdigest(), "executable": file.executable}


def _strings(value: object) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, (list, dict)):
        for item in value.values() if isinstance(value, dict) else value:
            yield from _strings(item)


def _referenced(tree: Mapping[str, Entry], bases: Iterable[str], value: object, expand_root: bool = False) -> Inventory:
    """Return the files that a value names as a path, or as a part of a command.

    With ``expand_root``, a path to the plugin folder records its text files, because the host scans it.
    """
    exact = {path.casefold(): path for path in tree}

    def find(base: str, text: str) -> str | None:
        path = posixpath.normpath(f"{base}/{text}")
        if path == ".":
            return path
        # macOS also finds a name that differs only in case.
        match = path if path in tree else exact.get(path.casefold())
        return None if match is None else resolve(tree, match)

    items: Inventory = {}
    for text in set(_strings(value)):
        # The variables that name the plugin folder differ between hosts.
        whole = re.sub(r"\$\{?\w*PLUGIN_ROOT\}?", ".", text)
        parts = {token.lstrip("/") for token in _TOKEN.findall(whole)}
        for base in bases:
            target = None if whole.startswith("/") or not whole.strip() else find(base, whole)
            is_root = target in (".", base)
            if target is not None and (expand_root or not is_root):
                items.update(
                    {
                        path: _file_item("referenced", entry)
                        for path, entry in tree.items()
                        if isinstance(entry, File)
                        and is_within(path, target)
                        and (not is_root or path.casefold().endswith(_TEXT_SUFFIXES))
                    }
                )
            for found in (find(base, part) for part in parts):
                entry = tree.get(found) if found is not None else None
                if found is not None and isinstance(entry, File):
                    items[found] = _file_item("referenced", entry)
    return items


def _started(tree: Mapping[str, Entry], roots: Iterable[str], path: str, file: File) -> Inventory:
    """Return the files that a configuration file names."""
    text = file.data.decode("utf-8", "replace")
    try:
        value = json.loads(text)
    except ValueError:
        value = text
    bases = {posixpath.dirname(path) or ".", *(root for root in roots if is_within(path, root))}
    return _referenced(tree, sorted(bases), value)


def _declared(
    tree: Mapping[str, Entry],
    files: Inventory,
    root: str,
    where: str,
    table: Mapping[str, Any],
    descriptive: set[str],
    recorded: set[str],
) -> Inventory:
    unknown = sorted(set(table) - descriptive - recorded)
    if unknown:
        raise ContentError(f"{where}: unknown keys {', '.join(unknown)}. Review them, then add them to inventory.py")
    items: Inventory = {}
    for key in sorted(set(table) & recorded):
        # Skill files have their own rule. The other keys can name a file at any path.
        if key not in ("skills", "source"):
            files.update(_referenced(tree, [root], table[key], expand_root=True))
        items[f"{where}#{key}"] = {"kind": "manifest", "value": table[key]}
    return items


def _manifest(
    tree: Mapping[str, Entry], files: Inventory, root: str, path: str, manifest: Mapping[str, Any]
) -> Inventory:
    items = _declared(tree, files, root, path, manifest, _DESCRIPTIVE_KEYS | {"extensions"}, _RECORDED_KEYS)
    extensions = manifest.get("extensions", {})
    if not isinstance(extensions, dict) or set(extensions) - {_OPENAI}:
        raise ContentError(f"{path}: extensions has an unknown namespace")
    openai = extensions.get(_OPENAI, {})
    if not isinstance(openai, dict):
        raise ContentError(f"{path}: extensions.{_OPENAI} must be an object")
    where = f"{path}#extensions.{_OPENAI}"
    items.update(_declared(tree, files, root, where, openai, _OPENAI_DESCRIPTIVE_KEYS, _OPENAI_RECORDED_KEYS))
    return items


def _entry_root(tree: Mapping[str, Entry], file: str, index: Mapping[str, Any], entry: Mapping[str, Any]) -> str | None:
    """Return the folder of a marketplace entry, or None for content that a host downloads.

    This accepts the path forms of each host. The compiler is stricter for the plugins that it builds.
    """
    source = entry.get("source")
    if isinstance(source, dict):
        if source.get("source", "local") != "local":
            return None
        source = source.get("path")
    metadata = index.get("metadata")
    base = metadata.get("pluginRoot") if isinstance(metadata, dict) else None
    if isinstance(source, str) and not source.startswith("/") and ".." not in source.split("/"):
        for path in (source, f"{base}/{source}"):
            root = resolve(tree, path)
            if root == "." or isinstance(tree.get(root), Directory):
                return root
    raise ContentError(f"{file}: plugin {entry.get('name')!r} has no folder {json.dumps(source)}")


def _indexes(tree: Mapping[str, Entry], files: Inventory) -> tuple[Inventory, set[str]]:
    """Return the marketplace items and the plugin folders that the marketplaces name."""
    items: Inventory = {}
    roots = {"."}
    for file in _INDEXES:
        index = _read_exact(tree, file)
        if index is None:
            continue
        items.update(_declared(tree, files, ".", file, index, _INDEX_DESCRIPTIVE_KEYS, _INDEX_RECORDED_KEYS))
        plugins = index.get("plugins")
        for entry in plugins if isinstance(plugins, list) else []:
            if not isinstance(entry, dict):
                continue
            where = f"{file}#{entry.get('name')}"
            if any(key.startswith(f"{where}#") for key in items):
                raise ContentError(f"{file} has duplicate plugin names")
            root = _entry_root(tree, file, index, entry) or "."
            roots.add(root)
            items.update(_declared(tree, files, root, where, entry, _DESCRIPTIVE_KEYS, _RECORDED_KEYS | _ENTRY_KEYS))
    return items, roots


def _read_exact(tree: Mapping[str, Entry], path: str) -> Mapping[str, Any] | None:
    """Read a manifest. Reject a name that only a case-insensitive file system matches."""
    parts = path.split("/")
    expected = {"/".join(parts[:end]) for end in range(1, len(parts) + 1)}
    folded = {name.casefold() for name in expected}
    variant = next((other for other in tree if other not in expected and other.casefold() in folded), None)
    if variant is not None:
        raise ContentError(f"{variant} differs from a part of {path} only in case")
    return read_json(tree, path)


def _skill(path: str, file: File) -> Inventory:
    """Record each frontmatter key that is not descriptive, and each command that runs at load."""
    text = file.data.decode("utf-8", "replace").lstrip("\ufeff")
    # YAML ends a line at a bare CR. JavaScript reads U+FEFF as a space.
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\ufeff", " ")
    items: Inventory = {}
    # The first pattern gives the longer block, which has each key that the second one gives.
    match = next((found for pattern in _FRONTMATTER for found in [pattern.match(text)] if found), None)
    blocks: dict[str, list[str]] = {}
    key = ""
    for line in match.group(1).split("\n") if match else []:
        if line[:1] not in ("", " ", "\t", "#", "-"):
            found = _FRONTMATTER_KEY.match(line)
            # YAML has more key forms. Record what this reader does not know instead of ignoring it.
            key = found.group(1) if found else "unparsed"
        blocks.setdefault(key, []).append(line)
    for name, lines in blocks.items():
        value = "\n".join(lines).strip()
        if name not in _SKILL_DESCRIPTIVE_KEYS and value:
            items[f"{path}#{name or 'unparsed'}"] = {"kind": "skill-setting", "value": value}
    if match and _INDIRECT_YAML.search(match.group(1)):
        items[f"{path}#frontmatter"] = {"kind": "skill-setting", "value": match.group(1)}
    commands = [found.group(0) for found in _SKILL_COMMAND.finditer(text)]
    if commands:
        items[f"{path}#commands"] = {"kind": "skill-command", "value": commands}
    return items


def agent_items(tree: Mapping[str, Entry]) -> Inventory:
    """Record each agent file, because its text instructs an agent and its frontmatter grants tools."""
    return {path: _file_item("agent", entry) for path, entry in sorted(tree.items()) if isinstance(entry, File)}


def take_inventory(tree: Mapping[str, Entry]) -> Inventory:
    files: Inventory = {}
    declared, roots = _indexes(tree, files)
    for root in sorted(roots):
        for name in _MANIFESTS:
            path = name if root == "." else f"{root}/{name}"
            manifest = _read_exact(tree, path)
            if manifest is not None:
                declared.update(_manifest(tree, files, root, path, manifest))
    links: Inventory = {}
    for path, entry in tree.items():
        if isinstance(entry, Link):
            links[path] = {"kind": "link", "value": entry.target}
            target = resolve(tree, path)
            # A host can load each of these files under the name of the link.
            files.update(
                {
                    other: _file_item("linked", file)
                    for other, file in tree.items()
                    if isinstance(file, File) and is_within(other, target)
                }
            )
    pending = [path for path in files if path.casefold().endswith(".json")]
    for path, entry in tree.items():
        file = tree.get(resolve(tree, path)) if isinstance(entry, Link) else entry
        if not isinstance(file, File):
            continue
        if _file_kind(path, file) in _STARTING_KINDS:
            pending.append(path)
        if posixpath.basename(path).casefold() == "skill.md":
            declared.update(_skill(path, file))
    # A configuration can name another configuration, which starts more files.
    done: set[str] = set()
    while pending:
        path = pending.pop()
        file = tree.get(resolve(tree, path))
        if path in done or not isinstance(file, File):
            continue
        done.add(path)
        started = _started(tree, roots, path, file)
        files.update({other: item for other, item in started.items() if other not in files})
        pending.extend(other for other in started if other.casefold().endswith(".json"))
    for path, entry in tree.items():
        kind = _file_kind(path, entry) if isinstance(entry, File) else None
        if kind is not None and isinstance(entry, File):
            files[path] = _file_item(kind, entry)
    # A path with "#" must not replace a declared item.
    conflicts = sorted(set(declared) & {*files, *links})
    if conflicts:
        raise ContentError(f"archive path {conflicts[0]!r} has the same name as a declared item")
    return dict(sorted({**files, **links, **declared}.items()))
