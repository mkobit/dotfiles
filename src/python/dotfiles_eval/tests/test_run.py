import hashlib
import json
import os
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from inspect_ai.log import EvalSample, list_eval_logs, read_eval_log

from dotfiles_eval import checks

CASE = """\
version = 1
prompt = "Update the workspace."

[skill]
name = "example"
source = "skills/example"

[[checks]]
type = "toml-equals"
file = "settings.toml"
key = ["name"]
value = "new"

[[checks]]
type = "response-matches"
pattern = "done"
"""
# Grader code in the case revision. The run fails loudly if it uses this code.
REVISION_GRADER = 'raise SystemExit("revision grader ran")\n'
FAKE_CODEX = f"""\
#!{sys.executable}
import json, os, shutil, sys
from pathlib import Path

if sys.argv[1:] == ["--version"]:
    print("codex-cli 1.0.0")
    raise SystemExit(0)
Path(sys.argv[0]).with_suffix(".argv").write_text(json.dumps(sys.argv[1:]), encoding="utf-8")
if "resume" in sys.argv:
    os.environ["FAKE_ACTION"] = os.environ["FAKE_ACTION_2"]
    os.environ["FAKE_STREAM"] = os.environ["FAKE_STREAM_2"]
action = os.environ["FAKE_ACTION"]
if action == "remove-workspace":
    shutil.rmtree(Path.cwd())
else:
    Path("settings.toml").write_text(f'name = "{{action}}"', encoding="utf-8")
sys.stdout.write(os.environ["FAKE_STREAM"])
raise SystemExit(int(os.environ["FAKE_EXIT"]))
"""
SKILL = "# Example skill\n\nWrite the new name into the settings file.\n"
SKILL_PATH = ".agents/skills/example/SKILL.md"
USAGE = {
    "input_tokens": 900,
    "cached_input_tokens": 700,
    "cache_write_input_tokens": 0,
    "output_tokens": 40,
    "reasoning_output_tokens": 5,
}
TURN = {"type": "turn.completed", "usage": USAGE}


def item(kind: str, number: int, event: str = "item.completed", /, **fields: object) -> dict[str, object]:
    return {"type": event, "item": {"id": f"item_{number}", "type": kind} | fields}


def command(number: int, line: str, output: str = "", exit_code: int = 0) -> list[dict[str, object]]:
    """A command inside its `tool_call` wrapper, as Codex reports it."""
    status = "completed" if exit_code == 0 else "failed"
    started: dict[str, object] = {"command": line, "aggregated_output": "", "exit_code": None, "status": "in_progress"}
    completed: dict[str, object] = {
        "command": line,
        "aggregated_output": output,
        "exit_code": exit_code,
        "status": status,
    }
    return [
        item("tool_call", number, "item.started", tool="exec"),
        item("command_execution", number + 1, "item.started", **started),
        item("command_execution", number + 1, **completed),
        item("tool_call", number, tool="exec"),
    ]


def message(number: int, text: str, phase: str | None) -> dict[str, object]:
    return item("agent_message", number, text=text, **({} if phase is None else {"phase": phase}))


def ndjson(*events: Mapping[str, object]) -> str:
    return "".join(json.dumps(event) + "\n" for event in events)


STREAM = ndjson(
    {"type": "thread.started", "thread_id": "thread-1"},
    {"type": "turn.started"},
    message(0, "I will do the update now.", "commentary"),
    *command(1, f"/bin/sh -lc 'cat {SKILL_PATH}'", SKILL),
    *command(3, "/bin/sh -lc false", exit_code=1),
    item("tool_call", 5, "item.started", tool="exec"),
    item("file_change", 6, changes=[{"path": "settings.toml", "kind": "update"}], status="completed"),
    item("tool_call", 5, tool="exec"),
    message(7, "Done.", "final_answer"),
    TURN,
)


