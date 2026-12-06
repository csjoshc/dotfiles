"""`av diff`: git's unified diff as a page that talks back, like any `av page`.

The page is a file under the repo's `.agent-local/av/`, named for the arguments, so running the
same `av diff` again rewrites it and the open page re-renders. A comment quotes the code as shown;
line numbers and the +/- signs are drawn by CSS, so they never land in a selection. Each row
carries `data-at="<path>:<line>"` (a removed line adds ` (old)`): the agent finds the row that
holds the passage in the page file to know where the comment points.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from html import escape
from pathlib import Path

from avlib import pages

HUNK = re.compile(r"@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")


@dataclass
class Line:
    kind: str  # add, del, ctx, or meta (git's "\ No newline at end of file")
    old: int | None
    new: int | None
    text: str


@dataclass
class Hunk:
    header: str
    lines: list[Line] = field(default_factory=list)


@dataclass
class File:
    old: str
    new: str
    status: str = "modified"
    binary: bool = False
    hunks: list[Hunk] = field(default_factory=list)

    @property
    def path(self) -> str:
        return self.old if self.status == "deleted" else self.new

    def count(self, kind: str) -> int:
        return sum(line.kind == kind for h in self.hunks for line in h.lines)


def _git_paths(header: str) -> tuple[str, str]:
    """The two paths of `diff --git a/<old> b/<new>`. Only a renamed, copied or mode-only file has
    no `---`/`+++` lines to read instead, and the first two say their paths again."""
    rest = header[len("diff --git ") :]
    half = (len(rest) - 1) // 2
    # The same name on both sides splits exactly in the middle, even with " b/" inside it.
    if rest[:2] == "a/" and rest[half : half + 3] == " b/" and rest[2:half] == rest[half + 3 :]:
        return rest[2:half], rest[half + 3 :]
    old, _, new = rest.partition(" b/")
    return old.removeprefix("a/"), new


def _side(line: str, prefix: str) -> str | None:
    # Git ends a name that holds a space with a tab on these lines.
    name = line[4:].rstrip("\t")
    return None if name == "/dev/null" else name.removeprefix(prefix)


def _header_status(f: File, raw: str) -> bool:
    """One status-carrying header line of a file; True when `raw` was one."""
    if raw.startswith("new file mode"):
        f.status = "added"
    elif raw.startswith("deleted file mode"):
        f.status = "deleted"
    elif raw.startswith(("rename from ", "copy from ")):
        f.old = raw.split(" from ", 1)[1]
        f.status = "renamed" if raw.startswith("rename") else "copied"
    elif raw.startswith(("rename to ", "copy to ")):
        f.new = raw.split(" to ", 1)[1]
    elif raw.startswith("old mode ") and f.status == "modified":
        f.status = "mode changed"
    elif raw.startswith("Binary files ") or raw == "GIT binary patch":
        f.binary = True
    else:
        return False
    return True


def _header_paths(f: File, raw: str) -> None:
    if raw.startswith("--- "):
        f.old = _side(raw, "a/") or f.old
    elif raw.startswith("+++ "):
        f.new = _side(raw, "b/") or f.new


def _body_line(hunk: Hunk, raw: str, old: int, new: int) -> tuple[int, int]:
    tag, body = raw[:1], raw[1:]
    if tag == "+":
        hunk.lines.append(Line("add", None, new, body))
        new += 1
    elif tag == "-":
        hunk.lines.append(Line("del", old, None, body))
        old += 1
    elif tag == " ":
        hunk.lines.append(Line("ctx", old, new, body))
        old += 1
        new += 1
    elif tag == "\\":
        hunk.lines.append(Line("meta", None, None, body.strip()))
    return old, new


def parse(text: str) -> list[File]:
    """Files of `git diff` output made with --no-color and the a/ and b/ prefixes."""
    files: list[File] = []
    f: File | None = None
    hunk: Hunk | None = None
    old = new = 0
    for raw in text.split("\n"):
        if raw.startswith("diff --git "):
            f = File(*_git_paths(raw))
            files.append(f)
            hunk = None
            continue
        if f is None:
            continue
        # Safe in any state: a line of a hunk starts with its own +, - or space.
        m = HUNK.match(raw)
        if m:
            hunk = Hunk(raw)
            f.hunks.append(hunk)
            old, new = int(m[1]), int(m[2])
            continue
        if hunk is None:
            if not _header_status(f, raw):
                _header_paths(f, raw)
            continue
        old, new = _body_line(hunk, raw, old, new)
    return files


def page_path(top: Path, git_args: list[str]) -> Path:
    """One file per argument list: the same `av diff` rewrites the page that is already open."""
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", "-".join(git_args)).strip("-")[:80] or "worktree"
    return top / ".agent-local" / "av" / f"diff-{slug}.html"


# Colours only through the palette's variables (theme/palette.json). The page defines them itself, ahead
# of these rules (pages.colour_variables): it runs in a frame, where no stylesheet of the shell reaches.
_CSS = """
body { margin: 0; background: var(--bg); color: var(--fg); font: 14px/1.5 -apple-system, sans-serif;
  font-weight: var(--text-weight); }
