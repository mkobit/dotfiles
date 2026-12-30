"""Ensure mise and editable local tools use the configured source checkout root."""

import subprocess
from pathlib import Path

from chezmoi_cli import ChezmoiCli

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
SCRIPT_DIR = REPOSITORY_ROOT / "src/chezmoi/.chezmoiscripts"
MISE_SCRIPT = SCRIPT_DIR / "run_onchange_after_07_trust-install-repo-mise-tools.sh.tmpl"
LOCAL_TOOLS_SCRIPT = SCRIPT_DIR / "run_onchange_after_08_install-local-bin-tools.sh.tmpl"


def _render(
    template: Path,
    *,
    source_root: Path | None = None,
    destination: Path | None = None,
    mise_method: str | None = "github_releases",
    python_version: str | None = None,
) -> subprocess.CompletedProcess[str]:
    data = {
        "local": {"bin": {"mise": {"installation_method": mise_method} if mise_method is not None else {}}},
        "local_bin_tools": {},
    }
    if python_version is not None:
        data["mise"] = {"global_tools": {"python": {"version": python_version}}}
    if source_root is not None:
        data["local_bin_tools_root"] = str(source_root)
        data["local_bin_tools"]["fixture"] = {
            "installation_method": "dotfiles.uv",
            "source_dir": "src/python/fixture",
        }
    else:
        data["local_bin_tools"]["termstatus"] = {
            "installation_method": "dotfiles.uv",
            "source_dir": "src/python/termstatus",
        }
    return (
        ChezmoiCli(config="/dev/null", config_format="toml", source=REPOSITORY_ROOT, destination=destination)
        .execute_template(file=template, override_data=data)
        .run()
    )


def test_mise_and_editable_tool_use_configured_checkout_root(tmp_path):
    source_root = tmp_path / "base-checkout"
    source_root.mkdir()
    (source_root / ".mise").mkdir()
    (source_root / ".mise/config.toml").write_text("[tools]\n", encoding="utf-8")
    source_dirs = (
        "termstatus",
        "transcribe",
        "termbud",
        "browser_sync",
        "dotfiles_eval",
        "vault_validation",
        "fixture",
    )
    for source_dir in source_dirs:
        project = source_root / "src/python" / source_dir
        project.mkdir(parents=True, exist_ok=True)
        (project / "pyproject.toml").write_text('[project]\nname = "fixture"\nversion = "0.1.0"\n', encoding="utf-8")

    mise = _render(MISE_SCRIPT, source_root=source_root)
    local_tools = _render(LOCAL_TOOLS_SCRIPT, source_root=source_root)

    assert mise.returncode == 0, mise.stderr
    assert local_tools.returncode == 0, local_tools.stderr
    assert f'mise trust "{source_root}/.mise/config.toml"' in mise.stdout
    assert f'mise install -C "{source_root}"' in mise.stdout
    assert f'--cd "{source_root}"' in local_tools.stdout
    assert f'--editable "{source_root}/src/python/fixture"' in local_tools.stdout


def test_mise_and_editable_tool_default_to_standalone_working_tree():
    mise = _render(MISE_SCRIPT)
    local_tools = _render(LOCAL_TOOLS_SCRIPT)

    assert mise.returncode == 0, mise.stderr
    assert local_tools.returncode == 0, local_tools.stderr
    assert f'mise trust "{REPOSITORY_ROOT}/.mise/config.toml"' in mise.stdout
    assert f'mise install -C "{REPOSITORY_ROOT}"' in mise.stdout
    assert f'--cd "{REPOSITORY_ROOT}"' in local_tools.stdout
    assert "uv tool install --force --python-preference system --python 3.14" in local_tools.stdout
    assert f'--editable "{REPOSITORY_ROOT}/src/python/termstatus"' in local_tools.stdout


def test_local_tools_reinstall_when_the_global_python_changes():
    # Chezmoi runs a run_onchange_ script again only when its rendered content changes.
    before = _render(LOCAL_TOOLS_SCRIPT, python_version="3.14.10")
    same = _render(LOCAL_TOOLS_SCRIPT, python_version="3.14.10")
    after = _render(LOCAL_TOOLS_SCRIPT, python_version="3.14.11")

    assert before.returncode == 0, before.stderr
    assert after.returncode == 0, after.stderr
    assert before.stdout == same.stdout
    assert before.stdout != after.stdout
