"""Offline: the generated loop's exit check escalates on pass and only on pass."""

import asyncio
import unittest
from types import SimpleNamespace

from loopgen.loop_parts import StateCheck


def run(state):
    check = StateCheck(name="research_loop_exit", key="judge_feedback", field="status", equals="pass")
    ctx = SimpleNamespace(session=SimpleNamespace(state=state))

    async def go():
        return [e async for e in check._run_async_impl(ctx)]

    (event,) = asyncio.run(go())
    return bool(event.actions.escalate)


class StateCheckTest(unittest.TestCase):
    def test_pass_dict(self):
        self.assertTrue(run({"judge_feedback": {"status": "pass", "feedback": "ok"}}))

    def test_pass_json_text(self):
        self.assertTrue(run({"judge_feedback": '{"status": "PASS", "feedback": "ok"}'}))

    def test_fail_keeps_looping(self):
        self.assertFalse(run({"judge_feedback": {"status": "fail", "feedback": "more dates"}}))

    def test_missing_or_garbled(self):
        self.assertFalse(run({}))
        self.assertFalse(run({"judge_feedback": "not json"}))


if __name__ == "__main__":
    unittest.main()
