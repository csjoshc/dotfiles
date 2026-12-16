"""`av diff`: git's unified diff as a page that talks back, like any `av page`.

The page is a file under the repo's `.agent-local/av/`, named for the arguments, so running the
same `av diff` again rewrites it and the open page re-renders. A comment quotes the code as shown;
line numbers and the +/- signs are drawn by CSS, so they never land in a selection. Each row
carries `data-at="<path>:<line>"` (a removed line adds ` (old)`): the agent finds the row that
holds the passage in the page file to know where the comment points.

`build` is the one I/O edge: it runs git in a worktree, reads what git printed, and writes the page
atomically. Its callers only say what to ask for (`av diff` passes the user's own arguments, the
board's View changes diffs a task's worktree against a merge base), so untracked files, the
generation stamp, a refused combined diff and the page's size budget read the same everywhere.
"""

from __future__ import annotations

import mimetypes
import os
import re
import stat
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from html import escape
from pathlib import Path
from urllib.parse import quote

from avlib import atomic, doc_css

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib" / "tools"))  # link-ok: av and the gates share one hunk header definition

# Seconds git is given for one call. A diff of a whole worktree over a slow filesystem is the slow
# case; a git that hangs must not hold the command or the board press that asked for the page.
TIMEOUT = 60.0
# git diff as every caller asks for it: fixed prefixes and no colour or external tool whatever the
# user's git config says, so the output is the shape `parse` reads; renames are shown as renames.
GIT = ("git", "-c", "core.quotePath=false", "-c", "diff.suppressBlankEmpty=false", "diff", "--no-color",
       "--no-ext-diff", "--find-renames", "--src-prefix=a/", "--dst-prefix=b/")
# The page's size budget: one line and the whole page. A minified file or a generated lock file is
# one enormous diff, and a page nobody can scroll is worse than a page that says what it left out.
LINE_CAP = 400
LINES_CAP = 6000
# Bytes of a binary copied beside the page for its asset link; a bigger one is named, not served.
ASSET_CAP = 2 * 1024 * 1024
# Untracked files shown: each one is a git call of its own, and a page of them helps nobody.
UNTRACKED_CAP = 100

# What runs one git call in a worktree: its exit status and what it printed. `press.call` is this
# shape, so the act modules pass it and a test that replaces their call still sees every call.
Runner = Callable[[Path, list[str], float], tuple[int, str]]


class Error(RuntimeError):
    """Why the builder made no page: git refused, printed a combined diff, or did not answer."""


@dataclass(frozen=True)
class Request:
    """One diff to build, all of it explicit: where to read, what to compare, what to add, where it goes."""

    worktree: Path  # git runs here, and pathspecs are relative to it
    root: Path  # the repository's top: what git prints for a file is relative to it
    page: Path  # the file written, atomically
    title: str = ""
    subject: str = ""  # the subtitle's own words; the generation stamp follows them
    git_args: tuple[str, ...] = ()  # git diff's own arguments: revisions, options and pathspecs
    merge_base: str | None = None  # diff against merge-base(HEAD, this rev) instead of git_args
    untracked: bool = False  # show files git does not track yet, in their own section


@dataclass
class Built:
    """What `build` made: the page, the files it holds, and the three facts of its generation."""

    page: Path
    files: list[File]
    head: str = ""
    base: str = ""
    generated: str = ""
    note: str = ""  # what the page left out, said on it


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
    untracked: bool = False
    kind: str = ""  # the binary's type, from its name
    size: int | None = None  # the binary's bytes, when the worktree still has it
    asset: str = ""  # the copy beside the page the asset link serves
    truncated: int = 0  # lines the page's budget left out
    hunks: list[Hunk] = field(default_factory=list)

    @property
    def path(self) -> str:
        return self.old if self.status == "deleted" else self.new

    def count(self, kind: str) -> int:
        return sum(line.kind == kind for h in self.hunks for line in h.lines)