FAKE_AGY = f"""\
#!{sys.executable}
import json, os, sys
from pathlib import Path

if sys.argv[1:] == ["--version"]:
    print("1.0.0")
    raise SystemExit(0)
if sys.argv[1:2] == ["usage"]:
    raise SystemExit(1)
resumed = "--conversation" in sys.argv
if resumed:
    # A resumed conversation keeps its paths.
    assert Path("../first-cwd").read_text() == str(Path.cwd())
Path("../first-cwd").write_text(str(Path.cwd()))
Path("settings.toml").write_text('name = "new"', encoding="utf-8")
turns = 2 if resumed else 1
# Like the real tool, count the tokens and turns of the full conversation.
usage = dict.fromkeys(["input_tokens", "output_tokens", "thinking_tokens", "cache_read_tokens", "total_tokens"], turns)
result = {{"conversation_id": "c", "status": "SUCCESS", "response": "Done.", "duration_seconds": 1.0}}
result["num_turns"] = turns
denied = json.loads(os.environ["FAKE_ACTION"])
sys.stdout.write(os.environ["FAKE_STREAM"] if '"step_update"' in os.environ["FAKE_STREAM"] else "")
print(json.dumps({{"event": "result", "result": result | {{"usage": usage}} | denied}}))
"""


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    files = {
        "evals/group/example/case.toml": CASE,
        "evals/group/example/grade.py": REVISION_GRADER,
        "evals/group/example/workspace/settings.toml": 'name = "old"\n',
        "skills/example/SKILL.md": SKILL,
        "src/chezmoi/.chezmoidata/bin/codex.toml": '[bin.codex]\nversion = "1.0.0"\n',
        "src/openshell/policies/agents/claude.yaml": "version: 1\n",
        "src/python/dotfiles_eval/dotfiles_eval/checks.py": REVISION_GRADER,
        "src/python/dotfiles_eval/dotfiles_eval/grading.py": REVISION_GRADER,
    }
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    git = ["git", "-C", str(root), "-c", "user.name=test", "-c", "user.email=test@example.invalid"]
    subprocess.run([*git, "init", "--quiet"], check=True)
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "-c", "commit.gpgsign=false", "commit", "--quiet", "--no-verify", "-m", "case"], check=True)
    return root


def trial(
    repo: Path, action: str, runner: str = "codex", stream: str = STREAM, agent_exit: int = 0
) -> tuple[subprocess.CompletedProcess[str], Path]:
    bin_dir = repo.parent / "bin"
    bin_dir.mkdir()
    agent = bin_dir / runner
    agent.write_text({"codex": FAKE_CODEX, "agy": FAKE_AGY}[runner], encoding="utf-8")
    agent.chmod(0o755)
    env = os.environ | {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "FAKE_ACTION": action}
    env |= {"FAKE_STREAM": stream, "FAKE_EXIT": str(agent_exit)}
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from dotfiles_eval.main import entrypoint; entrypoint()",
            "--runner",
            runner,
            "--case",
            "group/example",
        ],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    (run,) = (repo / ".scratch").glob("skill-eval.*")
    return result, run


def sample_of(run: Path) -> EvalSample:
    (log,) = list_eval_logs(str(run / "logs"))
    samples = read_eval_log(log).samples
    assert samples is not None
    return samples[0]


def record_of(run: Path) -> dict[str, Any]:
    return sample_of(run).store["trial_record"]


