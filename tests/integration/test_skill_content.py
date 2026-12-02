"""Test the skill content checker against rendered skill directories."""

import re
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("tiktoken")

CHECKER = Path(__file__).resolve().parents[2] / "scripts/check_skill_content.py"
SKILL = Path("marketplace/plugins/sample/skills/example/SKILL.md")
FRONTMATTER = "---\nname: example\ndescription: Validate a sample skill.\n---\n"


@pytest.fixture
def check_skill_content(tmp_path):
    """Write rendered files and run the checker against their common root."""

    def check(files):
        for relative_path, content in files.items():
            path = tmp_path / relative_path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        result = subprocess.run(
            [sys.executable, str(CHECKER), str(tmp_path)],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        return result.returncode, result.stdout + result.stderr

    return check


def test_accepts_nested_skill_with_closed_fences(check_skill_content, tmp_path):
    body = "```sh\nexit 0\n```\n\n~~~text\nexample\n~~~\n"
    reference = SKILL.parent / "references/examples/snippet.md"
    status, output = check_skill_content(
        {
            SKILL: "---\nname: example\ndescription: >\n  Validate a sample skill.\n---\n" + body,
            reference: "````markdown\n```sh\nexit 0\n```\n````\n",
            Path("outside.md"): "```\nThis file is outside the skill.\n",
        }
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
    ],
)
def test_rejects_invalid_frontmatter(check_skill_content, content, diagnostic):
    status, output = check_skill_content({SKILL: content})

    assert status == 1, output
    assert str(SKILL) in output
    assert re.search(diagnostic, output, re.IGNORECASE), output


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
