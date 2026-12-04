"""skills/hooks/coupling.py reads every tracked source of this checkout, and its report counts every folder."""

import subprocess
import sys
import tomllib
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


def test_the_report_counts_every_top_level_folder(tmp_path, monkeypatch, capsys):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, timeout=5)
    for folder in ("app", "lib", "isolated"):
        source = tmp_path / folder / "source.py"
        source.parent.mkdir()
        source.write_text("value = 1\n")
    subprocess.run(["git", "-C", str(tmp_path), "add", "."], check=True, timeout=5)
    monkeypatch.chdir(tmp_path)
    assert coupling.main([]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "folders 3, links 0 (a tree has 2)"
    assert lines[1].startswith("CCD 3, ") and ", NCCD " in lines[1]


@pytest.mark.pure
def test_this_repo_runs_the_check_after_an_edit_and_at_commit():
    assert tomllib.loads((REPO / "pyproject.toml").read_text())["tool"]["edit_check"]["coupling"] is True
    assert "entry: python -B skills/hooks/coupling.py --staged\n" in (REPO / ".pre-commit-config.yaml").read_text()
