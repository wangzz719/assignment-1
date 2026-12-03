"""The Part 1 coding agent: fix a software issue and submit a git patch."""

from __future__ import annotations

import json
from typing import Any

from assignment.agent.base import (
    DEFAULT_COMPACTION_KEEP_RECENT_STEPS,
    DEFAULT_COMPACTION_MAX_TOKENS,
    Agent,
    format_tool_output,
)
from assignment.agent.tools import EXECUTE_TOOL, SEND_MESSAGE_TOOL
from assignment.env import Environment


class CodeAgent(Agent):
    """An agent that fixes a software issue and submits a git patch."""

    def __init__(
        self,
        task: str,
        environment: Environment,
        model: str | None = None,
        logs_save_path: str | None = None,
        step_limit: int = 100,
        skills_path: str | None = None,
        auto_stop_environment: bool = True,
        compact_threshold_tokens: int | None = None,
        compaction_keep_recent_steps: int = DEFAULT_COMPACTION_KEEP_RECENT_STEPS,
        compaction_max_tokens: int = DEFAULT_COMPACTION_MAX_TOKENS,
    ):
        super().__init__(
            environment=environment,
            model=model,
            logs_save_path=logs_save_path,
            step_limit=step_limit,
            skills_path=skills_path,
            auto_stop_environment=auto_stop_environment,
            compact_threshold_tokens=compact_threshold_tokens,
            compaction_keep_recent_steps=compaction_keep_recent_steps,
            compaction_max_tokens=compaction_max_tokens,
        )
        self.task = task
        self.submitted_patch = ""

        # TODO(1.1.b): Construct the system prompt and task_prompt. These
        # should be usable by the `Agent.build_prompt` method.
        self.system_prompt = (
            "You are a software engineer that fixes software issues and submits git patches."
            f"\n\n{self.system_prompt}\n\n"
        )

        self.task_prompt = f"Task: {self.task}"

        # TODO(Part 1.3): Make the `execute` and `send_message` tools available
        # to the agent.
        self.tools.append(EXECUTE_TOOL)
        self.tools.append(SEND_MESSAGE_TOOL)

        # TODO(1.4): If any skills are available to the agent, make their
        # descriptions/metadata available to the agent in the prompt.
        if self.skills:
            catalog = "\n".join(
                skill["metadata"] for skill in self.skills.values()
            )

            self.system_prompt = f"""{self.system_prompt}
Reusable skills are available. Call `invoke_skill` with a skill's name to load its instructions, and follow them in place of your default approach.
<skills>
{catalog}
</skills>
"""

    def execute_tool_calls(
        self, tool_calls: list[dict[str, Any]]
    ) -> list[dict[str, str]]:
        """Execute ``execute`` and ``send_message`` calls in the code sandbox."""

        # TODO(Part 1.3): Parse each call, execute recognized tools, and return
        # one message per call (there may be multiple tool calls in one agent
        # response!). Malformed JSON and unknown tools must become recoverable
        # observations relayed to the agent instead of exceptions.
        observations = []
        name_to_tool = {tool["function"]["name"]: tool for tool in self.tools}

        for tool_call in tool_calls:
            call_id = tool_call["id"]
            if self.finished:
                observations.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "content": "Task already submitted; this call was not executed.",
                    }
                )
                continue

            tool_name = tool_call["function"]["name"]
            if tool_name not in name_to_tool:
                observations.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "name": tool_name,
                        "content": "Tool not found.",
                    }
                )
                continue

            try:
                arguments = json.loads(tool_call["function"]["arguments"])
            except json.JSONDecodeError:
                observations.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "name": tool_name,
                        "content": "Invalid JSON arguments.",
                    }
                )
                continue

            if tool_name == "execute":
                result = self.env.execute(**arguments)
                observations.append(
                    {
                        "role": "tool",
                        "tool_call_id": tool_call["id"],
                        "name": tool_name,
                        "content": format_tool_output(result),
                    }
                )
            elif tool_name == "send_message":
                if (
                    not isinstance(arguments, dict)
                    or set(arguments) != {"summary"}
                    or not isinstance(arguments["summary"], str)
                ):
                    observations.append(
                        {
                            "role": "tool",
                            "tool_call_id": call_id,
                            "content": "send_message requires exactly one string field: summary.",
                        }
                    )
                    continue

                summary = arguments["summary"]
                self.finished = True
                observations.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "content": f"Task marked complete. Summary: {summary}",
                    }
                )
            elif tool_name == "invoke_skill":
                if (
                    not isinstance(arguments, dict)
                    or set(arguments) != {"name"}
                    or not isinstance(arguments["name"], str)
                ):
                    content = (
                        "invoke_skill requires exactly one string field: name."
                    )
                else:
                    skill_name = arguments["name"]
                    skill = self.skills.get(skill_name)

                    if not skill:
                        content = f"Unknown skill: {skill_name}."
                    else:
                        content = skill["content"]

                observations.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "name": tool_name,
                        "content": content,
                    }
                )

        return observations
