"""`av diff`: reading git's unified diff, building it from a worktree and writing it as a page.

The parser and page tests are pure; the builder tests run git in a fixture repository, never in the
checkout, so a conflict or a binary is made and thrown away.
"""

import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from avlib import diff, doc_css

PALETTE = Path(__file__).resolve().parents[2] / "theme/palette.json"

TWO_HUNKS = """\
diff --git a/app.py b/app.py
index 1111111..2222222 100644
--- a/app.py
+++ b/app.py
@@ -3,3 +3,4 @@ def main():
 keep
-gone
+new one
+new two
@@ -40,2 +41,2 @@ def tail():
 same
-last
\\ No newline at end of file
+last
"""


def lines(f):
    return [(line.kind, line.old, line.new, line.text) for h in f.hunks for line in h.lines]


@pytest.mark.pure
def test_each_line_is_numbered_on_its_side_across_hunks():
    [f] = diff.parse(TWO_HUNKS)
    assert f.path == "app.py" and f.status == "modified"
    assert lines(f) == [
        ("ctx", 3, 3, "keep"),
        ("del", 4, None, "gone"),
        ("add", None, 4, "new one"),
        ("add", None, 5, "new two"),
        # The second hunk starts where its header says, not where the first one left off.
        ("ctx", 40, 41, "same"),
        ("del", 41, None, "last"),
        # Git's no-newline marker is not a line of the file: the next line keeps its number.
        ("meta", None, None, "No newline at end of file"),
        ("add", None, 42, "last"),
    ]
    assert (f.count("add"), f.count("del")) == (3, 2)


@pytest.mark.pure
def test_added_deleted_renamed_and_binary_files_name_the_path_that_exists():
    text = """\
diff --git a/new file.txt b/new file.txt
new file mode 100644
--- /dev/null
+++ b/new file.txt\t
@@ -0,0 +1 @@
+hello
diff --git a/old.txt b/old.txt
deleted file mode 100644
--- a/old.txt
+++ /dev/null
@@ -1 +0,0 @@
-bye
diff --git a/src/a.py b/lib/a.py
similarity index 100%
rename from src/a.py
rename to lib/a.py
diff --git a/logo.png b/logo.png
Binary files a/logo.png and b/logo.png differ
"""
    added, deleted, renamed, binary = diff.parse(text)
    # A name with a space: git ends its +++ line with a tab, which is not part of the name.
    assert (added.status, added.path) == ("added", "new file.txt")
    assert lines(added) == [("add", None, 1, "hello")]
    assert (deleted.status, deleted.path) == ("deleted", "old.txt")
    assert lines(deleted) == [("del", 1, None, "bye")]
    assert (renamed.status, renamed.old, renamed.path, renamed.hunks) == ("renamed", "src/a.py", "lib/a.py", [])
    assert (binary.binary, binary.path, binary.hunks) == (True, "logo.png", [])


@pytest.mark.pure
def test_copied_and_git_binary_patch_files():
    text = """\
diff --git a/src/a.py b/lib/a.py
similarity index 100%
copy from src/a.py
copy to lib/a.py
diff --git a/logo.png b/logo.png
GIT binary patch
literal 0
"""
    copied, binary = diff.parse(text)
    assert (copied.status, copied.old, copied.path, copied.hunks) == ("copied", "src/a.py", "lib/a.py", [])
    assert (binary.binary, binary.path, binary.hunks) == (True, "logo.png", [])


@pytest.mark.pure
def test_a_name_holding_b_slash_is_read_whole():
    [f] = diff.parse("diff --git a/x b/y.txt b/x b/y.txt\nold mode 100644\nnew mode 100755\n")
    assert (f.old, f.new, f.status) == ("x b/y.txt", "x b/y.txt", "mode changed")


@pytest.mark.pure
def test_c_quoted_names_are_read_back():
    text = (
        'diff --git "a/tab\\tname.txt" "b/tab\\tname.txt"\n'
        '--- "a/tab\\tname.txt"\n'
        '+++ "b/tab\\tname.txt"\n'
        "@@ -1 +1 @@\n-a\n+b\n"
        'diff --git a/old "b/ren\\tamed.txt"\n'
        "similarity index 100%\n"
        'rename from old\nrename to "ren\\tamed.txt"\n'
    )
    changed, renamed = diff.parse(text)
    assert changed.path == "tab\tname.txt"
    assert (renamed.old, renamed.new) == ("old", "ren\tamed.txt")


