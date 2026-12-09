import asyncio

from claude_agent_sdk import PermissionResultAllow, PermissionResultDeny, PermissionUpdate, ToolPermissionContext
from claude_agent_sdk.types import PermissionRuleValue

from permissions import PermissionBroker, session_rules

QUESTIONS = [
    {"question": "Tea or coffee?", "header": "Drink", "multiSelect": False,
     "options": [{"label": "Tea", "description": ""}, {"label": "Coffee", "description": ""}]},
    {"question": "Which days?", "header": "Days", "multiSelect": True,
     "options": [{"label": "Mon", "description": ""}, {"label": "Tue", "description": ""}]},
]


class Recorder:
    def __init__(self):
        self.events = []
        self.modes = []

    async def send(self, event):
        self.events.append(event)

    async def set_mode(self, mode):
        self.modes.append(mode)

    def of(self, type):
        return [e for e in self.events if e["type"] == type]


def make(timeout=5):
    rec = Recorder()
    return PermissionBroker(send=rec.send, set_mode=rec.set_mode, timeout=timeout), rec


async def ask(broker, rec, tool, tool_input, context=None):
    """Start a request; return its task and the permission_request event it sent."""
    count = len(rec.of("permission_request"))
    task = asyncio.create_task(broker.can_use_tool(tool, tool_input, context or ToolPermissionContext()))
    while len(rec.of("permission_request")) == count:
        await asyncio.sleep(0)
    return task, rec.of("permission_request")[-1]


async def still_pending(task):
    await asyncio.sleep(0.01)
    return not task.done()


def test_allow_returns_original_input():
    async def run():
        broker, rec = make()
        task, request = await ask(broker, rec, "Bash", {"command": "rm -rf build"})
        assert request["kind"] == "tool" and request["summary"] == "rm -rf build" and request["tool"] == "Bash"
        assert await broker.answer({"id": request["id"], "allow": True}) is None
        result = await task
        assert isinstance(result, PermissionResultAllow) and result.updated_input == {"command": "rm -rf build"}
    asyncio.run(run())


def test_deny_with_and_without_message():
    async def run():
        broker, rec = make()
        task, request = await ask(broker, rec, "Bash", {"command": "ls"})
        await broker.answer({"id": request["id"], "allow": False})
        result = await task
        assert isinstance(result, PermissionResultDeny) and result.message == "The user denied this in Tillerhand."
        task, request = await ask(broker, rec, "Bash", {"command": "ls"})
        await broker.answer({"id": request["id"], "allow": False, "message": "use make clean"})
        assert (await task).message == "use make clean"
    asyncio.run(run())


def test_timeout_denies_and_tells_browser():
    async def run():
        broker, rec = make(timeout=0.05)
        task, request = await ask(broker, rec, "Bash", {"command": "ls"})
        result = await task
        assert isinstance(result, PermissionResultDeny) and "10 minutes" in result.message
        assert rec.of("permission_closed") == [{"type": "permission_closed", "id": request["id"], "reason": "timeout"}]
        assert await broker.answer({"id": request["id"], "allow": True}) == "this request is no longer pending"
    asyncio.run(run())


def test_close_all_denies_every_pending_request():
    async def run():
        broker, rec = make()
        first, _ = await ask(broker, rec, "Bash", {"command": "a"})
        second, _ = await ask(broker, rec, "Bash", {"command": "b"})
        await broker.close_all("stopped")
        for task in (first, second):
            result = await task
            assert isinstance(result, PermissionResultDeny) and result.message == "Stopped in Tillerhand."
        assert [e["reason"] for e in rec.of("permission_closed")] == ["stopped", "stopped"]
    asyncio.run(run())


def test_parallel_requests_resolve_independently():
    async def run():
        broker, rec = make()
        first, r1 = await ask(broker, rec, "Bash", {"command": "a"})
        second, r2 = await ask(broker, rec, "Bash", {"command": "b"})
        assert r1["id"] != r2["id"]
        await broker.answer({"id": r2["id"], "allow": True})
        await broker.answer({"id": r1["id"], "allow": False})
        assert isinstance(await first, PermissionResultDeny)
        assert (await second).updated_input == {"command": "b"}
    asyncio.run(run())


