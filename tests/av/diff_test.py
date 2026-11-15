"""`av diff`: reading git's unified diff and writing it as a page. Pure."""

from pathlib import Path

import pytest
from avlib import diff

pytestmark = pytest.mark.pure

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


def test_a_name_holding_b_slash_is_read_whole():
    [f] = diff.parse("diff --git a/x b/y.txt b/x b/y.txt\nold mode 100644\nnew mode 100755\n")
    assert (f.old, f.new, f.status) == ("x b/y.txt", "x b/y.txt", "mode changed")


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


def test_the_same_arguments_rewrite_one_page_and_others_get_their_own():
    top = Path("/repo")
    assert diff.page_path(top, []) == top / ".agent-local/av/diff-worktree.html"
    assert diff.page_path(top, ["main..."]) == diff.page_path(top, ["main..."])
    assert diff.page_path(top, ["main..."]) != diff.page_path(top, ["main.."])
    assert diff.page_path(top, ["--staged"]) != diff.page_path(top, [])
