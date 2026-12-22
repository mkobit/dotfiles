"""Check the content of rendered or built Agent Skills."""

import argparse
import ast
import json
import re
import subprocess
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import unquote, urlsplit

import tiktoken
import yaml
from check_skill_metadata import display_name_error
from check_skill_plugins import HOST_MANIFESTS, plugin_errors
from markdown_it import MarkdownIt
from markdown_it.token import Token

BODY_TOKEN_LIMIT = 5_000
SKILL_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
GO_TEMPLATE = re.compile(r"\{\{.*?\}\}", re.DOTALL)
PLUGIN_ROOT = Path(".local/share/agent-plugins/marketplace/plugins")
MARKETPLACE_INDEXES = {"claude": ".claude-plugin/marketplace.json", "codex": ".agents/plugins/marketplace.json"}


def split_frontmatter(text: str) -> tuple[str | None, str, int]:
    """Return YAML, the Markdown body, and the number of preceding lines."""
    lines = text.splitlines(keepends=True)
    if lines and lines[0].rstrip() == "---":
        for index, line in enumerate(lines[1:], start=1):
            if line.rstrip() == "---":
                return "".join(lines[1:index]), "".join(lines[index + 1 :]), index + 1
    return None, text, 0


def frontmatter_errors(source: str | None, expected_name: str) -> Iterator[str]:
    if source is None:
        yield "missing or unclosed YAML frontmatter"
        return
    try:
        metadata = yaml.safe_load(source)
        node = yaml.compose(source, Loader=yaml.SafeLoader)
    except yaml.YAMLError as error:
        yield f"invalid YAML frontmatter: {error}"
        return
    if not isinstance(metadata, dict):
        yield "YAML frontmatter must be a mapping"
        return
    if isinstance(node, yaml.MappingNode):
        keys = set()
        for key, _ in node.value:
            if isinstance(key, yaml.ScalarNode):
                if key.value in keys:
                    yield f"duplicate YAML frontmatter key: {key.value}"
                keys.add(key.value)
    name = metadata.get("name")
    if not isinstance(name, str) or len(name) > 64 or not SKILL_NAME.fullmatch(name) or name != expected_name:
        yield f"name must be a valid skill name that matches the directory ({expected_name})"
    description = metadata.get("description")
    if not isinstance(description, str) or not description.strip() or len(description) > 1024:
        yield "description must be a nonempty string of at most 1,024 characters"


def reject_json_constant(value: str) -> None:
    raise ValueError(f"{value} is not a JSON value")


def code_fence_error(token: Token, span: int) -> str | None:
    # CommonMark allows implicit closure, so require an additional line for the closing fence.
    content_lines = token.content.count("\n") + int(bool(token.content and not token.content.endswith("\n")))
    if span == content_lines + 1:
        return f"unclosed {token.markup} code fence"

    info = token.info.split()
    if not info:
        return None
    language = info[0].lower()
    try:
        match language:
            case "sh" | "bash":
                result = subprocess.run(
                    [language, "-n"], input=token.content, capture_output=True, text=True, check=False, env={}
                )
                # Bash 3.2 can report an unterminated array and still exit zero.
                if result.returncode or result.stderr.strip():
                    return f"invalid {language} block: {result.stderr.strip()}"
            case "yaml" | "yml":
                list(yaml.safe_load_all(token.content))
            case "toml":
                tomllib.loads(token.content)
            case "json":
                json.loads(token.content, parse_constant=reject_json_constant)
            case "python":
                ast.parse(token.content)
    except tomllib.TOMLDecodeError as error:
        if not GO_TEMPLATE.search(token.content):
            return f"invalid {language} block: {error}"
    except (ValueError, yaml.YAMLError, SyntaxError, OSError) as error:
        return f"invalid {language} block: {error}"
    return None


def link_error(root: Path, source: Path, destination: str) -> str | None:
    try:
        url = urlsplit(destination)
        if url.scheme or url.netloc or not url.path or url.path.startswith("/"):
            return None
        target = (source.parent / unquote(url.path)).resolve()
    except (OSError, ValueError) as error:
        return f"invalid relative file reference {destination!r}: {error}"
    if not target.is_relative_to(root):
        return f"relative file reference {destination!r} escapes the rendered root"
    if not target.exists():
        return f"relative file reference {destination!r} does not exist"
    return None


