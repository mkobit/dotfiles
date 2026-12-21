import json
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest
from typer.testing import CliRunner

from bin_updater import publisher
from bin_updater.publisher import approved_catalog

ROOT = Path(__file__).resolve().parents[4]
runner = CliRunner()
BASE = """[bin.bkt]
version = "0.8.2"
minimum_release_age = "60d"

[bin.bkt.github_releases]
repo = "example/bkt"

[bin.bkt.github_releases.platforms]
linux_amd64 = "x86_64"

[bin.bkt.github_releases.checksums]
linux_amd64 = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
"""
NEW = BASE.replace("0.8.2", "0.8.3").replace("a" * 64, "b" * 64)


@pytest.fixture(autouse=True)
def stub_chezmoi_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    source = ROOT / "src/chezmoi/.chezmoidata/bin-updates.toml"
    policy = tomllib.loads(source.read_text(encoding="utf-8"))["bin_updates"]
    monkeypatch.setattr(publisher, "update_policy", lambda: policy)


def test_publisher_uses_trusted_catalog_bytes() -> None:
    candidate = NEW.replace('version = "0.8.3"', 'version = "0.8.3" # Added by generator')
    assert approved_catalog(BASE, candidate, "bkt") == (NEW, "0.8.2", "0.8.3")


@pytest.mark.parametrize(
    "candidate",
    [
        NEW.replace("60d", "0d"),
        NEW.replace("example/bkt", "other/bkt"),
        NEW.replace("0.8.3", "0.8.1"),
        NEW.replace("b" * 64, "not a checksum"),
        NEW.replace(f'linux_amd64 = "{"b" * 64}"', f'other = "{"b" * 64}"'),
    ],
)
def test_publisher_rejects_disallowed_catalog_edit(candidate: str) -> None:
    with pytest.raises(ValueError):
        approved_catalog(BASE, candidate, "bkt")