@pytest.mark.pure
def test_the_page_escapes_code_and_marks_where_each_row_points():
    text = """\
diff --git a/<b>.html b/<b>.html
--- a/<b>.html
+++ b/<b>.html
@@ -7 +7 @@
-<script>alert(1)</script>
+<p>&amp;</p>
"""
    html = diff.page(diff.parse(text), "git diff", "repo on main")
    # Code from the diff is shown, never run or parsed as markup.
    assert "<script>alert" not in html and "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "&lt;p&gt;&amp;amp;&lt;/p&gt;" in html and "<b>.html" not in html
    assert 'data-at="&lt;b&gt;.html:7 (old)"' in html
    assert 'data-at="&lt;b&gt;.html:7"' in html


@pytest.mark.pure
def test_the_same_arguments_rewrite_one_page_and_others_get_their_own():
    top = Path("/repo")
    assert diff.page_path(top, []) == top / ".agent-local/av/diff-worktree.html"
    assert diff.page_path(top, ["main..."]) == diff.page_path(top, ["main..."])
    assert diff.page_path(top, ["main..."]) != diff.page_path(top, ["main.."])
    assert diff.page_path(top, ["--staged"]) != diff.page_path(top, [])


def block_after(css: str, head: str) -> str:
    """What is between the braces of the first block of a stylesheet that follows `head`."""
    start = css.index("{", css.index(head))
    depth = 0
    for at in range(start, len(css)):
        depth += {"{": 1, "}": -1}.get(css[at], 0)
        if depth == 0:
            return css[start + 1 : at]
    raise AssertionError(f"the block after {head!r} never closes")


@pytest.mark.pure
def test_a_palette_missing_its_roles_is_an_error_not_a_second_set_of_colours(monkeypatch):
    # The tokens are embedded in doc_css now, so the unreadable palette is a table lacking its roles.
    monkeypatch.setattr(doc_css, "TOKYO_NIGHT", {})
    with pytest.raises(KeyError):
        doc_css.colour_variables()


@pytest.mark.pure
def test_the_diff_page_brings_its_own_palette_colours():
    html = diff.page(diff.parse(TWO_HUNKS), "git diff", "repo on main")
    [css] = re.findall(r"<style>(.*?)</style>", html, re.DOTALL)
    used = set(re.findall(r"var\((--[\w-]+)\)", css))
    # The page is drawn in variables: its ground, its text, and the green and red of a diff among them.
    assert {"--bg", "--fg", "--ok", "--err"} <= used
    # The page runs in a frame, where no stylesheet of av's shell reaches: what it uses, it defines itself,
    # once for dark and once under the light scheme. The light ones come a second time after that, for a
    # page whose theme toggle says light.
    light_css = block_after(css, "@media (prefers-color-scheme: light)")
    dark = dict(re.findall(r"(--[\w-]+):\s*([^;}]+)", css.split("@media (prefers-color-scheme: light)")[0]))
    light = dict(re.findall(r"(--[\w-]+):\s*([^;}]+)", light_css))
    palette = json.loads(PALETTE.read_text())
    night, day = set(palette["tokyo_night"].values()), set(palette["tokyo_night_day"].values())
    # Three variables carry a weight and a scale for secondary text, not a colour; every colour
    # the page uses is still a palette colour, by name.
    # red-first: exempt holds every colour variable to the palette, true before and after
    colours = used - {"--text-weight", "--quiet-weight", "--quiet-scale"}
    assert {name: dark.get(name) for name in colours if dark.get(name) not in night} == {}
    assert {name: light.get(name) for name in colours if light.get(name) not in day} == {}
    assert "av-panel" not in html, "the panel is in the shell, and no rule of the page is about it"


# --- the builder, over fixture repositories ---------------------------------------------------------


