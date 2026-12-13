# Dispatch OpenShell tasks

Use Sol on the host and native Codex Luna in a dedicated OpenShell guest for each task. Keep host approvals and sandbox controls active. The guest has its own writable clone. Use a repository-local `.worktrees/` checkout for each separate dotfiles work unit that needs host edits.

## Prepare the host

Use the live OpenShell 0.1.12 gateway and an image from a reviewed revision. Set up the gateway and the host signing key before running tasks. Keep signing keys, GitHub credentials, policy changes, and approval decisions on the host. [Gateway and image setup](openshell-bootstrap.md#1-enable-and-install-openshell) · [Host signing](openshell-bootstrap.md#6-review-and-sign-a-guest-commit)

Enroll each project on the host with its repository identity, the source of its reviewed base, and its allowed guest policy. Review the provider, image, checks, and delivery rules at enrollment. Keep routine tool pins in the repository. The Bun policy in PR #1309 applies to the chezmoi-skills pilot and includes a release version in both the download path and the binary path. A dispatch policy that uses this pilot definition needs a policy change when Bun changes. [Bun pilot policy change](https://github.com/mkobit/dotfiles/pull/1309)

Scope any routine host access grant to the installed dispatcher. Run enrollment and policy changes through the normal approval path. A host command allowlist and connectivity to the local gateway are separate controls. Verify the routine entry point with the approvals and sandbox settings that Sol will use.

## Verify the guest boundary

Start the guest with the enrolled image and policy. Attach only the required inference provider. Verify the effective policy for the exact sandbox ID before starting Codex with full guest access. Include provider-composed rules in the comparison. Stop if the effective policy differs from the approved policy or if the gateway returns an error.

The dispatcher records the current phase in task status. Before checkout and inference, it checks that the image can run native Codex and that Git, Python, and the inference provider placeholder are present. A preflight pass confirms these prerequisites. A task that finishes inference is the live check of provider authentication and transport.

At rollout, verify guest filesystem isolation, fail-closed policy checks, and the denial of unapproved credential or GitHub write access. Use test data for the boundary checks. Record the sandbox ID, policy hash, and results as host evidence.

## Submit and track a task

In a repository session, submit from the intended checkout. In a cross-repository session, pass the enrolled project name from the request. Both entry points must produce the same host task declaration with the repository, exact base SHA, issue, objective, required checks, and delivery authority.

Use the task ID to find the task and its evidence. A queued task is ready to start. A running task has an active attempt. A blocked task needs a human decision. A failed task shows the attempts and the remaining error. A complete pilot task links to the locally verified result. Retry timeouts and transient service errors once before a checkpoint exists. Authentication, policy, guest setup, and protocol errors stop for diagnosis. The status record names the error category and links to the attempt evidence.

## Resolve a human decision

Use a host decision when the next action changes task scope or delivery authority. Let the guest make routine editing choices within the assigned scope.

Before asking, collect the guest's progress and verify its referenced artifact and any completed external effects. Save it with the original host task declaration. Read back the checkpoint and verify that it contains the same task and references the verified evidence. Record the question with the checkpoint so the next host session can recover both.

Record the human answer on the host. Start a fresh native Codex invocation with the checkpoint and the exact decision. Keep the original authorization as the task source. The pilot resumes only in the original guest. [Checkpoint support](https://github.com/mkobit/dotfiles/pull/1310)

## Verify and deliver a result

Treat guest commits, check reports, and merge requests as candidate results. Import candidate objects into a private host review repository and verify the parent, changes, and required check evidence. Sign the verified result with the host key. Verify the signed head before publishing under the project's delivery authority. [Host review and signing](openshell-bootstrap.md#6-review-and-sign-a-guest-commit) · [Host publication](openshell-bootstrap.md#7-verify-and-publish-from-the-host)

For future delivery integration, let a guest agent request merge on green for its own task. The host must bind any merge action to the authorized repository, exact pull request, and exact verified signed head. Confirm required reviews and checks under repository rules. Require fresh verification when the head changes, and record the final delivery state from GitHub.

## Run the source pilot

From the reviewed dotfiles checkout, use these commands. Replace the absolute path and task fields with the reviewed values.

```bash
dispatcher=/path/to/dotfiles/src/openshell/tools/dispatch.py
python3 "$dispatcher" submit --issue ISSUE --objective 'Describe the task'
python3 "$dispatcher" submit --project PROJECT --issue ISSUE --objective 'Describe the task' --run
python3 "$dispatcher" run TASK
python3 "$dispatcher" list
python3 "$dispatcher" resolve TASK --decision CHOICE
```

The pilot reads the host catalog at `~/.config/openshell/dispatch.json`. Each project entry provides `repo`, `base`, `base_repo`, `image`, `policy`, `provider`, `policy_hash`, `model`, `checks`, and `paths`. Enroll the reviewed effective policy hash, including the inference provider, and select the Luna model. Use `decision` and `choices` for a task that needs a human choice before edits. The pilot checks that the guest remains on its clean base before blocking and records the answer on the host. It resumes in the same guest.

The pilot verifies the commit parent and changed paths in a private bare repository. A complete pilot task links to the local result. The pilot carries check names for the guest, and every declaration has an empty delivery list. Apply the host check, signing, publication, and merge procedure separately. Use `--run` to start a task directly or `run` to start a queued task. The pilot requires local gateway access and a host Codex login. It sends the account ID to the guest and uses the gateway provider placeholder for authentication.

## Queue requests without gateway access

The inbox is a separate entry point for a sandboxed Sol session. Its request carries only a project, issue, and objective. Run the installed client from the project checkout, or add `--project PROJECT` for a cross-repository request.

```bash
python3 ~/.local/share/openshell-dispatch/dispatch-inbox.py submit --issue ISSUE --objective 'Describe the task'
python3 ~/.local/share/openshell-dispatch/dispatch-inbox.py list
```

The reviewed host service consumes one new request per timer pass. It validates the request again before it reads the enrolled project. The service keeps receipts in private task state, so it can skip an ID already claimed. If it stops after claiming an ID, inspect its receipt, task record, and service journal before submitting again.

Deploy the service and timer through the reviewed dotfiles release. Enable the timer as a separate host enrollment step. Keep the installed code, project catalog, image and policy enrollment, and task state outside the inbox. An inbox request provides zero delivery authority. Record human decisions through the host procedure.

If a verified guest finishes inference but the gateway connection drops during collection, use `recover-result TASK` against the same guest. This command verifies the guest identity and policy again, then retrieves and verifies the existing result. It does not start another Luna run.

## Long-running project groups

Start a long-running host orchestrator with the project catalog for that group. It can submit requests without changing guest policies. For a future orchestrator guest, expose only group-scoped submission and status. Bind its access to the group at enrollment and have the host select the enrolled child policy and image. Test that a guest cannot submit outside its group, change a policy, attach another provider, or request delivery through the submission endpoint. The pilot inbox uses a host filesystem handoff and has no guest endpoint.
