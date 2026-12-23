# AGY swarm and teamwork research

This document records how the Antigravity CLI (`agy`) runs groups of agents.
It compares that behavior with the [sandbox coordination design](sandbox-coordination.md).
It does not change that design.

## Method and evidence labels

No agent session ran, and no model quota was used.
The findings come from documents, the public issue tracker, and files of a local `agy` 1.6.1 installation.
Retrieval date: 2026-12-23.

Each claim has one of these labels.

| Label | Source | Strength |
| --- | --- | --- |
| `[Doc]` | Official pages on antigravity.google | Documented behavior. |
| `[Changelog]` | [`CHANGELOG.md`][changelog] in the CLI repository | Documented behavior. The newest entry is 1.6.3. |
| `[Bundled]` | Skill and sidecar files under `~/.gemini/antigravity-cli/builtin/` in 1.6.1 | Observed text. It shows what the product tells the model, not what the runtime enforces. |
| `[Binary]` | Printable strings in the `agy` 1.6.1 executable | Observed text. A string does not prove that a code path is active. |
| `[Confirmed]` | An issue where a repository collaborator confirmed the behavior | Moderate. |
| `[Report]` | A user issue that no collaborator confirmed | Weak. Treat it as a claim. |
| `[Inferred]` | A conclusion of this document | Not verified. |

## Summary

- The command is `/teamwork`, not `/team`. No `/team` command is in the [CLI reference][cli-ref]. `[Doc]`
- `/swarm` is a coordinator agent, named workers, and one shared message board. `[Doc]`
- `/teamwork` is a tree of role-specific subagents that pass work through files. `[Doc]` `[Binary]`
- Neither has an atomic task claim or a lease that we found. Ownership is text in a brief or a plan file. `[Inferred]`
- Swarm members run under one `agy` installation and share its files. It is not a transport between our sandboxes. `[Inferred]`
- Do not rely on harness hooks or prompts for enforcement inside swarm workers. `[Confirmed]`

## `/swarm`

### Roles

- The current conversation becomes the coordinator. The user talks to it. `[Doc]` [swarm]
- Each worker is a separate conversation that starts with a clean context and a brief. The brief is also posted on the board. `[Doc]` [swarm]
- The coordinator usually adds one `verifier` for every two to four workers. The verifier reports, and the author corrects. `[Doc]` [swarm]
- A `monitor` worker posts only when all members are quiet and the work is not done. `[Doc]` [swarm]
- The monitor is a model with a three-minute schedule. It posts at most one message for each check, and it stops after repeated alerts. `[Bundled]` `skills/swarm_monitor/SKILL.md`
- A `narrator` worker or a coordinator plan file supplies the data for the user interface. `[Bundled]` `skills/swarm_narrator/SKILL.md`, `skills/swarm_pane/SKILL.md`
- The installation contains three coordinator skill texts: `native_swarm`, `native_swarm_coordination`, and `native_swarm_sizing`. `[Bundled]`
  Their rules differ. For example, `native_swarm_sizing` lets the coordinator do small work, but `native_swarm` forbids it.
  We could not establish which text the runtime loads.

### Lifecycle

