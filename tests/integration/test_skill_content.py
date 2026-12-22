"""Test the skill content checker against rendered skill directories."""

import json
import re
import shlex
import subprocess
import sys
from importlib import import_module
from pathlib import Path

import pytest

pytest.importorskip("tiktoken")

CHECKER = Path(__file__).resolve().parents[2] / "scripts/check_skill_content.py"
SKILL = Path("marketplace/plugins/sample/skills/example/SKILL.md")
FRONTMATTER = "---\nname: example\ndescription: Validate a sample skill.\n---\n"


@pytest.fixture(scope="module")
def skill_content_main():
    with pytest.MonkeyPatch.context() as patch:
        patch.syspath_prepend(str(CHECKER.parent))
        return import_module(CHECKER.stem).main


@pytest.fixture
def check_skill_content(tmp_path, capsys, skill_content_main):
    """Write rendered files and check them through the command entry point."""
    rendered = tmp_path / "rendered"
    rendered.mkdir()

    def check(files, *, spawn_cli=False):
        for relative_path, content in files.items():
            path = rendered / relative_path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        if spawn_cli:
            result = subprocess.run(
                [sys.executable, str(CHECKER), str(rendered)],
                capture_output=True,
                text=True,
                check=False,
                timeout=30,
            )
            return result.returncode, result.stdout + result.stderr
        status = skill_content_main([str(rendered)])
        captured = capsys.readouterr()
        return status, captured.out + captured.err

    return check


def test_accepts_nested_skill_with_closed_fences(check_skill_content, tmp_path):
    body = "```sh\nexit 0\n```\n\n~~~text\nexample\n~~~\n"
    reference = SKILL.parent / "references/examples/snippet.md"
    status, output = check_skill_content(
        {
            SKILL: "---\nname: example\ndescription: >\n  Validate a sample skill.\n---\n" + body,
            reference: "````markdown\n```sh\nexit 0\n```\n````\n",
            Path("outside.md"): "```\nThis file is outside the skill.\n",
        },
        spawn_cli=True,
    )

    assert status == 0, output
    assert str(SKILL) in output
    assert str(tmp_path) not in output


@pytest.mark.parametrize(
    ("content", "diagnostic"),
    [
        pytest.param("# Skill without metadata\n", r"front[- ]?matter", id="missing-frontmatter"),
        pytest.param("---\nname: example\n", r"front[- ]?matter", id="unclosed-frontmatter"),
        pytest.param("---\nname: [\n---\n", r"front[- ]?matter|yaml", id="malformed-yaml"),
        pytest.param("---\n- example\n---\n", r"front[- ]?matter|yaml|mapping", id="yaml-sequence"),
        pytest.param("---\ndescription: Example.\n---\n", r"\bname\b", id="missing-name"),
        pytest.param("---\nname: other\ndescription: Example.\n---\n", r"\bname\b", id="wrong-name"),
        pytest.param("---\nname: example\n---\n", r"\bdescription\b", id="missing-description"),
        pytest.param("---\nname: example\ndescription: '  '\n---\n", r"\bdescription\b", id="blank-description"),
        pytest.param(
            "---\nname: alias\nname: example\ndescription: Example.\n---\n",
            r"\bduplicate\b",
            id="duplicate-name-key",
        ),
    ],
)
def test_rejects_invalid_frontmatter(check_skill_content, content, diagnostic):
    status, output = check_skill_content({SKILL: content})

    assert status == 1, output
    assert str(SKILL) in output
    assert re.search(diagnostic, output, re.IGNORECASE), output


