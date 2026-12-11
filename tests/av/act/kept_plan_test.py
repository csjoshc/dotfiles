"""The plan epic's merge ends its kept failure: the kept file act/sent.py wrote for the epic is
dropped by the merge from the feature worktree its DAG names, not from a folder named for the epic.
Real git over three repositories, as tests/av/cleanup makes them; only gh is replaced."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from act_support import NOW
from avlib import passkey, pulls
from avlib.board import inputs, live, paths
from fake_bd import FakeBd, answer_reads, answer_writes
from git_support import commit, git, kept_to

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fixtures" / "webauthn"))

import make_fixtures  # noqa: E402
from act_support import owners_passkey
from avlib import runs
from avlib.act import landing, press

URL = "https://github.com/o/r/pull/7"
DAG = ".agent-local/plan/p-x/task-sequence.md"
BRANCH = "csjoshc/p-x"


@pytest.fixture()
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """The repositories, the tracker and gh of a plan epic whose pull is about to merge, on real git:
    a bare origin, a clone that merges as GitHub would, and the board's project. Only gh is replaced —
    as tests/av/cleanup/conftest.py's world makes one, for the merge this one test runs."""
    kept_to(tmp_path, monkeypatch)
    origin, github, project = tmp_path / "origin.git", tmp_path / "github", tmp_path / "project"
    git(tmp_path, "init", "--quiet", "--bare", "--initial-branch=main", str(origin))
    git(tmp_path, "clone", "--quiet", str(origin), str(github))
    commit(github, "page.txt", "first\n")
    git(github, "push", "--quiet", "origin", "main")
    git(tmp_path, "clone", "--quiet", str(origin), str(project))
    # The owner works in the primary checkout on a branch of their own; the board's files are ignored there.
    git(project, "switch", "--quiet", "-c", "notes")
    (project / ".git" / "info" / "exclude").write_text(".agent-local/\n")

    bd = FakeBd(NOW)
    made = SimpleNamespace(origin=origin, github=github, project=project, bd=bd, head="")
    listed = {"state": "OPEN"}
    real_run = press.call

    def gh_list(_project: Path) -> str:
        return json.dumps([{"number": 7, "state": listed["state"], "isDraft": False, "url": URL, "title": "t", "headRefName": BRANCH}])

    def gh_view(_project: Path, number: int) -> str:
        pull = {"number": number, "title": "t", "state": listed["state"], "isDraft": False, "mergeable": "MERGEABLE"}
        return json.dumps(pull | {"baseRefName": "main", "headRefOid": made.head, "url": URL})

    def run_call(cwd: Path, argv: list[str], timeout: float) -> tuple[int, str]:
        if argv[0] != "gh":
            return real_run(cwd, argv, timeout)
        # GitHub's side of the merge call: the pull's head merged into main, as a merge commit.
        git(github, "fetch", "--quiet", "origin", f"refs/pull/{argv[3]}/head")
        git(github, "merge", "--quiet", "--no-ff", "-m", f"Merge pull request #{argv[3]}", "FETCH_HEAD")
        git(github, "push", "--quiet", "origin", "main")
        listed["state"] = "MERGED"
        return 0, f"Merged pull request #{argv[3]}\n"

    def managed_merge(project: Path, pr: str, base: str | None = None, head: str | None = None,
                      repo: str | None = None) -> SimpleNamespace:
        # GitHub's side of the merge, as run_call's gh branch did for act's own merge call.
        git(github, "fetch", "--quiet", "origin", f"refs/pull/{pr}/head")
        git(github, "merge", "--quiet", "--no-ff", "-m", f"Merge pull request #{pr}", "FETCH_HEAD")
        git(github, "push", "--quiet", "origin", "main")
        listed["state"] = "MERGED"
        return SimpleNamespace(merged=True, said=f"Merged pull request #{pr}")

    monkeypatch.setattr(pulls, "_gh", gh_list)
    monkeypatch.setattr(pulls, "_view", gh_view)
    monkeypatch.setattr(press, "call", run_call)
    # contract: lib/tools/managed_merge.py, merge(project, pr, base, head, repo) -> Result.
    monkeypatch.setattr(landing.managed_merge, "merge", managed_merge)
    answer_reads(monkeypatch, bd.answer)
    answer_writes(monkeypatch, lambda _project, argv: (bd.run(argv), ""))
    monkeypatch.setattr(inputs, "fix", lambda _project, argv: bd.run(argv) == 0)
    refresh = live.refresh
    monkeypatch.setattr(live, "refresh", lambda top, **more: refresh(top, now=bd.now, **more))
    registering = passkey.challenge("register")["publicKey"]["challenge"]
    assert passkey.register(make_fixtures.registration(registering, origin=passkey.origin()), passkey.origin()) == ""
    return made


@pytest.mark.slow  # three repositories and a merge through real git: over a second
def test_a_plan_epics_merge_ends_the_kept_failure(world: SimpleNamespace):
    """A plan epic's run is the feature worktree its DAG names (runs.make_at): its worktree's folder
    is not the epic, so the kept file could not be dropped from it — the merge drops it by the id."""
    project, worktree = world.project, world.project / ".worktrees" / "p-x"
    (project / DAG).parent.mkdir(parents=True)
    (project / DAG).write_text(f"# Task sequence: p-x\n\nFeature-Worktree: {worktree}\nFeature-Branch: {BRANCH}\n")
    epic = world.bd.create("the plan", kind="epic", spec_id=DAG, external_ref="gh-7")
    run = runs.make_at(project, worktree, BRANCH)
    assert isinstance(run, runs.Run), run
    # The drive landed its ticket's commit on the feature branch and pushed it: pull 7 is at that commit.
    world.head = commit(worktree, "thing.txt", "done\n")
    git(worktree, "push", "--quiet", "-u", "origin", BRANCH)
    git(world.origin, "update-ref", "refs/pull/7/head", world.head)
    world.bd.run(["bd", "update", epic, "--status", "in_progress"])
    world.bd.run(["bd", "update", epic, *[w for k, v in vars(run).items() if v for w in ("--set-metadata", f"av_{k}={v}")]])

    kept = paths.task_kept(project, epic)
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_text(json.dumps({"text": "the plan's brief", "failed": "the model is overloaded"}))
    assert kept.exists()

    answer = landing.merge(project, epic, 7, owners_passkey(world.head))

    assert answer.done, answer.said
    assert not kept.exists()
    assert not worktree.exists() and git(project, "branch", "--list", BRANCH) == ""