def test_publisher_checks_remote_lease(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = tmp_path / "repo"
    remote = tmp_path / "remote"
    subprocess.run(["git", "init", "--quiet", "--bare", str(remote)], check=True)
    subprocess.run(["git", "init", "--quiet", "-b", "main", str(repo)], check=True)
    monkeypatch.chdir(repo)
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Fixture")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "fixture@example.com")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "Fixture")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "fixture@example.com")
    command = publisher.command
    catalog = Path("src/chezmoi/.chezmoidata/bin/bkt.toml")
    catalog.parent.mkdir(parents=True)
    catalog.write_text(BASE, encoding="utf-8")
    command("git", "add", ".")
    command("git", "-c", "commit.gpgsign=false", "commit", "-m", "Add catalog")
    command("git", "remote", "add", "origin", str(remote))
    command("git", "push", "origin", "main")
    base = command("git", "rev-parse", "HEAD").strip()
    directory = tmp_path / "index"
    directory.mkdir()
    ref = "refs/heads/automation/bin-update-bkt"

    def concurrent_push(*args, **kwargs):
        if "push" in args:
            command("git", "push", "origin", f"{base}:{ref}")
        return command(*args, **kwargs)

    monkeypatch.setattr(publisher, "command", concurrent_push)
    with pytest.raises(subprocess.CalledProcessError):
        publisher.update_branch("bkt", catalog, NEW, "chore(deps): bump bkt from 0.8.2 to 0.8.3", base, directory)
    assert publisher.remote_tip(ref) == base


MISE_BASE = """[mise.global_tools.java]
version = "temurin-21.0.12+101.0.LTS"

[mise.global_tools.node]
version = "22.23.2"
"""
MISE_NEW = MISE_BASE.replace("temurin-21.0.12+101.0.LTS", "temurin-21.0.13+9.0.LTS")


def test_publisher_updates_only_selected_mise_pin() -> None:
    candidate = MISE_NEW.replace('version = "temurin-21.0.13+9.0.LTS"', 'version = "temurin-21.0.13+9.0.LTS" # Hint')
    assert approved_catalog(MISE_BASE, candidate, "mise-java") == (
        MISE_NEW,
        "temurin-21.0.12+101.0.LTS",
        "temurin-21.0.13+9.0.LTS",
    )


@pytest.mark.parametrize(
    "candidate",
    [
        MISE_NEW.replace("21.0.13", "25.0.13"),
        MISE_NEW.replace("21.0.13+9", "21.0.12+9"),
        MISE_NEW.replace("22.23.2", "22.23.5"),
        MISE_NEW + '\n[mise.updates]\nminimum_release_age = "0d"\n',
    ],
)
def test_publisher_rejects_disallowed_mise_pin_edit(candidate: str) -> None:
    with pytest.raises(ValueError):
        approved_catalog(MISE_BASE, candidate, "mise-java")


def test_mise_generator_isolates_updates_and_failures(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = (
        MISE_BASE
        + """
[mise.global_tools.bun]
version = "1.4.4"

[mise.global_tools.ollama]
version = "0.40.16"

[mise.global_tools.python]
version = "3.14.10"
"""
    )
    versions = {
        "bun@1": "1.4.4",
        "java@temurin-21": "temurin-21.0.13+9.0.LTS",
        "node@22": "22.23.5",
        "python@3.14": "3.14.11",
    }

    def command(*args: str) -> str:
        if args[0] == "git":
            assert args == ("git", "show", "HEAD:src/chezmoi/.chezmoidata/mise_global_tools.toml")
            return source
        assert args[:5] == ("mise", "ls-remote", "--json", "--minimum-release-age", "21d")
        if args[5] == "ollama":
            raise subprocess.CalledProcessError(1, args)
        rows = [{"version": versions[args[5]], "created_at": "2025-01-02T00:00:00Z"}]
        if args[5] == "python@3.14":
            rows.extend(
                [
                    {"version": "3.14.99"},
                    {"version": "3.14.98", "created_at": "2099-01-01T00:00:00Z"},
                    {"version": "3.15.1", "created_at": "2025-01-02T00:00:00Z"},
                ]
            )
        return json.dumps(rows)

    monkeypatch.setattr(publisher, "command", command)
    publisher.generate_mise_updates(tmp_path, "all")

    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "failures.txt",
        "mise-java.json",
        "mise-java.toml",
        "mise-node.json",
        "mise-node.toml",
        "mise-python.json",
        "mise-python.toml",
    ]
    assert (tmp_path / "failures.txt").read_text() == "mise-ollama\n"
    for tool in ("mise-java", "mise-node", "mise-python"):
        candidate = (tmp_path / f"{tool}.toml").read_text()
        approved, old, new = approved_catalog(source, candidate, tool)
        assert approved == candidate
        report = json.loads((tmp_path / f"{tool}.json").read_text())[0]
        assert report["old_version"] == old
        assert report["new_version"] == new
        assert f"| `{old}` | `{new}` | 2025-01-02 | `21d` |" in report["pr_body"]
    node_report = json.loads((tmp_path / "mise-node.json").read_text())[0]
    assert node_report["pr_body"].endswith(
        "<details>\n<summary>Release notes</summary>\n\n"
        "[Read the upstream release notes](https://nodejs.org/en/blog/release/v22.23.5)\n\n</details>\n"
    )


@pytest.mark.parametrize(
    "tool, old, new",
    [
        ("python", "3.14.10", "3.15.1"),
        ("python", "3.14.10", "4.0.0"),
        ("ollama", "0.40.16", "1.0.0-rc.1"),
    ],
)
def test_publisher_rejects_mise_updates_outside_supported_series(tool: str, old: str, new: str) -> None:
    source = f'[mise.global_tools.{tool}]\nversion = "{old}"\n'
    with pytest.raises(ValueError, match="supported mise release series"):
        approved_catalog(source, source.replace(old, new), f"mise-{tool}")


def test_publisher_accepts_ollama_major_update() -> None:
    source = '[mise.global_tools.ollama]\nversion = "0.40.16"\n'
    candidate = source.replace("0.40.16", "1.0.0")
    assert approved_catalog(source, candidate, "mise-ollama") == (candidate, "0.40.16", "1.0.0")


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("case", ["fits", "expands", "contracts", "raw-oversize", "mise-oversize", "details-oversize"])
def test_publisher_does_not_send_mentions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, existing: bool, case: str
) -> None:
    publish = publisher.publish
    publication = publish.__globals__
    name, old, new, original, updated = "bkt", "0.8.2", "0.8.3", BASE, NEW
    upstream = "https://github.com/example/bkt/releases"
    if case == "mise-oversize":
        name, old, new = "mise-bun", "1.2.3", "1.2.4"
        original = f'[mise.global_tools.bun]\nversion = "{old}"\n'
        updated = original.replace(old, new)
        upstream = "https://bun.com/blog/bun-v1.2.4"
    body = (
        "Thanks @alice and @alice-dev, &#64;bob, &#x40;carol, and &commat;org/team.\n"
        "[@maintainer](https://unpkg.com/@scope/tool@1.2.3/README.md)\n"
        "Contact help@example.org. Keep &#640; and &#x400;.\n"
        "[Unclosed](https://example.org/@alice\n"
    )
    title = f"chore(deps): bump {name} from {old} to {new}"
    summary = (
        "| Current version | Target version | Target release date (UTC) | Cooldown |\n"
        "| --- | --- | --- | --- |\n"
        f"| `{old}` | `{new}` | 2020-01-01 | `21d` |\n\n"
    )
    if case == "expands":
        body = "@alice, " * 8000
    elif case == "contracts":
        body = "&commat;alice, " * 7000
    elif case == "details-oversize":
        body = (
            summary + "<details>\n<summary>Release notes</summary>\n\n> @alice\n> " + "x" * 65536 + "\n\n</details>\n"
        )
    elif case.endswith("oversize"):
        body = summary + "```\n@alice\n" + "x" * 65536
    (tmp_path / f"{name}.toml").write_text(updated, encoding="utf-8")
    (tmp_path / f"{name}.json").write_text(
        json.dumps(
            [
                {
                    "changed": True,
                    "tool_name": name,
                    "old_version": old,
                    "new_version": new,
                    "pr_title": title,
                    "pr_body": body,
                }
            ]
        ),
        encoding="utf-8",
    )
    sent = []

    def command(*args: str, stdin: str | None = None) -> str:
        if args[:2] == ("git", "show"):
            return original
        if existing:
            assert args[:4] == ("gh", "api", "--method", "PATCH")
            assert stdin is not None
            payload = json.loads(stdin)
            assert payload["title"] == title
            sent.append(payload["body"])
        else:
            assert args[:3] == ("gh", "pr", "create")
            assert args[args.index("--title") + 1] == title
            sent.append(Path(args[args.index("--body-file") + 1]).read_text(encoding="utf-8"))
        return ""

    monkeypatch.setitem(publication, "command", command)
    monkeypatch.setitem(publication, "open_pr", lambda *_: {"number": 3, "head": {"sha": "head"}} if existing else None)
    monkeypatch.setitem(publication, "update_branch", lambda *_: (f"automation/bin-update-{name}", "head"))
    monkeypatch.setitem(publication, "remote_tip", lambda ref: "base" if ref == "refs/heads/main" else "head")
    publish(name, tmp_path, "base", "example/repo")
    if case == "contracts":
        assert sent == ["@\u200balice, " * 7000]
        return
    if case != "fits":
        (published,) = sent
        intro, preview = published.split("\n\n", 1)
        assert f"[Read the full upstream release notes]({upstream})" in intro
        assert len(published) <= 65536
        if case.endswith("oversize"):
            assert preview.startswith(summary)
        if case == "details-oversize":
            assert preview.startswith(summary + "<details>\n<summary>Release notes</summary>\n\n>")
            assert preview.endswith("\n\n</details>")
        assert "@alice" not in preview
        assert "[alice](https://github.com/alice)" in preview
        return
    assert sent == [
        (
            "Thanks [alice](https://github.com/alice) and [alice-dev](https://github.com/alice-dev), "
            "@\u200bbob, @\u200bcarol, and @\u200borg/team.\n"
            "[@\u200bmaintainer](https://unpkg.com/%40scope/tool%401.2.3/README.md)\n"
            "Contact help@\u200bexample.org. Keep &#640; and &#x400;.\n"
            "[Unclosed](https://example.org/%40alice\n"
        )
    ]


