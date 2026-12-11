"""Live smoke of av's ACP client against plain `opencode acp`, and the proof the ACP session id is the
TUI's resume id: a session started over ACP shows in the project's `session list`, and `run --session`
continues it. Run by tests/live.sh; it spends a few tokens and needs the user's opencode login.

Scheduled re-runs go through longrun, from this checkout:

    lib/tools/longrun.sh start av-live -- tests/live.sh tests/av/live

On a shared 4 GiB host add `--serial ubuntu-heavy:1` (UBUNTU.md), as the Pi queues do. Run this module
through tests/live.sh or `python3 -m unittest` in this directory, not pytest: pytest isolates HOME, so
opencode's state file of recent models is not read and the session starts on its default model instead.
"""

import subprocess
import tempfile
import unittest
from pathlib import Path

import acp_smoke_live
from avlib.acp import client, harnesses, supervisor


class OpencodeSmoke(acp_smoke_live.Smoke, unittest.TestCase):
    HARNESS = "opencode"


class OpencodeResume(unittest.TestCase):
    def test_an_acp_session_id_continues_in_the_tui(self) -> None:
        if harnesses.HARNESSES["opencode"].missing():
            self.skipTest(harnesses.HARNESSES["opencode"].missing())
        supervisor.host()
        with tempfile.TemporaryDirectory(prefix="av-opencode-resume-") as top:
            repo = acp_smoke_live.scratch_repository(Path(top))
            try:
                session = supervisor.start(client.AgentSpec(repo, "resume-1", repo, "opencode"),
                                    "Reply with the one word READY. Run no tool.", trust=True)
                self.assertIsInstance(session, str, session)
                assert isinstance(session, str)
                print(f"ACP session: {session}")
                self.assertEqual(acp_smoke_live.until_settled(self, repo, "resume-1"), {"status": "idle"})
                # The ACP agent held the session; end it before the TUI takes the session, or two
                # writers contend for it while the first turn may still be running.
                supervisor.end_all()

                listed = subprocess.run(["opencode", "session", "list"], cwd=repo, capture_output=True,
                                        text=True, timeout=60)
                print(f"session list:\n{listed.stdout.strip()}")
                self.assertIn(session, listed.stdout, "the TUI does not know the ACP session")

                continued = subprocess.run(["opencode", "run", "--session", session,
                                            "Reply with the one word AGAIN. Run no tool."],
                                           cwd=repo, capture_output=True, text=True, timeout=300)
                print(f"run --session:\n{continued.stdout.strip()[-500:]}")
                self.assertEqual(continued.returncode, 0, continued.stderr[-1000:])
                self.assertIn("AGAIN", continued.stdout)
            finally:
                supervisor.end_all()


if __name__ == "__main__":
    unittest.main()
