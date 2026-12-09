"""A vitest coverage-final report's executed lines: decoded like Python coverage, judged like it too."""
# ruff: noqa: F401, F811 - the repo fixture is imported for pytest to discover

import shutil
import subprocess

from impact_support import impact, pytest, repo

pytestmark = pytest.mark.slow


def _loc(line: int, end: int | None = None) -> dict:
    return {"start": {"line": line, "column": 0}, "end": {"line": line if end is None else end, "column": None}}


@pytest.mark.pure
def test_a_vitest_report_decodes_to_executed_lines(tmp_path):
    slot = tmp_path / "slot"
    (slot / "pkg").mkdir(parents=True)
    (slot / "pkg/mod.js").write_text("one\ntwo\nthree\nfour\nfive\nsix\nseven\neight\n")
    (slot / "pkg/comp.jsx").write_text("one\ntwo\nthree\n")
    (slot / "pkg/other.js").write_text("one\ntwo\n")
    (slot / "data.txt").write_text("one\ntwo\n")
    report = {
        str(slot / "pkg/mod.js"): {
            "path": str(slot / "pkg/mod.js"),
            "statementMap": {"0": _loc(1), "1": _loc(3, 5), "2": _loc(6), "3": _loc(8, 99)},
            "s": {"0": 2, "1": 1, "2": 0, "3": 1},
            "branchMap": {"0": {"line": 2, "locations": [_loc(2), {"start": {}, "end": {}}]}},
            "b": {"0": [0, 4]},
            "fnMap": {"0": {"line": 7, "decl": _loc(7)}, "1": {"line": 6, "decl": _loc(6)}},
            "f": {"0": 3, "1": 0},
        },
        str(slot / "pkg/comp.jsx"): {
            "statementMap": {"0": _loc(2)},
            "s": {"0": 1},
            "branchMap": {},
            "b": {},
            "fnMap": {},
            "f": {},
        },
        str(slot / "pkg/other.js"): {"statementMap": {"0": _loc(1)}, "s": {"0": 1}},
        str(slot / "data.txt"): {"statementMap": {"0": _loc(1)}, "s": {"0": 1}},
        "/outside/mod.js": {"statementMap": {"0": _loc(1)}, "s": {"0": 1}},
    }
    tracked = {"pkg/mod.js", "pkg/comp.jsx", "data.txt"}

    # 1 and 8 are executed statements (8 clamped to the file's end), 3-5 one multi-line
    # statement, 2 the taken branch whose location is empty, 7 a called function's declaration.
    assert impact._vitest_coverage_lines(report, slot, tracked) == {
        "pkg/mod.js": [1, 2, 3, 4, 5, 7, 8], "pkg/comp.jsx": [2]}


@pytest.mark.pure
def test_a_report_that_is_not_a_map_decodes_to_nothing(tmp_path):
    slot = tmp_path / "slot"
    slot.mkdir()
    assert impact._vitest_coverage_lines([], slot, {"mod.js"}) == {}
    assert impact._vitest_coverage_lines({"mod.js": "junk"}, slot, {"mod.js"}) == {}


@pytest.mark.pure
def test_the_js_coverage_file_reads_the_report_it_names(tmp_path):
    slot = tmp_path / "slot"
    slot.mkdir()
    (slot / "mod.js").write_text("one\ntwo\n")
    declared = tmp_path / "coverage-js.json"
    declared.write_text('{"' + str(slot / "mod.js") + '": {"statementMap": {"0": {"start": {"line": 2}, '
                        '"end": {"line": 2}}}, "s": {"0": 1}}}')

    lines, found = impact._js_coverage_lines(slot, declared, {"mod.js"})
    assert (lines, found) == ({"mod.js": [2]}, True)
    assert impact._js_coverage_lines(slot, tmp_path / "absent.json", {"mod.js"}) == ({}, False)
    declared.write_text("not json")
    assert impact._js_coverage_lines(slot, declared, {"mod.js"}) == ({}, True)