def markdown_errors(root: Path, path: Path, tokens: list[Token]) -> Iterator[tuple[int, str]]:
    for token in tokens:
        if token.map is None:
            continue
        start, end = token.map
        if token.type == "fence" and (error := code_fence_error(token, end - start)):
            yield start + 1, error
        for child in token.children or ():
            if child.type in {"link_open", "image"}:
                destination = child.attrGet("href" if child.type == "link_open" else "src")
                if isinstance(destination, str) and (error := link_error(root, path, destination)):
                    yield start + 1, error


def check_skill(root: Path, skill: Path, markdown: MarkdownIt, encoding: tiktoken.Encoding) -> Iterator[str]:
    for path in sorted(skill.parent.rglob("*.md")):
        relative = path.relative_to(root)
        try:
            frontmatter, body, offset = split_frontmatter(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError) as error:
            yield f"{relative}: {error}"
            continue
        if path == skill:
            for error_text in frontmatter_errors(frontmatter, skill.parent.name):
                yield f"{relative}: {error_text}"
            count = len(encoding.encode_ordinary(body))
            print(f"{relative}: {count} body tokens")
            if count > BODY_TOKEN_LIMIT:
                yield f"{relative}: {count} body tokens exceeds the {BODY_TOKEN_LIMIT} token limit"
        for line, error in markdown_errors(root, path, markdown.parse(body)):
            yield f"{relative}:{offset + line}: {error}"


def built_errors(tree: Path, host: str, catalog: dict) -> Iterator[str]:
    """Check one `<host>/<marketplace>` compiler tree against the rendered authored plugin catalog."""
    expected = {
        name: {"enabled": True, "packages": {host: f"plugins/{name}"}, "skills": {host: plugin["skills"][host]}}
        for name, plugin in sorted(catalog.items())
        if plugin["enabled"] and host in plugin["hosts"] and plugin["marketplace"] == tree.name
    }
    plugins = tree / "plugins"
    built = sorted(path.name for path in plugins.glob("*"))
    if built != list(expected):
        yield f"{plugins}: built plugins {built} must be {list(expected)}"
    yield from plugin_errors(plugins, catalog=expected)
    for other, location in HOST_MANIFESTS.items():
        if other != host:
            yield from (f"{path}: manifest of another host" for path in sorted(plugins.glob(f"*/{location}")))
    if index := MARKETPLACE_INDEXES.get(host):
        entries = json.loads((tree / index).read_text(encoding="utf-8"))["plugins"]
        listed = {entry["name"]: entry["source"]["path"] if host == "codex" else entry["source"] for entry in entries}
        if listed != {name: f"./plugins/{name}" for name in expected}:
            yield f"{tree / index}: entries {listed} must list each built plugin folder"
    if host == "codex":
        for skill in sorted(plugins.glob("*/skills/*/SKILL.md")):
            if error := display_name_error(skill.parent, agents="agents"):
                yield error


def main(argv: list[str] | None = None) -> int:
    """Check each skill under the rendered root and report all failures."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Directory containing rendered skills")
    parser.add_argument("--plugin-catalog", type=Path, help="Rendered authored plugin catalog JSON")
    parser.add_argument("--skill-externals", type=Path, help="Rendered skill external declarations in TOML")
    parser.add_argument(
        "--built-host",
        choices=sorted(HOST_MANIFESTS),
        help="Treat the root as the <marketplace> tree that the compiler built for this host",
    )
    args = parser.parse_args(argv)
    if args.built_host and not args.plugin_catalog:
        parser.error("--built-host needs --plugin-catalog")
    root = args.root.resolve()
    skills = sorted(root.rglob("SKILL.md"))
    if not skills:
        print(f"{root}: no rendered skills found", file=sys.stderr)
        return 1
    markdown = MarkdownIt("commonmark")
    encoding = tiktoken.get_encoding("o200k_base")
    errors = [error for skill in skills for error in check_skill(root, skill, markdown, encoding)]
    if args.plugin_catalog:
        try:
            catalog = json.loads(args.plugin_catalog.read_text(encoding="utf-8"))
            if args.built_host:
                errors.extend(built_errors(root, args.built_host, catalog))
            externals = tomllib.loads(args.skill_externals.read_text(encoding="utf-8")) if args.skill_externals else {}
            excluded = [
                Path(path).relative_to(PLUGIN_ROOT) for path in externals if Path(path).is_relative_to(PLUGIN_ROOT)
            ]
            if not args.built_host:
                errors.extend(plugin_errors(root, excluded_skills=excluded, catalog=catalog))
        except (ValueError, KeyError, TypeError, OSError) as error:
            errors.append(f"invalid rendered plugin input: {error}")
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
