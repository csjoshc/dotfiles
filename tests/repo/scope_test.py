"""tests/scope.py: the test files a ticket's Files must name, from test-impact's records."""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests"))
import scope  # noqa: E402


def test_it_names_the_test_files_that_read_a_path_by_kind(monkeypatch, capsys):
    everything = [path.relative_to(REPO).as_posix() for path in (REPO / "skills").rglob("*.md")]
    read = {"dt lint": ["av/avlib/pages.py"], "skills/hooks/test_edit_check.py": ["av/avlib/pages.py"],
            "tests/av/pages_test.py": ["av/avlib/pages.py"], "tests/repo/line_endings_test.py": everything,
            "wezterm/tests/logic_test.lua": ["av/avlib/pages.py"], "wsl": everything}
    monkeypatch.setattr(scope.impact, "readers", lambda config, store, files, paths: read if paths == ["av/avlib/pages.py"] else {})
    assert len(everything) > scope.WIDE
    assert scope.main(["--paths", "av/avlib/pages.py"]) == 0
    # Not a test that reads the whole repo, and not a suite, which is no file to list.
    assert capsys.readouterr().out == ("pytest: tests/av/pages_test.py wezterm/tests/logic_test.lua\n"
                                       "skills: skills/hooks/test_edit_check.py\n")
    assert scope.main(["--paths", "docs/dt.md"]) == 0
    assert capsys.readouterr().out == "pytest: \nskills: \n"