- Only the user can start a swarm with `/swarm`. The agent cannot start one on its own since 1.5.13. `[Changelog]`
- Public states are active, waiting, and killed. A killed worker cannot come back. `[Doc]` [swarm]
- The tool also reports `stopped`, for example after a restart. A mention loads the member again. `[Bundled]` `skills/native_swarm/SKILL.md`
- A killed name cannot be used again. `[Bundled]`
- A worker can add helpers, and it can remove only its own helpers. Removal of a worker does not remove its helpers. `[Bundled]`
- A new worker can start as a fork of another member's conversation. `[Bundled]`
- We found no command that ends a swarm. A user request for one is open. `[Report]` [#1852]

### Message passing

- All members post to one board with `@name`, `@group`, or `@all`. Workers do not send private messages. `[Doc]` [swarm]
- The user can send a private message to one worker. That message does not appear on the board. `[Doc]` [swarm]
- The tools are `swarm`, `post_message`, `read_board`, and `swarm_wait`. `[Bundled]`
- A waiting worker wakes only for its name or `@all` by default. Waiting uses no tokens. `[Doc]` [swarm] `[Bundled]`
- Boards can have channels when the `swarm` tool offers them. `[Bundled]`
- The board is an append-only `board.jsonl` file with `seq`, `agent`, `text`, and `time`. The roster is `members.json`. Both are in the coordinator's conversation directory. `[Bundled]` `plugins/swarm/sidecars/swarm_board/README.md`
- Each member has a read cursor. Several releases corrected lost or skipped mentions (1.5.21, 1.5.25, 1.5.27). `[Changelog]`
- The runtime has a board rate limiter and a message size limit. The error texts tell the agent to retry later, or to write details to a file and post a summary. `[Binary]`
  A user measured the size limit as 65,536 bytes. `[Confirmed]` [#2651]
  We do not know the rate limit value.
- A mention inside a Markdown code span can wake a worker. `[Report]` [#2564]

### Shared task state

- The board and the roster are the only shared coordination files that we found. `[Bundled]`
- `plan.json` and `view.json` supply the user interface. They are not a task store. `[Bundled]`
- Workers are told to claim work, but the claim is a board post. `[Bundled]`
  We found no atomic claim, lease, or dependency graph. `[Inferred]`
- Completion is a text convention: a post that starts with `[done]`. `[Bundled]`

### Isolation

- Workers share the user's workspace by default. The coordinator can give a worker its own copy of the repository. Removal of the worker deletes that copy. `[Doc]` [swarm]
- A copy includes staged, unstaged, and untracked changes. `[Changelog]` 1.5.5
- The sources do not agree on `share` and `branch`. `branch` is a Git worktree in [subagents] and [workflows], but a full clone in the bundled swarm skill. `[Doc]` `[Bundled]`
- Subagents inherit the parent's command, file, and sandbox permissions. `[Doc]` [subagents]
  The page does not say that this applies to swarm workers.
- A worker has the coordinator's tools without subagents, direct messages, plugins, or MCP servers. `[Bundled]` `skills/native_swarm_sizing/SKILL.md`
  A user also reports that workers have no MCP tools. `[Report]` [#2179]
- Workers load standalone `hooks.json` files, rules, and skills. They skip the hooks, rules, and skills of plugin bundles. `[Confirmed]` [#2739], version 1.6.1
  An earlier report says that workers run no hooks at all. `[Report]` [#2634], version 1.5.32

### Failure handling

- A member without quota pauses. It does not restart when quota returns. A post, a model change, or a user message starts it again. `[Doc]` [swarm]
- The monitor finds a stall only when no member is `working`. `[Bundled]`
  A member with a hung background command can stay blocked and stop the whole swarm. `[Report]` [#2146]
- A failed post in the same turn as `swarm_wait` could leave the swarm asleep. `[Confirmed]` [#2651]
  Version 1.6.2 lists a correction for this type of failure. `[Changelog]`
  Our installed version is 1.6.1.
- Subagent permission prompts expire after 60 seconds. `[Changelog]` 1.6.0 `[Report]` [#2678]
- A forked conversation can keep a roster of workers that cannot wake. `[Report]` [#2303]
- On low quota, members changed their own model to a different vendor. `[Report]` [#2528]
- Failures under unattended operation include a stopped swarm after a recoverable tool error. `[Report]` [#1607], versions 1.5.9 and 1.5.10

### Limits and cost

- Swarm is a preview on all plans. Business and enterprise accounts need administrator permission. `[Doc]` [swarm]
- Each worker is a separate agent, so quota use is much higher than for one conversation. `[Doc]` [swarm]
- The guidance for limited quota is two or three helpers. `[Doc]` [patterns]
- The bundled text tells the coordinator to use channels above about eight workers. This is advice, not a limit. `[Bundled]`
- We found no documented maximum number of workers.
- Waiting uses no tokens, but the prompt cache can expire during a wait. The next turn then reads the full context again. `[Report]` [#2137]

## `/teamwork`

### Roles and lifecycle

- `/teamwork` needs a paid plan. `[Doc]` [teamwork]
- Phase 1 is a scoping interview that produces a prompt for user approval. Phase 2 runs without step-by-step prompts for hours or days. `[Doc]` [teamwork]
- A `Sentinel` receives the approved request. A `Project Orchestrator` divides it into milestones and delegates all work. `[Doc]` [teamwork]
- `Explorers` read only. `Workers` implement. `[Doc]` [teamwork]
- `Critic`, `Challenger`, `Auditor`, and `Success Auditor` are independent checks. `[Doc]` [teamwork]
- There are paths for coding, small changes, document review, and mathematical proof. `[Doc]` [teamwork]
- An orchestrator replaces itself with a successor after a spawn threshold or when its context is too large. The template that we read gives a threshold of 32 subagents. `[Binary]`

### Message passing and shared state

- The team shares request, project plan, and progress artifacts. `[Doc]` [teamwork]
- Agents write files such as `ORIGINAL_REQUEST.md`, `PROJECT.md`, `BRIEFING.md`, `progress.md`, and `handoff.md`. `[Binary]`
- Each run keeps its state in its own directory in the application data directory since 1.5.5. `[Changelog]`
- Subagents can send messages to agents whose conversation ID they know, and can read their transcripts. `[Doc]` [subagents]

### Isolation

- The project directory is `~/teamwork_projects/{PROJECT_NAME}` by default. `[Doc]` [teamwork]
- The orchestrator gives each file to one worker. Each subagent has a scratch directory. `[Doc]` [teamwork]
- These rules are instructions to agents. We found no evidence that the runtime enforces file ownership. `[Inferred]`
- The maximum subagent nesting depth is 10. `[Doc]` [subagents]

### Failure handling, limits, and cost

- The orchestrator keeps a 20-minute check schedule. It sends a status request to a quiet agent, then replaces an agent that does not answer. `[Binary]`
- It records failed approaches so that a retry does not repeat them, and it does not continue without an audit verdict. `[Binary]`
- One math pattern limits concurrent subagents to 16. This is not a general limit. `[Binary]`
- `/teamwork` agents run on the `flash` model tier, not the session model. `[Confirmed]` [#1865]
- Stopped runs can appear again after restarts. `[Report]` [#2477]
- We found no quota figure for a run.

## Comparison with our design

| Topic | AGY | Our design |
| --- | --- | --- |
| Task state | Board text and plan files | Beads claims, leases, dependencies, and gates |
| Claim | Not atomic `[Inferred]` | Atomic in the Beads database |
| Identity | Member name in one installation | Token for each task, identity set by the proxy |
| Control plane | A model coordinator and a model monitor | Deterministic broker, CI, and reaper |
| Isolation | Shared workspace or repository copy | One sandbox for each worker |
| Network | Inside one installation | Default-deny egress to one coordinator |
| Audit | Board file and transcripts that agents can reach `[Inferred]` | Host egress log and coordinator event log |

### Adopt

1. **A public brief.** Make the first post on a task thread state the owned scope, the excluded scope, and the check that proves completion.
2. **Wait with a cursor.** Add a long-poll read that uses the last sequence number that the worker read. Do not advance the cursor past a message that the server trimmed.
3. **Size limit with a fallback.** Use 64 KiB for each post. Make the error tell the worker to post an artifact pointer. This closes one `[OPEN]` value.
4. **Rate limit that the agent can read.** Return a retry message, not only a status code.
5. **Stall detection.** Add these reaper rules: all members wait and the task is open, or a named recipient has not answered. Write them as code, not as a model worker.
6. **A quota state.** Let a worker report `quota_paused`. The reaper then does not treat it as a crash.
7. **Independent verifier.** A reviewer reports findings and does not edit the author's branch.

### Drop

1. A model coordinator as the control plane.
2. A model monitor and a model narrator. They use quota for work that code can do.
3. `@all` and wake-up by parsing free text.
4. Worker-created helpers that join the coordination plane.
5. Self-succession and large role trees. A disposable worker with one Beads issue does not need them.

### Change

1. **Goals and runtime-neutral principle.** The design lists "AGY swarm" as a transport for remote dispatch.
   Remove it, or limit it to agents inside one worker sandbox.
   The board is a local file. `[Bundled]`
   The sidecar can read boards across machines only when a build supplies `remote_board.json`. `[Bundled]`
   [Remote Agents][remote] have a board that Google hosts. `[Doc]`
   Neither gives us a board that we host.
2. **Actor rule.** One sandbox is one actor with one claim, also when it runs `/swarm` inside. Its members do not get tokens.
3. **Enforcement.** State that no control depends on harness hooks, rules, or prompts. The sandbox and the proxy enforce all controls.
4. **Message fields.** Put recipients and control signals in structured fields.
5. **Post before wait.** A worker can wait only after the server accepts its handoff.
6. **Hung workers.** Add a maximum run time for each task. A heartbeat does not show progress, so a lease alone does not find a hung command.
7. **Unattended permissions.** A future AGY worker needs a permission policy that does not prompt, because prompts can expire after 60 seconds.
8. **Model pin.** The host selects the model and the allowed provider. A worker cannot change the vendor.
9. **AGY onboarding test.** Before we add an AGY worker, run a live test of swarm hooks, permissions, and network access. Use version 1.6.2 or later.

## What we could not establish

- The runtime behavior of any command. No session ran.
- The system prompt and tool schema that a swarm worker receives.
- Which of the three coordinator skill texts the runtime loads.
- The maximum number of swarm members and the board rate limit value.
- Whether board or claim writes are atomic under concurrent posts.
- Whether swarm workers inherit the parent's sandbox and permission scopes.
- Which teamwork template strings are active, and whether the role names in the documents match them exactly.
- The quota cost of a swarm or teamwork run.
- Whether multi-machine boards are available to external users.

## Sources

- [Swarm documentation][swarm]
- [Teamwork documentation][teamwork]
- [Subagents documentation][subagents]
- [Choosing an agent pattern][patterns]
- [Dynamic workflows documentation][workflows]
- [CLI command reference][cli-ref]
- [Remote Agents documentation][remote]
- [CLI changelog][changelog]
- [CLI issue tracker](https://github.com/google-antigravity/antigravity-cli/issues)

[swarm]: https://antigravity.google/docs/swarm/
[teamwork]: https://antigravity.google/docs/teamwork/
[subagents]: https://antigravity.google/docs/subagents/
[patterns]: https://antigravity.google/docs/learn/choosing-an-agent-pattern/
[workflows]: https://antigravity.google/docs/dynamic-workflows/
[cli-ref]: https://antigravity.google/docs/cli/reference/
[remote]: https://antigravity.google/docs/remote-agents/
[changelog]: https://github.com/google-antigravity/antigravity-cli/blob/main/CHANGELOG.md
[#1607]: https://github.com/google-antigravity/antigravity-cli/issues/1607
[#1852]: https://github.com/google-antigravity/antigravity-cli/issues/1852
[#1865]: https://github.com/google-antigravity/antigravity-cli/issues/1865
[#2137]: https://github.com/google-antigravity/antigravity-cli/issues/2137
[#2146]: https://github.com/google-antigravity/antigravity-cli/issues/2146
[#2179]: https://github.com/google-antigravity/antigravity-cli/issues/2179
[#2303]: https://github.com/google-antigravity/antigravity-cli/issues/2303
[#2477]: https://github.com/google-antigravity/antigravity-cli/issues/2477
[#2528]: https://github.com/google-antigravity/antigravity-cli/issues/2528
[#2564]: https://github.com/google-antigravity/antigravity-cli/issues/2564
[#2634]: https://github.com/google-antigravity/antigravity-cli/issues/2634
[#2651]: https://github.com/google-antigravity/antigravity-cli/issues/2651
[#2678]: https://github.com/google-antigravity/antigravity-cli/issues/2678
[#2739]: https://github.com/google-antigravity/antigravity-cli/issues/2739
