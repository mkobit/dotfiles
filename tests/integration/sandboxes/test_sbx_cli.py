import pytest


@pytest.mark.integration
@pytest.mark.chezmoi_installation("local.bin.sbx", methods={"github_releases"})
@pytest.mark.parametrize("shell_cmd", ["bash -l -c", "zsh -l -c"])
def test_sbx_available(host, shell_cmd):
    """Verify sbx is on PATH in bash and zsh, if supported by the OS."""
    result = host.run(f"{shell_cmd} 'command -v sbx'")
    assert result.rc == 0, f"'sbx' not found via {shell_cmd!r}.\nstderr: {result.stderr}"


@pytest.mark.integration
@pytest.mark.chezmoi_installation("local.bin.sbx", methods={"github_releases"})
def test_sbx_help(host):
    """Verify sbx --help runs successfully on supported platforms."""
    result = host.run("sbx --help")
    assert result.rc == 0, f"'sbx --help' failed.\nstderr: {result.stderr}\nstdout: {result.stdout}"


@pytest.mark.integration
@pytest.mark.chezmoi_installation("local.bin.sbx", methods={"github_releases"})
def test_sbx_env_help(host):
    """Verify sbx env --help runs successfully on supported platforms."""
    result = host.run("sbx env --help")
    assert result.rc == 0, f"'sbx env --help' failed.\nstderr: {result.stderr}\nstdout: {result.stdout}"
