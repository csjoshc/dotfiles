"""Test-impact runs harness tests and av server tests one file per process.

Batched, impact.py credits a chunk's reads to every file in it, so a server file's stack would
rerun its batch mates; recomputing the set from fixture params keeps the solo list honest.
"""

import ast
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lib/tools"))  # link-ok: base package owns the repository tooling
import impact  # noqa: E402  # link-ok: base package owns the repository tooling

pytestmark = pytest.mark.pure

# Fixtures that start (or serve through) an av server; a test reaching one is solo.
BASE = {"servers", "listeners", "module_listeners", "av_server", "read_only_seeded", "riddle_server"}
EXCLUDED = {"e2e", "timing"}
# The one av wrapper with no top unit: it aggregates the Vitest riddle files and runs in the full
# suite; tests/repo/runner_inventory_test.py pins it the same way.
WRAPPER = "tests/av/riddle/riddle_components_test.py"


def _params(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    return [arg.arg for arg in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)]


def _marks(node: ast.AST) -> set[str]:
    return {hit.attr for hit in ast.walk(node)
            if isinstance(hit, ast.Attribute) and isinstance(hit.value, ast.Attribute) and hit.value.attr == "mark"}


# A fixture as the closure reads it: its params, its body (for getfixturevalue calls), whether it is autouse.
Fixture = tuple[list[str], "ast.FunctionDef | ast.AsyncFunctionDef", bool]


def _fixtures(tree: ast.Module) -> dict[str, Fixture]:
    found: dict[str, Fixture] = {}
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            func = decorator.func if isinstance(decorator, ast.Call) else decorator
            if not ((isinstance(func, ast.Attribute) and func.attr == "fixture")
                    or (isinstance(func, ast.Name) and func.id == "fixture")):
                continue
            name = node.name
            autouse = False
            if isinstance(decorator, ast.Call):
                for keyword in decorator.keywords:
                    if keyword.arg == "name" and isinstance(keyword.value, ast.Constant) \
                            and isinstance(keyword.value.value, str):
                        name = keyword.value.value
                    if keyword.arg == "autouse" and isinstance(keyword.value, ast.Constant) \
                            and keyword.value.value is True:
                        autouse = True
            found[name] = (_params(node), node, autouse)
            break
    return found


def _dynamic(node: ast.AST) -> list[str]:
    """Fixture names a `getfixturevalue("...")` call in `node` reaches without naming a param."""
    found: list[str] = []
    for hit in ast.walk(node):
        if isinstance(hit, ast.Call) and isinstance(hit.func, ast.Attribute) \
                and hit.func.attr == "getfixturevalue":
            named = [keyword.value for keyword in hit.keywords if keyword.arg == "argname"]
            for value in [*hit.args[:1], *named]:
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    found.append(value.value)
    return found


def _usefixtures(*nodes: ast.AST) -> list[str]:
    """Fixture names a usefixtures mark in `nodes` asks for."""
    return [arg.value for node in nodes for hit in ast.walk(node)
            if isinstance(hit, ast.Call) and isinstance(hit.func, ast.Attribute) and hit.func.attr == "usefixtures"
            for arg in hit.args if isinstance(arg, ast.Constant) and isinstance(arg.value, str)]


def _plugin_fixtures(path: Path, tree: ast.Module, av: Path,
                     cache: dict[Path, dict[str, Fixture]]) -> dict[str, Fixture]:
    # A test file takes a support module's fixtures by naming it in `pytest_plugins` (the riddle
    # files' `riddle_browser_support`); resolution here is same folder, else a folder one level under tests/av.
    found: dict[str, Fixture] = {}
    for node in tree.body:
        if not (isinstance(node, ast.Assign)
                and any(isinstance(target, ast.Name) and target.id == "pytest_plugins" for target in node.targets)):
            continue
        for hit in ast.walk(node.value):
            if not (isinstance(hit, ast.Constant) and isinstance(hit.value, str)):
                continue
            module = hit.value.rsplit(".", 1)[-1]
            candidates = [path.parent / f"{module}.py"]
            if not candidates[0].exists():
                candidates = sorted(av.glob(f"*/{module}.py"))
            assert candidates, f"pytest_plugins names {module!r}, which is not beside {path} or one folder under {av}"
            if candidates:
                resolved = candidates[0]
                cache.setdefault(resolved, _fixtures(ast.parse(resolved.read_text())))
                found.update(cache[resolved])
    return found