@pytest.mark.parametrize(
    ("name", "expected_status"),
    [
        pytest.param("Example", 1, id="uppercase"),
        pytest.param("-example", 1, id="leading-hyphen"),
        pytest.param("example-", 1, id="trailing-hyphen"),
        pytest.param("two--words", 1, id="double-hyphen"),
        pytest.param("a" * 65, 1, id="too-long"),
        pytest.param("a" * 64, 0, id="maximum-length"),
    ],
)
def test_validates_name_that_matches_skill_directory(check_skill_content, name, expected_status):
    skill = SKILL.parent.with_name(name) / "SKILL.md"
    status, output = check_skill_content({skill: f"---\nname: {name}\ndescription: Example.\n---\n"})

    assert status == expected_status, output
    assert str(skill) in output
    if expected_status == 1:
        assert re.search(r"\bname\b", output, re.IGNORECASE), output


def test_accepts_existing_local_links_and_skips_non_file_links(check_skill_content):
    reference = SKILL.parent / "references/a guide.md"
    image = SKILL.parent / "assets/sample image.svg"
    sibling = SKILL.parent.with_name("other") / "SKILL.md"
    body = """\
[Guide](references/a%20guide.md?format=full#section)
[Other skill](../other/SKILL.md#section)
[Example website](https://example.invalid/remote.md)
[Section](#section)

```markdown
[Missing example](not-a-real-file.md)
![Missing example image](not-a-real-image.svg)
```
"""
    status, output = check_skill_content(
        {
            SKILL: FRONTMATTER + body,
            reference: "![Sample image][logo]\n\n[logo]: ../assets/sample%20image.svg?size=small#icon\n",
            image: '<svg xmlns="http://www.w3.org/2000/svg"/>',
            sibling: "---\nname: other\ndescription: Example.\n---\n",
        }
    )

    assert status == 0, output


@pytest.mark.parametrize(
    ("body", "target"),
    [
        pytest.param("[Guide](missing-guide.md)\n", "missing-guide.md", id="inline-link"),
        pytest.param("![Image](missing-image.svg)\n", "missing-image.svg", id="inline-image"),
        pytest.param("[Guide][read]\n\n[read]: missing-guide.md\n", "missing-guide.md", id="reference-link"),
        pytest.param("![Image][logo]\n\n[logo]: missing-image.svg\n", "missing-image.svg", id="reference-image"),
        pytest.param(
            "[Guide](local%20docs/missing-guide.md?view=full#section)\n",
            "missing-guide.md",
            id="encoded-link-with-query-and-fragment",
        ),
    ],
)
def test_reports_missing_local_targets_in_reference(check_skill_content, body, target):
    reference = SKILL.parent / "references/guide.md"
    status, output = check_skill_content({SKILL: FRONTMATTER, reference: body})

    assert status == 1, output
    assert str(reference) in output
    assert target in output


def test_rejects_link_to_existing_file_outside_scan_root(check_skill_content, tmp_path):
    (tmp_path / "outside.md").write_text("# Outside\n", encoding="utf-8")
    status, output = check_skill_content({SKILL: FRONTMATTER + "[Outside](../../../../../../outside.md)\n"})

    assert status == 1, output
    assert str(SKILL) in output
    assert "outside.md" in output


def test_accepts_syntax_examples_without_executing_shell(check_skill_content, tmp_path):
    marker = tmp_path / "shell-ran"
    body = f"""\
```sh
touch {shlex.quote(str(marker))}
```
```bash
items=(one two)
```
```YAML
items:
  - one
```
```yml
items: [one, two]
```
```toml
[example]
enabled = true
```
```json
{{"enabled": true}}
```
```unknown
{{
```
```
if [
```
"""
    status, output = check_skill_content({SKILL: FRONTMATTER + body})

    assert status == 0, output
    assert not marker.exists()


@pytest.mark.parametrize(
    ("language", "example"),
    [
        ("sh", "if true; then"),
        ("bash", "items=(one two"),
        ("yaml", "items: [one, two"),
        ("yml", "items: [one, two"),
        ("toml", "enabled ="),
        ("json", '{"enabled": true,}'),
    ],
)
def test_reports_opening_line_of_invalid_syntax_example(check_skill_content, language, example):
    reference = SKILL.parent / "references/guide.md"
    status, output = check_skill_content(
        {SKILL: FRONTMATTER, reference: f"# Examples\n\n```{language}\n{example}\n```\n"}
    )

    assert status == 1, output
    assert re.search(rf"{re.escape(str(reference))}[^\n]*(?::|line\s+)3\b", output), output


