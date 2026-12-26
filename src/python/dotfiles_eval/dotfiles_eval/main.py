"""Stage a skill eval from Git and run it with Inspect and agy, Codex, or Claude Code."""

import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from typing import Annotated

import typer

from dotfiles_eval import checks
from dotfiles_eval.runner import (
    MOCKS_NEED_A_GUEST,
    SUPPORTED_GUESTS,
    Effort,
    GuestKind,
    ModelChoice,
    RunnerKind,
    agy,
    evaluate,
)
from dotfiles_eval.runner.guest import OpenShellConfig
from dotfiles_eval.runner.guest.signals import stop_signals_interrupt
from dotfiles_eval.schema import CommandCheck, CommandOrder, PortableCase, ResponseCheck, load_case

app = typer.Typer(add_completion=False)
DEFAULT_CASE = "mise-writing/split-root-tasks"
CODEX_CATALOG = "src/chezmoi/.chezmoidata/bin/codex.toml"
AUTHORED_PLUGINS = "src/chezmoi/dot_local/share/dotfiles-ai/exact_authored/exact_dotfiles"
# The host setup in docs/openshell-bootstrap.md makes these.
OPENSHELL_GATEWAY = "openshell-microvm"
OPENSHELL_IMAGE = "dotfiles-openshell-sandbox:local"
CLAUDE_PROVIDER = "claude-dispatch"
CLAUDE_POLICY = "src/openshell/policies/agents/claude.yaml"
COMMAND_POLICY = "src/openshell/policies/evals/check-command.yaml"
# Values of --compare that are not a revision.
WITHOUT_SKILL = "without-skill"
SAME = "same"
CASE_PATH = r"([a-z0-9-]+(?:/[a-z0-9-]+)*)/case[.]toml"


def command(*args: str, cwd: Path | None = None) -> str:
    return subprocess.check_output(args, cwd=cwd, text=True).strip()


def tree(repo: Path, revision: str, directory: str) -> dict[str, str]:
    entries = subprocess.check_output(["git", "ls-tree", "-r", "-z", revision, "--", directory + "/"], cwd=repo)
    result = {}
    for entry in entries.rstrip(b"\0").split(b"\0") if entries else []:
        metadata, name = entry.decode().split("\t", 1)
        result[name] = metadata.split()[0]
    return result


def tree_id(repo: Path, revision: str, directory: str) -> str:
    """Return the Git object of a directory, or an empty text if the revision does not have it."""
    return command("git", "ls-tree", "-d", "--object-only", revision, "--", directory, cwd=repo)


def discover(repo: Path, revision: str) -> dict[str, str]:
    locations = (
        ("evals", rf"evals/{CASE_PATH}"),
        (AUTHORED_PLUGINS, rf"{AUTHORED_PLUGINS}/exact_[^/]+/exact_skills/[.]evals/{CASE_PATH}"),
    )
    cases: dict[str, str] = {}
    for directory, pattern in locations:
        for path, mode in tree(repo, revision, directory).items():
            if mode != "100644" or not (match := re.fullmatch(pattern, path)):
                continue
            case_id = match[1]
            if case_id in cases:
                raise ValueError(f"Duplicate case {case_id!r}: {cases[case_id]}/case.toml and {path}")
            cases[case_id] = path.removesuffix("/case.toml")
    return cases


class Source:
    """Read files from Git and keep the hash of each one."""

    def __init__(self, repo: Path) -> None:
        self.repo = repo
        self.hashes: dict[str, str] = {}

    def read(self, revision: str, path: str) -> bytes:
        data = subprocess.check_output(["git", "show", f"{revision}:{path}"], cwd=self.repo)
        self.hashes[path] = hashlib.sha256(data).hexdigest()
        return data