def _hook_excludes(tree: ast.Module) -> bool:
    # board_ui/conftest.py marks its folder's tests e2e in this hook.
    return any(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
               and node.name == "pytest_collection_modifyitems" and _marks(node) & EXCLUDED
               for node in ast.walk(tree))


def _conftests(av: Path) -> tuple[dict[Path, dict[str, Fixture]], set[Path]]:
    found: dict[Path, dict[str, Fixture]] = {}
    excluded: set[Path] = set()
    for conftest in sorted(av.rglob("conftest.py")):
        tree = ast.parse(conftest.read_text())
        found[conftest.parent] = _fixtures(tree)
        if _hook_excludes(tree):
            excluded.add(conftest.parent)
    return found, excluded


def _module_excluded(tree: ast.Module) -> bool:
    values = [node.value for node in tree.body
              if isinstance(node, ast.Assign)
              and any(isinstance(target, ast.Name) and target.id == "pytestmark" for target in node.targets)]
    return bool(set().union(*(_marks(value) for value in values)) & EXCLUDED)


def _visible(path: Path, tree: ast.Module, av: Path, conftests: dict[Path, dict[str, Fixture]],
             cache: dict[Path, dict[str, Fixture]]) -> dict[str, Fixture]:
    # Farthest conftest to nearest, then this file's pytest_plugins, then its own definitions,
    # which shadow every name they reuse (a local `listeners` is not BASE's).
    visible: dict[str, Fixture] = {}
    folder = av
    folders = [av]
    for part in path.parent.relative_to(av).parts:
        folder = folder / part
        folders.append(folder)
    for folder in folders:
        visible.update(conftests.get(folder, {}))
    visible.update(_plugin_fixtures(path, tree, av, cache))
    visible.update(_fixtures(tree))
    return visible


def _tests(tree: ast.Module) -> Iterator[ast.FunctionDef | ast.AsyncFunctionDef]:
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_") \
                and not any(_marks(decorator) & EXCLUDED for decorator in node.decorator_list):
            yield node


def _reaches(node: ast.FunctionDef | ast.AsyncFunctionDef, visible: dict[str, Fixture], by_text: bool,
             extra: list[str] | None = None) -> bool:
    if by_text:
        return True
    seen: set[str] = set()
    # Implicit reaches seed the closure beside the params: a getfixturevalue or usefixtures
    # name in the test, and every autouse fixture visible to the file (it runs for this test).
    stack = [*_params(node), *_dynamic(node), *_usefixtures(*node.decorator_list), *(extra or ()),
             *(name for name, entry in visible.items() if entry[2])]
    while stack:
        name = stack.pop()
        if name not in seen:
            seen.add(name)
            if (entry := visible.get(name)) is not None:
                stack.extend(entry[0])
                stack.extend(_dynamic(entry[1]))
    return bool(seen & BASE)


