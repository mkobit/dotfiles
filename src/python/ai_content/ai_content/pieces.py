"""Take single skills and agents from an upstream archive that is not a plugin marketplace."""

from __future__ import annotations

import posixpath
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Mapping, Sequence

from ai_content.tree import ContentError, Directory, Entry, File, Tree, check_links, is_within

if TYPE_CHECKING:
    from ai_content.catalog import Source

# Folders that each host scans. The installer writes only below these.
SKILL_FOLDERS = {
    "antigravity": ".gemini/antigravity-cli/skills",
    "claude": ".claude/skills",
    "codex": ".codex/skills",
    "cursor": ".cursor/skills",
}
AGENT_FOLDERS = {"claude": ".claude/agents", "codex": ".codex/agents"}

# A host can load a folder with one of these as a complete plugin, with hooks and MCP servers.
_PLUGIN_NAMES = {".antigravity-plugin", ".claude-plugin", ".codex-plugin", ".cursor-plugin", ".plugin", "plugin.json"}

# Codex ignores an agent that exceeds one of these, with only a warning at startup.
_CODEX_NAME_LIMIT = 64
_CODEX_DESCRIPTION_LIMIT = 1024
_TOML_ESCAPES = {
    "\\": "\\\\",
    '"': '\\"',
    "\b": "\\b",
    "\t": "\\t",
    "\n": "\\n",
    "\f": "\\f",
    "\r": "\\r",
}


@dataclass(frozen=True)
class FolderCopy:
    """A folder of a host that this repository owns."""

    source: str
    host: str
    path: str  # relative to the home directory
    tree: Mapping[str, Entry]
    pins: Mapping[str, Any]


@dataclass(frozen=True)
class PluginSkill:
    """An upstream skill that goes into an authored plugin."""

    name: str
    plugin: str
    hosts: tuple[str, ...]
    tree: Mapping[str, Entry]


def _location(source: Source, name: str) -> str:
    """Return the path of a selected skill or agent in the archive."""
    if source.kind == "agents":
        name = f"{name}.md"
    elif source.skill_file is not None:
        return source.skill_file
    return posixpath.normpath(f"{source.root}/{name}")


def _missing(source: Source, name: str) -> ContentError:
    return ContentError(f"the archive has no {source.kind[:-1]} {_location(source, name)!r}")


def selected_content(source: Source, tree: Mapping[str, Entry]) -> Tree:
    """Return the archive content that a declaration names, also when it is not enabled.

    The other files of the archive cannot reach a host, so the lock leaves them out.
    """
    content: Tree = {}
    for name, selection in source.select.items():
        path = _location(source, name)
        if (
            source.kind == "skills"
            and selection.install
            and any(
                other.startswith(f"{path}/") and other[len(path) + 1 :].split("/")[0].casefold() in _PLUGIN_NAMES
                for other in tree
            )
        ):
            raise ContentError(f"{path!r} is a plugin and not only a skill")
        if source.skill_file is not None and path in tree:
            content["SKILL.md"] = tree[path]  # The name that a host gets decides how the lock reads it.
        elif path in tree:
            content.update({other: entry for other, entry in tree.items() if is_within(other, path)})
        elif selection.install:
            raise _missing(source, name)
    return content


def _skill(source: Source, name: str, tree: Mapping[str, Entry]) -> Tree:
    path = _location(source, name)
    entry = tree.get(path)
    if source.skill_file is not None and isinstance(entry, File):
        return {"SKILL.md": entry}
    if source.skill_file is not None or not isinstance(entry, Directory):
        raise _missing(source, name)
    check_links(tree, path)
    skill = {other[len(path) + 1 :]: item for other, item in tree.items() if other.startswith(f"{path}/")}
    if not isinstance(skill.get("SKILL.md"), File):
        raise ContentError(f"{path!r} has no SKILL.md")
    return skill