def stage_workspace(
    source: Source, revision: str, skill_revision: str | None, case_dir: str, case: PortableCase, root: Path
) -> None:
    """Copy the fixture and the skills to `root/workspace`.

    Without a skill revision, omit the skill under test. The alternatives always come from the case revision.
    """
    workspace = f"{case_dir}/workspace"
    skills = [(other, revision) for other in case.alternatives]
    if skill_revision is not None:
        skills.insert(0, (case.skill, skill_revision))
    for skill in (case.skill, *case.alternatives):
        if f"{workspace}/".startswith(f"{skill.source}/") or f"{skill.source}/".startswith(f"{workspace}/"):
            raise ValueError("The fixture and skill source directories must not overlap")
    (root / "workspace").mkdir(parents=True)
    fixture = tree(source.repo, revision, workspace)
    needs_fixture = any(not isinstance(check, ResponseCheck | CommandCheck | CommandOrder) for check in case.checks)
    if needs_fixture and not fixture:
        raise ValueError("The workspace needs fixture files")
    for path, mode in sorted(fixture.items()):
        relative = path.removeprefix(workspace + "/")
        if relative.split("/", 1)[0] == ".agents":
            raise ValueError(f"Reserved fixture path: {relative}")
        _stage_file(source, revision, path, mode, relative, root / "workspace")
    for skill, from_revision in skills:
        files = tree(source.repo, from_revision, skill.source)
        if f"{skill.source}/SKILL.md" not in files:
            raise ValueError(f"The skill needs {skill.source}/SKILL.md at {from_revision}")
        for path, mode in sorted(files.items()):
            parts = path.removeprefix(skill.source + "/").split("/")
            relative = "/".join(part.removeprefix("exact_") for part in parts)
            target = root / "workspace/.agents/skills" / skill.name
            _stage_file(source, from_revision, path, mode, relative, target)


