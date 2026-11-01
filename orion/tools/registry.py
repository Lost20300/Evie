"""Describes tools to the LLM and runs the calls it makes, validating them first."""

import re
from dataclasses import dataclass
from typing import Any, Callable

from pydantic import BaseModel, ValidationError

from ..wake import normalize

DECLINED = "The user did not approve this, so nothing was run. Tell them, and do not try again."



class ToolError(Exception):
    """A problem the LLM should hear about, such as a missing file."""


def as_data(text: str) -> str:
    """Marks where outside content stops, so a document can't pose as the rest of the chat.

    Kept neutral on purpose: a marker mentioning instructions made the LLM warn
    Jean about hidden instructions in harmless files. The system prompt holds the rule.
    """
    return f"{text}\n\n[End of file or command output.]"


@dataclass(frozen=True)
class Confirmation:
    """What Jean is asked to approve. High risk actions can't be approved by voice."""

    description: str
    high_risk: bool = False
    # A short name she can say out loud, like "Discord". A command stays on screen.
    spoken: str | None = None
    # Asked out loud as closing an app instead of starting one.
    closing: bool = False
    # If Jean's own request contains every word of this, he already asked for it.
    unless_said: str | None = None


def words_in(text: str) -> set[str]:
    return set(re.findall(r"[^\W_]+", normalize(text)))


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    args_model: type[BaseModel]
    run: Callable[[Any], str]
    # Set on tools that need Jean's approval: builds the question to ask him, or
    # returns None when there is nothing to ask about.
    confirmation: Callable[[Any], Confirmation | None] | None = None
    # Says if this tool knows a name, without doing anything.
    recognizes: Callable[[str], bool] | None = None

    def schema(self) -> dict[str, Any]:
        # The Pydantic model is the single source of truth: it generates the
        # JSON schema the LLM sees and later validates what the LLM sends back.
        parameters = self.args_model.model_json_schema()
        parameters.pop("title", None)
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": parameters,
            },
        }


class ToolRegistry:
    def __init__(
        self, tools: list[Tool], confirm: Callable[[Confirmation], bool] | None = None
    ):
        self._tools = {tool.name: tool for tool in tools}
        self.confirm = confirm
        self.refused = False
        self.request = ""

    def new_request(self, text: str = "") -> None:
        self.refused = False
        self.request = text

    def has(self, name: str) -> bool:
        return name in self._tools

    def recognizes(self, tool: str, name: str) -> bool:
        check = self._tools[tool].recognizes if tool in self._tools else None
        return bool(check and check(name))

    def approve(self, action: Confirmation) -> bool:
        """Asks Jean. One no covers the whole request, or the LLM simply tries something else.

        With no way of asking him, the answer is no.
        """
        if self.refused or self.confirm is None or not self.confirm(action):
            self.refused = True
            return False
        return True

    def named_by_him(self, action: Confirmation) -> bool:
        """Only his own words count here, so a document can't ask on his behalf."""
        return bool(action.unless_said) and words_in(action.unless_said) <= words_in(self.request)

    def schemas(self) -> list[dict[str, Any]]:
        return [tool.schema() for tool in self._tools.values()]

    def execute(self, name: str, arguments: dict[str, Any]) -> str:
        """Always returns text: errors go back to the LLM so it can recover."""
        tool = self._tools.get(name)
        if tool is None:
            return f"Error: unknown tool '{name}'. Available: {', '.join(self._tools)}"
        try:
            args = tool.args_model.model_validate(arguments)
        except ValidationError as e:
            problems = "; ".join(
                f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors()
            )
            return f"Error: invalid arguments for {name}: {problems}"
        # This check lives here, not in the prompt, so the LLM can't talk its way past it.
        request = tool.confirmation(args) if tool.confirmation else None
        if request is not None and not self.named_by_him(request) and not self.approve(request):
            return DECLINED
        try:
            return tool.run(args)
        except (ToolError, OSError) as e:
            return f"Error: {e}"