def take_skills(source: Source, tree: Mapping[str, Entry]) -> tuple[Sequence[PluginSkill], Sequence[FolderCopy]]:
    """Return the skills for authored plugins, and the skills that go directly to a host."""
    skills: list[PluginSkill] = []
    copies: list[FolderCopy] = []
    for name, selection in source.select.items():
        if not selection.install:
            continue
        content = _skill(source, name, tree)
        if selection.plugin is not None:
            skills.append(PluginSkill(name, selection.plugin, selection.hosts, content))
            continue
        copies.extend(
            FolderCopy(source.name, host, f"{SKILL_FOLDERS[host]}/{name}", content, source.pins)
            for host in selection.hosts
        )
    return skills, copies


@dataclass(frozen=True)
class _Agent:
    name: str
    description: str  # the complete frontmatter line
    body: str
    file: File


def _read_agent(path: str, file: File) -> _Agent:
    try:
        lines = file.data.decode("utf-8").split("\n")
    except UnicodeDecodeError as error:
        raise ContentError(f"agent {path!r} is not UTF-8") from error
    if lines[0] != "---" or "---" not in lines[1:]:
        raise ContentError(f"agent {path!r} has no complete frontmatter")
    end = lines.index("---", 1)
    description = next((line for line in lines[1:end] if line.startswith("description:")), None)
    if description is None:
        raise ContentError(f"agent {path!r} has no description")
    return _Agent(posixpath.basename(path)[: -len(".md")], description, "\n".join(lines[end + 1 :]), file)


def _as_skill(agent: _Agent) -> File:
    return File(f"---\nname: {agent.name}\n{agent.description}\n---\n{agent.body}".encode())


def _toml_string(value: str) -> str:
    """Quote text on one line. The multi-line form has more cases that need an escape."""
    text = "".join(
        _TOML_ESCAPES.get(char, f"\\u{ord(char):04X}" if char < " " or char == "\x7f" else char) for char in value
    )
    return f'"{text}"'


def _as_codex_role(agent: _Agent) -> File:
    description = agent.description.partition(":")[2].strip()
    if not description:
        raise ContentError(f"agent {agent.name!r} has an empty description")
    for what, value, limit in (
        ("name", agent.name, _CODEX_NAME_LIMIT),
        ("description", description, _CODEX_DESCRIPTION_LIMIT),
    ):
        if len(value) > limit:
            raise ContentError(f"agent {agent.name!r}: the {what} has {len(value)} characters. Codex permits {limit}")
    fields = {"name": agent.name, "description": description, "developer_instructions": agent.body.strip()}
    return File("".join(f"{key} = {_toml_string(value)}\n" for key, value in fields.items()).encode())


def take_agents(source: Source, tree: Mapping[str, Entry]) -> Sequence[FolderCopy]:
    """Return one folder for each host with native agents, and one skill for each agent on the other hosts."""
    native: dict[str, Tree] = {}
    copies: list[FolderCopy] = []
    for name, selection in source.select.items():
        if not selection.install:
            continue
        path = _location(source, name)
        file = tree.get(path)
        if not isinstance(file, File):
            raise _missing(source, name)
        agent = _read_agent(path, file)
        for host in selection.hosts:
            if host not in AGENT_FOLDERS:
                skill = {"SKILL.md": _as_skill(agent)}
                copies.append(FolderCopy(source.name, host, f"{SKILL_FOLDERS[host]}/{agent.name}", skill, source.pins))
                continue
            entry, suffix = (_as_codex_role(agent), "toml") if host == "codex" else (File(file.data), "md")
            folder = native.setdefault(host, {})
            if f"{agent.name}.{suffix}" in folder:
                raise ContentError(f"two selected agents have the name {agent.name!r}")
            folder[f"{agent.name}.{suffix}"] = entry
    copies.extend(
        FolderCopy(source.name, host, f"{AGENT_FOLDERS[host]}/{source.name}", folder, source.pins)
        for host, folder in sorted(native.items())
    )
    return copies