def _unquote(name: str) -> str:
    """A name as git spells it, C-quoted when it holds a quote, a backslash or a control character:
    the quotes off and each escape read back. Bytes come out as text the same way the caller of git
    reads them, so a name that is not UTF-8 is shown, not raised."""
    if len(name) < 2 or name[0] != '"' or name[-1] != '"':
        return name
    simple = {'"': b'"', "\\": b"\\", "a": b"\a", "b": b"\b", "f": b"\f", "n": b"\n", "r": b"\r",
              "t": b"\t", "v": b"\v"}
    raw, out, i = name[1:-1], bytearray(), 0
    while i < len(raw):
        if raw[i] == "\\" and i + 1 < len(raw):
            octal = raw[i + 1 : i + 4]
            if len(octal) == 3 and all(c in "01234567" for c in octal):
                out.append(int(octal, 8))
                i += 4
                continue
            out += simple.get(raw[i + 1], raw[i + 1].encode())
            i += 2
            continue
        out += raw[i].encode()
        i += 1
    return out.decode(errors="replace")


def _quoted(rest: str) -> tuple[str, str]:
    """The quoted first token of `rest` and what follows it: a quoted name holds spaces, so it ends
    at its closing quote, not at a space."""
    i = 1
    while i < len(rest):
        if rest[i] == "\\":
            i += 2
            continue
        if rest[i] == '"':
            return _unquote(rest[: i + 1]), rest[i + 1 :]
        i += 1
    return _unquote(rest), ""


def _tail(token: str) -> str:
    """The new side of a header token, its b/ prefix off and its quotes read."""
    return _unquote(token).removeprefix("b/")


def _git_paths(header: str) -> tuple[str, str]:
    """The two paths of `diff --git a/<old> b/<new>`. Only a renamed, copied or mode-only file has
    no `---`/`+++` lines to read instead, and the first two say their paths again."""
    rest = header[len("diff --git ") :]
    if rest.startswith('"'):
        old, after = _quoted(rest)
        return old.removeprefix("a/"), _tail(after.strip())
    half = (len(rest) - 1) // 2
    # The same name on both sides splits exactly in the middle, even with " b/" inside it.
    if rest[:2] == "a/" and rest[half : half + 3] == " b/" and rest[2:half] == rest[half + 3 :]:
        return rest[2:half], rest[half + 3 :]
    # The new side may be the quoted one, as a rename to a name with a tab quotes it.
    at = rest.find(' "b/')
    if at >= 0:
        return _unquote(rest[:at].removeprefix("a/")), _tail(rest[at + 1 :])
    old, _, new = rest.partition(" b/")
    return _unquote(old.removeprefix("a/")), _tail(new)


def _side(line: str, prefix: str) -> str | None:
    # An unquoted name that holds a space ends with a tab on these lines; a quoted one has no tab.
    raw = line[4:]
    name = _unquote(raw if raw.startswith('"') else raw.rstrip("\t"))
    return None if name == "/dev/null" else name.removeprefix(prefix)


def _header_status(f: File, raw: str) -> bool:
    """One status-carrying header line of a file; True when `raw` was one."""
    if raw.startswith("new file mode"):
        f.status = "added"
    elif raw.startswith("deleted file mode"):
        f.status = "deleted"
    elif raw.startswith(("rename from ", "copy from ")):
        f.old = _unquote(raw.split(" from ", 1)[1])
        f.status = "renamed" if raw.startswith("rename") else "copied"
    elif raw.startswith(("rename to ", "copy to ")):
        f.new = _unquote(raw.split(" to ", 1)[1])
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
    import unified  # here: a top-level import would grow the import closure av's tests reach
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
        if (parsed := unified.parse_header(raw)) is not None:
            hunk = Hunk(raw)
            f.hunks.append(hunk)
            old, new = parsed[0], parsed[2]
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


# --- the builder: the one place git runs and the page is written ------------------------------------


