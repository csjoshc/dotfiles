"""edit_check.py hook mode: lint findings on the lines an agent just changed."""
# ruff: noqa: F401, F811 - fixtures are imported for pytest to discover, and a test may shadow one

from edit_check_support import (
    Path,
    cli,
    committed,
    edit_check,
    git,
    moved_repo,
    pytest,
    repo,
    staged_change,
    subprocess,
)


def test_bare_scan_on_unchanged_line_passes_staged(repo: Path) -> None:
    # red-first: exempt no scan runs at base either; this fails if staged mode ever flags unchanged lines
    path = committed(repo, "scan_committed.py",
                     "import subprocess\nsubprocess.run(['git', 'ls-files'], check=True)\n")
    path.write_text("import subprocess\nsubprocess.run(['git', 'ls-files'], check=True)\ny = 2\n")
    git(repo, "add", "scan_committed.py")
    assert cli("--staged", path) == (0, "")

def test_staged_repo_rooted_iterdir_in_test_file_refused(repo: Path) -> None:
    path = staged_change(repo, "tests/scan_iter_test.py", "x = 1\n",
                         "from pathlib import Path\nREPO = Path('.')\nfound = list(REPO.iterdir())\n")
    code, output = cli("--staged", path)
    assert code == 1
    assert "tests/scan_iter_test.py:3: SCAN" in output and "iterdir" in output

def test_staged_repo_rooted_listdir_scandir_and_glob_in_test_files_refused(repo: Path) -> None:
    cases = [
        ("tests/scan_listdir_test.py", "import os\nREPO = object()\nfound = os.listdir(REPO / 'tests')\n",
         "listdir"),
        ("tests/scan_scandir_test.py", "from os import scandir\nfrom pathlib import Path\nROOT = Path('.')\nfound = list(scandir(ROOT / 'tests'))\n",
         "scandir"),
        ("tests/scan_glob1_test.py", "from pathlib import Path\nROOT = Path('.')\nfound = list(ROOT.glob('*.toml'))\n",
         "glob"),
        ("harness/tests/scan_iter_test.py", "from pathlib import Path\nREPO = Path('.')\nfound = list(REPO.iterdir())\n",
         "iterdir"),
        ("skills/test_scan_glob.py", "from pathlib import Path\nROOT = Path('.')\nfound = list(ROOT.glob('*.py'))\n",
         "glob"),
    ]
    for rel, after, idiom in cases:
        path = staged_change(repo, rel, "x = 1\n", after)
        code, output = cli("--staged", path)
        assert code == 1 and " SCAN " in output and idiom in output, (rel, output)

def test_staged_file_chain_and_lowercase_alias_receivers_refused(repo: Path) -> None:
    path = staged_change(repo, "tests/scan_file_iter_test.py", "x = 1\n",
                         "from pathlib import Path\nfound = list(Path(__file__).parent.iterdir())\n")
    code, output = cli("--staged", path)
    assert code == 1 and "tests/scan_file_iter_test.py:2: SCAN" in output
    path = staged_change(repo, "tests/scan_alias_iter_test.py", "x = 1\n",
                         "from pathlib import Path\nREPO = Path('.')\nmine = REPO / 'tests'\nfound = list(mine.iterdir())\n")
    code, output = cli("--staged", path)
    assert code == 1 and "tests/scan_alias_iter_test.py:4: SCAN" in output

def test_staged_fixture_enumeration_in_test_file_passes(repo: Path) -> None:
    # tmp_path receivers are lowercase fixture names, not repo-rooted: identical idioms pass.
    path = staged_change(repo, "tests/scan_tmp_test.py", "x = 1\n",
                         "def test_listing(tmp_path):\n"
                         "    assert list(tmp_path.iterdir()) == []\n"
                         "    assert list(tmp_path.glob('*.txt')) == []\n")
    assert cli("--staged", path) == (0, "")