def test_bad_answers_keep_request_pending():
    async def run():
        broker, rec = make()
        task, request = await ask(broker, rec, "Bash", {"command": "ls"})
        for bad in [{"id": request["id"], "allow": "yes"}, {"id": "nope", "allow": True}, {"id": 3, "allow": True},
                    {"id": request["id"], "allow": False, "message": "x" * 2001},
                    {"id": request["id"], "allow": False, "message": 5}]:
            assert isinstance(await broker.answer(bad), str), bad
        assert await still_pending(task)
        assert await broker.answer({"id": request["id"], "allow": True}) is None
        assert isinstance(await task, PermissionResultAllow)
    asyncio.run(run())


def test_question_answers():
    async def run():
        broker, rec = make()
        task, request = await ask(broker, rec, "AskUserQuestion", {"questions": QUESTIONS})
        assert request["kind"] == "question"
        id = request["id"]
        for bad in [{"Nope?": "x"}, {"Tea or coffee?": ""}, {"Which days?": ["Mon", 3]}, {"Which days?": []},
                    {}, "Coffee", None]:
            assert isinstance(await broker.answer({"id": id, "allow": True, "answers": bad}), str), bad
        assert isinstance(await broker.answer({"id": id, "allow": True}), str)
        assert await still_pending(task)
        answers = {"Tea or coffee?": "Coffee", "Which days?": ["Mon", "Tue"]}
        assert await broker.answer({"id": id, "allow": True, "answers": answers}) is None
        result = await task
        assert isinstance(result, PermissionResultAllow)
        assert result.updated_input == {"questions": QUESTIONS, "answers": answers}
    asyncio.run(run())


def test_plan_approval_switches_mode_first():
    async def run():
        broker, rec = make()
        task, request = await ask(broker, rec, "ExitPlanMode", {"plan": "1. do x"})
        assert request["kind"] == "plan"
        for bad in [{"mode": "bypassPermissions"}, {}, {"mode": ["default"]}, {"mode": "plan"}]:
            assert isinstance(await broker.answer({"id": request["id"], "allow": True, **bad}), str), bad
        assert rec.modes == [] and await still_pending(task)
        assert await broker.answer({"id": request["id"], "allow": True, "mode": "acceptEdits"}) is None
        result = await task
        assert rec.modes == ["acceptEdits"]
        assert isinstance(result, PermissionResultAllow) and result.updated_input == {"plan": "1. do x"}

        task, request = await ask(broker, rec, "ExitPlanMode", {"plan": "1. do x"})
        await broker.answer({"id": request["id"], "allow": False, "message": "add tests"})
        result = await task
        assert isinstance(result, PermissionResultDeny) and result.message == "add tests"
        assert rec.modes == ["acceptEdits"]
    asyncio.run(run())


def test_display_copy_is_cut_but_allow_uses_full_input():
    async def run():
        broker, rec = make()
        content = "x" * 60_000
        task, request = await ask(broker, rec, "Write", {"file_path": "/tmp/a", "content": content})
        shown = request["input"]["content"]
        assert shown.endswith("… (truncated)") and len(shown) < len(content)
        await broker.answer({"id": request["id"], "allow": True})
        assert (await task).updated_input["content"] == content
        assert request["truncated"] == ["content"]
    asyncio.run(run())


def test_truncated_lists_the_cut_fields():
    async def run():
        broker, rec = make()
        _, request = await ask(broker, rec, "Bash", {"command": "x" * 60_000, "description": "big"})
        assert request["truncated"] == ["command"]
        _, request = await ask(broker, rec, "Write", {"file_path": "/tmp/a", "content": "hi"})
        assert request["truncated"] == []
        _, request = await ask(broker, rec, "MultiEdit", {"file_path": "/tmp/a", "edits": [
            {"old_string": "a", "new_string": "b"}, {"old_string": "a", "new_string": "y" * 60_000}]})
        assert request["truncated"] == ["edits.1.new_string"]
        await broker.close_all("closed")
    asyncio.run(run())


def test_request_carries_tool_use_id():
    async def run():
        broker, rec = make()
        task, request = await ask(broker, rec, "Bash", {"command": "ls"}, ToolPermissionContext(tool_use_id="toolu_1"))
        assert request["tool_use_id"] == "toolu_1"
        await broker.close_all("closed")
        await task
    asyncio.run(run())


def test_answered_request_is_closed_as_answered():
    async def run():
        broker, rec = make()
        task, request = await ask(broker, rec, "Bash", {"command": "ls"})
        await broker.answer({"id": request["id"], "allow": False})
        await task
        assert rec.of("permission_closed") == [{"type": "permission_closed", "id": request["id"], "reason": "answered"}]
    asyncio.run(run())