main { max-width: 1280px; margin: 0 auto; padding: 24px 24px 6rem; }
h1 { font-size: 1.25em; margin: 0 0 .2em; }
.sub { color: var(--dim); margin: 0 0 1em; font-weight: var(--quiet-weight);
  font-size: calc(1em * var(--quiet-scale)); }
nav ul { list-style: none; margin: 0 0 1.5em; padding: 0; font: 13px/1.6 ui-monospace, Menlo, monospace; }
nav a { color: var(--accent); text-decoration: none; }
.plus { color: var(--ok); } .minus { color: var(--err); }
.st { color: var(--dim); font-weight: var(--quiet-weight); font-size: calc(1em * var(--quiet-scale)); }
details { border: 1px solid var(--s0); border-radius: 6px; margin: 0 0 16px; }
summary { background: var(--bg2); padding: .5em .8em; cursor: pointer; border-radius: 6px 6px 0 0;
  font: 13px/1.5 ui-monospace, Menlo, monospace; }
table { border-collapse: collapse; width: 100%; font: 12.5px/1.5 ui-monospace, Menlo, monospace; tab-size: 4; }
td { padding: 0 .6em; vertical-align: top; }
td.o, td.n { width: 1%; min-width: 3ch; text-align: right; color: var(--dim); white-space: nowrap;
  font-weight: var(--quiet-weight); font-size: calc(1em * var(--quiet-scale)); user-select: none; }
td.o::before, td.n::before { content: attr(data-n); }
td.c { white-space: pre-wrap; overflow-wrap: anywhere; }
td.c::before { content: " "; display: inline-block; width: 1.5ch; color: var(--dim); user-select: none;
  font-weight: var(--quiet-weight); font-size: calc(1em * var(--quiet-scale)); }
tr.add td.c::before { content: "+"; color: var(--ok); }
tr.del td.c::before { content: "-"; color: var(--err); }
tr.add { background: color-mix(in srgb, var(--ok) 14%, transparent); }
tr.del { background: color-mix(in srgb, var(--err) 14%, transparent); }
tr.hunk td { background: var(--bg2); color: var(--dim); padding: .15em .6em;
  font-weight: var(--quiet-weight); font-size: calc(1em * var(--quiet-scale)); }
tr.meta td.c { color: var(--dim); font-style: italic; font-weight: var(--quiet-weight);
  font-size: calc(1em * var(--quiet-scale)); }
.note { padding: .6em .8em; color: var(--dim); font-weight: var(--quiet-weight);
  font-size: calc(1em * var(--quiet-scale)); }
"""


def _status(f: File) -> str:
    if f.status in ("renamed", "copied"):
        return f"{f.status} from {escape(f.old)}"
    return "binary" if f.binary and f.status == "modified" else f.status


def _row(f: File, line: Line) -> str:
    if line.kind == "del":
        at = f"{f.old}:{line.old} (old)"
    elif line.kind == "meta":
        at = f.path
    else:
        at = f"{f.new}:{line.new}"
    o = "" if line.old is None else line.old
    n = "" if line.new is None else line.new
    return (
        f'<tr class="{line.kind}" data-at="{escape(at)}"><td class="o" data-n="{o}"></td>'
        f'<td class="n" data-n="{n}"></td><td class="c">{escape(line.text)}</td></tr>'
    )


def _file(i: int, f: File) -> str:
    head = (
        f'<summary><b>{escape(f.path)}</b> <span class="st">{_status(f)}</span> '
        f'<span class="plus">+{f.count("add")}</span> <span class="minus">-{f.count("del")}</span></summary>'
    )
    if not f.hunks:
        note = "binary file, not shown" if f.binary else "no lines changed"
        return f'<details open id="f{i}">{head}<div class="note">{note}</div></details>'
    rows = []
    for h in f.hunks:
        rows.append(f'<tr class="hunk"><td colspan="3">{escape(h.header)}</td></tr>')
        rows.extend(_row(f, line) for line in h.lines)
    return f'<details open id="f{i}">{head}<table>{"".join(rows)}</table></details>'


def page(files: list[File], title: str, subtitle: str) -> str:
    added = sum(f.count("add") for f in files)
    removed = sum(f.count("del") for f in files)
    nav = "".join(
        f'<li><a href="#f{i}">{escape(f.path)}</a> <span class="plus">+{f.count("add")}</span> '
        f'<span class="minus">-{f.count("del")}</span></li>'
        for i, f in enumerate(files)
    )
    body = "".join(_file(i, f) for i, f in enumerate(files))
    noun = "file" if len(files) == 1 else "files"
    return f"""<!doctype html>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title>
<style>{pages.colour_variables()}{_CSS}</style>
<body>
<main>
<h1>{escape(title)}</h1>
<p class="sub">{escape(subtitle)} · {len(files)} {noun}, <span class="plus">+{added}</span> <span class="minus">-{removed}</span></p>
<nav><ul>{nav}</ul></nav>
{body}
</main>
</body>
"""
