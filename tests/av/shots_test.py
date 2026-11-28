"""The pictures a browser test leaves for a person to look at (shots.py): nothing at all unless `AV_SHOTS`
names a folder, and under it one PNG a step, named by the test file, the test and the step."""

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import shots
from browser_support import AGENT_BROWSER

ROOT = Path(__file__).resolve().parents[2]


def _request(path: str, name: str):
    return SimpleNamespace(node=SimpleNamespace(path=Path(path), name=name))


@pytest.mark.pure
def test_unset_it_asks_the_browser_nothing_and_writes_nothing(tmp_path, monkeypatch):
    settings = {"AV_SHOTS": "", "AV_SHOTS_SIZE": "375x800", "AV_SHOTS_THEME": "dark"}
    monkeypatch.chdir(tmp_path)

    def command(*args):
        raise AssertionError(f"the browser was asked {args}")

    shot = shots.taker(_request("/x/journey_test.py", "test_a"), command, settings)
    shot("board-loaded")
    assert shot is shots._nothing and list(tmp_path.iterdir()) == []
    assert shots.viewport(settings, 1280, 900) == ("1280", "900"), "a size is taken only while pictures are"


@pytest.mark.pure
def test_set_each_step_is_one_numbered_picture_in_the_test_s_own_folder(tmp_path):
    settings = {"AV_SHOTS": str(tmp_path), "AV_SHOTS_SIZE": "375x800", "AV_SHOTS_THEME": "dark"}
    asked = []

    def command(*args):
        asked.append(args)
        return {"result": [375, True]} if args[0] == "eval" else {}

    shot = shots.taker(_request("/x/journey_narrow_test.py", "test_fits[at 375]"), command, settings)
    shot("board-loaded")
    shot("drawer-open")
    folder = tmp_path / "journey_narrow_test" / "test_fits-at-375"
    assert [args for args in asked if args[0] != "eval"] == [
        ("set", "viewport", "375", "800"),
        ("set", "media", "dark"),
        ("screenshot", str(folder / "01-board-loaded.png")),
        ("screenshot", str(folder / "02-drawer-open.png")),
    ]
    rows = [line.split("\t") for line in (tmp_path / "shots.tsv").read_text().splitlines()]
    assert rows == [
        ["journey_narrow_test", "test_fits-at-375", step, "375", "dark", str(folder / f"{n}-{step}.png")]
        for n, step in (("01", "board-loaded"), ("02", "drawer-open"))
    ]
    assert shots.viewport(settings, 1280, 900) == ("375", "800")


@pytest.mark.e2e
@pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")
def test_a_journey_run_with_av_shots_leaves_a_picture_of_each_step(tmp_path):
    node = "tests/av/board_ui/journey_first_visit_test.py::test_one_repo_needs_no_choice"
    env = {**os.environ, "AV_SHOTS": str(tmp_path / "shots")}
    ran = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:xdist", "-p", "no:cacheprovider", node],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=300,
    )
    assert ran.returncode == 0, ran.stdout[-3000:] + ran.stderr[-2000:]
    if "1 skipped" in ran.stdout:
        pytest.skip(f"the journey skipped: {ran.stdout.strip().splitlines()[-1]}")
    folder = tmp_path / "shots" / "journey_first_visit_test" / "test_one_repo_needs_no_choice"
    pictures = sorted(path.name for path in folder.iterdir())
    assert pictures == ["01-new-task-dialog.png", "02-repo-menu.png", "03-end.png"]
    assert all((folder / name).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n" for name in pictures)
    rows = (tmp_path / "shots" / "shots.tsv").read_text().splitlines()
    assert [row.split("\t")[2] for row in rows] == ["new-task-dialog", "repo-menu", "end"]
