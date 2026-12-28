import pytest


@pytest.mark.integration
@pytest.mark.parametrize("shell_cmd", ["bash -l -c", "zsh -l -c"])
@pytest.mark.parametrize(
    "binary",
    [
        "fzf",
        "rg",
        "eza",
        "bat",
        "zoxide",
        pytest.param("btop", marks=pytest.mark.chezmoi_installation("local.bin.btop", methods={"github_releases"})),
        pytest.param("codex", marks=pytest.mark.chezmoi_installation("local.bin.codex", methods={"github_releases"})),
        pytest.param(
            "codex-code-mode-host",
            marks=pytest.mark.chezmoi_installation("local.bin.codex", methods={"github_releases"}),
        ),
        pytest.param("pi", marks=pytest.mark.chezmoi_installation("local.bin.pi", methods={"github_releases"})),
    ],
)
def test_cli_tool_available(host, binary, shell_cmd):
    """Verify each CLI binary is on PATH in bash and zsh."""
    result = host.run(f"{shell_cmd} 'command -v {binary}'")
    assert result.rc == 0, f"'{binary}' not found via {shell_cmd!r}.\nstderr: {result.stderr}"


@pytest.mark.integration
@pytest.mark.chezmoi_installation("local.bin.ffmpeg", methods={"github_releases"})
@pytest.mark.parametrize("binary", ["ffmpeg", "ffprobe"])
def test_ffmpeg_version(host, binary):
    """Verify the user-space ffmpeg build runs on this host."""
    result = host.run(
        f"""bash -l -c 'test "$(command -v {binary})" = "$HOME/.local/bin/{binary}" && {binary} -version'"""
    )
    assert result.rc == 0, f"'{binary} -version' failed.\nstderr: {result.stderr}"


@pytest.mark.integration
@pytest.mark.chezmoi_installation("local.bin.watchexec", methods={"github_releases"})
@pytest.mark.parametrize("shell_cmd", ["bash -l -c", "zsh -l -c"])
def test_watchexec_help(host, shell_cmd):
    """Verify the chezmoi-installed watchexec runs in bash and zsh."""
    result = host.run(
        f"""{shell_cmd} 'test "$(command -v watchexec)" = "$HOME/.local/bin/watchexec" && watchexec --help'"""
    )
    assert result.rc == 0, f"'watchexec --help' failed via {shell_cmd!r}.\nstderr: {result.stderr}"
    assert "Usage: watchexec" in result.stdout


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