def test_staged_module_glob_with_rooted_pattern_in_test_file_refused(repo: Path) -> None:
    cases = [
        ("tests/scan_modglob_test.py", "import glob\nfrom pathlib import Path\nROOT = Path('.')\nfound = glob.glob(ROOT + '/*.toml')\n",
         "glob"),
        ("tests/scan_strglob_test.py", "import glob\nfrom pathlib import Path\nROOT = Path('.')\nfound = glob.glob(str(ROOT / '*.toml'))\n",
         "glob"),
        ("tests/scan_kwlistdir_test.py", "import os\nfrom pathlib import Path\nREPO = Path('.')\nfound = os.listdir(path=REPO / 'tests')\n",
         "listdir"),
        ("tests/scan_rootdir_test.py", "import glob\nfrom pathlib import Path\nROOT = Path('.')\nfound = glob.glob('*.toml', root_dir=ROOT)\n",
         "glob"),
        ("tests/scan_irootdir_test.py", "import glob\nfrom pathlib import Path\nROOT = Path('.')\nfound = list(glob.iglob('*.toml', root_dir=ROOT))\n",
         "glob"),
    ]
    for rel, after, idiom in cases:
        path = staged_change(repo, rel, "x = 1\n", after)
        code, output = cli("--staged", path)
        assert code == 1 and " SCAN " in output and idiom in output, (rel, output)

def test_staged_module_glob_with_tmp_path_pattern_passes(repo: Path) -> None:
    path = staged_change(repo, "tests/scan_tmpglob_test.py", "x = 1\n",
                         "import glob\ndef test_listing(tmp_path):\n"
                         "    assert glob.glob(str(tmp_path / '*.toml')) == []\n")
    assert cli("--staged", path) == (0, "")
    path = staged_change(repo, "tests/scan_tmprootdir_test.py", "x = 1\n",
                         "import glob\ndef test_listing(tmp_path):\n"
                         "    assert glob.glob('*.toml', root_dir=tmp_path) == []\n")
    assert cli("--staged", path) == (0, "")

def test_staged_repo_rooted_iterdir_with_scan_ok_passes(repo: Path) -> None:
    path = staged_change(repo, "tests/scan_iter_ok_test.py", "from pathlib import Path\nREPO = Path('.')\n",
                         "from pathlib import Path\nREPO = Path('.')\n"
                         "found = list(REPO.iterdir())  # scan-ok: enumerate the checkout on purpose\n")
    assert cli("--staged", path) == (0, "")

def test_staged_repo_rooted_iterdir_outside_test_files_passes(repo: Path) -> None:
    # The enumeration rule is scoped to test files; the same idiom elsewhere is untouched by it.
    path = staged_change(repo, "scan_plain_iter.py", "x = 1\n",
                         "from pathlib import Path\nREPO = Path('.')\nfound = list(REPO.iterdir())\n")
    assert cli("--staged", path) == (0, "")
    path = staged_change(repo, "skills/helper_iter.py", "x = 1\n",
                         "from pathlib import Path\nREPO = Path('.')\nfound = list(REPO.iterdir())\n")
    assert cli("--staged", path) == (0, "")

def test_repo_rooted_iterdir_on_unchanged_line_passes_staged(repo: Path) -> None:
    # red-first: exempt no scan runs at base either; this fails if staged mode ever flags unchanged lines
    path = committed(repo, "tests/scan_kept_iter_test.py",
                     "from pathlib import Path\nREPO = Path('.')\nfound = list(REPO.iterdir())\n")
    path.write_text("from pathlib import Path\nREPO = Path('.')\nfound = list(REPO.iterdir())\ny = 2\n")
    git(repo, "add", "tests/scan_kept_iter_test.py")
    assert cli("--staged", path) == (0, "")

def test_staged_rename_flags_a_stale_glob_over_the_moved_dir(tmp_path: Path) -> None:
    path = moved_repo(tmp_path, {"run.sh": '#!/bin/sh\nfor s in "$REPO"/oldlib/*.sh; do echo "$s"; done\n'}) / "run.sh"
    code, output = cli("--staged", "--moved-only", path)
    assert code == 1
    assert "run.sh:2: STALE-PATH" in output and "oldlib/tool.sh" in output and "lib/tool.sh" in output

    path.write_text('#!/bin/sh\nfor s in "$REPO"/lib/*.sh; do echo "$s"; done\n')
    git(path.parent, "add", "run.sh")
    assert cli("--staged", "--moved-only", path) == (0, "")

