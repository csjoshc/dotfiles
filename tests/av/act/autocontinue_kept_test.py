"""act/autocontinue.py's kept state: the question a turn ended with and the continues sent in a
row, kept on the bead so a restarted server carries them on (`runs.ASKED`, `runs.CONTINUES`).
Pure: the tracker and the agents are in memory, as in autocontinue_test.py."""

import threading
import time
from pathlib import Path

import pytest
from avlib import act

pytestmark = pytest.mark.pure



def test_a_question_is_kept_off_the_status_tellers_thread(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """The asks branch runs on hooks' one shared teller thread: the bd write that keeps the question
    waits on a thread of its own, so a slow tracker stalls no other task's status telling. The
    in-memory flag is still set before `status` returns."""
    entered, release, done = threading.Event(), threading.Event(), threading.Event()

    def held(project: Path, bead: str):
        entered.set()
        assert release.wait(5)
        done.set()
        return None

    monkeypatch.setattr(act.autocontinue.runs, "set_asked", held)
    auto = act.autocontinue
    try:
        begin = time.monotonic()
        auto.status(tmp_path, "t-1", {"status": "idle", "asks": True})
        assert time.monotonic() - begin < 1, "status waited on the kept write"
        assert (str(tmp_path), "t-1") in auto._ASKED
        assert entered.wait(5)
    finally:
        release.set()
        assert done.wait(5)
        with auto._LOCK:
            auto._ASKED.discard((str(tmp_path), "t-1"))
            auto._RESET.discard((str(tmp_path), "t-1"))
