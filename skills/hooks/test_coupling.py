"""coupling.py: what counts as a read in each language, the CCD arithmetic, and the report on a small repo.

The reader cases are short texts over a made-up tree; the report runs on a throwaway git repo.
"""

import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import coupling  # noqa: E402

TREE = ["Manifest", "cfg/managed.json", "suite/run.sh", "base/lib/packs.sh", "base/tools/cli.py",
        "term/lib/panes.lua", "term/suite/run.sh", "core/lease.py", "core/lib/packs.sh", "core/notify.sh"]
REPO = coupling.Checkout(Path("."), frozenset(TREE),
                         frozenset(d.as_posix() for p in TREE for d in Path(p).parents) - {"."},
                         {"cli": "base/tools/cli.py", "lease": "core/lease.py"})
# A balanced binary tree of seven: the root brings all 7, each of two branches 3, each of four leaves 1.
BINARY = {"a": {"b", "c"}, "b": {"d", "e"}, "c": {"f", "g"}}
RING = {"a": {"b"}, "b": {"c"}, "c": {"a"}}


@pytest.mark.pure
@pytest.mark.parametrize(("src", "text"), [
    ("a/x.py", 'run([sys.executable, REPO / "core" / "notify.sh"])'),
    ("a/x.py", 'SCRIPT = "core/notify.sh"'),
    ("a/x.sh", "link core/notify.sh \"$HOME/.local/bin/notify\""),
    ("a/x.lua", 'local argv = { PYTHON, "-B", REPO .. "/core/notify.sh" }'),
    ("a/x.ps1", "$script = Join-Path $RepoRoot 'core/notify.sh'"),
    ("a/x.ps1", '& bash "$linuxRepo\\core\\notify.sh"'),
    ("a/x.ts", 'const script = join(repo, "core/notify.sh")'),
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
    assert coupling.reads("import lease\n", "a/x.py", neighbour) == set()


@pytest.mark.pure
def test_a_test_or_an_eval_fixture_is_not_a_source():
    tests = ["core/tests/helper.py", "apps/evals/cases.json", "apps/run_test.py", "apps/test_run.py",
             "apps/edit.test.ts", "apps/test-support.ts", "apps/test.mjs"]
    assert [p for p in tests if not coupling.is_test(p)] == []
    assert [p for p in ("core/notify.sh", "apps/contest.py", "apps/latest/run.py") if coupling.is_test(p)] == []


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


@pytest.fixture(scope="module")
def repo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The root reads app and lib, app reads lib twice and lib reads app once; a test and a doc name paths too."""
    root = tmp_path_factory.mktemp("coupling") / "repo"
    files = {
        "bootstrap.sh": '. "$REPO/lib/common.sh"\npython3 "$REPO/app/main.py"\n',
        "app/main.py": 'import helper\nCONFIG = "lib/settings.json"\n',
        "app/tests/test_main.py": 'FIXTURE = "docs/guide.md"\n',
        "lib/helper.py": '"""Shared."""\n',
        "lib/common.sh": "# sourced by bootstrap.sh\n",
        "lib/settings.json": '{"hook": "app/main.py"}\n',
        "docs/guide.md": "Run app/main.py.\n",
    }
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    # No template: the machine's guard hooks have no place in a throwaway repo.
    subprocess.run(["git", "init", "-q", "--template=", "-b", "main", str(root)], check=True)
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(root)]
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "base"], check=True)
    return root


def test_crossings_are_the_reads_of_non_test_code_that_leave_their_folder(repo):
    assert coupling.crossings(coupling.checkout(repo)) == [
        ("app/main.py", "lib/helper.py"), ("app/main.py", "lib/settings.json"),
        ("bootstrap.sh", "app/main.py"), ("bootstrap.sh", "lib/common.sh"), ("lib/settings.json", "app/main.py")]


def test_the_report_gives_the_measure_and_the_cheapest_way_out_of_the_cycle(repo, monkeypatch, capsys):
    monkeypatch.chdir(repo / "app")
    assert coupling.main([]) == 0
    # ., app, docs and lib: the root brings 3, app and lib bring each other, docs stands alone.
    assert capsys.readouterr().out.splitlines()[:6] == [
        "folders 4, links 4 (a tree has 3)",
        "CCD 8, balanced binary tree 8, NCCD 1.05",
        "cycle of 2: app lib",
        "  out of it by moving 1 reads, for CCD 7 and NCCD 0.92; the links that point up this order:",
        "  app > lib",
        "    lib -> app  (1)"]


def test_two_folder_names_print_the_reads_behind_their_link(repo, monkeypatch, capsys):
    monkeypatch.chdir(repo)
    assert coupling.main(["app", "lib"]) == 0
    assert capsys.readouterr().out == "app/main.py -> lib/helper.py\napp/main.py -> lib/settings.json\n"


def test_outside_a_git_checkout_the_report_says_so(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    assert coupling.main([]) == 2
    assert "not inside a git checkout" in capsys.readouterr().err
