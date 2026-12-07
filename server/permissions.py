"""Claude Code's permission prompts, answered in the browser: one PermissionBroker per conversation."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import uuid4

from claude_agent_sdk import PermissionResultAllow, PermissionResultDeny, ToolPermissionContext

from conversation import summarize_tool

PERMISSION_TIMEOUT: float = 600
MAX_DISPLAY = 50_000
MAX_NOTE = 2000
KINDS = {"AskUserQuestion": "question", "ExitPlanMode": "plan"}
# Modes a plan approval may switch to (never plan again, never bypassPermissions).
PLAN_MODES = ("default", "acceptEdits")
NOT_PENDING = "this request is no longer pending"


def display_input(value) -> Any:
    """A copy for the browser: a 5 MB Write must not be sent whole to the page."""
    if isinstance(value, str):
        return value if len(value) <= MAX_DISPLAY else value[:MAX_DISPLAY] + "\n… (truncated)"
    if isinstance(value, dict):
        return {k: display_input(v) for k, v in value.items()}
    if isinstance(value, list):
        return [display_input(v) for v in value]
    return value


def valid_answers(answers, tool_input: dict) -> bool:
    questions = tool_input.get("questions")
    asked = {q["question"] for q in questions if isinstance(q, dict) and isinstance(q.get("question"), str)} \
        if isinstance(questions, list) else set()

    def ok(value):
        if isinstance(value, list):
            return bool(value) and all(isinstance(v, str) and v for v in value)
        return isinstance(value, str) and bool(value)

    return isinstance(answers, dict) and bool(answers) and set(answers) <= asked and all(map(ok, answers.values()))


class PermissionBroker:
    def __init__(self, send: Callable[[dict], Awaitable[None]], set_mode: Callable[[str], Awaitable[None]],
                 timeout: float = PERMISSION_TIMEOUT):
        self.send, self.set_mode, self.timeout = send, set_mode, timeout
        self.pending: dict[str, tuple[str, dict, asyncio.Future]] = {}

    async def can_use_tool(self, tool_name: str, tool_input: dict,
                           context: ToolPermissionContext) -> PermissionResultAllow | PermissionResultDeny:
        id = uuid4().hex
        # Resolved with (result, mode to switch to first).
        future = asyncio.get_running_loop().create_future()
        self.pending[id] = (tool_name, tool_input, future)
        try:
            await self.send({
                "type": "permission_request", "id": id, "tool": tool_name, "kind": KINDS.get(tool_name, "tool"),
                "summary": summarize_tool(tool_name, tool_input), "input": display_input(tool_input),
                "title": context.title, "description": context.description, "reason": context.decision_reason,
                "blocked_path": context.blocked_path,
            })
            try:
                result, mode = await asyncio.wait_for(future, self.timeout)
            except asyncio.TimeoutError:
                self.pending.pop(id, None)
                await self.send({"type": "permission_closed", "id": id, "reason": "timeout"})
                return PermissionResultDeny(message="No answer in Tillerhand within 10 minutes.")
            if mode is not None:
                # The mode after ExitPlanMode is not documented: set it explicitly before Claude continues.
                await self.set_mode(mode)
            return result
        finally:
            self.pending.pop(id, None)

    async def answer(self, message: dict) -> str | None:
        """Resolve a pending request from the browser's answer; return an error text (request left pending) or None."""
        id = message.get("id")
        entry = self.pending.get(id) if isinstance(id, str) else None
        if entry is None or entry[2].done():
            return NOT_PENDING
        tool_name, tool_input, future = entry
        allow, note = message.get("allow"), message.get("message", "")
        if not isinstance(allow, bool):
            return "allow must be true or false"
        if not isinstance(note, str) or len(note) > MAX_NOTE:
            return f"message must be text of at most {MAX_NOTE} characters"
        mode = None
        if not allow:
            result = PermissionResultDeny(message=note or "The user denied this in Tillerhand.")
        elif tool_name == "ExitPlanMode":
            mode = message.get("mode")
            if not isinstance(mode, str) or mode not in PLAN_MODES:
                return "approving a plan needs mode default or acceptEdits"
            result = PermissionResultAllow(updated_input=tool_input)
        elif tool_name == "AskUserQuestion":
            answers = message.get("answers")
            if not valid_answers(answers, tool_input):
                return "answers must answer the questions that were asked"
            result = PermissionResultAllow(updated_input={"questions": tool_input.get("questions"), "answers": answers})
        else:
            result = PermissionResultAllow(updated_input=tool_input)
        del self.pending[id]
        future.set_result((result, mode))
        return None

    async def close_all(self, reason: str):
        """Deny every pending request: Stop, a closed tab or shutdown."""
        text = "Stopped in Tillerhand." if reason == "stopped" else "Tillerhand closed."
        for id in list(self.pending):
            # A request may have ended (timeout) while a previous send was awaited.
            if (entry := self.pending.pop(id, None)) is None:
                continue
            future = entry[2]
            if not future.done():
                future.set_result((PermissionResultDeny(message=text), None))
            await self.send({"type": "permission_closed", "id": id, "reason": reason})
