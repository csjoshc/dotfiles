"""`pulls`: the repo's pull requests as gh tells them, asked at most once a minute. Pure."""

import json
import os
from pathlib import Path

import pytest
from avlib import pulls

pytestmark = pytest.mark.pure

_LISTED = json.dumps(
    [
        {"number": 417, "state": "MERGED", "isDraft": False, "url": "https://github.com/o/r/pull/417", "title": "a"},
        {"number": 12, "state": "OPEN", "isDraft": True, "url": "https://github.com/o/r/pull/12", "title": "b"},
        {"number": 13, "state": "OPEN", "isDraft": False, "url": "https://github.com/o/r/pull/13", "title": "c"},
        {"number": 14, "state": "CLOSED", "isDraft": False, "url": "https://github.com/o/r/pull/14", "title": "d"},
    ]
)


def _gh(answer, calls):
    def run(project):
        calls.append(project)
        return answer

    return run


def test_a_ref_names_a_pull_request_only_as_gh_number():
    assert [pulls.number(ref) for ref in ("gh-417", "GH-12", "jira-9", "gh-x")] == [417, 12, None, None]
    assert [pulls.number(ref) for ref in ("", None, "gh-417-b", "xgh-4")] == [None] * 4


def test_gh_is_asked_at_most_once_a_minute(tmp_path: Path):
    cache, calls = tmp_path / "board" / ".pulls.json", list[Path]()
    first = pulls.read(tmp_path, cache, _gh(_LISTED, calls))
    assert pulls.read(tmp_path, cache, _gh("[]", calls)) == first and len(calls) == 1
    # A draft is a state of its own; the URL is gh's.
    assert first == {
        417: {"number": 417, "state": "merged", "url": "https://github.com/o/r/pull/417"},
        12: {"number": 12, "state": "draft", "url": "https://github.com/o/r/pull/12"},
        13: {"number": 13, "state": "open", "url": "https://github.com/o/r/pull/13"},
        14: {"number": 14, "state": "closed", "url": "https://github.com/o/r/pull/14"},
    }
    # Past the minute the file is stale and gh is asked again.
    old = cache.stat().st_mtime - 61
    os.utime(cache, (old, old))
    assert pulls.read(tmp_path, cache, _gh("[]", calls)) == {} and len(calls) == 2


@pytest.mark.parametrize("answer", [None, "", "not json", '{"message": "no"}', '[{"number": "x"}]'])
def test_a_gh_that_fails_gives_no_pulls(tmp_path: Path, answer):
    cache, calls = tmp_path / ".pulls.json", list[Path]()
    assert pulls.read(tmp_path, cache, _gh(answer, calls)) == {}
    # The failure is kept for the minute too: a missing gh is not started on every poll.
    assert pulls.read(tmp_path, cache, _gh(answer, calls)) == {} and len(calls) == 1


def test_a_missing_gh_answers_nothing(tmp_path: Path, monkeypatch):
    def missing(*args, **kwargs):
        raise FileNotFoundError("gh")

    monkeypatch.setattr(pulls.subprocess, "run", missing)
    assert pulls.read(tmp_path, tmp_path / ".pulls.json") == {}
