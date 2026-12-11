"""act/landing.py's merge as one run at a time: a second press while one runs is told so, whatever its
challenge, and a merge that raises leaves nothing recorded as running.
The pull, the passkey and gh are the act tests' in-memory ones (Repo)."""

import threading
from typing import Any

import pytest
from act_support import Repo
from avlib.act import landing as landing_mod
from avlib.act import press

pytestmark = pytest.mark.pure


def test_a_merge_re_pressed_while_one_runs_is_told_so(repo: Repo, monkeypatch: pytest.MonkeyPatch):
    ticket = repo.confirmed()
    reached, let_go = threading.Event(), threading.Event()
    merged = landing_mod.managed_merge.merge

    def held(*args: Any, **more: Any) -> Any:
        reached.set()
        assert let_go.wait(10)
        return merged(*args, **more)

    monkeypatch.setattr(landing_mod.managed_merge, "merge", held)
    answers: list[press.Answer] = []
    thread = threading.Thread(target=lambda: answers.append(landing_mod.merge(repo.project, repo.task, 7, ticket)))
    thread.start()
    try:
        assert reached.wait(10), "the first merge never reached gh"
        # The first merge spends the challenge; a re-press with it is answered by the run that is
        # still going, not by the spent challenge.
        again = landing_mod.merge(repo.project, repo.task, 7, ticket)
        assert not again.done and "still running" in again.said and "no passkey" not in again.said
    finally:
        let_go.set()
        thread.join(10)
    assert answers and answers[0].done


def test_a_merge_that_raises_still_releases_its_run(repo: Repo, monkeypatch: pytest.MonkeyPatch):
    def broken(*args: Any, **more: Any) -> Any:
        raise RuntimeError("gh fell over")

    monkeypatch.setattr(landing_mod.managed_merge, "merge", broken)
    with pytest.raises(RuntimeError, match="gh fell over"):
        landing_mod.merge(repo.project, repo.task, 7, repo.confirmed())
    # The press is over, whatever it raised: the next one is not told a merge still runs.
    assert not landing_mod.press.running(repo.project, repo.task, "merge")