def server_starting(root: Path) -> set[str]:
    """The tests/av files with a non-e2e/non-timing test whose fixture closure reaches a BASE fixture."""
    av = root / "tests" / "av"
    if not av.is_dir():
        return set()
    conftests, directory_excluded = _conftests(av)
    cache: dict[Path, dict[str, Fixture]] = {}
    solo: set[str] = set()
    for path in sorted(av.rglob("*_test.py")):
        if any(parent in directory_excluded for parent in path.parents):
            continue
        text = path.read_text()
        tree = ast.parse(text)
        if _module_excluded(tree):
            continue
        visible = _visible(path, tree, av, conftests, cache)
        # A usefixtures mark on the module's pytestmark asks for its names on every test here.
        extra = _usefixtures(*[node.value for node in tree.body
                               if isinstance(node, ast.Assign)
                               and any(isinstance(target, ast.Name) and target.id == "pytestmark"
                                       for target in node.targets)])
        # restart_test.py starts the server as a subprocess, with no server fixture to reach.
        by_text = '"server", "run"' in text
        if any(_reaches(node, visible, by_text, extra) for node in _tests(tree)):
            solo.add(path.relative_to(root).as_posix())
    return solo


def test_the_solo_av_unit_is_exactly_the_server_starting_files():
    config = tomllib.loads((ROOT / "tests/test-impact.toml").read_text())
    units = config.get("unit", [])
    batches = [unit for unit in units if unit.get("batch")]
    assert len(batches) == 1
    solos = [unit for unit in units if not unit.get("batch") and "tests/av/server_test.py" in unit.get("files", [])]
    assert len(solos) == 1, "one non-batch unit must name tests/av/server_test.py (the solo av unit)"
    solo = set(solos[0]["files"])
    computed = server_starting(ROOT)
    assert computed == solo, (f"add to the solo unit: {sorted(computed - solo)}; "
                              f"remove from the solo unit: {sorted(solo - computed)}")
    av_files = sorted(path.relative_to(ROOT).as_posix() for path in (ROOT / "tests" / "av").rglob("*_test.py"))
    # The batch unit derives its files from the units selecting them, so a solo file is out of the
    # batch by the expansion itself, not by a hand-kept exclusion list.
    batched = set(impact.batch_templates(config, av_files))
    not_excluded = solo & batched
    assert not not_excluded, f"solo files in the batch unit: {sorted(not_excluded)}"
    entries = [unit for unit in units if unit.get("inside") is None]
    counts = {name: 0 for name in av_files}
    for _entry, names in impact._file_members(entries, av_files):
        for name in names:
            counts[name] += 1
    wrong = {name: count for name, count in counts.items() if count != (0 if name == WRAPPER else 1)}
    assert not wrong, f"av files not in exactly one top unit (the wrapper exempt): {wrong}"


def test_harness_files_run_solo_even_at_the_batch_threshold():
    config = tomllib.loads((ROOT / "tests/test-impact.toml").read_text())
    names = [f"harness/tests/test_agent_{i}.py" for i in range(config["batch"]["least"])]
    units = impact.units(config, names)
    wanted = {name: units[name] for name in names}
    jobs = impact.scheduled(wanted, impact.batch_templates(config, names), config)
    assert sorted(job.names for job in jobs) == sorted((name,) for name in names)


def test_only_the_doc_edit_seam_runs_apart_from_light_client_tests():
    config = tomllib.loads((ROOT / "tests/test-impact.toml").read_text())
    folder = "tests/av/doc_edit_client"
    seam = f"{folder}/client_seam_test.py"
    light = tuple(f"{folder}/client_{part}_test.py" for part in ("persist", "pick", "place", "store"))
    names = [*light, seam]
    units = impact.units(config, names)
    jobs = impact.scheduled({name: units[name] for name in names}, impact.batch_templates(config, names), config)
    assert {job.names for job in jobs} == {(seam,), light}


def test_the_batch_cap_splits_a_directory_across_processes():
    config = tomllib.loads((ROOT / "tests/test-impact.toml").read_text())
    assert config["batch"]["most"] == 8
    assert config["max_processes"] == 4
    names = [f"tests/repo/cap_{i:02d}_test.py" for i in range(10)]
    wanted = {name: f"pytest {name}" for name in names}
    templates = {name: ("pytest ", "") for name in names}
    jobs = impact.scheduled(wanted, templates, config)
    assert [len(job.names) for job in jobs] == [8, 2]