def _run(cwd: Path, argv: list[str], timeout: float) -> tuple[int, str]:
    """Run one git call and read what it printed. A failed call says why on stderr, so that wins over
    a half-written stdout; a `--no-index` diff exits 1 with its diff on stdout and is kept. Bytes that
    are not text are replaced, never raised."""
    out = subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
    said = out.stdout if out.returncode == 0 else (out.stderr if out.stderr.strip() else out.stdout)
    return out.returncode, said.decode(errors="replace")


def _call(run: Runner, cwd: Path, argv: list[str]) -> tuple[int, str]:
    try:
        return run(cwd, list(argv), TIMEOUT)
    except subprocess.TimeoutExpired:
        raise Error(f"git did not answer within {TIMEOUT:g} seconds") from None
    except OSError as e:
        raise Error(f"git could not be started: {e.strerror or e}") from None


def _sha(run: Runner, cwd: Path, rev: str) -> str:
    """The commit `rev` names, or "" when it names none (an empty repository has no HEAD)."""
    status, said = _call(run, cwd, ["git", "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}"])
    return said.strip() if status == 0 else ""


def _base_of(run: Runner, cwd: Path, git_args: tuple[str, ...], head: str) -> str:
    """The commit a plain git diff is read against, for the stamp: the first argument that names one,
    else HEAD (what the index, and so a bare diff or --staged, stands on)."""
    tokens = list(git_args)
    if "--" in tokens:
        tokens = tokens[: tokens.index("--")]
    for token in tokens:
        if token.startswith("-"):
            continue
        spec = token.split("..")[0] or "HEAD"  # a range or a symmetric difference is read from its left
        if sha := _sha(run, cwd, spec):
            return sha
    return head


def _refuse_combined(text: str) -> None:
    """A conflicted tree makes git print a combined diff, whose hunks `parse` does not read: refuse it
    loudly rather than show a page that looks complete and is not."""
    for raw in text.split("\n"):
        if raw.startswith(("diff --cc ", "diff --combined ")):
            raise Error(f"combined diff of {raw.split(' ', 2)[2]}: resolve the conflict, then view it again")
        if raw.startswith("@@@ "):
            raise Error("combined diff: resolve the conflict, then view it again")


def _pathspecs(run: Runner, worktree: Path, git_args: tuple[str, ...]) -> list[str]:
    """The arguments git diff reads as pathspecs, so untracked files are limited as tracked ones are:
    everything after `--`, else each non-option argument that names no commit, which is git's own rule
    for telling a revision from a path."""
    if "--" in git_args:
        return list(git_args[git_args.index("--") + 1 :])
    found = []
    for a in git_args:
        if a.startswith("-"):
            continue
        if not _sha(run, worktree, a.split("..")[0] or "HEAD"):  # a range is read from its left
            found.append(a)
    return found


def _untracked_files(run: Runner, root: Path, worktree: Path, pathspecs: list[str]) -> tuple[list[File], int]:
    """The files git does not track yet, each as an added-file diff, marked untracked: at most
    UNTRACKED_CAP of them, and how many more the listing held. Paths are made root-relative, as
    tracked ones are, since ls-files prints them relative to the directory it runs in."""
    argv = ["git", "ls-files", "--others", "--exclude-standard", "-z", *(["--", *pathspecs] if pathspecs else [])]
    status, said = _call(run, worktree, argv)
    if status:
        return [], 0
    names = [name for name in said.split("\0") if name]
    found: list[File] = []
    for name in names[:UNTRACKED_CAP]:
        rel = Path(os.path.relpath(worktree / name, root)).as_posix()
        status, said = _call(run, root, [*GIT, "--no-index", "--", "/dev/null", rel])
        if status not in (0, 1):  # it went away between the listing and the read
            continue
        for f in parse(said):
            f.status, f.untracked = "untracked", True
            found.append(f)
    return found, max(0, len(names) - UNTRACKED_CAP)


def _size(n: int) -> str:
    for unit, step in (("GB", 1024**3), ("MB", 1024**2), ("kB", 1024)):
        if n >= step:
            return f"{n / step:.1f} {unit}"
    return f"{n} bytes"


