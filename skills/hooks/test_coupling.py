"""coupling.py: what counts as a read in each language, the CCD arithmetic, and the report on a small repo.

The reader cases are short texts over a made-up tree; the report runs on a throwaway git repo.
"""

import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[2] / "lib/tools"  # link-ok: base package owns the repository tooling
sys.path.insert(0, str(HERE))
import coupling  # noqa: E402  # link-ok: base package owns the repository tooling

TREE = ["Manifest", "cfg/managed.json", "suite/run.sh", "base/lib/packs.sh", "base/tools/cli.py",
        "term/lib/panes.lua", "term/suite/run.sh", "core/lease.py", "core/lib/packs.sh", "core/notify.sh"]
REPO = coupling.Checkout(Path("."), frozenset(TREE),
                         frozenset(d.as_posix() for p in TREE for d in Path(p).parents) - {"."},
                         {"cli": "base/tools/cli.py", "lease": "core/lease.py"})
# A balanced binary tree of seven: the root brings all 7, each of two branches 3, each of four leaves 1.
BINARY = {"a": {"b", "c"}, "b": {"d", "e"}, "c": {"f", "g"}}
RING = {"a": {"b"}, "b": {"c"}, "c": {"a"}}


@pytest.fixture(autouse=True)
def git_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """GIT_TIMEOUT is the edit hook's budget, not what these tests check. Fast runs at load 17 and more took
    one `git ls-files` on these small repos to 3.8 s while the skills suite ran 250 s; the runs that failed
    here ran it for up to 560 s and so went past 5 s. 60 s still stops a git that hangs."""
    monkeypatch.setattr(coupling, "GIT_TIMEOUT", 60.0)


@pytest.mark.pure
@pytest.mark.parametrize(("src", "text"), [
    ("a/x.py", 'run([sys.executable, REPO / "core" / "notify.sh"])'),
    ("a/x.py", 'SCRIPT = "core/notify.sh"'),
    ("a/x.sh", "link core/notify.sh \"$HOME/.local/bin/notify\""),
    ("a/x.lua", 'local argv = { PYTHON, "-B", REPO .. "/core/notify.sh" }'),
    ("a/x.ps1", "$script = Join-Path $RepoRoot 'core/notify.sh'"),
    ("a/x.ps1", '& bash "$linuxRepo\\core\\notify.sh"'),
    ("a/x.ts", 'const script = join(repo, "core/notify.sh")'),
    ("a/x.jsx", 'const script = join(repo, "core/notify.sh")'),
    ("a/x.zsh", "_notify=${${(%):-%x}:A:h:h}/core/notify.sh"),
    ("a/x.json", '{"check": ["bash", "core/notify.sh"], "command": "pwsh -File \\"{checkout}\\\\core\\\\notify.sh\\""}'),
    ("a/x.yaml", "entry: bash core/notify.sh"),
    ("a/x.toml", 'files = ["core/notify.sh"]'),
    ("a/x.conf", "run-shell '#{d:current_file}/../core/notify.sh'"),
    ("a/hook", "#!/bin/sh\nexec \"$root/core/notify.sh\"\n"),
    ("a/zshrc", "source $DOTFILES/core/notify.sh"),
])
def test_a_path_the_code_anchors_is_a_read_in_every_language(src, text):
    assert coupling.reads(text, src, REPO) == {"core/notify.sh"}


@pytest.mark.pure
@pytest.mark.parametrize(("src", "text"), [
    ("a/x.py", 'sys.exit("cannot run core/notify.sh here")'),
    ("a/x.py", '"""Wraps core/notify.sh."""\nimport os\n'),
    ("a/x.py", 'PATH = "core/notify.sh"\ndef broken(:\n'),
    ("a/x.sh", 'echo "notify: see core/notify.sh for the events"'),
    ("a/x.sh", "run_it  # the same events as core/notify.sh"),
    ("a/x.lua", "-- core/notify.sh writes the record this reads\nlocal M = {}"),
    ("a/x.ps1", "<# The Windows side of\n   core/notify.sh #>\n$x = 1"),
    ("a/x.ts", "/* linked by\n * core/notify.sh */\nexport const x = 1 // see core/notify.sh"),
    ("a/x.jsx", "/* linked by\n * core/notify.sh */\nexport const x = 1 // see core/notify.sh"),
    ("a/x.json", '{"_why": "core/notify.sh reads the port from here, so both agree"}'),
    ("a/x.md", "Run `core/notify.sh` by hand."),
    ("a/notes", "core/notify.sh"),
])
def test_a_path_in_a_sentence_a_comment_or_prose_is_not_a_read(src, text):
    assert coupling.reads(text, src, REPO) == set()


