"""act/landing.py's merge preflight: the gh checks that stop a merge before any passkey is asked."""

import pytest
from act_support import Repo
from avlib.act import landing

pytestmark = pytest.mark.pure


def test_a_failing_check_blocks_before_the_passkey(repo: Repo):
    assert repo.pull is not None
    repo.pull["statusCheckRollup"] = [
        {"__typename": "CheckRun", "name": "tests", "status": "COMPLETED", "conclusion": "FAILURE"},
        {"__typename": "StatusContext", "context": "lint", "state": "SUCCESS"},
    ]
    plan = landing.merge_plan(repo.project, repo.task)
    assert plan["checks"] == [{"name": "tests", "state": "fail"}, {"name": "lint", "state": "pass"}]
    assert plan["blocked"] == "pull request #7 has failing checks: tests."
    # Nothing was asked of git or gh's merge call: the failing check stopped it before the passkey's answer.
    answer = landing.merge(repo.project, repo.task, 7, plan["passkey"]["ticket"])
    assert not answer.done and "failing checks: tests" in answer.said
    assert repo.merges() == [] and repo.calls == []