def test_a_new_file_using_a_server_fixture_would_be_solo(tmp_path: Path):
    av = tmp_path / "tests" / "av"
    av.mkdir(parents=True)
    (av / "conftest.py").write_text(
        "import pytest\n\n\n@pytest.fixture()\ndef servers():\n    pass\n\n\n"
        "@pytest.fixture()\ndef wrapped(servers):\n    pass\n")
    (av / "new_server_test.py").write_text("def test_uses_a_server(wrapped):\n    pass\n")
    # A starter named only in a comment or a string is not a fixture param: it must not solo.
    (av / "plain_test.py").write_text("# servers\n\ndef test_plain():\n    assert 'servers'\n")
    assert server_starting(tmp_path) == {"tests/av/new_server_test.py"}


def test_a_new_file_reaching_a_server_implicitly_would_be_solo(tmp_path: Path):
    av = tmp_path / "tests" / "av"
    av.mkdir(parents=True)
    (av / "conftest.py").write_text(
        "import pytest\n\n\n@pytest.fixture()\ndef servers():\n    pass\n\n\n"
        "@pytest.fixture()\ndef wrapped(servers):\n    pass\n")
    # The page_at shape: a fixture taking only `request`, reaching the server dynamically.
    (av / "dynamic_fixture_test.py").write_text(
        "import pytest\n\n\n@pytest.fixture()\ndef page_at(request):\n"
        "    return request.getfixturevalue('wrapped')\n\n\ndef test_uses_page_at(page_at):\n    pass\n")
    # The same reach made directly in the test body.
    (av / "dynamic_test_test.py").write_text(
        "def test_uses_it_directly(request):\n    request.getfixturevalue('wrapped')\n")
    # The keyword form of the same reach, in a fixture and in a test body.
    (av / "keyword_fixture_test.py").write_text(
        "import pytest\n\n\n@pytest.fixture()\ndef page_at(request):\n"
        "    return request.getfixturevalue(argname='wrapped')\n\n\ndef test_uses_page_at(page_at):\n    pass\n")
    (av / "keyword_test_test.py").write_text(
        "def test_uses_it_directly(request):\n    request.getfixturevalue(argname='wrapped')\n")
    # An autouse fixture runs for a test that names nothing.
    (av / "autouse_test.py").write_text(
        "import pytest\n\n\n@pytest.fixture(autouse=True)\ndef guard(wrapped):\n    pass\n\n\n"
        "def test_names_nothing():\n    pass\n")
    # A usefixtures mark asks for the wrapper without a param.
    (av / "marked_test.py").write_text(
        "import pytest\n\n\n@pytest.mark.usefixtures('wrapped')\ndef test_marked():\n    pass\n")
    (av / "plain_test.py").write_text("def test_plain():\n    pass\n")
    assert server_starting(tmp_path) == {
        "tests/av/dynamic_fixture_test.py", "tests/av/dynamic_test_test.py",
        "tests/av/keyword_fixture_test.py", "tests/av/keyword_test_test.py",
        "tests/av/autouse_test.py", "tests/av/marked_test.py"}


def test_repo_scans_keep_their_reads_out_of_neighboring_units():
    config = tomllib.loads((ROOT / "tests/test-impact.toml").read_text())
    scans = [f"tests/repo/{name}_test.py" for name in ("line_endings", "import_closure", "impact_batch")]
    peers = tuple(f"tests/repo/{name}_test.py" for name in (
        "git_isolation", "hub_budget", "impact_bare_slot", "impact_coverage", "impact_packet"))
    names = [*peers, *scans]
    units = impact.units(config, names)
    jobs = impact.scheduled({name: units[name] for name in names}, impact.batch_templates(config, names), config)
    assert {job.names for job in jobs} == {(scan,) for scan in scans} | {peers}
