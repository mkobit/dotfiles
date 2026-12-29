import pytest


@pytest.mark.integration
@pytest.mark.chezmoi_installation("local.bin.agy", methods={"github_releases", "preinstalled"})
@pytest.mark.parametrize("shell_cmd", ["bash -l -c", "zsh -l -c"])
def test_agy_available(host, shell_cmd):
    """Verify agy is on PATH in bash and zsh when enabled."""
    result = host.run(f"{shell_cmd} 'command -v agy'")
    assert result.rc == 0, f"'agy' not found via {shell_cmd!r}.\nstderr: {result.stderr}"


@pytest.mark.integration
@pytest.mark.chezmoi_installation("local.bin.agy", methods={"none"})
@pytest.mark.parametrize("shell_cmd", ["bash -l -c", "zsh -l -c"])
def test_agy_not_available(host, shell_cmd):
    """Verify agy is not on PATH in bash and zsh when disabled."""
    result = host.run(f"{shell_cmd} 'command -v agy'")
    assert result.rc != 0, f"'agy' was found via {shell_cmd!r} despite local.bin.agy.installation_method = 'none'"