@pytest.mark.pure
@pytest.mark.parametrize(("src", "text", "path"), [
    ("core/lib/packs.sh", '. "${BASH_SOURCE[0]%/*}/../../base/lib/packs.sh"', "base/lib/packs.sh"),
    ("term/install.ps1", "Get-Content (Join-Path $here '..\\cfg\\managed.json')", "cfg/managed.json"),
    # The config dir this is joined to holds a link to term/lib, so the path climbs out to the checkout.
    ("term/lib/panes.lua", 'local lease = wezterm.config_dir .. "/lib/../../core/notify.sh"', "core/notify.sh"),
    ("term/lib/panes.lua", 'local suite = here .. "/../suite/run.sh"', "term/suite/run.sh"),
    ("term/install.sh", 'echo "$HERE/../core/${1#lib/}"', "core"),
])
def test_a_path_with_dots_resolves_from_the_source_then_from_the_checkout(src, text, path):
    assert coupling.reads(text, src, REPO) == {path}


@pytest.mark.pure
def test_a_glob_or_a_trailing_slash_reads_the_directory_it_names():
    owns = '{"owns": ["base/tools/**", "core/lib/", "core/*.sh", "*.md"]}'
    assert coupling.reads(owns, "a/x.json", REPO) == {"base/tools", "core/lib"}
    assert coupling.reads("for script in core/lib/*.sh; do . \"$script\"; done", "a/x.sh", REPO) == {"core/lib"}


@pytest.mark.pure
def test_a_root_level_file_or_a_one_word_dir_needs_the_checkout_before_it():
    assert coupling.reads('load --file "$REPO/Manifest"', "a/x.sh", REPO) == {"Manifest"}
    assert coupling.reads('cp Manifest "$HOME/Manifest"; cd core; ls "$tmp/cfg"', "a/x.sh", REPO) == set()
    source = 'FACTS = REPO / "Manifest"\nHOME_COPY = home / "Manifest"\nNAME = "Manifest"'
    assert coupling.reads(source, "a/x.py", REPO) == {"Manifest"}


@pytest.mark.pure
def test_a_python_import_reads_the_one_file_of_that_name_unless_a_neighbour_has_it():
    assert coupling.reads("import lease\nfrom cli import main\nimport json\n", "a/x.py", REPO) == {"core/lease.py", "base/tools/cli.py"}
    # A module in the source's own directory wins the name, as it does on sys.path.
    neighbour = coupling.Checkout(REPO.root, REPO.files | {"a/lease.py"}, REPO.dirs | {"a"}, REPO.modules)
    assert coupling.reads("import lease\n", "a/x.py", neighbour) == {"a/lease.py"}


# A script and the package beside it: the script reads the server and the server reads the store; x, y and z
# read one another in a ring; lib stands alone, and a second folder has a package of the same name.
PACKAGED = {
    "app/run.py": "from pkg import server\n",
    "app/pkg/__init__.py": "",
    "app/pkg/server.py": "from pkg import store\n",
    "app/pkg/store.py": "ROWS = []\n",
    "app/pkg/x.py": "import y\n",
    "app/pkg/y.py": "from . import z\n",
    "app/pkg/z.py": "from pkg.x import start\n",
    "lib/util.py": "LIMIT = 3\n",
}
TWICE = [*PACKAGED, "other/pkg/store.py"]


@pytest.mark.pure
@pytest.mark.parametrize(("src", "text", "path"), [
    ("app/run.py", "from pkg import store\n", "app/pkg/store.py"),  # a package beside the source
    ("app/run.py", "import pkg.store\n", "app/pkg/store.py"),
    ("app/run.py", "from pkg.store import ROWS\n", "app/pkg/store.py"),
    ("app/run.py", "from pkg import VERSION\n", "app/pkg/__init__.py"),  # a name the package holds itself
    ("app/pkg/server.py", "import store\n", "app/pkg/store.py"),  # a neighbour
    ("app/pkg/server.py", "from . import store\n", "app/pkg/store.py"),
    ("app/pkg/server.py", "from .store import ROWS\n", "app/pkg/store.py"),
    ("app/pkg/server.py", "from .. import run\n", "app/run.py"),
    ("app/pkg/server.py", "from pkg import store\n", "app/pkg/store.py"),  # the one package of that name
    ("lib/util.py", "def late():\n    from pkg import store\n", "app/pkg/store.py"),
])
def test_a_python_import_reads_the_module_beside_the_source_or_in_the_one_package_of_that_name(src, text, path):
    assert coupling.reads(text, src, coupling.listed(Path("."), PACKAGED)) == {path}


@pytest.mark.pure
@pytest.mark.parametrize(("src", "text"), [
    ("lib/util.py", "import json\nfrom os import path\n"),
    ("lib/util.py", "from missing import store\n"),
    ("lib/util.py", "from . import store\n"),  # relative to lib, which has none
    ("lib/util.py", "from pkg import store\n"),  # two packages have that name, and neither is beside lib
])
def test_an_import_that_names_no_one_tracked_file_is_not_a_read(src, text):
    assert coupling.reads(text, src, coupling.listed(Path("."), TWICE)) == set()
    assert coupling.reads("from pkg import store\n", "other/main.py", coupling.listed(Path("."), TWICE)) == {"other/pkg/store.py"}