class Repo:
    """A git repository under a temporary directory, with its own author and nothing of the caller's."""

    def __init__(self, root: Path):
        self.root = root
        root.mkdir(parents=True)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")

    def git(self, *args: str, input: str | None = None) -> subprocess.CompletedProcess:
        done = subprocess.run(
            ["git", *args], cwd=self.root, capture_output=True, text=True, timeout=30, input=input
        )
        assert done.returncode == 0, done.stderr
        return done

    def write(self, name: str, data: str | bytes) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data.encode() if isinstance(data, str) else data)

    def commit(self, said: str = "base") -> None:
        self.git("add", "-A")
        self.git("commit", "-qm", said)


@pytest.fixture()
def repo(tmp_path) -> Repo:
    return Repo(tmp_path / "repo")


def built(
    repo: Repo,
    tmp_path: Path,
    git_args: tuple[str, ...] = (),
    merge_base: str | None = None,
    untracked: bool = False,
    worktree: Path | None = None,
) -> diff.Built:
    """Build the diff of the fixture repo into a page outside it, with what the test asks for."""
    request = diff.Request(
        worktree=worktree or repo.root,
        root=repo.root,
        page=tmp_path / "out" / "diff.html",
        title="git diff",
        subject="repo on main",
        git_args=git_args,
        merge_base=merge_base,
        untracked=untracked,
    )
    return diff.build(request)


def test_builder_untracked_and_generation_stamp(repo, tmp_path):
    repo.write("tracked.txt", "one\n")
    repo.commit()
    repo.write("tracked.txt", "two\n")
    repo.write("new.txt", "fresh\n")
    made = built(repo, tmp_path, untracked=True)
    html = made.page.read_text()
    # The tracked change and the untracked file, the second under its own banner and section.
    assert "tracked.txt" in html and "new.txt" in html and ">fresh<" in html
    assert html.index("Untracked:") < html.index(">fresh<")
    # The subtitle stamps the generation: when, and the two SHAs it was read from.
    assert re.search(r"generated \d{4}-\d\d-\d\d \d\d:\d\d", html)
    head = repo.git("rev-parse", "HEAD").stdout.strip()
    assert f"HEAD {head[:7]}" in html and f"base {head[:7]}" in html
    assert made.head == head and made.base == head


def test_builder_refuses_combined_diff(repo, tmp_path):
    repo.write("conflict.txt", "one\n")
    repo.commit()
    base = repo.git("rev-parse", "HEAD:conflict.txt").stdout.strip()
    ours = repo.git("hash-object", "-w", "--stdin", input="ours\n").stdout.strip()
    theirs = repo.git("hash-object", "-w", "--stdin", input="theirs\n").stdout.strip()
    stages = f"100644 {base} 1\tconflict.txt\n100644 {ours} 2\tconflict.txt\n100644 {theirs} 3\tconflict.txt\n"
    repo.git("update-index", "--index-info", input=stages)
    repo.write("conflict.txt", "one\n")
    with pytest.raises(diff.Error, match="combined diff"):
        built(repo, tmp_path)
    assert not (tmp_path / "out" / "diff.html").exists()


def test_builder_quoted_paths_and_binary(repo, tmp_path):
    odd = 'quo"te\tname.txt'
    repo.write(odd, "one\n")
    repo.write("pic.png", b"\x89PNG\r\n\x1a\n\x00\x01")
    repo.commit()
    repo.write(odd, "two\n")
    png = b"\x89PNG\r\n\x1a\n\x00\x02"
    repo.write("pic.png", png)
    made = built(repo, tmp_path)
    assert odd in [f.path for f in made.files]
    [pic] = [f for f in made.files if f.path == "pic.png"]
    # A binary is named by kind and size, and copied beside the page for the link to serve.
    assert pic.binary and pic.kind == "image/png" and pic.size == len(png)
    assert pic.asset and (made.page.parent / pic.asset).read_bytes() == png
    html = made.page.read_text()
    assert "binary image/png" in html and f"asset/{pic.asset}" in html
    assert f"{len(png)} bytes" in html


