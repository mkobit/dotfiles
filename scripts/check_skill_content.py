"""Check the content of rendered Agent Skills."""

import argparse
import re
import sys
from collections.abc import Iterator
from pathlib import Path

import tiktoken
import yaml
from markdown_it import MarkdownIt

BODY_TOKEN_LIMIT = 5_000
SKILL_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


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
    except yaml.YAMLError as error:
        yield f"invalid YAML frontmatter: {error}"
        return
    if not isinstance(metadata, dict):
        yield "YAML frontmatter must be a mapping"
        return
    name = metadata.get("name")
    if not isinstance(name, str) or len(name) > 64 or not SKILL_NAME.fullmatch(name) or name != expected_name:
        yield f"name must be a valid skill name that matches the directory ({expected_name})"
    description = metadata.get("description")
    if not isinstance(description, str) or not description.strip() or len(description) > 1024:
        yield "description must be a nonempty string of at most 1,024 characters"


def unclosed_fences(markdown: MarkdownIt, body: str) -> Iterator[tuple[int, str]]:
    for token in markdown.parse(body):
        if token.type != "fence" or token.map is None:
            continue
        start, end = token.map
        # CommonMark allows an implicit close at the end of the enclosing block.
        # The source span includes an explicit closing line that the code content omits.
        content_lines = token.content.count("\n") + int(bool(token.content and not token.content.endswith("\n")))
        if end - start == content_lines + 1:
            yield start + 1, token.markup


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
        for line, marker in unclosed_fences(markdown, body):
            yield f"{relative}:{offset + line}: unclosed {marker} code fence"


def main() -> int:
    """Check each skill under the rendered root and report all failures."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Directory containing rendered skills")
    root = parser.parse_args().root
    skills = sorted(root.rglob("SKILL.md"))
    if not skills:
        print(f"{root}: no rendered skills found", file=sys.stderr)
        return 1
    markdown = MarkdownIt("commonmark")
    encoding = tiktoken.get_encoding("o200k_base")
    errors = [error for skill in skills for error in check_skill(root, skill, markdown, encoding)]
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