# A package inside a package: no module of the outer one has the inner one beside it.
NESTED = {
    "app/pkg/__init__.py": "",
    "app/pkg/act.py": "from pkg import board\n",
    "app/pkg/board/__init__.py": "from pkg.board import state\n",
    "app/pkg/board/state.py": "RUN_KEYS = ()\n",
}


@pytest.mark.pure
def test_an_import_of_a_package_reads_its_init():
    repo = coupling.listed(Path("."), NESTED)
    assert coupling.reads(NESTED["app/pkg/act.py"], "app/pkg/act.py", repo) == {"app/pkg/board/__init__.py"}
    assert coupling.reads("import pkg.board\n", "lib/util.py", repo) == {"app/pkg/board/__init__.py"}
    # The rule for a module holds: app/pkg is the one directory named pkg that holds Python, so a package
    # under another pkg does not take the name, and with Python in both the name means neither.
    stray = coupling.listed(Path("."), [*NESTED, "other/pkg/board/__init__.py"])
    assert coupling.reads("from pkg import board\n", "lib/util.py", stray) == {"app/pkg/board/__init__.py"}
    twice = coupling.listed(Path("."), [*stray.files, "other/pkg/store.py"])
    assert coupling.reads("from pkg import board\n", "lib/util.py", twice) == set()


@pytest.mark.pure
def test_a_name_imported_from_a_package_reads_its_init():
    repo = coupling.listed(Path("."), NESTED)
    assert coupling.reads("from pkg.board import task_state\n", "app/pkg/act.py", repo) == {"app/pkg/board/__init__.py"}
    # A module of the package still wins its name; without that file the name is one the package holds itself.
    assert coupling.reads("from pkg.board import state\n", "app/pkg/act.py", repo) == {"app/pkg/board/state.py"}
    bare = coupling.listed(Path("."), set(NESTED) - {"app/pkg/board/state.py"})
    assert coupling.reads("from pkg.board import state\n", "app/pkg/act.py", bare) == {"app/pkg/board/__init__.py"}


# A package beside a test folder of its name: two directories named act hold Python, so `act.press` names no
# file. The package's file reads lifecycle, lifecycle reads press, and a test reads press.
SHADOWED = {
    "app/pkg/__init__.py": "",
    "app/pkg/act/__init__.py": "from pkg.act import lifecycle\n",
    "app/pkg/act/lifecycle.py": "from pkg.act import press\n",
    "app/pkg/act/press.py": "TIMEOUT = 5\n",
    "tests/app/act/press_test.py": "from pkg.act import press\n",
}


@pytest.mark.pure
def test_a_module_of_a_package_is_read_through_the_package():
    repo, src = coupling.listed(Path("."), SHADOWED), "app/pkg/act/lifecycle.py"
    assert coupling.reads(SHADOWED[src], src, repo) == {"app/pkg/act/press.py"}
    assert coupling.reads("import pkg.act.press\n", src, repo) == {"app/pkg/act/press.py"}
    assert coupling.reads("from pkg.act.press import TIMEOUT\n", src, repo) == {"app/pkg/act/press.py"}
    # A name taken from a module is that module's, also where a module beside it has the name.
    assert coupling.reads("from pkg.act.press import lifecycle\n", "lib/util.py", repo) == {"app/pkg/act/press.py"}
    # The package's file reads its module, where it seemed to read itself.
    assert coupling.reads(SHADOWED["app/pkg/act/__init__.py"], "app/pkg/act/__init__.py", repo) == {src}
    # A package inside it is found the same way, and so is that one's module; a module comes before a
    # package of its name.
    deeper = coupling.listed(Path("."), [*SHADOWED, "app/pkg/act/forms/__init__.py", "app/pkg/act/forms/card.py",
                                         "tests/app/act/forms/card_test.py"])
    assert coupling.reads("from pkg.act import forms\n", src, deeper) == {"app/pkg/act/forms/__init__.py"}
    assert coupling.reads("from pkg.act.forms import card\n", src, deeper) == {"app/pkg/act/forms/card.py"}
    both = coupling.listed(Path("."), [*deeper.files, "app/pkg/act/forms.py"])
    assert coupling.reads("from pkg.act import forms\n", src, both) == {"app/pkg/act/forms.py"}


@pytest.mark.pure
def test_a_test_folder_named_like_a_package_hides_none_of_its_modules():
    repo, src = coupling.listed(Path("."), SHADOWED), "tests/app/act/press_test.py"
    assert coupling.reads(SHADOWED[src], src, repo) == {"app/pkg/act/press.py"}
    assert coupling.reads("import pkg.act.lifecycle\n", src, repo) == {"app/pkg/act/lifecycle.py"}
    # A name that is no module is one the package holds itself.
    assert coupling.reads("from pkg.act import step\n", src, repo) == {"app/pkg/act/__init__.py"}