def test_builder_shows_a_rename_as_one_file(repo, tmp_path):
    repo.write("old name.txt", "one\n")
    repo.commit()
    repo.git("mv", "old name.txt", "new name.txt")
    [f] = built(repo, tmp_path, git_args=("--staged",)).files
    assert (f.status, f.old, f.path) == ("renamed", "old name.txt", "new name.txt")


def test_builder_budgets_an_oversized_diff(repo, tmp_path):
    repo.write("big.txt", "line\n" * (diff.LINES_CAP + 50))
    repo.commit()
    repo.write("big.txt", "changed\n" * (diff.LINES_CAP + 50))
    made = built(repo, tmp_path)
    [f] = made.files
    shown = sum(len(h.lines) for h in f.hunks)
    assert shown == diff.LINES_CAP and f.truncated > 0
    assert "over this page's budget" in made.page.read_text()


def test_a_file_fully_cut_by_the_budget_says_so(repo, tmp_path):
    # The first file takes the whole budget, so the second keeps no line: it must not read as unchanged.
    repo.write("first.txt", "line\n" * diff.LINES_CAP)
    repo.write("second.txt", "line\n")
    repo.commit()
    repo.write("first.txt", "changed\n" * diff.LINES_CAP)
    repo.write("second.txt", "changed\n")
    made = built(repo, tmp_path)
    second = next(f for f in made.files if f.path == "second.txt")
    assert second.hunks == [] and second.truncated
    section = made.page.read_text().split('id="f1"')[1].split("</details>")[0]
    assert "over this page's budget" in section and "no lines changed" not in section


def test_builder_cuts_one_enormous_line(repo, tmp_path):
    long_line = "x" * (diff.LINE_CAP + 100)
    repo.write("long.txt", long_line + "\n")
    repo.commit()
    repo.write("long.txt", "short\n")
    html = built(repo, tmp_path).page.read_text()
    assert long_line not in html and long_line[: diff.LINE_CAP] + "…" in html


def test_builder_limits_both_sides_to_the_pathspec(repo, tmp_path):
    repo.write("dir/a.txt", "a\n")
    repo.write("dir/b.txt", "b\n")
    repo.write("top.txt", "t\n")
    repo.commit()
    repo.write("dir/a.txt", "A\n")
    repo.write("dir/b.txt", "B\n")
    repo.write("dir/new.txt", "new\n")
    repo.write("top.txt", "T\n")
    made = built(repo, tmp_path, git_args=("--", "dir"), untracked=True)
    assert sorted(f.path for f in made.files) == ["dir/a.txt", "dir/b.txt", "dir/new.txt"]


def test_builder_against_a_merge_base_reads_the_branch_and_its_uncommitted_work(repo, tmp_path):
    repo.write("app.py", "one\n")
    repo.commit()
    repo.git("switch", "-qc", "task")
    repo.write("app.py", "two\n")
    repo.commit("committed")
    repo.write("app.py", "three\n")
    repo.write("extra.py", "extra\n")
    made = built(repo, tmp_path, merge_base="main", untracked=True)
    html = made.page.read_text()
    assert ">three<" in html and ">extra<" in html
    # The base is the merge base, which is main here, and the title says what the page compares.
    main = repo.git("rev-parse", "main").stdout.strip()
    assert made.base == main and f"base {main[:7]}" in html


def test_builder_resolves_a_binary_from_a_subdirectory(repo, tmp_path, monkeypatch):
    png = b"\x89PNG\r\n\x1a\n\x00\x02"
    repo.write("sub/pic.png", b"\x89PNG\r\n\x1a\n\x00\x01")
    repo.write("sub/notes.txt", "one\n")
    repo.commit()
    repo.write("sub/pic.png", png)
    repo.write("sub/notes.txt", "two\n")
    monkeypatch.chdir(repo.root / "sub")
    made = built(repo, tmp_path, worktree=Path.cwd())
    # git prints paths from the repository's top, so the binary is found there, not under the cwd.
    [pic] = [f for f in made.files if f.path == "sub/pic.png"]
    assert pic.binary and pic.kind == "image/png" and pic.size == len(png)
    assert pic.asset and (made.page.parent / pic.asset).read_bytes() == png


