"""What reads.py takes as a read, in each language: a path the code anchors, and never one a sentence mentions.

The sources are short texts over a small made-up tree, so the checks hold while the repo's own links move.
"""

from pathlib import Path

import pytest
import reads

TREE = ["Brewfile", "harness/managed.json", "tests/run.sh", "utils/lib/packs.sh", "utils/tools/dt.py",
        "wezterm/lib/panes.lua", "wezterm/tests/run.sh", "wsl/lib/packs.sh", "wsl/notify.sh"]


@pytest.fixture
def tree(monkeypatch):
    monkeypatch.setattr(reads, "FILES", set(TREE))
    monkeypatch.setattr(reads, "DIRS", {d.as_posix() for p in TREE for d in Path(p).parents} - {"."})


@pytest.mark.pure
@pytest.mark.parametrize(("src", "text"), [
    ("a/x.py", 'run([sys.executable, REPO / "wsl" / "notify.sh"])'),
    ("a/x.py", 'SCRIPT = "wsl/notify.sh"'),
    ("a/x.sh", "link wsl/notify.sh \"$HOME/.local/bin/notify\""),
    ("a/x.lua", 'local argv = { PYTHON, "-B", REPO .. "/wsl/notify.sh" }'),
    ("a/x.ps1", "$script = Join-Path $RepoRoot 'wsl/notify.sh'"),
    ("a/x.ps1", '& bash "$linuxRepo\\wsl\\notify.sh"'),
    ("a/x.ts", 'const script = join(repo, "wsl/notify.sh")'),
    ("a/x.zsh", "_notify=${${(%):-%x}:A:h:h}/wsl/notify.sh"),
    ("a/x.json", '{"check": ["bash", "wsl/notify.sh"], "command": "pwsh -File \\"{checkout}\\\\wsl\\\\notify.sh\\""}'),
    ("a/x.yaml", "entry: bash wsl/notify.sh"),
    ("a/x.toml", 'files = ["wsl/notify.sh"]'),
    ("a/x.conf", "run-shell '#{d:current_file}/../wsl/notify.sh'"),
    ("a/hook", "#!/bin/sh\nexec \"$root/wsl/notify.sh\"\n"),
    ("a/zshrc", "source $DOTFILES/wsl/notify.sh"),
])
def test_a_path_the_code_anchors_is_a_read_in_every_language(tree, src, text):
    assert reads.anchored(text, src) == {"wsl/notify.sh"}


@pytest.mark.pure
@pytest.mark.parametrize(("src", "text"), [
    ("a/x.py", 'sys.exit("cannot run wsl/notify.sh here")'),
    ("a/x.py", '"""Wraps wsl/notify.sh."""\nimport os\n'),
    ("a/x.sh", 'echo "notify: see wsl/notify.sh for the events"'),
    ("a/x.sh", "run_it  # the same events as wsl/notify.sh"),
    ("a/x.lua", "-- wsl/notify.sh writes the record this reads\nlocal M = {}"),
    ("a/x.ps1", "<# The Windows side of\n   wsl/notify.sh #>\n$x = 1"),
    ("a/x.ts", "/* linked by\n * wsl/notify.sh */\nexport const x = 1 // see wsl/notify.sh"),
    ("a/x.json", '{"_why": "wsl/notify.sh reads the port from here, so both agree"}'),
    ("a/x.md", "Run `wsl/notify.sh` by hand."),
    ("a/notes", "wsl/notify.sh"),
])
def test_a_path_in_a_sentence_a_comment_or_prose_is_not_a_read(tree, src, text):
    assert reads.anchored(text, src) == set()


@pytest.mark.pure
@pytest.mark.parametrize(("src", "text", "path"), [
    ("wsl/lib/packs.sh", '. "${BASH_SOURCE[0]%/*}/../../utils/lib/packs.sh"', "utils/lib/packs.sh"),
    ("wezterm/install.ps1", "Get-Content (Join-Path $here '..\\harness\\managed.json')", "harness/managed.json"),
    # The config dir this is joined to holds a link to wezterm/lib, so the path climbs out to the checkout.
    ("wezterm/lib/panes.lua", 'local lease = wezterm.config_dir .. "/lib/../../wsl/notify.sh"', "wsl/notify.sh"),
    ("wezterm/lib/panes.lua", 'local suite = here .. "/../tests/run.sh"', "wezterm/tests/run.sh"),
    ("wezterm/install.sh", 'echo "$HERE/../wsl/${1#lib/}"', "wsl"),
])
def test_a_path_with_dots_resolves_from_the_source_then_from_the_checkout(tree, src, text, path):
    assert reads.anchored(text, src) == {path}


@pytest.mark.pure
def test_a_glob_or_a_trailing_slash_reads_the_directory_it_names(tree):
    assert reads.anchored('{"owns": ["utils/tools/**", "wsl/lib/", "wsl/*.sh", "*.md"]}', "a/x.json") == {"utils/tools", "wsl/lib"}
    assert reads.anchored("for script in wsl/lib/*.sh; do . \"$script\"; done", "a/x.sh") == {"wsl/lib"}


@pytest.mark.pure
def test_a_root_level_file_or_a_one_word_dir_needs_the_checkout_before_it(tree):
    assert reads.anchored('brew bundle --file "$REPO/Brewfile"', "a/x.sh") == {"Brewfile"}
    assert reads.anchored('cp Brewfile "$HOME/Brewfile"; cd wsl; ls "$tmp/harness"', "a/x.sh") == set()
    assert reads.anchored('BREW = REPO / "Brewfile"\nHOME_COPY = home / "Brewfile"\nNAME = "Brewfile"', "a/x.py") == {"Brewfile"}


@pytest.mark.pure
def test_a_test_or_an_eval_fixture_is_not_a_source():
    tests = ["wsl/tests/test_x.py", "tests/repo/reads.py", "skills/hooks/adapters/omp/edit-check.test.ts",
             "skills/hooks/adapters/test-support.ts", "wezterm/opencode/test.mjs", "skills/tdd/evals/evals.json"]
    assert [p for p in tests if not reads.is_test(p)] == []
    assert [p for p in ("wsl/notify.sh", "utils/tools/syntax_check.py", "skills/tdd/scripts/red_first.py") if reads.is_test(p)] == []


@pytest.mark.pure
def test_every_crossing_is_by_non_test_code_and_leaves_its_folder():
    found = reads.crossings()
    assert found, "the reader found nothing"
    assert [src for src, _ in found if reads.is_test(src)] == []
    assert [(src, path) for src, path in found if reads.folder(src) == reads.folder(path)] == []
    assert [path for _, path in found if path.rstrip("/") not in reads.FILES | reads.DIRS] == []
