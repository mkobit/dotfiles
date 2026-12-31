# Design and run evals

## Choose the case and check

Look for a case in the target suite that already checks the decision. Extend it if that preserves its purpose.
For a new case or a change to what counts as a pass, prefer a more capable case author when the host supports model selection and delegation is permitted.
Give the author the behavior to test and ask for an observable check and a plausible near miss.
Use the current model for routine fixture edits or when a stronger author is unavailable.
This preference applies only to authoring; keep the trial and judge settings separate.

- **Selection:** Use requests that should select the skill and similar requests that should not. Check what the host selected and loaded.
- **Behavior:** Make the intended skill or subagent instructions available and check what the agent did or produced. For a subagent, run the actual role on the target host and verify its invocation. An emulation can test the prompt but does not verify native invocation.

Choose checks in this order. Use a later kind only for what an earlier kind cannot show:

1. **End state:** a file, a structured value, or another result. An agent can get to a correct result in different ways.
2. **Path and cost:** an action that the agent must or must not take, a required order, or the number of tool calls or tokens. Check the path only if the path is the requirement, such as no push before approval.
3. **One narrow judge for each criterion:** a decision that code cannot check. Calibrate the judge against human-reviewed examples, including a near miss. Give the judge only its criterion and the necessary synthetic evidence.

## Check the case before a trial

A weak case gives a result that looks valid but does not measure the behavior. Correct each item that is not true:

- [ ] The prompt is a request that a user would type. It does not reveal the expected result or the checks, and it does not name the skill if the case tests implicit selection.
- [ ] The fixture is synthetic and has only what the decision needs. Its file names and text do not reveal the answer, unless the real task would.
- [ ] The checks pass for each acceptable result, also with other wording or another method. They fail for a known bad result and for the unchanged fixture, unless no change is the correct result.
- [ ] The trial agent cannot read comparative scores, leaderboards, or results of other runs before it finalizes its output. If it can, it can copy or tune to a known result.
- [ ] Each judge criterion tests one observable claim, and the judge can answer that the evidence is inconclusive.
- [ ] If the result can change between runs, the plan has repeated trials and reports pass counts. One pass does not show that the behavior is reliable.

## Compare versions

Use the target project's runner procedure, or one supplied by an already active environment-specific companion, if it fits the case.
The runner must support the target behavior and show which instructions the agent received. If no suitable runner is available, use separate fresh sessions on the target host when you can verify the setup and result. If you cannot verify either, report the limit.

1. Save the current version before editing. Use it as the baseline for an existing skill or subagent. For a new skill, a run without it can measure the added value.
2. Run each trial in a fresh context and workspace. Match the prompt, fixture, model, host, settings, permissions, and grader. Change only the version under test. Do not pass in source history, prior runs, or authoring notes.
3. Verify from host evidence which skill version was loaded or which subagent instructions were used. An installed file or the agent's claim of using it is insufficient. In a selection case, verify that the expected absence of an invocation is observable too.
4. For a fix, require a valid failure of the intended baseline check before editing. If the baseline passes, do not force a failure by weakening the baseline or grading incidental wording. If you find a defect in the case or grader, correct it and repeat the baseline.
5. Run the candidate with the same case and checks. Repeat matched trials if variation could change the decision. Require a passing candidate and run the relevant cases that protect existing behavior. Keep runner or grader errors separate from behavior failures.

## Maintain the suite

Keep useful cases in the target suite's format, with fixtures and graders that another maintainer can run. Record the versions, settings, check results, and synthetic evidence that support the conclusion. State which behavior you did not verify.
Review overlapping and stale cases when the instructions, host, or model changes. Fix or retire cases that no longer measure the intended behavior.

Record which kind of guidance the skill gives, because the result without the skill means different things:

- **Capability:** how to do something that the model does not do reliably. If a newer model passes without the skill, propose to remove that guidance.
- **Preference:** a choice of the user or project that the model cannot know. A pass without the skill can be luck. Keep the guidance until the owner changes the choice.

A case that always passes in each arm, also without the skill, is saturated. Do not use it as evidence that the skill helps. Keep it only if it protects a behavior that can regress. If not, make it harder or retire it.

Keep cases synthetic. After each change to a case, read the full case again for personal or private details, such as names, hosts, paths, and text from a real session. A small edit can add them, and the repository can be public.

## Sources

- [Agent Skills: Evaluating skill output quality](https://agentskills.io/skill-creation/evaluating-skills) describes realistic prompts, paired runs in clean contexts, and checks based on observable output.
- [Agent Skills: Optimizing skill descriptions](https://agentskills.io/skill-creation/optimizing-descriptions) describes measuring selection with positive and near-miss requests.
- [SkillsBench](https://arxiv.org/abs/2602.12670) uses matched comparisons and deterministic verifiers across model and harness configurations. Its findings guide case design. Check the target host to establish local results.
- [Anthropic: Demystifying evals for AI agents](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents) recommends isolated trials, deterministic graders where possible, and model judges calibrated against human judgment.
