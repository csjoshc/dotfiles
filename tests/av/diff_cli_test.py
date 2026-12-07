"""`av diff` against a real repository: git's own output, under settings a user may have, through the
command to the page file it writes."""

import re
import subprocess
from pathlib import Path

import pytest

import av

# Two blank lines above the change, inside the hunk's context.
BEFORE = "one\n\ntwo\nthree\n\nfour\nfive\nsix\n"
AFTER = BEFORE.replace("five", "FIVE")
# The one changed line is line 7 on both sides.
CHANGED = [("del", "notes.txt:7 (old)"), ("add", "notes.txt:7")]


class Repo:
    """A repository holding notes.txt, committed as BEFORE and edited to AFTER, with the cwd inside it."""

    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
        self.root, self.monkeypatch, self.capsys = root, monkeypatch, capsys
        self.git("init", "-q", "-b", "main")
        (root / "notes.txt").write_text(BEFORE)
        self.git("add", "notes.txt")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "base")
        (root / "notes.txt").write_text(AFTER)
        monkeypatch.chdir(root)

    def git(self, *args: str) -> None:
        done = subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True, timeout=30)
        assert done.returncode == 0, done.stderr

    def diff(self, *argv: str) -> tuple[str, str]:
        """Run `av diff --no-open <argv>`: (stdout, stderr)."""
        self.monkeypatch.setattr("sys.argv", ["av", "diff", "--no-open", *argv])
        av.main()
        shown = self.capsys.readouterr()
        return shown.out, shown.err

    def changed_rows(self) -> list[tuple[str, str]]:
        """Each changed row of the page `av diff --no-open` wrote, as (add or del, where the row points).
        The page is the file named on stderr."""
        out, err = self.diff()
        assert out == "", "stdout is for the page URL, and nothing was opened"
        return re.findall(r'<tr class="(add|del)" data-at="([^"]*)">', self.page_of(err))

    def page_of(self, err: str) -> str:
        """The text of the page stderr named."""
        named = re.fullmatch(r"av: diff page (.+)\n", err)
        assert named, err
        return Path(named[1]).read_text()


@pytest.fixture()
def repo(tmp_path, monkeypatch, capsys):
    return Repo(tmp_path, monkeypatch, capsys)


def test_a_blank_context_line_git_prints_empty_does_not_shift_the_line_numbers(repo):
    # With this setting git writes a blank context line as an empty line, with no space in front.
    repo.git("config", "diff.suppressBlankEmpty", "true")
    assert repo.changed_rows() == CHANGED


@pytest.mark.slow
@pytest.mark.parametrize(
    "setting",
    [None, "diff.noprefix=true", "diff.mnemonicPrefix=true", "color.ui=always", "diff.external=echo"],
)
def test_each_row_points_at_the_files_own_line_whatever_git_is_set_to_print(repo, setting):
    # red-first: exempt preservation; the command had no test, and its output was already right under these
    if setting:
        repo.git("config", *setting.split("="))
    assert repo.changed_rows() == CHANGED


@pytest.mark.slow
def test_no_changes_is_one_line_on_stderr_and_no_page(repo, capsys):
    # red-first: exempt preservation; the command had no test
    (repo.root / "notes.txt").write_text(BEFORE)
    with pytest.raises(SystemExit) as stopped:
        repo.diff()
    assert stopped.value.code == 1
    shown = capsys.readouterr()
    assert shown.out == ""
    [line] = shown.err.splitlines()
    assert line.startswith("av: no changes for git diff")
    assert not (repo.root / ".agent-local").exists()


@pytest.mark.slow
def test_diff_page_is_written_atomically_with_mode_644(repo, monkeypatch):
    from avlib import atomic

    calls: list[tuple[Path, int]] = []
    real_write = atomic.write

    def spy_write(path: Path, data: bytes | str, mode: int = 0o600) -> None:
        calls.append((path, mode))
        real_write(path, data, mode)

    monkeypatch.setattr(atomic, "write", spy_write)
    assert repo.changed_rows() == CHANGED
    assert len(calls) == 1
    written_path, mode = calls[0]
    assert mode == 0o644
    assert (written_path.stat().st_mode & 0o777) == 0o644


@pytest.mark.slow
def test_cli_staged_via_builder(repo):
    (repo.root / "staged.txt").write_text("new\n")
    repo.git("add", "staged.txt")
    (repo.root / "loose.txt").write_text("loose\n")
    out, err = repo.diff("--", "--staged")
    assert out == ""
    rows = re.findall(r'<tr class="(add|del)" data-at="([^"]*)">', repo.page_of(err))
    # Only the index: the staged file, not the unstaged edit and not the untracked one.
    assert rows == [("add", "staged.txt:1")]
    html = repo.page_of(err)
    assert "notes.txt" not in html and "loose.txt" not in html


@pytest.mark.slow
def test_cli_plain_diff_includes_untracked_and_stamps_the_generation(repo):
    (repo.root / "loose.txt").write_text("loose\n")
    _, err = repo.diff()
    html = repo.page_of(err)
    assert "loose.txt" in html and ">loose<" in html and "Untracked:" in html
    assert re.search(r"generated \d{4}-\d\d-\d\d \d\d:\d\d", html)



@pytest.mark.slow
def test_cli_from_a_subdirectory_keeps_the_binary_asset(repo):
    png = b"\x89PNG\r\n\x1a\n\x00\x02"
    (repo.root / "sub").mkdir()
    (repo.root / "sub/pic.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x01")
    repo.git("add", "-A")
    repo.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "pic")
    (repo.root / "sub/pic.png").write_bytes(png)
    repo.monkeypatch.chdir(repo.root / "sub")
    _, err = repo.diff()
    html = repo.page_of(err)
    named = re.fullmatch(r"av: diff page (.+)\n", err)
    assert named, err
    page = Path(named[1])
    [asset] = page.parent.glob("*-asset-*")
    # git prints sub/pic.png from the repository's top; the asset is that file, not sub/sub/pic.png.
    assert asset.read_bytes() == png and f"asset/{asset.name}" in html
