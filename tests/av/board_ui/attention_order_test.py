"""The Attention panel's order in a real Chrome driven by agent-browser: a repo whose tracker cannot be
read comes first, ahead of the repos with stale claims, which keep the board's order among themselves.
The seeded board and the page come from this directory's conftest."""

import json

from browser_support import wait_for


def _js(page, script: str):
    return page("eval", script)["result"]


def _repo(repo, error: str = "", stale: int = 0) -> dict:
    """The repo as a live event carries it: `error` when its tracker cannot be read, else `stale`
    stale-claim findings."""
    findings = [
        {"uid": "", "rule": f"stale-claim-{n}", "what": f"A claim {n} went stale.", "command": "bd list", "verb": ""}
        for n in range(stale)
    ]
    return {"key": repo.key, "name": repo.name, "error": error, "findings": findings}


def test_an_unreadable_repo_comes_first(board_at):
    page, seed = board_at(repos=3)
    assert len(seed.repos) >= 3, "the seed holds three repos"
    first, second, third = seed.repos[:3]
    # The board's order is the snapshot's: the unreadable repo is the last of the three.
    for repo in (_repo(first, stale=2), _repo(second, stale=1), _repo(third, error="bd could not be read.")):
        _js(page, f"window.__board.dispatch({json.dumps({'type': 'repo', 'payload': {'repo': repo}})}); 1")
    order = [repo.key for repo in seed.repos[:3]]
    wait_for(lambda: _js(page, "window.__board.getState().repos.map((r) => r.key).slice(0, 3)") == order, "the repos")
    page("click", "#header-attention")
    wait_for(lambda: _js(page, "document.getElementById('attention-panel')?.checkVisibility() === true"), "the panel")
    names = _js(page, "[...document.querySelectorAll('#attention-panel .attention-name')].map((h) => h.textContent)")
    assert names[:3] == [third.name, first.name, second.name], names
    assert _js(page, "document.querySelector('#attention-panel .attention-row')?.dataset.rule") == "error"