def _asset_name(page: Path, i: int, suffix: str) -> str:
    """The name a binary is copied under beside the page: the page's own, so a rebuild replaces it,
    and no dot-file, which the asset route refuses to serve."""
    return re.sub(r"[^A-Za-z0-9._-]+", "-", f"{page.stem}-asset-{i}{suffix}").lstrip(".")


def _binary(f: File, root: Path, page: Path, i: int) -> None:
    """Name a binary's kind and size, and copy it beside the page when it is small enough to serve:
    the page's asset link is a route under the page's own directory, so that is where it must be.
    The path is the repository's, read under `root`; one that is gone, is no regular file (a symlink
    where the diff's file was) or is too big is named but not copied."""
    f.kind = mimetypes.guess_type(f.path)[0] or "binary"
    if f.status == "deleted":  # what stands at the path now is not the file the diff removed
        return
    path = root / f.path
    try:
        info = path.lstat()
    except OSError:
        return
    if not stat.S_ISREG(info.st_mode):
        return
    f.size = info.st_size
    if info.st_size > ASSET_CAP:
        return
    try:
        with path.open("rb") as src:
            data = src.read(ASSET_CAP + 1)  # bounded: the file may grow after the stat
    except OSError:
        return
    if len(data) > ASSET_CAP:
        return
    name = _asset_name(page, i, path.suffix)
    try:
        atomic.write(page.parent / name, data, 0o644)
    except OSError:
        return
    f.asset = name


def _budget(files: list[File]) -> None:
    """Keep the page under its line budget, in order, and count what each file lost."""
    left = LINES_CAP
    for f in files:
        kept = []
        for h in f.hunks:
            lines = []
            for line in h.lines:
                if left <= 0:
                    f.truncated += 1
                    continue
                lines.append(line)
                left -= 1
            if lines:
                kept.append(Hunk(h.header, lines))
        f.hunks = kept


def _compare(run: Runner, worktree: Path, request: Request, head: str) -> tuple[str, list[str]]:
    """The commit the diff is read against, and the git diff arguments that take it there."""
    if request.merge_base is not None:
        if request.git_args:
            raise Error("a merge-base diff takes no other git arguments")
        status, said = _call(run, worktree, ["git", "merge-base", "HEAD", request.merge_base])
        if status:
            raise Error(f"no merge base of HEAD and {request.merge_base}: {said.strip()[:300]}")
        base = said.strip()
        return base, [base]
    return _base_of(run, worktree, request.git_args, head), list(request.git_args)


def _assets(request: Request, files: list[File]) -> None:
    """Copy each binary beside the page for its asset link, replacing the last build's copies."""
    request.page.parent.mkdir(parents=True, exist_ok=True)
    for stale in request.page.parent.glob(f"{request.page.stem}-asset-*"):
        stale.unlink(missing_ok=True)
    for i, f in enumerate(files):
        if f.binary:
            _binary(f, request.root, request.page, i)


def build(request: Request, run: Runner = _run) -> Built:
    """Run the diff `request` names, write its page atomically, and answer what was made.

    Every git call goes through `run`, so a caller that already has one (the board press) keeps it.
    Raises Error, having written nothing, when git refuses or times out, or prints a combined diff.
    A diff with no files writes no page: the caller says there was nothing to show, in its own words."""
    worktree = request.worktree
    head = _sha(run, worktree, "HEAD")
    base, args = _compare(run, worktree, request, head)
    status, said = _call(run, worktree, [*GIT, *args])
    if status:
        raise Error(f"git diff failed: {said.strip()[:300] or f'exited {status}'}")
    _refuse_combined(said)
    files = parse(said)
    note, more = "", 0
    if request.untracked:
        extra, more = _untracked_files(run, request.root, worktree, _pathspecs(run, worktree, request.git_args))
        files += extra
    if files:
        _assets(request, files)
    _budget(files)
    if more:
        note = f"… and {more} more untracked files, over this page's limit"
    when = datetime.now().astimezone()
    stamp = f"generated {when:%Y-%m-%d %H:%M} · HEAD {head[:7] or 'none'} · base {base[:7] or 'none'}"
    html = page(files, request.title, f"{request.subject} · {stamp}" if request.subject else stamp, note, generation=stamp)
    if files:
        try:
            atomic.write(request.page, html, 0o644)
        except OSError as e:
            raise Error(f"the page could not be written: {e.strerror or e}") from None
    return Built(request.page, files, head, base, f"{when:%Y-%m-%d %H:%M}", note)