@pytest.mark.parametrize("report_size", [600_000, 8 * 1024 * 1024 + 1])
def test_publisher_checks_the_report_transfer_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, report_size: int
) -> None:
    base = "a" * 40
    monkeypatch.setenv("GITHUB_REPOSITORY", "example/repo")
    monkeypatch.setenv("GITHUB_SHA", base)
    monkeypatch.setenv("GH_TOKEN", "test-token")
    monkeypatch.setattr(publisher, "command", lambda *_: base)
    monkeypatch.setattr(publisher, "remote_tip", lambda *_: base)
    sent: list[str] = []
    monkeypatch.setattr(publisher, "publish", lambda name, *_: sent.append(name))
    (tmp_path / "bkt.toml").write_text(NEW, encoding="utf-8")
    with (tmp_path / "bkt.json").open("wb") as report:
        report.truncate(report_size)

    result = runner.invoke(publisher.app, [str(tmp_path)])
    if report_size == 600_000:
        assert result.exit_code == 0, result.output
        assert sent == ["bkt"]
    else:
        assert result.exit_code == 2
        assert "bkt.json exceeds the 8,388,608-byte transfer limit" in result.output
        assert not sent


@pytest.mark.parametrize(
    "command",
    [
        ["bin-updater", "--help"],
        ["bin-updater-publish", "--help"],
        ["python", ".github/scripts/publish-bin-updates.py", "--help"],
    ],
)
def test_bin_updater_package_runs_isolated(command: list[str]) -> None:
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("uv is not on PATH")
    result = subprocess.run(
        [uv, "run", "--frozen", "--offline", "--isolated", "--no-dev", "--package", "bin-updater", *command],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


PLUGIN_BASE = f"""[ai.plugins.demo]
version = "1.0.0"
repo = "example/demo"
# Skills reviewed at v1.0.0.
ref = "{"a" * 40}"
sha256 = "{"1" * 64}"
"""
PLUGIN_NEW = PLUGIN_BASE.replace('"1.0.0"', '"1.1.0"').replace("a" * 40, "b" * 40).replace("1" * 64, "2" * 64)


def test_publisher_approves_plugin_pin_with_trusted_bytes() -> None:
    approved = PLUGIN_NEW
    assert approved_catalog(PLUGIN_BASE, PLUGIN_NEW + "# injected\n", "ai-plugin-demo") == (approved, "1.0.0", "1.1.0")


@pytest.mark.parametrize(
    "candidate",
    [
        PLUGIN_NEW.replace("example/demo", "other/demo"),
        PLUGIN_NEW.replace('"1.1.0"', '"0.9.0"'),
        PLUGIN_NEW.replace("b" * 40, "not-a-commit"),
        PLUGIN_NEW.replace("2" * 64, "not a checksum"),
        PLUGIN_NEW + 'path = "elsewhere"\n',
    ],
)
def test_publisher_rejects_disallowed_plugin_edit(candidate: str) -> None:
    with pytest.raises(ValueError):
        approved_catalog(PLUGIN_BASE, candidate, "ai-plugin-demo")


def test_publisher_maps_plugin_name_to_data_file() -> None:
    assert publisher.catalog_path("ai-plugin-egm") == Path("src/chezmoi/.chezmoidata/ai/plugins/egm.toml")


def test_publisher_maps_mise_runtime_and_binary_to_separate_files() -> None:
    assert publisher.catalog_path("mise-python") == Path("src/chezmoi/.chezmoidata/mise_global_tools.toml")
    assert publisher.catalog_path("mise") == Path("src/chezmoi/.chezmoidata/bin/mise.toml")
