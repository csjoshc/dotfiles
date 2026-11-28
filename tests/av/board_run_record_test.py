"""`av board`: the run record `data["runs"]` holds is read as `avlib.runs` reads it, so every key of
the record has one parser and the text bd wrote is what the board sees. Pure."""

import pytest
from avlib import runs
from board_support import _issue, _shape, _started

pytestmark = pytest.mark.pure


def test_the_board_reads_a_run_as_runs_reads_it():
    # bd types a metadata value it can read as a number, true, false or null: `av_session` 7 comes
    # back a number in the export, and both readers keep the text it was written as.
    [task] = _shape([_issue("p-1", status="in_progress", **_started("task/p-1", av_session=7, av_driver="todo"))])["issues"]
    data = _shape([task])
    record, run = runs.read(task), data["runs"]["p-1"]
    assert record is not None and record.session == "7"
    assert run["av_session"] == "7"
    # Every field and mark the record holds agrees with the run and the marks `runs` gives.
    for key in runs.RUN_KEYS:
        assert run.get(key, "") == getattr(record, key.removeprefix("av_"))
    for key in runs.MARKS:
        assert run.get(key, "") == runs.marks(task).get(key, "")
