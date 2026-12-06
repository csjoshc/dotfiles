"""tests/scope.py: the test files a ticket's Files must name, from test-impact's records."""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests"))
import scope  # noqa: E402


def test_it_names_the_test_files_that_read_a_path_by_kind(monkeypatch, capsys):
    # Synthetic wide names: tracked_files is stubbed below, so no real skills file is read or listed.
    everything = [f"skills/s{i}/page.md" for i in range(scope.WIDE * 2)]
    page = "av/avlib/pages.py"
    wide = {p: "h" for p in everything} | {page: "h"}
    inputs = {"dt lint": {page: "h"}, "skills/hooks/test_edit_check.py": {page: "h"},
              "tests/av/pages_test.py": {page: "h"}, "tests/repo/line_endings_test.py": wide,
              "wezterm/tests/logic_test.lua": {page: "h"}, "wsl": wide}

    class Store:
        def records(self, name, command):
            return [{"inputs": inputs.get(name, {})}]

    # The real impact.readers runs (it is the change); its git-asking pieces are stubbed for red-first's export.
    monkeypatch.setattr(scope.impact, "units", lambda config, files, inside=None: {name: "run" for name in inputs})
    monkeypatch.setattr(scope.impact, "Store", lambda *a, **k: Store())
    monkeypatch.setattr(scope, "tracked_files", lambda: {*everything, *(u for u in inputs if "/" in u)})
    assert len(everything) > scope.WIDE
    assert scope.main(["--paths", "av/avlib/pages.py"]) == 0
    # Not a test that reads the whole repo, and not a suite, which is no file to list.
    assert capsys.readouterr().out == ("pytest: tests/av/pages_test.py wezterm/tests/logic_test.lua\n"
                                       "skills: skills/hooks/test_edit_check.py\n")
    assert scope.main(["--paths", "docs/dt.md"]) == 0
    assert capsys.readouterr().out == "pytest: \nskills: \n"