def test_node_check_is_the_js_parse_verdict():
    if shutil.which("node") is None:
        pytest.skip("no node on PATH: every JS verdict is whole-file there")
    assert impact._compiles("probe-valid.js", "export const probeValidJs = 1;\n")
    assert not impact._compiles("probe-invalid.js", "export const probeInvalidJs = (\n")
    jsx = "export const probeJsxVerdict = <div />;\n"
    if impact._compiles("probe.jsx", jsx):
        pytest.skip("this node has a JSX verdict; the no-verdict pin does not apply")
    assert not impact._compiles("probe-again.jsx", jsx)


JS_SOURCE = "\n".join(f"export const {word} = {number};" for number, word in enumerate(
    ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine"], 1)) + "\n"
JSX_SOURCE = "\n".join(f"export const Wave{number} = () => <span>{word}</span>;" for number, word in enumerate(
    ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine"], 1)) + "\n"


def commit_all(root, message: str) -> None:
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t",
                    "commit", "-q", "-m", message], check=True, capture_output=True)


def committed(root, name: str, text: str) -> str:
    """Write and commit a file, returning its blob id: both versions stay in the object store."""
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.touch()
    commit_all(root, name)
    return impact.blobs(root)[name]


def recorded(inputs: dict[str, str], lines: dict[str, list[list[int]]] | None = None) -> dict:
    record = {"inputs": inputs, "seconds": 0.1}
    if lines is not None:
        record["lines"] = lines
    return record


def _node_or_skip() -> None:
    if shutil.which("node") is None:
        pytest.skip("no node on PATH: a JS edit can hold only with a parse verdict")


def test_a_change_to_an_executed_js_line_stales(repo):
    _node_or_skip()
    old = committed(repo, "mod.js", JS_SOURCE)
    store = impact.Store(repo, {})
    record = recorded({"mod.js": old}, {"mod.js": [[5, 5]]})
    committed(repo, "mod.js", JS_SOURCE.replace("five = 5", "five = 50"))
    assert impact.stale([record], impact.state(impact.blobs(repo)), store) == ["mod.js"]


def test_a_change_to_only_unexecuted_js_lines_holds(repo):
    _node_or_skip()
    old = committed(repo, "mod.js", JS_SOURCE)
    store = impact.Store(repo, {})
    record = recorded({"mod.js": old}, {"mod.js": [[5, 5]]})
    committed(repo, "mod.js", JS_SOURCE.replace("nine = 9", "nine = 90"))
    assert impact.stale([record], impact.state(impact.blobs(repo)), store) is None


def test_a_js_file_that_no_longer_parses_stales_on_any_change(repo):
    _node_or_skip()
    old = committed(repo, "mod.js", JS_SOURCE)
    store = impact.Store(repo, {})
    record = recorded({"mod.js": old}, {"mod.js": [[5, 5]]})
    committed(repo, "mod.js", JS_SOURCE.replace("nine = 9", "nine = ("))
    assert impact.stale([record], impact.state(impact.blobs(repo)), store) == ["mod.js"]


def test_a_jsx_edit_keeps_the_whole_file_rule_without_a_node_verdict(repo):
    jsx = "export const probeJsxJudge = <div />;\n"
    if shutil.which("node") is not None and impact._compiles("probe-judge.jsx", jsx):
        pytest.skip("this node has a JSX verdict; the whole-file pin does not apply")
    old = committed(repo, "mod.jsx", JSX_SOURCE)
    store = impact.Store(repo, {})
    record = recorded({"mod.jsx": old}, {"mod.jsx": [[5, 5]]})
    committed(repo, "mod.jsx", JSX_SOURCE.replace(">nine<", ">NINE<"))
    assert impact.stale([record], impact.state(impact.blobs(repo)), store) == ["mod.jsx"]
