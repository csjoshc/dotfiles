"""Exercise the review command outside the test process so its imports stay local."""
import subprocess
import sys
from pathlib import Path

import pytest

TOOL = Path(__file__).with_name("change_audit.py")


def commit(root, body):
    (root / "app.py").write_text(body)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                    "commit", "-qm", "test"], cwd=root, check=True)


@pytest.mark.slow
def test_compare_committed_trees_even_below_the_hook_threshold(tmp_path):
    subprocess.run(["git", "init", "-q", "--template="], cwd=tmp_path, check=True)
    simple = "def choose(x):\n    return x\n"
    commit(tmp_path, simple)
    commit(tmp_path, "def choose(x):  # noqa: C901\n    if x:\n        return x\n    return 0\n")
    (tmp_path / "app.py").write_text(simple)
    result = subprocess.run([sys.executable, "-B", str(TOOL), "--base", "HEAD^", "HEAD"],
                            cwd=tmp_path, text=True, capture_output=True)
    assert result.returncode == 1, result.stderr
    assert "app.py choose#1 complexity 1 -> 2" in result.stdout
    assert "no impact configuration" in result.stdout


@pytest.mark.slow
def test_graph_growth_and_missing_evidence_are_distinct(tmp_path):
    subprocess.run(["git", "init", "-q", "--template="], cwd=tmp_path, check=True)
    for name in ("client", "server"):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "component.json").write_text('{"components":[{"id":"test","owns":[]}]}')
        (folder / "run.sh").write_text("echo ok\n")
    (tmp_path / "test-impact.toml").write_text('[[unit]]\nname = "example"\nrun = "true"\n')
    commit(tmp_path, "")
    (tmp_path / "client/run.sh").write_text('. "$REPO/server/run.sh"\n')
    commit(tmp_path, "")
    result = subprocess.run([sys.executable, "-B", str(TOOL), "--base", "HEAD^", "HEAD^", "HEAD"],
                            cwd=tmp_path, text=True, capture_output=True)
    assert result.returncode == 1, result.stderr
    assert result.stdout.count("prod NCCD increased") == 1
    assert "review prod dependency client -> server" in result.stdout
    assert "comparable reads: 0 of 1" in result.stdout
    assert "1 without baseline evidence" in result.stdout


@pytest.mark.slow
def test_a_new_read_is_attributed_to_the_unit_that_gained_it(tmp_path):
    from impact_support import git, populated

    root = populated(tmp_path / "repo")
    unit = "checks/told.check"
    runner = [sys.executable, "-B", str(TOOL.parents[2] / "tools/impact.py"), "run", unit]
    subprocess.run(runner, cwd=root, check=True)
    (root / unit).write_text('echo src/sum.sh > "$TEST_IMPACT_READS"\n')
    git(root, "add", unit)
    git(root, "commit", "-qm", "read sum")
    subprocess.run(runner, cwd=root, check=True)
    result = subprocess.run([sys.executable, "-B", str(TOOL), "--base", "HEAD^", "HEAD"],
                            cwd=root, text=True, capture_output=True, check=True)
    assert "review added reads checks/told.check: src/sum.sh" in result.stdout


@pytest.mark.slow
def test_a_new_package_cannot_hide_its_first_internal_cycle(tmp_path):
    subprocess.run(["git", "init", "-q", "--template="], cwd=tmp_path, check=True)
    (tmp_path / "base").mkdir()
    (tmp_path / "base/component.json").write_text('{"components":[{"id":"base","owns":[]}]}')
    (tmp_path / "base/run.sh").write_text("echo ok\n")
    commit(tmp_path, "")
    folder = tmp_path / "feature"
    folder.mkdir()
    (folder / "component.json").write_text('{"components":[{"id":"test","owns":[]}]}')
    (folder / "a.sh").write_text('. "$REPO/feature/b.sh"\n')
    (folder / "b.sh").write_text('. "$REPO/feature/a.sh"\n')
    commit(tmp_path, "")
    result = subprocess.run([sys.executable, "-B", str(TOOL), "--base", "HEAD^", "HEAD"],
                            cwd=tmp_path, text=True, capture_output=True)
    assert "NCCD increased" not in result.stdout
    assert "feature new cycle" in result.stdout and result.returncode == 1, result.stdout