# Colours only through the palette's variables (the generated block in avlib/doc_css.py). The page defines them itself, ahead
# of these rules (doc_css.colour_variables): it runs in a frame, where no stylesheet of the shell reaches.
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
a { color: var(--accent); }
"""


def _status(f: File) -> str:
    if f.untracked:
        return "untracked"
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
    text = line.text if len(line.text) <= LINE_CAP else line.text[:LINE_CAP] + "…"
    return (
        f'<tr class="{line.kind}" data-at="{escape(at)}"><td class="o" data-n="{o}"></td>'
        f'<td class="n" data-n="{n}"></td><td class="c">{escape(text)}</td></tr>'
    )


def _binary_note(f: File) -> str:
    said = f"binary {escape(f.kind or 'file')}"
    if f.size is not None:
        said += f", {_size(f.size)}"
    if f.asset:
        said += f' · <a href="asset/{quote(f.asset)}">open</a>'
    return said


def _file(i: int, f: File) -> str:
    head = (
        f'<summary><b>{escape(f.path)}</b> <span class="st">{_status(f)}</span> '
        f'<span class="plus">+{f.count("add")}</span> <span class="minus">-{f.count("del")}</span></summary>'
    )
    if not f.hunks:
        if f.binary:
            note = _binary_note(f)
        elif f.untracked:
            note = "empty file"
        else:
            # The budget can take every line: say so instead of calling the file unchanged.
            note = f"… {f.truncated} more lines, over this page's budget" if f.truncated else "no lines changed"
        return f'<details open id="f{i}">{head}<div class="note">{note}</div></details>'
    rows = []
    for h in f.hunks:
        rows.append(f'<tr class="hunk"><td colspan="3">{escape(h.header)}</td></tr>')
        rows.extend(_row(f, line) for line in h.lines)
    cut = f'<div class="note">… {f.truncated} more lines, over this page\'s budget</div>' if f.truncated else ""
    return f'<details open id="f{i}">{head}<table>{"".join(rows)}</table>{cut}</details>'


def page(files: list[File], title: str, subtitle: str, note: str = "", generation: str = "") -> str:
    added = sum(f.count("add") for f in files)
    removed = sum(f.count("del") for f in files)
    nav = "".join(
        f'<li><a href="#f{i}">{escape(f.path)}</a> <span class="plus">+{f.count("add")}</span> '
        f'<span class="minus">-{f.count("del")}</span></li>'
        for i, f in enumerate(files)
    )
    sections, banner = [], False
    for i, f in enumerate(files):
        if f.untracked and not banner:
            sections.append('<div class="note">Untracked: git does not track these yet, so they are shown apart.</div>')
            banner = True
        sections.append(_file(i, f))
    noun = "file" if len(files) == 1 else "files"
    return f"""<!doctype html>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title>
<style>{doc_css.colour_variables()}{_CSS}</style>
<body>
<main>
<h1>{escape(title)}</h1>
<p class="sub" data-generation="{escape(generation)}">{escape(subtitle)} · {len(files)} {noun}, <span class="plus">+{added}</span> <span class="minus">-{removed}</span></p>
<nav><ul>{nav}</ul></nav>
{f'<div class="note">{escape(note)}</div>' if note else ""}
{"".join(sections)}
</main>
</body>
"""
