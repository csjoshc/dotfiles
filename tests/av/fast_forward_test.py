"""landing.fast_forward against real git: what one fast-forward-only pull does to a checkout.

Every repository here is made under the test's own temp directory: a bare one as `origin`, a clone
that pushes to it, and the clone under test. git is kept there: it reads no config of the user's,
and it cannot find a repository above the temp directory, so no test reaches a real checkout.
"""

import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
from avlib.act import landing
from git_support import commit, git, kept_to


def state(where: Path) -> dict:
    """All of a checkout a pull could change: its branch, its commit, what git says of its files, the
    files themselves, and whether an operation was left half done."""
    files = {p.name: p.read_text() for p in sorted(where.iterdir()) if p.is_file()}
    half_done = [name for name in ("rebase-merge", "rebase-apply", "MERGE_HEAD") if (where / ".git" / name).exists()]
    return {
        "branch": git(where, "symbolic-ref", "--short", "HEAD"),
        "commit": git(where, "rev-parse", "HEAD"),
        "status": git(where, "status", "--porcelain"),
        "files": files,
        "half done": half_done,
    }


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str]:
    """The three repositories, made once: each test works in its own copy. They name their origin by
    a path from the checkout, so a copy pulls from the origin copied with it."""
    root = tmp_path_factory.mktemp("built")
    origin, other, work = root / "origin.git", root / "other", root / "work"
    with pytest.MonkeyPatch.context() as monkeypatch:
        kept_to(root, monkeypatch)
        git(root, "init", "--quiet", "--bare", "--initial-branch=main", str(origin))
        git(root, "clone", "--quiet", str(origin), str(other))
        commit(other, "page.txt", "first\n")
        git(other, "push", "--quiet", "origin", "main")
        git(root, "clone", "--quiet", str(origin), str(work))
        ahead = commit(other, "page.txt", "second\n")
        git(other, "push", "--quiet", "origin", "main")
        for clone in (other, work):
            git(clone, "remote", "set-url", "origin", "../origin.git")
    return root, ahead


@pytest.fixture()
def repos(built: tuple[Path, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """`work`, a clean clone on main one commit behind its origin, which is at `ahead`; `other` is the
    clone that pushed that commit."""
    root, ahead = built
    kept_to(tmp_path, monkeypatch)
    shutil.copytree(root, tmp_path / "repos", symlinks=True)
    return SimpleNamespace(other=tmp_path / "repos" / "other", work=tmp_path / "repos" / "work", ahead=ahead)


def test_a_clean_checkout_behind_its_origin_moves_to_it(repos):
    said = landing.fast_forward(repos.work, "main")
    assert said == f"The checkout at {repos.work} was fast-forwarded to {repos.ahead[:7]}."
    assert state(repos.work) == {"branch": "main", "commit": repos.ahead, "status": "", "files": {"page.txt": "second\n"}, "half done": []}
    # Again, with nothing to bring: it stays where it is.
    assert landing.fast_forward(repos.work, "main") == said and git(repos.work, "rev-parse", "HEAD") == repos.ahead


@pytest.mark.slow
def test_a_checkout_that_has_diverged_is_left_exactly_as_it_was(repos):
    # A commit origin lacks, in a checkout whose own config has every pull rebase.
    commit(repos.work, "local.txt", "mine\n")
    git(repos.work, "config", "pull.rebase", "true")
    git(repos.work, "config", "rebase.autoStash", "true")
    before = state(repos.work)
    said = landing.fast_forward(repos.work, "main")
    assert state(repos.work) == before and before["files"] == {"page.txt": "first\n", "local.txt": "mine\n"}
    assert said.startswith(f"The checkout at {repos.work} was left alone: git refused the fast-forward: ")
    assert "fast-forward" in said.split("fast-forward: ", 1)[1]


@pytest.mark.slow
def test_a_file_git_does_not_track_does_not_stop_the_fast_forward_and_is_kept(repos):
    (repos.work / "session.lock").write_text("held\n")
    said = landing.fast_forward(repos.work, "main")
    assert said == f"The checkout at {repos.work} was fast-forwarded to {repos.ahead[:7]}."
    after = state(repos.work)
    assert (after["commit"], after["status"]) == (repos.ahead, "?? session.lock")
    assert after["files"] == {"page.txt": "second\n", "session.lock": "held\n"}


@pytest.mark.slow
def test_an_untracked_file_the_incoming_commit_would_overwrite_is_kept_and_git_says_so(repos):
    commit(repos.other, "notes.txt", "theirs\n")
    git(repos.other, "push", "--quiet", "origin", "main")
    (repos.work / "notes.txt").write_text("mine, never committed\n")
    before = state(repos.work)
    said = landing.fast_forward(repos.work, "main")
    assert state(repos.work) == before and before["files"]["notes.txt"] == "mine, never committed\n"
    assert said.startswith(f"The checkout at {repos.work} was left alone: git refused the fast-forward: ")
    assert "notes.txt" in said and "overwritten" in said


@pytest.mark.slow
@pytest.mark.parametrize("staged", [False, True])
def test_a_tracked_file_with_a_change_stops_the_fast_forward(repos, staged):
    (repos.work / "page.txt").write_text("first, edited\n")
    if staged:
        git(repos.work, "add", "page.txt")
    before = state(repos.work)
    said = landing.fast_forward(repos.work, "main")
    assert said == f"The checkout at {repos.work} was left alone: it has uncommitted changes."
    assert state(repos.work) == before
    # Nothing was fetched either: the checkout does not yet know of origin's commit.
    assert git(repos.work, "rev-parse", "origin/main") == before["commit"]


@pytest.mark.slow
def test_a_linked_worktree_fast_forwards_the_primary_checkout_and_not_itself(repos):
    linked = repos.work.parent / "linked"
    git(repos.work, "worktree", "add", "--quiet", "-b", "a-feature", str(linked))
    before = state(linked)
    said = landing.fast_forward(linked, "main")
    assert said == f"The checkout at {repos.work.resolve()} was fast-forwarded to {repos.ahead[:7]}."
    assert git(repos.work, "rev-parse", "HEAD") == repos.ahead and state(linked) == before
    # With the primary checkout off main, a board in the worktree that is on main pulls nothing anywhere.
    git(repos.work, "switch", "--quiet", "--detach")
    assert landing.fast_forward(linked, "main") == f"The checkout at {repos.work.resolve()} was left alone: it is on no branch."


@pytest.mark.slow
def test_a_project_that_is_no_checkout_is_said(repos, tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    said = landing.fast_forward(plain, "main")
    assert said.startswith("The checkout was left alone: git could not name the project's primary checkout: ")
    assert "not a git repository" in said and list(plain.iterdir()) == []
    # A project that is not there at all is an answer too.
    assert landing.fast_forward(tmp_path / "gone", "main").startswith("The checkout was left alone: git could not be started (")