@pytest.mark.pure
def test_a_test_or_an_eval_fixture_is_named_and_is_still_a_source():
    tests = ["core/tests/helper.py", "apps/evals/cases.json", "apps/run_test.py", "apps/test_run.py",
             "apps/edit.test.ts", "apps/test-support.ts", "apps/test.mjs"]
    assert [p for p in tests if not coupling.is_test(p)] == []
    assert [p for p in ("core/notify.sh", "apps/contest.py", "apps/latest/run.py") if coupling.is_test(p)] == []
    # Testing a folder brings along whatever its tests read, so a test is a source like any other.
    assert [p for p in tests if not coupling.readable(p)] == []


@pytest.mark.pure
def test_ccd_is_each_folder_plus_all_it_reaches_summed():
    assert coupling.ccd(BINARY, list("abcdefg")) == 17
    assert coupling.ccd({"a": {"b"}, "b": {"c"}, "c": {"d"}}, list("abcd")) == 10  # a chain: 4 + 3 + 2 + 1
    assert coupling.ccd({}, list("abcd")) == 4  # no links: each folder alone
    assert coupling.ccd(RING, list("abc")) == 9  # a ring: every folder brings all three


@pytest.mark.pure
def test_nccd_of_a_balanced_binary_tree_is_one():
    assert coupling.tree_ccd(7) == 17
    assert coupling.tree_ccd(15) == 49  # 15 + 2*7 + 4*3 + 8*1
    assert coupling.ccd(BINARY, list("abcdefg")) / coupling.tree_ccd(7) == 1.0


@pytest.mark.pure
def test_a_cycle_lists_the_folders_on_it_and_no_other():
    links = {**RING, "d": {"a"}, "e": {"f"}, "f": {"e"}}
    assert coupling.cycles(links, list("abcdefg")) == [["a", "b", "c"], ["e", "f"]]
    assert coupling.cycles(BINARY, list("abcdefg")) == []


@pytest.mark.pure
def test_a_cut_is_worth_the_ccd_its_link_costs():
    # d reads the ring, so d brings 4 and the ring's three bring 3 each: 13. Without d -> a, d brings 1: 10.
    links = {**RING, "d": {"a"}}
    assert coupling.ccd(links, list("abcd")) == 13
    assert coupling.cuts(links, list("abcd"))[("d", "a")] == 3
    assert coupling.cuts(links, list("abcd"))[("a", "b")] == 5  # the ring opens into a chain, 1 + 3 + 2, and d brings 2: 8


@pytest.mark.pure
def test_the_way_out_of_a_cycle_points_up_the_links_with_the_fewest_reads():
    assert coupling.way_out(["a", "b", "c"], {("a", "b"): 3, ("b", "c"): 2, ("c", "a"): 1}) == (["a", "b", "c"], [("c", "a")])
    # Two rings share b: a over b costs the 2 reads of b -> a, b over d the 1 read of d -> b.
    weight = {("a", "b"): 4, ("b", "a"): 2, ("b", "d"): 3, ("d", "b"): 1, ("x", "a"): 9}
    assert coupling.way_out(["a", "b", "d"], weight) == (["a", "b", "d"], [("b", "a"), ("d", "b")])


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(root), *args], check=True)


