"""Fill a trial record from the events of one `agy` run.

`failed_calls` stays unknown because the stream does not mark a failed or denied tool step.
"""

import re

from dotfiles_eval.record import StagedSkill, Tokens, TrialRecord
from dotfiles_eval.runner.agy.events import StepUpdateEvent, StepUpdatePayload, extract_result, parse_stream_line

READ_OUTPUT = re.compile(r"\d+ lines?, \d+ bytes")
COMMAND_SUCCESS = "Command exited with code 0."


def _reads_skill(step: StepUpdatePayload, skill: StagedSkill) -> bool:
    info = step.tool_info or {}
    parameters = info.get("parameters") or {}
    output = str(info.get("output", ""))
    if step.state != "DONE" or not isinstance(parameters, dict):
        return False
    if step.tool_name == "read_file":
        return str(parameters.get("Path", "")).endswith(f"/{skill.path}") and bool(READ_OUTPUT.match(output))
    return output.startswith(COMMAND_SUCCESS) and skill.shown_by(str(parameters.get("CommandLine", "")), output)


def fill_record(data: bytes, skill: StagedSkill, record: TrialRecord) -> None:
    """Record what the stream shows. Lines that do not parse are not evidence."""
    events = []
    for line in data.decode(errors="replace").splitlines():
        try:
            events.append(parse_stream_line(line))
        except ValueError:
            continue
    if not events:
        return
    tools = [e.step_update for e in events if isinstance(e, StepUpdateEvent) and e.step_update.tool_name is not None]
    record.tool_calls = len({step.step_index for step in tools})
    record.skill_read = any(_reads_skill(step, skill) for step in tools)
    result = extract_result(events)
    if result is None:
        return
    usage = result.usage
    record.turns = result.num_turns
    record.final_response = result.response
    # `agy` counts cache reads apart from the input. The record counts them as part of the input.
    record.tokens = Tokens(
        input_tokens=usage.input_tokens + usage.cache_read_tokens,
        cached_input_tokens=usage.cache_read_tokens,
        output_tokens=usage.output_tokens,
        reasoning_output_tokens=usage.thinking_tokens,
    )