@pytest.mark.skipif(os.name != "posix", reason="Requires an executable script")
@pytest.mark.parametrize(("action", "exit_status"), [("new", 0), ("other", 1)])
def test_trial_records_the_same_results_as_the_script(repo: Path, action: str, exit_status: int) -> None:
    result, run = trial(repo, action)

    assert result.returncode == exit_status, result.stdout + result.stderr
    script = subprocess.run(
        [sys.executable, checks.__file__, run / "case.toml", run / "workspace", run / "response.txt"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert script.returncode == exit_status, script.stderr
    expected = {item["key"]: "C" if item["passed"] else "I" for item in json.loads(script.stdout)["results"]}
    scores = sample_of(run).scores
    assert scores is not None
    score = scores["workspace_checks"]
    assert score.value == expected
    assert list(expected) == ["toml-equals settings.toml name", "response-matches 'done'"]
    assert score.explanation is not None
    assert all(key in score.explanation for key in expected)

    provenance = json.loads((run / "provenance.json").read_text(encoding="utf-8"))
    assert provenance["check_engine"] == {
        "version": checks.ENGINE_VERSION,
        "sha256": hashlib.sha256(Path(checks.__file__).read_bytes()).hexdigest(),
    }
    assert not list(run.rglob("*.py"))


@pytest.mark.skipif(os.name != "posix", reason="Requires an executable script")
def test_invalid_check_run_is_a_runner_error(repo: Path) -> None:
    result, _ = trial(repo, "remove-workspace")

    assert result.returncode == 2, result.stdout + result.stderr
    assert "InvalidCheckRunError" in result.stdout + result.stderr


@pytest.mark.skipif(os.name != "posix", reason="Requires an executable script")
def test_denied_action_is_a_runner_error(repo: Path) -> None:
    denied = {"denied_actions": [{"action": "command", "display_name": "Bash"}]}
    result, run = trial(repo, json.dumps(denied), "agy")

    assert result.returncode == 2, result.stdout + result.stderr
    assert "agy denied these actions: Bash" in result.stderr
    record = record_of(run)
    assert record["outcome"] == "runner_error"
    assert "agy denied these actions: Bash" in record["error"]
    assert record["checks"] is None
    assert record["final_response"] == "Done."
    assert "agy_summary" not in json.loads((run / "provenance.json").read_text(encoding="utf-8"))


@pytest.mark.skipif(os.name != "posix", reason="Requires an executable script")
def test_agy_trial_without_denied_actions_uses_the_checks(repo: Path) -> None:
    result, _ = trial(repo, "{}", "agy")

    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.skipif(os.name != "posix", reason="Requires an executable script")
@pytest.mark.parametrize(("action", "exit_status", "outcome"), [("new", 0, "pass"), ("other", 1, "fail")])
def test_codex_trial_keeps_the_record(repo: Path, action: str, exit_status: int, outcome: str) -> None:
    result, run = trial(repo, action)

    assert result.returncode == exit_status, result.stdout + result.stderr
    record = record_of(run)
    (turn,) = record.pop("turn_records")
    assert turn["tool_calls"] == record["tool_calls"]
    assert record.pop("duration_seconds") > 0
    assert record == {
        "outcome": outcome,
        "error": None,
        "checks": [
            {"key": "toml-equals settings.toml name", "passed": action == "new", "reason": None},
            {"key": "response-matches 'done'", "passed": True, "reason": None},
        ],
        "turns": 1,
        "tool_calls": 3,
        "failed_calls": 1,
        "tokens": {
            "input_tokens": 900,
            "cached_input_tokens": 700,
            "cache_write_input_tokens": 0,
            "output_tokens": 40,
            "reasoning_output_tokens": 5,
        },
        "skill_read": True,
        "final_response": "Done.",
        "boundary": "none",
        "boundary_version": None,
        "agent_version": "1.0.0",
        "models": None,
        "selected_model": None,
        "selected_effort": None,
        "denied_requests": None,
        "mock_calls": None,
        "session_id": "thread-1",
    }
    assert (run / "response.txt").read_text(encoding="utf-8") == "Done."
    assert f"outcome: {outcome}" in result.stdout
    assert "tool calls: 3, failed: 1" in result.stdout
    assert "skill read: yes" in result.stdout


@pytest.mark.skipif(os.name != "posix", reason="Requires an executable script")
@pytest.mark.parametrize(
    "events",
    [
        [],
        command(1, f"cat {SKILL_PATH}", "cat: No such file or directory", exit_code=1),
        command(1, f"ls {SKILL_PATH}", f"{SKILL_PATH}\n"),
        command(1, "cat notes.md", SKILL),
    ],
    ids=["no-command", "failed-read", "list-only", "other-file"],
)
def test_skill_is_not_read(repo: Path, events: list[dict[str, object]]) -> None:
    _, run = trial(repo, "new", stream=ndjson(*events, message(9, "Done.", "final_answer"), TURN))

    assert record_of(run)["skill_read"] is False


@pytest.mark.skipif(os.name != "posix", reason="Requires an executable script")
def test_skill_read_counts_when_a_later_command_part_fails(repo: Path) -> None:
    events = command(1, f"cat {SKILL_PATH}; false", SKILL, exit_code=1)

    _, run = trial(repo, "new", stream=ndjson(*events, message(9, "Done.", "final_answer"), TURN))

    record = record_of(run)
    assert (record["skill_read"], record["failed_calls"]) == (True, 1)


@pytest.mark.skipif(os.name != "posix", reason="Requires an executable script")
@pytest.mark.parametrize(
    ("output", "read"),
    [
        (f"Command exited with code 1.\n{SKILL}", True),
        ("Command exited with code 1.\ncat: No such file or directory", False),
    ],
)
def test_agy_skill_read_uses_the_output_of_a_failed_command(repo: Path, output: str, read: bool) -> None:
    info = {"name": "run_command", "parameters": {"CommandLine": f"cat {SKILL_PATH}; false"}, "output": output}
    update = {"conversation_id": "c", "step_index": 1, "state": "DONE", "step_type": "tool"}
    step = {"event": "step_update", "step_update": update | {"tool_name": "run_command", "tool_info": info}}

    _, run = trial(repo, "{}", "agy", stream=ndjson(step))

    assert record_of(run)["skill_read"] is read


@pytest.mark.skipif(os.name != "posix", reason="Requires an executable script")
def test_tool_call_without_an_inner_action_is_one_call(repo: Path) -> None:
    stream = ndjson(
        item("tool_call", 1, "item.started", tool="other"),
        item("new_kind", 2, status={"unexpected": "shape"}),
        item("tool_call", 1, tool="other"),
        TURN,
    )

    _, run = trial(repo, "new", stream=stream)

    record = record_of(run)
    assert (record["tool_calls"], record["failed_calls"]) == (1, 0)


@pytest.mark.skipif(os.name != "posix", reason="Requires an executable script")
def test_message_without_phase_is_the_final_answer(repo: Path) -> None:
    stream = ndjson(message(0, "Working.", None), message(1, "Done.", None), TURN)

    result, run = trial(repo, "new", stream=stream)

    assert result.returncode == 0, result.stdout + result.stderr
    assert record_of(run)["final_response"] == "Done."


@pytest.mark.skipif(os.name != "posix", reason="Requires an executable script")
def test_commentary_is_not_a_final_answer(repo: Path) -> None:
    result, run = trial(repo, "new", stream=ndjson(message(0, "Done.", "commentary"), TURN))

    assert result.returncode == 1, result.stdout + result.stderr
    record = record_of(run)
    assert record["final_response"] is None
    assert record["checks"][1] == {
        "key": "response-matches 'done'",
        "passed": False,
        "reason": "no response text recorded",
    }
    assert not (run / "response.txt").exists()


@pytest.mark.skipif(os.name != "posix", reason="Requires an executable script")
def test_unknown_events_and_fields_are_ignored(repo: Path) -> None:
    stream = ndjson({"type": "new.event", "item": 3, "error": "text"}, item("new_item", 20, text=[1])) + STREAM
    stream += ndjson({"type": "turn.completed", "usage": {"input_tokens": 1, "new_tokens": {}}, "new": 1})

    result, run = trial(repo, "new", stream=stream)

    assert result.returncode == 0, result.stdout + result.stderr
    record = record_of(run)
    assert record["turns"] == 2
    assert record["tool_calls"] == 3
    assert record["tokens"]["input_tokens"] == 901
    assert record["tokens"]["output_tokens"] is None


FAILED = {"type": "turn.failed", "error": {"message": "usage limit"}}


@pytest.mark.skipif(os.name != "posix", reason="Requires an executable script")
@pytest.mark.parametrize(
    ("stream", "agent_exit", "error", "tool_calls"),
    [
        ("", 0, "codex.jsonl is empty", None),
        ("not json\n", 0, "Line 1 of codex.jsonl is not a JSON event", None),
        (ndjson(*command(1, "true")) + "{cut", 0, "Line 5 of codex.jsonl is not a JSON event", 1),
        (ndjson(*command(1, "true")), 0, "codex.jsonl has no completed turn", 1),
        (ndjson(*command(1, "true"), FAILED), 1, "Codex turn failed: usage limit", 1),
        (STREAM, 3, "codex exec exited with status 3", 3),
    ],
    ids=["empty", "not-json", "partly-json", "no-turn", "turn-failed", "exit-status"],
)
def test_codex_runner_error_keeps_the_partial_record(
    repo: Path, stream: str, agent_exit: int, error: str, tool_calls: int | None
) -> None:
    result, run = trial(repo, "new", stream=stream, agent_exit=agent_exit)

    assert result.returncode == 2, result.stdout + result.stderr
    assert error in result.stderr
    record = record_of(run)
    assert record["outcome"] == "runner_error"
    assert error in record["error"]
    assert record["checks"] is None
    assert record["tool_calls"] == tool_calls
    assert record["duration_seconds"] > 0
    assert "outcome: runner error" in result.stdout


@pytest.mark.skipif(os.name != "posix", reason="Requires an executable script")
def test_invalid_check_run_keeps_the_record(repo: Path) -> None:
    result, run = trial(repo, "remove-workspace")

    assert result.returncode == 2, result.stdout + result.stderr
    record = record_of(run)
    assert record["outcome"] == "runner_error"
    assert "InvalidCheckRunError" in record["error"]
    assert (record["tool_calls"], record["final_response"]) == (3, "Done.")


@pytest.mark.skipif(os.name != "posix", reason="Requires an executable script")
def test_agy_trial_reports_unknown_values_as_null(repo: Path) -> None:
    result, run = trial(repo, "{}", "agy")

    assert result.returncode == 0, result.stdout + result.stderr
    record = record_of(run)
    assert record["outcome"] == "pass"
    assert record["failed_calls"] is None
    assert record["tokens"] == {
        "input_tokens": 2,
        "cached_input_tokens": 1,
        "cache_write_input_tokens": None,
        "output_tokens": 1,
        "reasoning_output_tokens": 1,
    }
    assert (record["turns"], record["tool_calls"], record["skill_read"]) == (1, 0, False)
    assert "agy_summary" not in json.loads((run / "provenance.json").read_text(encoding="utf-8"))


@pytest.mark.skipif(os.name != "posix", reason="Requires an executable script")
def test_agy_record_counts_tool_steps_and_the_skill_read(repo: Path) -> None:
    def step(index: int, state: str, name: str, parameters: dict[str, str], output: str) -> dict[str, object]:
        info = {"name": name, "parameters": parameters, "output": output}
        update = {"conversation_id": "c", "step_index": index, "state": state, "step_type": "tool"}
        return {"event": "step_update", "step_update": update | {"tool_name": name, "tool_info": info}}

    path = {"Path": f"/tmp/ws/{SKILL_PATH}"}
    steps = ndjson(
        step(1, "ACTIVE", "read_file", path, ""),
        step(1, "DONE", "read_file", path, "3 lines, 60 bytes"),
        step(2, "DONE", "run_command", {"CommandLine": "ls"}, "Command exited with code 0."),
    )

    _, run = trial(repo, json.dumps({}), "agy", stream=steps)

    record = record_of(run)
    assert (record["tool_calls"], record["skill_read"]) == (2, True)