@pytest.mark.parametrize(
    "body",
    [
        pytest.param("# Example\n\n```sh\nexit 0\n", id="missing-close"),
        pytest.param("# Example\n\n```sh\nexit 0\n~~~\n", id="different-marker"),
        pytest.param("# Example\n\n````markdown\nExample\n```\n", id="short-close"),
    ],
)
def test_reports_line_of_unclosed_skill_fence(check_skill_content, body):
    status, output = check_skill_content({SKILL: FRONTMATTER + body})

    assert status == 1, output
    assert re.search(rf"{re.escape(str(SKILL))}[^\n]*(?::|line\s+)7\b", output), output
    assert "fence" in output.lower()


def test_reports_line_of_unclosed_reference_fence(check_skill_content):
    reference = SKILL.parent / "references/examples/snippet.md"
    status, output = check_skill_content(
        {
            SKILL: FRONTMATTER + "Read the reference.\n",
            reference: "# Example\n\n~~~text\nExample\n",
        }
    )

    assert status == 1, output
    assert re.search(rf"{re.escape(str(reference))}[^\n]*(?::|line\s+)3\b", output), output
    assert "fence" in output.lower()


@pytest.mark.parametrize(("token_count", "expected_status"), [(5000, 0), (5001, 1)])
def test_enforces_skill_body_token_limit(check_skill_content, token_count, expected_status):
    # Each occurrence of " hello" encodes as one token in o200k_base.
    status, output = check_skill_content({SKILL: FRONTMATTER + " hello" * token_count})

    assert status == expected_status, output
    assert str(SKILL) in output
    assert re.search(rf"\b{token_count}\b", output), output
    assert "token" in output.lower()


def test_reports_skill_body_count_in_o200k_base(check_skill_content):
    status, output = check_skill_content({SKILL: FRONTMATTER + "お誕生日おめでとう"})

    assert status == 0, output
    assert str(SKILL) in output
    assert re.search(r"\b8\s+(?:body\s+)?tokens?\b", output), output


def test_rejects_empty_scan(check_skill_content):
    status, output = check_skill_content({})

    assert status == 1, output
    assert "skill" in output.lower()


def test_reports_violations_in_multiple_files(check_skill_content):
    reference = SKILL.parent / "references/snippet.md"
    other_skill = SKILL.parent.with_name("other") / "SKILL.md"
    status, output = check_skill_content(
        {
            SKILL: FRONTMATTER + "```sh\nexit 0\n",
            reference: "~~~text\nExample\n",
            other_skill: "---\nname: other\n---\n",
        }
    )

    assert status == 1, output
    assert all(str(path) in output for path in (SKILL, reference, other_skill)), output
    assert "fence" in output.lower()
    assert "description" in output.lower()


def _built_tree(tmp_path):
    """Write one built codex tree, the rendered marketplace that it must equal, and the authored catalog."""
    tree, rendered = tmp_path / "codex/market", tmp_path / "rendered-market"
    for root in (tree, rendered):
        package = root / "plugins/sample"
        skill = package / "skills/example"
        (skill / "agents").mkdir(parents=True)
        (skill / "SKILL.md").write_text(FRONTMATTER)
        (skill / "agents/openai.yaml").write_text('interface:\n  display_name: "Example"\n')
        (package / ".codex-plugin").mkdir()
        manifest = {
            "name": "sample",
            "version": "1",
            "description": "Sample.",
            "author": {"name": "writer"},
            "skills": "./skills",
            "interface": {"capabilities": ["example"]},
        }
        (package / ".codex-plugin/plugin.json").write_text(json.dumps(manifest))
        (root / ".agents/plugins").mkdir(parents=True)
        entry = {"name": "sample", "source": {"source": "local", "path": "./plugins/sample"}}
        index = {"name": "market", "interface": {"displayName": "Market"}, "plugins": [entry]}
        (root / ".agents/plugins/marketplace.json").write_text(json.dumps(index))
    # The rendered package has the manifests of the other hosts too.
    (rendered / "plugins/sample/plugin.json").write_text("{}")
    catalog = tmp_path / "plugins.json"
    plugin = {"enabled": True, "hosts": ["codex"], "marketplace": "market", "packages": {"codex": "plugins/sample"}}
    catalog.write_text(json.dumps({"sample": plugin}))
    return tree, catalog, rendered


