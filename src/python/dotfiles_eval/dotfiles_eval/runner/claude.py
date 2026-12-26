"""Execute one non-interactive trial using Claude Code in a guest."""

from pathlib import Path
from typing import Any

from dotfiles_eval.record import StagedSkill, TrialRecord
from dotfiles_eval.runner.claude_events import CONFIG_DIR, read_stream
from dotfiles_eval.runner.cli import run_in_guest
from dotfiles_eval.runner.guest import GUEST_WORKSPACE, GuestEnvironment, GuestError
from dotfiles_eval.runner.turn import Turn

COMMAND = [
    "claude",
    "--print",
    "--output-format",
    "stream-json",
    "--verbose",
    "--strict-mcp-config",
    # The guest is the boundary, so Claude Code can run without approvals.
    "--dangerously-skip-permissions",
    # The API runs web searches, so the network policy of the guest cannot deny them.
    "--disallowedTools",
    "WebSearch,WebFetch",
]
# Claude Code does not look in `.agents/skills`. A link keeps the workspace the same for all agents.
LINK_SKILL = 'mkdir -p "$1" && ln -s "$2" "$1/"'


async def run_claude_in_guest(
    guest: GuestEnvironment[Any],
    turn: Turn,
    *,
    skill: StagedSkill,
    record: TrialRecord,
    timeout: int = 600,
) -> None:
    """Run `claude --print` with a new profile that has only the staged skills."""
    record.agent_version = (await guest.output(["claude", "--version"])).removesuffix(" (Claude Code)")
    if turn.session_id is None:
        for staged in (skill, *skill.alternatives):
            if staged.present:
                await _link_skill(guest, staged)
    session = [] if turn.keep_session else ["--no-session-persistence"]
    if turn.session_id is not None:
        session += ["--resume", turn.session_id]
    choice = turn.choice
    model = [] if choice.model is None else ["--model", choice.model]
    effort = [] if choice.effort is None else ["--effort", choice.effort.value]
    await run_in_guest(
        guest,
        [COMMAND[0], *session, *model, *effort, *COMMAND[1:]],
        turn,
        name="claude",
        label="claude",
        record=record,
        read_stream=lambda data: read_stream(data, skill, record),
        env={"CLAUDE_CONFIG_DIR": CONFIG_DIR},
        timeout=timeout,
    )


async def _link_skill(guest: GuestEnvironment[Any], skill: StagedSkill) -> None:
    source = f"{GUEST_WORKSPACE}/{Path(skill.path).parent}"
    linked = await guest.command(["sh", "-c", LINK_SKILL, "sh", f"{CONFIG_DIR}/skills", source], login_shell=False)
    if linked.code:
        detail = linked.stderr.decode(errors="replace").strip()
        raise GuestError(f"Cannot add the skill to the Claude Code profile: {detail}")