def committed(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    # No template: the machine's guard hooks have no place in a throwaway repo.
    subprocess.run(["git", "init", "-q", "--template=", "-b", "main", str(root)], check=True)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    return root


@pytest.fixture(scope="module")
def repo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The root reads app and lib, app reads lib twice and docs through its test, and lib reads app once."""
    return committed(tmp_path_factory.mktemp("coupling") / "repo", {
        "bootstrap.sh": '. "$REPO/lib/common.sh"\npython3 "$REPO/app/main.py"\n',
        "app/main.py": 'import helper\nCONFIG = "lib/settings.json"\n',
        "app/tests/test_main.py": 'FIXTURE = "docs/guide.md"\n',
        "lib/helper.py": '"""Shared."""\n',
        "lib/common.sh": "# sourced by bootstrap.sh\n",
        "lib/settings.json": '{"hook": "app/main.py"}\n',
        "docs/guide.md": "Run app/main.py.\n",
    })


def test_crossings_are_the_reads_that_leave_their_folder_a_tests_included(repo):
    assert coupling.crossings(coupling.checkout(repo)) == [
        ("app/main.py", "lib/helper.py"), ("app/main.py", "lib/settings.json"),
        ("app/tests/test_main.py", "docs/guide.md"),
        ("bootstrap.sh", "app/main.py"), ("bootstrap.sh", "lib/common.sh"), ("lib/settings.json", "app/main.py")]


def test_the_report_gives_the_measure_and_the_cheapest_way_out_of_the_cycle(repo, monkeypatch, capsys):
    monkeypatch.chdir(repo / "app")
    assert coupling.main([]) == 0
    # ., app, docs and lib: the root brings 3, app and lib bring each other and docs (through the test), docs 1.
    assert capsys.readouterr().out.splitlines()[:6] == [
        "folders 4, links 5 (a tree has 3)",
        "CCD 11, balanced binary tree 8, NCCD 1.45",
        "cycle of 2: app lib",
        "  out of it by moving 1 reads, for CCD 9 and NCCD 1.18; the links that point up this order:",
        "  app > lib",
        "    lib -> app  (1)"]


def test_two_folder_names_print_the_reads_behind_their_link(repo, monkeypatch, capsys):
    monkeypatch.chdir(repo)
    assert coupling.main(["app", "lib"]) == 0
    assert capsys.readouterr().out == "app/main.py -> lib/helper.py\napp/main.py -> lib/settings.json\n"
    assert coupling.main(["app", "docs"]) == 0
    assert capsys.readouterr().out == "app/tests/test_main.py -> docs/guide.md\n"


def test_outside_a_git_checkout_the_report_says_so(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    assert coupling.main([]) == 2
    assert "not inside a git checkout" in capsys.readouterr().err


# The root reads app and app reads lib; one, two and three read each other in a ring; leaf stands alone.
LAYERED = {
    "top.sh": '. "$REPO/app/run.sh"\n',
    "app/run.sh": '. "$REPO/lib/common.sh"\n',
    "app/extra.sh": "echo extra\n",
    "lib/common.sh": "echo shared\n",
    "lib/private.sh": "echo private\n",
    "leaf/data.json": "{}\n",
    "one/a.sh": '. "$REPO/two/b.sh"\n',
    "two/b.sh": '. "$REPO/three/c.sh"\n',
    "three/c.sh": '. "$REPO/one/a.sh"\n',
}


@pytest.fixture
def layered(tmp_path: Path) -> Path:
    return committed(tmp_path / "repo", LAYERED)


def staged(root: Path, edits: dict[str, str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> tuple[int, list[str]]:
    """Exit status and output lines of `coupling.py --staged` once `edits` are written and added."""
    for name, text in edits.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    git(root, "add", "-A")
    monkeypatch.chdir(root)
    return coupling.main(["--staged"]), capsys.readouterr().out.splitlines()


def test_a_staged_link_that_closes_a_loop_fails_the_commit_and_names_the_route(layered, monkeypatch, capsys):
    status, lines = staged(layered, {"lib/common.sh": 'echo shared\n. "$REPO/app/run.sh"\n'}, monkeypatch, capsys)
    assert status == 1
    assert [line.split(";")[0] for line in lines] == [
        "lib/common.sh:2: loop lib now reads app, and app already reaches lib (app -> lib)"]
    assert "link-ok: <reason>" in lines[0]


def test_a_listing_git_cannot_give_ends_the_check_instead_of_passing_it(layered, monkeypatch, capsys):
    whole = coupling.git
    with monkeypatch.context() as patched:
        patched.setattr(coupling, "git", lambda root, *args: None if args[0] == "diff" else whole(root, *args))
        with pytest.raises(SystemExit, match="coupling: git diff --cached"):
            staged(layered, {"lib/common.sh": '. "$REPO/app/run.sh"\n'}, monkeypatch, capsys)
    # A git that runs past its timeout answers the same way; the edit hook skips it, a gate ends the run.
    def slow(*_args, **kwargs):
        raise subprocess.TimeoutExpired("git", kwargs["timeout"])

    monkeypatch.setattr(coupling.subprocess, "run", slow)
    assert coupling.git(layered, "diff", "--cached") is None
    with pytest.raises(SystemExit, match="failed or timed out"):
        coupling.changes(layered, "diff", "--cached")


def test_a_staged_python_file_that_does_not_parse_fails_the_commit(layered, monkeypatch, capsys):
    with pytest.raises(SystemExit, match=r"coupling: lib/broken.py:1: does not parse"):
        staged(layered, {"lib/broken.py": "import (\n"}, monkeypatch, capsys)


def test_two_staged_files_that_close_a_loop_between_them_both_fail(layered, monkeypatch, capsys):
    edits = {"leaf/run.sh": '. "$REPO/lib/private.sh"\n', "lib/private.sh": 'cat "$REPO/leaf/data.json"\n'}
    status, lines = staged(layered, edits, monkeypatch, capsys)
    assert status == 1
    assert [line.split(";")[0] for line in lines] == [
        "leaf/run.sh:1: loop leaf now reads lib, and lib already reaches leaf (lib -> leaf)",
        "lib/private.sh:1: loop lib now reads leaf, and leaf already reaches lib (leaf -> lib)"]


def test_a_staged_test_file_that_closes_a_loop_fails_the_commit_as_shipped_code_would(layered, monkeypatch, capsys):
    status, lines = staged(layered, {"lib/tests/test_common.sh": '. "$REPO/app/run.sh"\n'}, monkeypatch, capsys)
    assert status == 1
    assert [line.split(";")[0] for line in lines] == [
        "lib/tests/test_common.sh:1: loop lib now reads app, and app already reaches lib (app -> lib)"]


@pytest.mark.parametrize("edits", [
    {"app/extra.sh": '. "$REPO/lib/common.sh"\n'},  # one more read along a link that exists
    {"app/extra.sh": 'cat "$REPO/leaf/data.json"\n'},  # a new link down to a folder that reads nothing
    {"lib/common.sh": 'echo "see app/run.sh for the caller"\n'},  # a mention
    {"one/a.sh": '. "$REPO/two/b.sh"\n. "$REPO/three/c.sh"\n'},  # a new link inside a loop that was already there
    {"lib/common.sh": 'echo shared\n. "$REPO/app/run.sh"  # link-ok: each loads the other at start-up\n'},
])
def test_a_staged_change_that_closes_no_new_loop_or_gives_its_reason_passes_in_silence(layered, edits, monkeypatch, capsys):
    assert staged(layered, edits, monkeypatch, capsys) == (0, [])


def test_a_file_renamed_inside_a_loop_that_exists_adds_no_link(layered, monkeypatch, capsys):
    git(layered, "mv", "two/b.sh", "two/moved.sh")
    assert staged(layered, {"one/a.sh": '. "$REPO/two/moved.sh"\n'}, monkeypatch, capsys) == (0, [])


def test_an_edit_is_told_of_a_link_inside_a_loop_a_fourth_folder_and_a_first_outside_read(layered):
    (layered / "one/a.sh").write_text('. "$REPO/two/b.sh"\n. "$REPO/three/c.sh"\n')
    (layered / "app/run.sh").write_text('. "$REPO/lib/common.sh"\n. "$REPO/lib/private.sh"\n'
                                        'cat "$REPO/leaf/data.json" "$REPO/one/a.sh"\ncat "$REPO/two/b.sh"\n')
    assert coupling.edited(layered, ["one/a.sh", "app/run.sh", "docs/notes.md"]) == [
        ("app/run.sh", 2, "interface", "first read of lib/private.sh from outside lib, which joins lib's interface"),
        ("app/run.sh", 3, "fan-out", "app now reads 4 folders with leaf, one, two; a tree has 2 or 3"),
        ("one/a.sh", 2, "tangle", "one now reads three inside the loop they are both on (three -> one); one more link to move before it opens")]
    assert coupling.edited(layered, ["lib/private.sh", "leaf/data.json"]) == []


@pytest.fixture
def packaged(tmp_path: Path) -> Path:
    return committed(tmp_path / "repo", PACKAGED)


LOOP = ("app/pkg/store.py", 3, "loop", "this file now reads app/pkg/server.py, which already reaches it (app/pkg/server.py -> "
        "app/pkg/store.py); move what both need below them, or say why on this line: link-ok: <reason>")
# The first line names the server in prose; the import is on the third.
BACK = '"""Rows the server keeps."""\nROWS = []\nfrom pkg import server\n'


def test_a_staged_import_that_closes_a_loop_between_two_files_of_one_folder_fails_the_commit(packaged, monkeypatch, capsys):
    status, lines = staged(packaged, {"app/pkg/store.py": BACK}, monkeypatch, capsys)
    assert (status, lines) == (1, ["{}:{}: {} {}".format(*LOOP)])


@pytest.mark.parametrize("edits", [
    {"app/pkg/store.py": "ROWS = []\nfrom pkg import x\n"},  # a new link down to a file that does not reach back
    {"app/pkg/x.py": "import y\nimport z\n"},  # a new link inside a loop that was already there
    {"app/pkg/store.py": BACK.replace("server\n", "server  # link-ok: the server registers its rows at import\n")},
    {"app/pkg/store.py": '"""Rows that server.py keeps."""\nROWS = []\n'},  # a mention
    {"app/pkg/tests/test_store.py": "from pkg import server, store\n", "app/pkg/store.py": "ROWS = [1]\n"},  # a test reads both
])
def test_a_staged_import_inside_a_folder_that_closes_no_new_loop_or_gives_its_reason_passes_in_silence(packaged, edits, monkeypatch, capsys):
    # red-first: exempt these are the edits the loop rule must leave alone, so code without the rule passes them too
    assert staged(packaged, edits, monkeypatch, capsys) == (0, [])


def test_a_staged_import_of_its_own_package_closes_a_loop(tmp_path, monkeypatch, capsys):
    # The package's file reads its module already; the module now imports the package back.
    back = {"app/pkg/board/state.py": "RUN_KEYS = ()\nfrom pkg import board\n"}
    status, lines = staged(committed(tmp_path / "repo", NESTED), back, monkeypatch, capsys)
    assert status == 1
    assert [line.split(";")[0] for line in lines] == [
        "app/pkg/board/state.py:2: loop this file now reads app/pkg/board/__init__.py, which already reaches it "
        "(app/pkg/board/__init__.py -> app/pkg/board/state.py)"]


def test_a_loop_inside_a_package_fails_beside_a_folder_of_its_name(tmp_path, monkeypatch, capsys):
    # lifecycle reads press already; press now imports lifecycle back.
    back = {"app/pkg/act/press.py": "TIMEOUT = 5\nfrom pkg.act import lifecycle\n"}
    status, lines = staged(committed(tmp_path / "repo", SHADOWED), back, monkeypatch, capsys)
    assert status == 1
    assert [line.split(";")[0] for line in lines] == [
        "app/pkg/act/press.py:2: loop this file now reads app/pkg/act/lifecycle.py, which already reaches it "
        "(app/pkg/act/lifecycle.py -> app/pkg/act/press.py)"]


def test_a_file_renamed_on_a_loop_inside_a_folder_adds_none_and_a_file_that_joins_it_does(packaged, monkeypatch, capsys):
    git(packaged, "mv", "app/pkg/y.py", "app/pkg/w.py")
    assert staged(packaged, {"app/pkg/x.py": "import w\n"}, monkeypatch, capsys) == (0, [])
    git(packaged, "commit", "-q", "-m", "renamed")
    status, lines = staged(packaged, {"app/pkg/x.py": "import v\n", "app/pkg/v.py": "import w\n"}, monkeypatch, capsys)
    assert status == 1
    assert [line.split(";")[0] for line in lines] == [
        "app/pkg/v.py:1: loop this file now reads app/pkg/w.py, which already reaches it (app/pkg/w.py -> app/pkg/z.py -> app/pkg/x.py -> app/pkg/v.py)",
        "app/pkg/x.py:1: loop this file now reads app/pkg/v.py, which already reaches it (app/pkg/v.py -> app/pkg/w.py -> app/pkg/z.py -> app/pkg/x.py)"]


def test_an_edit_and_a_branch_are_told_of_a_new_loop_inside_a_folder(packaged, monkeypatch, capsys):
    (packaged / "app/pkg/store.py").write_text(BACK)
    assert coupling.edited(packaged, ["app/pkg/store.py"]) == [LOOP]
    status, lines = against(packaged, {}, monkeypatch, capsys)
    assert (status, lines[1:]) == (1, ["{}:{}: {} {}".format(*LOOP)])
    (packaged / "app/pkg/store.py").write_text("ROWS = [2]\nimport json\n")
    assert coupling.edited(packaged, ["app/pkg/store.py", "app/pkg/x.py"]) == []


def test_a_loop_that_reads_a_file_missing_from_disk_is_still_judged(packaged):
    (packaged / "app/pkg/z.py").write_text("from pkg.x import start\nimport store\n")
    git(packaged, "commit", "-q", "-am", "the ring reads the store")
    (packaged / "app/pkg/store.py").unlink()
    (packaged / "app/pkg/server.py").write_text("from pkg import store, x\n")
    assert coupling.edited(packaged, ["app/pkg/server.py"]) == []


def test_one_folder_name_prints_the_measure_of_the_files_inside_it(packaged, monkeypatch, capsys):
    (packaged / "app/pkg/server.py").write_text("from pkg import store, x, y, z\n")
    monkeypatch.chdir(packaged)
    assert coupling.main(["app"]) == 0
    # run brings the server and all it reads (6), the server 5, each of the ring 3, the store and the package file 1.
    assert capsys.readouterr().out.splitlines() == [
        "files 7, links 8 (a tree has 6)",
        "CCD 22, balanced binary tree 17, NCCD 1.29",
        "cycle of 3: app/pkg/x.py app/pkg/y.py app/pkg/z.py",
        "reads more than three: app/pkg/server.py 4",
        "CCD drop from cutting one link (drop, link, reads behind it):",
        "    5  app/run.py -> app/pkg/server.py  (1)",
        "    3  app/pkg/x.py -> app/pkg/y.py  (1)",
        "    3  app/pkg/y.py -> app/pkg/z.py  (1)",
        "    3  app/pkg/z.py -> app/pkg/x.py  (1)",
        "    2  app/pkg/server.py -> app/pkg/store.py  (1)",
        "    0  app/pkg/server.py -> app/pkg/x.py  (1)",
        "    0  app/pkg/server.py -> app/pkg/y.py  (1)",
        "    0  app/pkg/server.py -> app/pkg/z.py  (1)"]
    assert coupling.main(["nowhere"]) == 2
    assert "no source files in top-level folder nowhere" in capsys.readouterr().err


def test_one_folder_report_prints_the_ccd_drop_from_cutting_one_link(packaged, monkeypatch, capsys):
    monkeypatch.chdir(packaged)
    assert coupling.main(["app"]) == 0
    lines = capsys.readouterr().out.splitlines()
    heading = lines.index("CCD drop from cutting one link (drop, link, reads behind it):")
    # The ring links each cost 3 alone; server -> store costs 2 (the run loses it too),
    # and run -> server costs 2; ties break on the link name, as in the repo-wide report.
    assert lines[heading:] == [
        "CCD drop from cutting one link (drop, link, reads behind it):",
        "    3  app/pkg/x.py -> app/pkg/y.py  (1)",
        "    3  app/pkg/y.py -> app/pkg/z.py  (1)",
        "    3  app/pkg/z.py -> app/pkg/x.py  (1)",
        "    2  app/pkg/server.py -> app/pkg/store.py  (1)",
        "    2  app/run.py -> app/pkg/server.py  (1)",
    ]


def test_the_first_commit_of_a_repo_has_nothing_to_compare_with(tmp_path, monkeypatch, capsys):
    subprocess.run(["git", "init", "-q", "--template=", "-b", "main", str(tmp_path)], check=True)
    edits = {"a/x.sh": '. "$REPO/b/y.sh"\n', "b/y.sh": '. "$REPO/a/x.sh"\n'}
    assert staged(tmp_path, edits, monkeypatch, capsys) == (0, [])


def against(root: Path, edits: dict[str, str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> tuple[int, list[str]]:
    for name, text in edits.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    monkeypatch.chdir(root)
    # The budget path is passed in (here a missing one, so no ceilings, as before); coupling names none.
    return coupling.main(["--against", "main", "--budget", str(root / "budget.toml")]), capsys.readouterr().out.splitlines()


def test_against_a_branch_gives_the_measure_on_both_sides_and_fails_a_new_loop(layered, monkeypatch, capsys):
    # The gate lists a whole-repo diff, and one on a WSL checkout of a Windows drive took 21 s, so it runs
    # with its own budget rather than the edit hook's 5 s.
    seen, plain = [], coupling.git

    def watched(root, *args, **kwargs):
        seen.append(coupling.GIT_TIMEOUT)
        return plain(root, *args, **kwargs)

    monkeypatch.setattr(coupling, "git", watched)
    # 7 folders: the root brings app and lib (3), app brings lib (2), the ring of three brings 3 each, lib and leaf 1.
    assert against(layered, {"app/extra.sh": "echo more\n"}, monkeypatch, capsys) == (0, ["CCD 16 -> 16, NCCD 0.94 -> 0.94"])
    status, lines = against(layered, {"lib/common.sh": '. "$REPO/app/run.sh"\n'}, monkeypatch, capsys)
    assert status == 1
    assert lines[0] == "CCD 16 -> 17, NCCD 0.94 -> 1.00"
    assert lines[1].startswith("lib/common.sh:1: loop lib now reads app, and app already reaches lib (app -> lib)")
    assert seen and set(seen) == {coupling.GATE_TIMEOUT}


def test_against_a_branch_fails_a_measure_over_the_passed_budget(layered, monkeypatch, capsys):
    # The ceilings come from the file --budget names: repo-wide 0.50 under the 0.94 measure, and the
    # app folder's own cap under its measure inside the folder (its runner reaches lib, outside it).
    (layered / "budget.toml").write_text("max_nccd = 0.50\n[nccd_folders]\napp = 0.10\n")
    monkeypatch.chdir(layered)
    assert coupling.main(["--against", "main", "--budget", "budget.toml"]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "CCD 16 -> 16, NCCD 0.94 -> 0.94"
    assert any(line.startswith("budget: NCCD repo: 0.94 > ceiling 0.5 in budget.toml") for line in lines)
    assert any(line.startswith("budget: NCCD app: ") and " > ceiling 0.1 in budget.toml" in line for line in lines)


def test_against_a_branch_fails_a_rise_that_comes_with_a_fourth_folder_and_passes_one_with_a_reason(layered, monkeypatch, capsys):
    wide = '. "$REPO/lib/common.sh"\ncat "$REPO/leaf/data.json" "$REPO/one/a.sh" "$REPO/two/b.sh"\n'
    status, lines = against(layered, {"app/run.sh": wide}, monkeypatch, capsys)
    assert status == 1 and lines[0].startswith("CCD 16 -> ") and "fan-out app now reads 4 folders" in lines[1]
    reasoned = wide.replace('"$REPO/two/b.sh"', '"$REPO/two/b.sh"  # link-ok: the installer of all four')
    assert against(layered, {"app/run.sh": reasoned}, monkeypatch, capsys)[0] == 0