def _stage_file(source: Source, revision: str, path: str, mode: str, relative: str, root: Path) -> None:
    if not checks.safe_path(relative) or mode != "100644":
        raise ValueError(f"Expected a regular text file at {path}")
    target = root / relative
    if target.exists():
        raise ValueError(f"Duplicate workspace path: {relative}")
    data = source.read(revision, path)
    if "\0" in data.decode():
        raise ValueError(f"Expected text in {path}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)


def stage(repo: Path, revision: str, case_id: str, case_dir: str, run: Path) -> dict[str, object]:
    source = Source(repo)
    manifest = source.read(revision, f"{case_dir}/case.toml")
    case = load_case(manifest)
    (run / "case.toml").write_bytes(manifest)
    codex_version = tomllib.loads(source.read(revision, CODEX_CATALOG).decode())["bin"]["codex"]["version"]
    stage_workspace(source, revision, revision, case_dir, case, run)
    return {
        "case": case_id,
        "revision": revision,
        "check_engine": {
            "version": checks.ENGINE_VERSION,
            "sha256": hashlib.sha256(Path(checks.__file__).read_bytes()).hexdigest(),
        },
        "codex_version": codex_version,
        "inputs_sha256": source.hashes,
    }


def stage_other_arms(
    repo: Path, revision: str, case_dir: str, run: Path, compare: list[str], data: dict[str, object]
) -> dict[str, Path]:
    """Stage an arm for each `--compare` value. Return the directory of each arm by its name."""
    case = load_case((run / "case.toml").read_bytes())
    arms: dict[str, Path] = {}
    receipt = {}
    for value in compare:
        name = value
        skill_revision = {WITHOUT_SKILL: None, SAME: revision}.get(value)
        if value not in {WITHOUT_SKILL, SAME}:
            skill_revision = command(
                "git", "rev-parse", "--verify", "--end-of-options", f"{value}^{{commit}}", cwd=repo
            )
            name = f"rev-{skill_revision[:12]}"
            if tree_id(repo, skill_revision, case.skill.source) == tree_id(repo, revision, case.skill.source):
                raise ValueError(f"The skill is the same at {value}. Use --compare {SAME} to measure the noise.")
        if name in arms:
            raise ValueError(f"--compare has the arm {name} more than one time")
        arms[name] = run / "arms" / name
        source = Source(repo)
        stage_workspace(source, revision, skill_revision, case_dir, case, arms[name])
        receipt[name] = {"skill_revision": skill_revision, "inputs_sha256": source.hashes}
    if receipt:
        data["other_arms"] = receipt
    return arms


def write_receipt(run: Path, data: dict[str, object]) -> None:
    (run / "provenance.json").write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def hash_package(directory: Path) -> dict[str, str]:
    """Compute SHA-256 hashes for all Python files under a package directory."""
    return {
        path.relative_to(directory).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(directory.rglob("*.py"))
    }


def _openshell_guest(repo: Path, run: Path, policy: str, provider: str | None) -> OpenShellConfig:
    return OpenShellConfig(
        run_dir=str(run),
        gateway=OPENSHELL_GATEWAY,
        image=OPENSHELL_IMAGE,
        provider=provider,
        policy=str(repo / policy),
    )


def _describe_guest(config: OpenShellConfig) -> dict[str, object]:
    policy = Path(config.policy).read_bytes()
    return config.model_dump(mode="json", exclude={"run_dir", "policy"}) | {
        "policy_sha256": hashlib.sha256(policy).hexdigest()
    }


def _command_guest(repo: Path, run: Path) -> OpenShellConfig:
    """Return the settings of the guest for `guest-command` checks. Fail now, not after the agent used its limit."""
    try:
        command("openshell", "sandbox", "list", "-g", OPENSHELL_GATEWAY, "--names")
    except (OSError, subprocess.CalledProcessError) as error:
        raise ValueError(
            f"This case runs commands in an OpenShell guest, but OpenShell is not ready: {error}"
        ) from error
    config = _openshell_guest(repo, run, COMMAND_POLICY, None)
    return config.model_copy(update={"cpu": "1", "memory": "1Gi"})


def _record_codex_version(data: dict[str, object], codex_version: str) -> None:
    data["codex_version_actual"] = codex_version
    if codex_version != data["codex_version"]:
        print(f"Warning: revision pins Codex {data['codex_version']}; found {codex_version}", file=sys.stderr)


def _execute_in_guest(
    repo: Path,
    run: Path,
    case: str,
    revision: str,
    env: dict[str, str],
    data: dict[str, object],
    *,
    runner: RunnerKind,
    guest: GuestKind,
    choice: ModelChoice,
    trials: int,
    retries: int,
    other_arms: dict[str, Path],
    command_guest: OpenShellConfig | None,
) -> int:
    """Run in a guest. The guest supplies the agent and its login, so the host ones are not used."""

    def record_version(version: str) -> None:
        if runner is RunnerKind.CODEX:
            _record_codex_version(data, version)
        else:
            data[f"{runner.value}_version"] = version
        write_receipt(run, data)

    openshell = None
    if guest is GuestKind.OPENSHELL:
        openshell = _openshell_guest(repo, run, CLAUDE_POLICY, CLAUDE_PROVIDER)
        data["openshell"] = _describe_guest(openshell)
    write_receipt(run, data)
    with stop_signals_interrupt():
        return evaluate(
            run,
            case,
            revision,
            env,
            runner=runner,
            choice=choice,
            guest=guest,
            openshell=openshell,
            on_guest_version=record_version,
            trials=trials,
            retries=retries,
            other_arms=other_arms,
            command_guest=command_guest,
        )


def _execute_codex(
    run: Path,
    scratch: Path,
    case: str,
    revision: str,
    env: dict[str, str],
    data: dict[str, object],
    *,
    login: bool,
    choice: ModelChoice,
    trials: int,
    retries: int,
    other_arms: dict[str, Path],
    command_guest: OpenShellConfig | None,
) -> int:
    codex_version = command("codex", "--version").removeprefix("codex-cli ")
    _record_codex_version(data, codex_version)
    profile = scratch / "skill-eval-codex"
    profile.mkdir(mode=0o700, exist_ok=True)
    env["CODEX_HOME"] = str(profile)
    for name in ("OPENAI_API_KEY", "CODEX_API_KEY"):
        env.pop(name, None)
    write_receipt(run, data)
    if login:
        return subprocess.run(["codex", "login"], cwd=run, env=env, check=False).returncode
    return evaluate(
        run,
        case,
        revision,
        env,
        runner=RunnerKind.CODEX,
        choice=choice,
        agent_version=codex_version,
        trials=trials,
        retries=retries,
        other_arms=other_arms,
        command_guest=command_guest,
    )


def _execute_agy(
    run: Path,
    case: str,
    revision: str,
    env: dict[str, str],
    data: dict[str, object],
    *,
    choice: ModelChoice,
    trials: int,
    retries: int,
    other_arms: dict[str, Path],
    command_guest: OpenShellConfig | None,
) -> int:
    agy_config = agy.Config(model=choice.model, effort=choice.effort)
    data["agy_version"] = command("agy", "--version")
    data["agy_config"] = agy_config.model_dump(mode="json")
    quota_before = agy.read_quota(env)
    write_receipt(run, data)
    code = evaluate(
        run,
        case,
        revision,
        env,
        runner=RunnerKind.AGY,
        choice=choice,
        agy_config=agy_config,
        agent_version=str(data["agy_version"]),
        trials=trials,
        retries=retries,
        other_arms=other_arms,
        command_guest=command_guest,
    )
    quota_after = agy.read_quota(env)
    if quota_before is not None and quota_after is not None:
        data["agy_quota_delta"] = agy.quota_delta(quota_before, quota_after)
    write_receipt(run, data)
    return code


@app.command()
def main(
    rev: Annotated[str, typer.Option(help="Git revision of the case, skill, and Codex pin")] = "HEAD",
    case: Annotated[str, typer.Option(help="Case ID from --list")] = DEFAULT_CASE,
    runner: Annotated[RunnerKind, typer.Option(help="Agent CLI runner backend")] = RunnerKind.CODEX,
    guest: Annotated[GuestKind, typer.Option(help="Disposable guest for the agent")] = GuestKind.NONE,
    model: Annotated[str | None, typer.Option(help="Model ID. The default is the default of the agent")] = None,
    effort: Annotated[Effort | None, typer.Option(help="Reasoning effort")] = None,
    trials: Annotated[int, typer.Option(min=1, help="Number of trials")] = 1,
    retries: Annotated[
        int, typer.Option(min=0, help="Times to run a trial again after a runner error. A failed check has no retry")
    ] = 0,
    compare: Annotated[
        list[str] | None,
        typer.Option(help="Also run an arm: without-skill, same, or a Git revision of the skill. Repeat for more arms"),
    ] = None,
    list_cases: Annotated[bool, typer.Option("--list", help="List cases at the selected revision")] = False,
    stage_only: Annotated[bool, typer.Option("--stage-only", help="Stage inputs without starting the agent")] = False,
    login: Annotated[
        bool, typer.Option("--login", help="Sign in to Codex in the dedicated eval profile and exit")
    ] = False,
) -> None:
    """Stage or run a skill eval with Inspect and Codex (default), Claude Code, or agy."""
    if sum((list_cases, stage_only, login)) > 1:
        raise typer.BadParameter("Use only one of --list, --stage-only, or --login.")
    if runner is RunnerKind.CLAUDE and effort is Effort.NONE:
        raise typer.BadParameter("Claude Code has no effort level 'none'.", param_hint="--effort")
    if login and runner is not RunnerKind.CODEX:
        raise typer.BadParameter("--login requires --runner codex.")
    if guest not in SUPPORTED_GUESTS[runner]:
        supported = ", ".join(kind.value for kind in SUPPORTED_GUESTS[runner])
        raise typer.BadParameter(f"--runner {runner.value} supports only --guest {supported}.")
    if login and guest is not GuestKind.NONE:
        raise typer.BadParameter("--login signs in on the host. Do not use it with --guest.")

    repo = Path(command("git", "rev-parse", "--show-toplevel"))
    revision = command("git", "rev-parse", "--verify", "--end-of-options", f"{rev}^{{commit}}", cwd=repo)
    try:
        cases = discover(repo, revision)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    if list_cases:
        typer.echo("\n".join(sorted(cases)))
        return
    if case not in cases:
        raise typer.BadParameter(f"{case!r} is not present at {revision}; use --list.", param_hint="--case")

    scratch = repo / ".scratch"
    scratch.mkdir(mode=0o700, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="skill-eval.", dir=scratch))
    print(f"Eval files: {run}", flush=True)
    data = stage(repo, revision, case, cases[case], run)
    data["wrapper_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    other_arms = stage_other_arms(repo, revision, cases[case], run, compare or [], data)
    write_receipt(run, data)
    if stage_only:
        return
    manifest = load_case((run / "case.toml").read_bytes())
    if guest is GuestKind.NONE and not login and manifest.mocks:
        raise typer.BadParameter(MOCKS_NEED_A_GUEST, param_hint="--guest")
    command_guest = None
    if manifest.guest_commands and not login:
        command_guest = _command_guest(repo, run)
        data["command_guest"] = _describe_guest(command_guest)

    data["runner"] = runner.value
    data["trials"] = trials
    data["retries"] = retries
    data["boundary"] = guest.value
    data["runner_sha256"] = hash_package(Path(__file__).with_name("runner"))
    data["platform"] = {"os": platform.system(), "machine": platform.machine()}
    data["python"] = command(sys.executable, "--version")

    choice = ModelChoice(model, effort)
    (run / "tmp").mkdir()
    env = os.environ | {"TMPDIR": str(run / "tmp")}
    if guest is not GuestKind.NONE:
        code = _execute_in_guest(
            repo,
            run,
            case,
            revision,
            env,
            data,
            runner=runner,
            guest=guest,
            choice=choice,
            trials=trials,
            retries=retries,
            other_arms=other_arms,
            command_guest=command_guest,
        )
    elif runner is RunnerKind.CODEX:
        code = _execute_codex(
            run,
            scratch,
            case,
            revision,
            env,
            data,
            login=login,
            choice=choice,
            trials=trials,
            retries=retries,
            other_arms=other_arms,
            command_guest=command_guest,
        )
    else:
        code = _execute_agy(
            run,
            case,
            revision,
            env,
            data,
            choice=choice,
            trials=trials,
            retries=retries,
            other_arms=other_arms,
            command_guest=command_guest,
        )
    raise typer.Exit(code)


def entrypoint() -> None:
    try:
        app()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error)) from error
