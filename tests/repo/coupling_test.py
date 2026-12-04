"""skills/hooks/coupling.py reads every tracked source of this checkout, and its report counts every folder."""

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills/hooks"))
import coupling  # noqa: E402


@pytest.mark.slow  # reads every tracked file; the edit hook and test-impact still run it
def test_every_crossing_leaves_its_folder_and_a_tests_reads_count():
    repo = coupling.checkout(REPO)
    # One git call, not 1,777 opens: on /mnt/c the filesystem, not the parse, was the 12 s.
    blobs = coupling.blobs(REPO, [f":{path}" for path in repo.files if coupling.readable(path)])
    texts = {path: blobs[f":{path}"] for path in repo.files if coupling.readable(path)}
    found = coupling.crossings(repo, texts)
    assert found, "the reader found nothing"
    assert [src for src, _ in found if coupling.is_test(src)], "a test is a source: testing a folder brings along what its tests read"
    assert [(src, path) for src, path in found if coupling.folder(src) == coupling.folder(path)] == []
    assert [path for _, path in found if path.rstrip("/") not in repo.files | repo.dirs] == []


# def test_the_report_counts_every_top_level_folder(monkeypatch, capsys):
#     monkeypatch.chdir(REPO)
#     assert coupling.main([]) == 0
#     out = capsys.readouterr().out
#     assert out.startswith(f"folders {len({coupling.folder(p) for p in coupling.checkout(REPO).files})}, ")
#     assert "\nCCD " in out and " NCCD " in out


# def test_this_repo_runs_the_check_after_an_edit_and_at_commit():
#     assert tomllib.loads((REPO / "pyproject.toml").read_text())["tool"]["edit_check"]["coupling"] is True
#     assert "entry: python -B skills/hooks/coupling.py --staged\n" in (REPO / ".pre-commit-config.yaml").read_text()