def test_staged_rename_flags_stale_loop_var_and_split_join(tmp_path: Path) -> None:
    root = moved_repo(tmp_path, {
        "loop.sh": '#!/bin/sh\nfor name in "$REPO"/oldlib/$tool; do echo "$name"; done\n',
        "join.py": 'from pathlib import Path\nTOOL = Path("oldlib") / "tool.sh"\n',
    })
    code, output = cli("--staged", "--moved-only", root / "loop.sh")
    assert code == 1
    assert "loop.sh:2: STALE-PATH" in output
    assert "join.py:2: STALE-PATH" in output

def test_staged_rename_flags_os_path_join_spellings(tmp_path: Path) -> None:
    root = moved_repo(tmp_path, {
        "join.py": "import os\nTOOL = os.path.join('oldlib', 'tool.sh')\n",
        "nested.py": "import os\nTOOL = os.path.join(os.path.join('oldlib', 'sub'), 'tool.sh')\n",
    })
    code, output = cli("--staged", "--moved-only", root / "join.py")
    assert code == 1
    assert "join.py:2: STALE-PATH" in output and "nested.py:2: STALE-PATH" in output

def test_staged_rename_flags_a_symlink_to_the_old_path(tmp_path: Path) -> None:
    root = moved_repo(tmp_path, {})
    link = root / "link.sh"
    link.symlink_to("oldlib/tool.sh")
    git(root, "add", "link.sh")
    code, output = cli("--staged", "--moved-only", link)
    assert code == 1
    assert "link.sh:1: STALE-PATH" in output and "oldlib/tool.sh" in output

    link.unlink()
    link.symlink_to("lib/tool.sh")
    git(root, "add", "link.sh")
    assert cli("--staged", "--moved-only", link) == (0, "")

def test_a_clean_rename_with_updated_refs_passes(tmp_path: Path) -> None:
    root = moved_repo(tmp_path, {"run.sh": '#!/bin/sh\n. "$REPO/lib/tool.sh"\n'})
    # The moved file may still name its old home; only other files' references are stale.
    (root / "lib/tool.sh").write_text("#!/bin/sh\n# moved from oldlib/tool.sh\necho tool\n")
    git(root, "add", "-A")
    assert cli("--staged", "--moved-only", root / "run.sh") == (0, "")
    assert cli("--base", "HEAD", "--moved-only", root / "run.sh") == (0, "")

def test_a_dated_record_naming_the_old_path_passes(tmp_path: Path) -> None:
    root = moved_repo(tmp_path, {"docs/decisions/record.md": "# Record\n\nKept `oldlib/tool.sh` as it was then.\n"})
    assert cli("--staged", "--moved-only", root / "docs/decisions/record.md") == (0, "")

def test_moved_sweep_with_a_bad_base_fails_closed(tmp_path: Path,
                                                  capsys: pytest.CaptureFixture[str]) -> None:
    path = moved_repo(tmp_path, {"run.sh": '#!/bin/sh\n. "$REPO/oldlib/tool.sh"\n'}) / "run.sh"
    code, output = cli("--base", "no-such-ref-xyz", "--moved-only", path)
    err = capsys.readouterr().err
    assert code == 1 and output == ""
    assert "no-such-ref-xyz" in err and "git diff" in err

def test_moved_sweep_with_a_failed_ls_files_fails_closed(tmp_path: Path,
                                                         capsys: pytest.CaptureFixture[str],
                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    path = moved_repo(tmp_path, {"run.sh": '#!/bin/sh\n. "$REPO/oldlib/tool.sh"\n'}) / "run.sh"
    real_git = edit_check._git

    def broken_ls_files(cwd, *args):
        if args[:1] == ("ls-files",):
            return subprocess.CompletedProcess(args=list(args), returncode=1, stdout="",
                                               stderr="fatal: ls-files boom\n")
        return real_git(cwd, *args)

    monkeypatch.setattr(edit_check, "_git", broken_ls_files)
    code, output = cli("--staged", "--moved-only", path)
    err = capsys.readouterr().err
    assert code == 1 and output == ""
    assert "git ls-files" in err and "ls-files boom" in err