def _check_built(skill_content_main, tree, catalog, rendered):
    arguments = ["--built-host", "codex", "--plugin-catalog", str(catalog), "--rendered", str(rendered)]
    return skill_content_main([str(tree), *arguments])


def test_accepts_built_tree(skill_content_main, tmp_path):
    assert _check_built(skill_content_main, *_built_tree(tmp_path)) == 0


@pytest.mark.parametrize(
    ("path", "content", "diagnostic"),
    [
        ("plugins/extra/file", "", "built plugins"),
        ("plugins/sample/notes", "", "files differ"),
        ("plugins/sample/plugin.json", "{}", "files differ"),
        ("plugins/sample/skills/example/SKILL.md", FRONTMATTER + "changed\n", "files differ"),
        ("plugins/sample/.codex-plugin/plugin.json", '{"name": "sample"}', "differ from the rendered manifest"),
        (".agents/plugins/marketplace.json", '{"name": "other"}', "differs from the rendered marketplace index"),
        (".claude-plugin/marketplace.json", "{}", "files outside plugins/"),
        ("plugins/sample/skills/example/agents/openai.yaml", "{}", "interface.display_name"),
    ],
)
def test_rejects_built_tree(skill_content_main, tmp_path, capsys, path, content, diagnostic):
    tree, catalog, rendered = _built_tree(tmp_path)
    (tree / path).parent.mkdir(parents=True, exist_ok=True)
    (tree / path).write_text(content)

    assert _check_built(skill_content_main, tree, catalog, rendered) == 1
    assert diagnostic in capsys.readouterr().err


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(lambda skill: (skill / "agents/openai.yaml").unlink(), id="lost-file"),
        pytest.param(lambda skill: (skill / "SKILL.md").chmod(0o755), id="execute-bit"),
    ],
)
def test_rejects_built_skill_that_differs(skill_content_main, tmp_path, capsys, change):
    tree, catalog, rendered = _built_tree(tmp_path)
    change(tree / "plugins/sample/skills/example")

    assert _check_built(skill_content_main, tree, catalog, rendered) == 1
    assert "files differ" in capsys.readouterr().err


def test_current_catalog_keys_convert_to_the_compiler_keys(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(CHECKER.parent))
    (tmp_path / "dotfiles/sample").mkdir(parents=True)
    ai = {
        "plugins": {"sample": {"author": "old", "host_dirs": {"codex": "codex"}}, "upstream": {"repo": "a/b"}},
        "authored_plugins": {"dotfiles": {"sample": {"description": "New.", "author": "new"}}},
        "plugin_bridge": {
            "default_hosts": ["claude"],
            "marketplaces": {"dotfiles": {"authored": True}, "public": {}},
            "capabilities": {"sample": {"enabled": False, "host_paths": {}}},
        },
    }

    assert import_module("authored_catalog_compat").convert(ai, tmp_path) == {
        "plugins": {},
        "default_hosts": ["claude"],
        "environment": "default",
        "marketplaces": {"dotfiles": {"authored": True}},
        "authored_plugins": {
            "dotfiles": {
                "sample": {"description": "New.", "author": "new", "host_dirs": {"codex": "codex"}, "enabled": False}
            }
        },
    }
