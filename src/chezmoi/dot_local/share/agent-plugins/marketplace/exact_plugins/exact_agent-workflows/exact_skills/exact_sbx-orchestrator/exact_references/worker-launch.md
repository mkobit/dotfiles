# Worker launch

Use the repository's tracked harness. Confirm the absolute guest workdir and executable path in the guest. Use the verified absolute executable if the guest's `PATH` does not resolve it.
Host `sbx env exec` or `sbx exec` starts the coding process inside the guest; it does not move the supervisor or its tools.
Use [CLI automation](../../sbx-sandboxes/references/cli-automation.md) to choose the command. Save the [run record](recovery.md#durable-host-task-record) before launch.

## Codex launcher

This host example requires a private clone with valid guest Git metadata.
Before launch, verify and record the effective guest `model_reasoning_effort` and its source. Show the effective environment name, model, and thinking setting for launch or resume. Stop if the setting cannot be verified.
Use the same recorded `SBX_SANDBOX_NAME` for each environment command, including any override.
Set `SBX_TASK_LOG` to a host path with an existing parent; a host log path is not a guest mount.
For an edit and check task with a tracker ID, use [read-only task context](subagent-task.md#read-only-task-context).

```sh
environment="${SBX_ENVIRONMENT:?Set SBX_ENVIRONMENT to the selected environment path}"
sandbox_name="${SBX_SANDBOX_NAME:?Set SBX_SANDBOX_NAME to the recorded effective sandbox name}"
agent_executable="${CODEX_EXECUTABLE:?Set CODEX_EXECUTABLE to the verified guest executable}"
guest_workdir="${SBX_GUEST_WORKDIR:?Set SBX_GUEST_WORKDIR to the verified guest workdir}"
model="${CODEX_MODEL:?Set CODEX_MODEL to the selected task model}"
prompt="${SBX_TASK_PROMPT:?Set SBX_TASK_PROMPT to the implementation task or task ID}"
task_log="${SBX_TASK_LOG:?Set SBX_TASK_LOG to the host log path}"
if sbx env exec --name "$sandbox_name" "$environment" -- sh -c \
  'cd "$2" && exec "$1" exec --model "$3" --disable hooks --dangerously-bypass-approvals-and-sandbox "$4" </dev/null' \
  sbx-codex "$agent_executable" "$guest_workdir" "$model" "$prompt" >"$task_log" 2>&1; then
  status=0
else
  status=$?
fi
printf 'Worker exit code: %s\nHost log: %s\n' "$status" "$task_log"
(exit "$status")
```

The executable, workdir, model, and prompt pass as positional arguments without shell evaluation of their contents.
`--disable hooks` disables inner Codex hooks, and `</dev/null` closes inner stdin.
`--dangerously-bypass-approvals-and-sandbox` permits the authorized guest edit, check, and repair loop.
Both flags apply only to the inner guest process; never apply them to a host coding process.
The launcher captures stdout and stderr in the host log and returns the worker exit code.
A nonzero exit is evidence, not permission to discard changes or start another writer.
For host approval boundaries, read [permissions](../../sbx-sandboxes/references/permissions.md).

## Codex resume example

First load the durable record and complete the ownership and source checks in [recovery](recovery.md).
Confirm that the previous writer and child checks stopped before invoking resume.
Use the recorded session ID, not an unverified most-recent session.
Set `SBX_SANDBOX_NAME` to the same recorded effective sandbox name used at launch, including any override.
Set a new host log path so previous evidence is not overwritten.
Keep the recorded model unless a model change is explicitly authorized.

```sh
environment="${SBX_ENVIRONMENT:?Set SBX_ENVIRONMENT to the verified environment path}"
sandbox_name="${SBX_SANDBOX_NAME:?Set SBX_SANDBOX_NAME to the recorded effective sandbox name}"
agent_executable="${CODEX_EXECUTABLE:?Set CODEX_EXECUTABLE to the verified guest executable}"
guest_workdir="${SBX_GUEST_WORKDIR:?Set SBX_GUEST_WORKDIR to the verified guest workdir}"
model="${CODEX_MODEL:?Set CODEX_MODEL to the recorded task model}"
prompt="${SBX_TASK_PROMPT:?Set SBX_TASK_PROMPT to the reconciled continuation task}"
session_id="${SBX_SESSION_ID:?Set SBX_SESSION_ID to the recorded guest session}"
task_log="${SBX_TASK_LOG:?Set SBX_TASK_LOG to a new host log path}"
if sbx env exec --name "$sandbox_name" "$environment" -- sh -c \
  'cd "$2" && exec "$1" exec resume --model "$3" --disable hooks --dangerously-bypass-approvals-and-sandbox "$5" "$4" </dev/null' \
  sbx-codex "$agent_executable" "$guest_workdir" "$model" "$prompt" "$session_id" >"$task_log" 2>&1; then
  status=0
else
  status=$?
fi
printf 'Worker exit code: %s\nHost log: %s\n' "$status" "$task_log"
(exit "$status")
```

The session ID and continuation prompt also pass as literal positional arguments.
Use installed help for supported JSON events or final-message output if the task needs them.
Record the selected output paths and session identity in the host record.
Do not use ephemeral session storage when later session recovery is required.