def test_a_binary_section_reads_its_size_and_never_a_symlink(repo, tmp_path):
    repo.write("pic.png", b"\x89PNG\r\n\x1a\n\x00\x01")
    repo.write("secret.bin", b"\x00\x01secret")
    repo.commit()
    (repo.root / "pic.png").unlink()
    (repo.root / "pic.png").symlink_to("secret.bin")
    made = built(repo, tmp_path)
    [pic] = [f for f in made.files if f.binary]
    # Whatever holds the path now is not the file the diff removed: it is named, never copied.
    assert pic.status == "deleted" and pic.size is None and pic.asset == ""
    assert not list(made.page.parent.glob("*-asset-*"))


def test_binary_reads_no_more_than_the_asset_cap(tmp_path, monkeypatch):
    big = tmp_path / "big.bin"
    big.write_bytes(b"\x00" * (diff.ASSET_CAP + 10))
    # A stat that says the file is small, as one taken just before it grew would.
    small = os.stat_result((stat.S_IFREG | 0o644, 0, 0, 0, 0, 0, 1, 0, 0, 0))
    monkeypatch.setattr(Path, "lstat", lambda self: small)
    f = diff.File("big.bin", "big.bin")
    diff._binary(f, tmp_path, tmp_path, 0)
    assert f.size == 1 and f.asset == ""


def test_a_binary_over_the_asset_cap_is_named_not_copied(repo, tmp_path):
    big = b"\x00" * (diff.ASSET_CAP + 10)
    repo.write("big.bin", b"\x00\x01")
    repo.commit()
    repo.write("big.bin", big)
    [f] = built(repo, tmp_path).files
    assert f.binary and f.size == len(big) and f.asset == ""
    assert not list((tmp_path / "out").glob("*-asset-*"))


def test_untracked_is_not_limited_by_a_revision_argument(repo, tmp_path):
    repo.write("tracked.txt", "one\n")
    repo.commit()
    repo.write("tracked.txt", "two\n")
    repo.write("loose.txt", "loose\n")
    made = built(repo, tmp_path, git_args=("HEAD",), untracked=True)
    paths = [f.path for f in made.files]
    # HEAD is a revision, not a pathspec: it filters nothing, so the untracked file is still there.
    assert "tracked.txt" in paths and "loose.txt" in paths


def test_a_failing_git_keeps_its_stderr_over_a_partial_stdout(tmp_path):
    code = "import sys; print('half a diff'); print('fatal: nope', file=sys.stderr); sys.exit(1)"
    status, said = diff._run(tmp_path, [sys.executable, "-c", code], 30)
    assert status == 1 and "fatal: nope" in said and "half a diff" not in said


def test_merge_base_with_other_arguments_is_refused(repo, tmp_path):
    repo.write("a.txt", "a\n")
    repo.commit()
    with pytest.raises(diff.Error, match="merge-base diff takes no other"):
        built(repo, tmp_path, merge_base="main", git_args=("HEAD",))


def test_a_rebuild_prunes_assets_the_new_page_does_not_reference(repo, tmp_path):
    repo.write("one.png", b"\x00\x01one")
    repo.write("two.png", b"\x00\x01two")
    repo.commit()
    repo.write("one.png", b"\x00\x02one")
    repo.write("two.png", b"\x00\x02two")
    assert len(list(built(repo, tmp_path).page.parent.glob("*-asset-*"))) == 2
    (repo.root / "two.png").unlink()  # a deleted binary has nothing left to serve
    made = built(repo, tmp_path)
    assert len(list(made.page.parent.glob("*-asset-*"))) == 1


def test_untracked_files_stop_at_the_cap_with_a_note(repo, tmp_path):
    repo.write("tracked.txt", "t\n")
    repo.commit()
    for i in range(diff.UNTRACKED_CAP + 2):
        repo.write(f"loose/{i}.txt", f"{i}\n")
    made = built(repo, tmp_path, untracked=True)
    assert len([f for f in made.files if f.untracked]) == diff.UNTRACKED_CAP
    assert "2 more untracked files" in made.page.read_text()
