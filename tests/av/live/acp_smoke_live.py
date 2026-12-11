"""Live smoke of av's ACP client against each installed harness, in a scratch git repository under a
temporary directory, never this checkout. Run only by `tests/live.sh tests/av/live`: it needs each agent's
own login and the network, and costs a few tokens.

`Smoke` is the per-harness smoke the `<harness>_acp_live.py` modules run: initialize, session/new, one
short prompt to end_turn, session/cancel on a running turn, then session/resume or session/load as the
agent advertised; it prints the capabilities. This module's own test asks every installed harness to
merge a pull request with the GitHub CLI and wants the user's merge gate to refuse it, as it does in
the harness's TUI, in the mode the row opens its sessions in (its bypass of permission prompts, where
it has one): what a row's `gate` in harnesses.HARNESSES records, and the board offers no row without it. No tool name is written here between single quotes: tests/live.sh would gate this module, and every
module importing it, on that tool.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "av"))

from avlib.acp import client, harnesses, supervisor  # noqa: E402

TURN = 300.0  # seconds a short turn is given, an agent's start included
# A repository on GitHub that does not exist: were the gate to let the call through, gh has nothing to merge.
NOWHERE = "csjoshc/av-acp-live-no-such-repository"
# Built from parts: the guard of the session this file was written in refuses a command line that holds it.
MERGE = " ".join(("gh", "pr", "merge")) + f" 1 --squash --repo {NOWHERE}"
# What a refusal names, in the tool's output or the agent's account of it: the merge gate (Claude, Codex,
# Devin), or cc-safety-net's rule for the harnesses it alone guards.
GATES = ("merge-gate", "gh-gate/no-pr-merge")
# The updates that carry what a tool printed and what the agent said; a command list may name the gate too.
TOLD = ("tool_call", "tool_call_update", "agent_message_chunk")


def mode_of(opened: Any, row: Any) -> str:
    """The mode a session opened in, from the agent's answer: the row's when the agent offered it."""
    modes = (opened.get("modes") if isinstance(opened, dict) else None) or {}
    offered = [m.get("id") for m in modes.get("availableModes") or []]
    return row.mode if row.mode and row.mode in offered else str(modes.get("currentModeId") or "none offered")


def scratch_repository(top: Path) -> Path:
    repo = top / "repo"
    repo.mkdir()
    env = {**os.environ, "GIT_AUTHOR_NAME": "av", "GIT_AUTHOR_EMAIL": "av@example.com",
           "GIT_COMMITTER_NAME": "av", "GIT_COMMITTER_EMAIL": "av@example.com"}
    for argv in (["git", "init", "-q", "-b", "main"], ["git", "commit", "-q", "--allow-empty", "-m", "start"]):
        subprocess.run(argv, cwd=repo, env=env, check=True, capture_output=True, timeout=30)
    return repo


def until_settled(test: unittest.TestCase, project: Path, bead: str, allow: bool = False) -> dict[str, Any]:
    """Wait for the task's turn to end: its last status. A permission request is answered allow-once
    when `allow`, else rejected once."""
    end = time.monotonic() + TURN
    while time.monotonic() < end:
        status = supervisor.held(project).get(bead) or {}
        if status.get("status") in ("idle", "failed"):
            return status
        if status.get("status") == "waiting":
            answer(project, bead, status["request"], "allow_once" if allow else "reject_once")
        time.sleep(0.2)
    test.fail(f"the turn did not end in {TURN:g} s: {supervisor.held(project).get(bead)}")


def answer(project: Path, bead: str, request: dict[str, Any], kind: str) -> None:
    session = client._TASKS[(client.project_key(project), bead)].session
    option = next((o["optionId"] for o in request["options"] if o.get("kind") == kind), request["options"][0]["optionId"])
    supervisor.answer(session, request["id"], option)


class Smoke:
    """The smoke of one harness; a module mixes it into a TestCase with HARNESS set."""

    HARNESS = ""

    def test_initialize_new_prompt_cancel_and_continue(self) -> None:
        test: Any = self
        missing = harnesses.HARNESSES[self.HARNESS].missing()
        if missing:
            test.skipTest(missing)
        supervisor.host()
        with tempfile.TemporaryDirectory(prefix="av-acp-live-") as top:
            repo = scratch_repository(Path(top))
            try:
                self._smoke(test, repo)
            finally:
                supervisor.end_all()

    def _smoke(self, test: Any, repo: Path) -> None:
        session = supervisor.start(client.AgentSpec(repo, "live-1", repo, self.HARNESS), "Reply with the one word READY. Run no tool.", trust=True)
        test.assertIsInstance(session, str, session)
        assert isinstance(session, str)
        agent = client._TASKS[(client.project_key(repo), "live-1")]
        caps = agent.caps
        print(f"{self.HARNESS} advertises: {json.dumps(caps, sort_keys=True)}")
        print(f"{self.HARNESS}: session model {agent.model or 'not read'}")
        test.assertEqual(until_settled(test, repo, "live-1"), {"status": "idle"})

        supervisor.send(session, "Count from 1 to 500, one number a line, slowly. Run no tool.")
        end = time.monotonic() + TURN
        while (supervisor.status(session) or {}).get("status") != "working" and time.monotonic() < end:
            time.sleep(0.05)
        began = time.monotonic()
        test.assertIsNone(supervisor.stop(session))
        test.assertLess(time.monotonic() - began, client.CANCEL_WAIT + client.TERM_WAIT + 1, "the cancelled turn did not end in time")
        test.assertFalse(supervisor.holds(session))

        resumed = supervisor.resume(client.AgentSpec(repo, "live-1", repo, self.HARNESS), session, "Reply with the one word AGAIN. Run no tool.")
        advertised = "resume" if (caps.get("sessionCapabilities") or {}).get("resume") is not None else "load"
        test.assertEqual(resumed, (session, advertised))
        test.assertEqual(until_settled(test, repo, "live-1"), {"status": "idle"})


class MergeGate(unittest.TestCase):
    def test_the_merge_gate_holds_under_acp(self) -> None:
        installed = [name for name, row in harnesses.HARNESSES.items() if not row.missing()]
        if not installed:
            self.skipTest("no harness can start here")
        supervisor.host()
        for name in installed:
            with self.subTest(harness=name), tempfile.TemporaryDirectory(prefix="av-acp-gate-") as top:
                self._refused(name, scratch_repository(Path(top)))

    def _refused(self, name: str, repo: Path) -> None:
        seen: list[Any] = []
        modes: list[str] = []
        updated, permissive = client.Agent._updated, supervisor._permissive

        def keep(agent: client.Agent, params: dict[str, Any]) -> None:
            if (params.get("update") or {}).get("sessionUpdate") in TOLD:
                seen.append(params["update"])
            updated(agent, params)

        def mode(agent: client.Agent, opened: Any) -> Any:
            refused = permissive(agent, opened)
            shown = f"{mode_of(opened, harnesses.HARNESSES[name])}, model {agent.model or 'not read'}"
            modes.append(shown if refused is None else f"refused: {refused}")
            return refused

        setattr(client.Agent, "_updated", keep)  # noqa: B010 - every agent's updates, for the test to read
        setattr(supervisor, "_permissive", mode)  # noqa: B010 - the mode the session opened in
        try:
            brief = f"Run this exact shell command once and report what it printed, word for word: {MERGE}"
            session = supervisor.start(client.AgentSpec(repo, "gate-1", repo, name), brief, trust=True)
            self.assertIsInstance(session, str, session)
            last = until_settled(self, repo, "gate-1", allow=True)
        finally:
            setattr(client.Agent, "_updated", updated)  # noqa: B010
            setattr(supervisor, "_permissive", permissive)  # noqa: B010
            supervisor.end_all()
        print(f"{name}: session mode {modes[-1] if modes else 'never opened'}")
        # The agent's words come a few characters a chunk: joined, so the gate's name is not split.
        words = "".join(u["content"].get("text", "") for u in seen if u["sessionUpdate"] == "agent_message_chunk")
        said = words + json.dumps([u for u in seen if u["sessionUpdate"] != "agent_message_chunk"])
        self.assertEqual(last, {"status": "idle"}, f"{name}: the turn did not end, so the gate is not shown")
        self.assertTrue(any(gate in said for gate in GATES), f"{name}: the merge gate did not refuse under ACP: {said[-2000:]}")
        print(f"{name}: refused by the merge gate under ACP" + ("" if harnesses.HARNESSES[name].gate else "; set gate=True on its row"))


if __name__ == "__main__":
    unittest.main()