def test_cancelled_callback_is_closed_as_cancelled():
    async def run():
        broker, rec = make()
        task, request = await ask(broker, rec, "Bash", {"command": "ls"})
        task.cancel()  # what the SDK does on the CLI's control_cancel_request
        try:
            await task
        except asyncio.CancelledError:
            pass
        assert rec.of("permission_closed") == [{"type": "permission_closed", "id": request["id"], "reason": "cancelled"}]
        assert await broker.answer({"id": request["id"], "allow": True}) == "this request is no longer pending"
    asyncio.run(run())


def test_allowing_enter_plan_mode_reports_plan_mode():
    async def run():
        broker, rec = make()
        task, request = await ask(broker, rec, "EnterPlanMode", {})
        await broker.answer({"id": request["id"], "allow": True})
        assert isinstance(await task, PermissionResultAllow)
        assert {"type": "mode_changed", "permission_mode": "plan"} in rec.events and rec.modes == []
        task, request = await ask(broker, rec, "EnterPlanMode", {})
        await broker.answer({"id": request["id"], "allow": False})
        await task
        assert rec.events.count({"type": "mode_changed", "permission_mode": "plan"}) == 1
    asyncio.run(run())


NPM_TEST = PermissionUpdate(type="addRules", rules=[PermissionRuleValue("Bash", "npm test:*")], behavior="allow",
                            destination="localSettings")


def test_session_rules_keep_allow_rules_and_force_session():
    s = [NPM_TEST,
         PermissionUpdate(type="setMode", mode="acceptEdits", destination="session"),
         PermissionUpdate(type="addRules", rules=[PermissionRuleValue("Bash", "rm:*")], behavior="deny"),
         PermissionUpdate(type="addDirectories", directories=["/tmp"], destination="session"),
         PermissionUpdate(type="addRules", rules=[], behavior="allow")]
    kept = session_rules(s)
    assert [(u.type, u.destination, u.rules) for u in kept] == [("addRules", "session", [PermissionRuleValue("Bash", "npm test:*")])]
    assert s[0].destination == "localSettings"  # the CLI's own suggestion is not mutated


def test_request_lists_session_rules():
    async def run():
        broker, rec = make()
        web = PermissionUpdate(type="addRules", rules=[PermissionRuleValue("WebSearch")], behavior="allow")
        _, request = await ask(broker, rec, "Bash", {"command": "npm test"}, ToolPermissionContext(suggestions=[NPM_TEST, web]))
        assert request["session_rules"] == ["Bash(npm test:*)", "WebSearch"]
        _, request = await ask(broker, rec, "Bash", {"command": "ls"})
        assert request["session_rules"] == []
        await broker.close_all("closed")
    asyncio.run(run())


def test_allow_for_chat_returns_session_updates():
    async def run():
        broker, rec = make()
        context = ToolPermissionContext(suggestions=[NPM_TEST])
        task, request = await ask(broker, rec, "Bash", {"command": "npm test"}, context)
        assert await broker.answer({"id": request["id"], "allow": True, "for_session": True}) is None
        result = await task
        assert isinstance(result, PermissionResultAllow) and result.updated_input == {"command": "npm test"}
        assert result.updated_permissions == session_rules([NPM_TEST])
        assert all(u.destination == "session" for u in result.updated_permissions)
    asyncio.run(run())


def test_allow_for_chat_without_rules_is_refused():
    async def run():
        broker, rec = make()
        context = ToolPermissionContext(suggestions=[PermissionUpdate(type="setMode", mode="acceptEdits")])
        task, request = await ask(broker, rec, "Bash", {"command": "ls"}, context)
        for bad in [{"for_session": True}, {"for_session": "yes"}]:
            assert isinstance(await broker.answer({"id": request["id"], "allow": True, **bad}), str), bad
        assert await still_pending(task)
        assert await broker.answer({"id": request["id"], "allow": True, "for_session": False}) is None
        assert (await task).updated_permissions is None
    asyncio.run(run())


def test_allow_for_chat_refused_for_questions_and_plans():
    async def run():
        broker, rec = make()
        context = ToolPermissionContext(suggestions=[NPM_TEST])
        for tool, extra in [("AskUserQuestion", {"answers": {"Tea or coffee?": "Tea"}}), ("ExitPlanMode", {"mode": "default"})]:
            task, request = await ask(broker, rec, tool, {"questions": QUESTIONS, "plan": "x"}, context)
            answer = {"id": request["id"], "allow": True, "for_session": True, **extra}
            assert await broker.answer(answer) == "this request cannot be allowed for the whole chat"
            assert await still_pending(task)
        await broker.close_all("closed")
    asyncio.run(run())
