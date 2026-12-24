"""tests/scope.py: the test files a ticket's Files must name, from test-impact's records."""

import ast
import sys
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests"))
sys.path.insert(0, str(REPO / "lib/tools"))  # link-ok: base package owns the repository tooling
import impact  # noqa: E402  # link-ok: base package owns the repository tooling
import scope  # noqa: E402


def _marked(node: ast.AST, name: str) -> bool:
    """Whether `node` is a decorator `pytest.mark.<name>`, called or bare."""
    call = node.func if isinstance(node, ast.Call) else node
    return (
        isinstance(call, ast.Attribute)
        and call.attr == name
        and isinstance(call.value, ast.Attribute)
        and call.value.attr == "mark"
    )


def test_strict_xfails_tracked_with_reason():
    """An xfail that passes unexpectedly fails a strict run, so each one names its reason: the gap is
    tracked, or it was fixed and the mark removed."""
    missing = []
    for path in sorted((REPO / "tests/av").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for deco in node.decorator_list:
                if _marked(deco, "xfail") and not any(kw.arg == "reason" for kw in getattr(deco, "keywords", [])):
                    missing.append(f"{path.relative_to(REPO)}::{node.name}")
    assert not missing, f"xfail without a reason: {missing}"


def test_riddle_smoke_unit_selected_by_scope():
    """The riddle journeys' marker is registered, and the push gate's smoke command selects it
    beside the board's: a failing riddle journey therefore blocks a client push."""
    markers = tomllib.loads((REPO / "pyproject.toml").read_text())["tool"]["pytest"]["ini_options"]["markers"]
    assert any(marker.startswith("riddle_smoke:") for marker in markers), "the marker pytest runs is registered"
    impact_config = tomllib.loads((REPO / "tests/test-impact.toml").read_text())
    # The server-starting riddle files run solo in test-impact records, outside the batch unit:
    # the batch expansion itself leaves them out, with no hand-kept exclusion list to keep in step.
    solo = [
        "tests/av/riddle/riddle_components_test.py",
        "tests/av/riddle/riddle_doc_event_test.py",
        "tests/av/riddle/riddle_image_routes_test.py",
        "tests/av/riddle/riddle_layout_test.py",
        "tests/av/riddle/riddle_routes_faults_test.py",
        "tests/av/riddle/riddle_routes_test.py",
        "tests/av/riddle/riddle_security_test.py",
        "tests/av/riddle/riddle_thought_api_test.py",
        "tests/av/riddle/riddle_thought_cli_test.py",
    ]
    batched = set(impact.batch_templates(impact_config, solo))
    assert not batched, "the server-starting riddle files run solo, outside the batch unit"
    assert (REPO / "tests/av/riddle").is_dir()
    gate = impact_config["extra_gates"]
    assert gate["source"] == "av/web/src/"
    assert gate["smoke"][-1] == "board_smoke or riddle_smoke", "both smoke tiers gate a client change"


def test_it_names_the_test_files_that_read_a_path_by_kind(monkeypatch, capsys):
    # Synthetic wide names: tracked_files is stubbed below, so no real skills file is read or listed.
    everything = [f"skills/s{i}/page.md" for i in range(scope.WIDE * 2)]
    page = "av/avlib/pages.py"
    wide = {p: "h" for p in everything} | {page: "h"}
    inputs = {"dt lint": {page: "h"}, "lib/tests/tools/edit_check_test.py": {page: "h"},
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
    assert capsys.readouterr().out == ("pytest: lib/tests/tools/edit_check_test.py tests/av/pages_test.py wezterm/tests/logic_test.lua\n"
                                       "skills: \n")
    assert scope.main(["--paths", "docs/dt.md"]) == 0
    assert capsys.readouterr().out == "pytest: \nskills: \n"
