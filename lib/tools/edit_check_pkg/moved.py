from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from .header import Finding, ToolFailed
from .paths import _git, locate


def _dated_record(rel: str) -> bool:
    """Whether rel sits in the dated records tree, spelled in parts so this tool reads no path there."""
    parts = Path(rel).parts
    return len(parts) > 2 and parts[:2] == ("docs", "decisions")


def _repo_root(cwd: Path) -> Path | None:
    proc = _git(cwd, "rev-parse", "--show-toplevel")
    return Path(proc.stdout.strip()).resolve() if proc is not None and proc.returncode == 0 else None


def _git_detail(proc: subprocess.CompletedProcess[str] | None) -> str:
    """One-line git failure detail for a ToolFailed message."""
    if proc is None:
        return "git could not run"
    return " ".join(proc.stderr.split()) or f"git exited {proc.returncode}"


def renames(root: Path, staged: bool, base: str) -> list[tuple[str, str]]:
    """(old, new) rename pairs of the diff: the index against HEAD staged, else the tree against base.

    A failed diff fails closed (ToolFailed), same as ratchet_changes on a bad base: a sweep that
    read the failure as "no renames" would exit 0 over a stale tree.
    """
    args = ["diff", "--cached", "-M", "--name-status", "--no-color"] if staged \
        else ["diff", "-M", "--name-status", "--no-color", base]
    proc = _git(root, *args)
    if proc is None or proc.returncode != 0:
        raise ToolFailed(f"edit-check: git diff against {'the index' if staged else base} "
                         f"failed in {root}: {_git_detail(proc)}")
    found = []
    for line in proc.stdout.splitlines():
        fields = line.split("\t")
        if len(fields) == 3 and fields[0].startswith("R"):
            found.append((fields[1], fields[2]))
    return found


def _join_commas(text: str) -> str:
    """Commas inside a join call as slashes, so os.path.join(old, sub) reads as old/sub.

    Depth is counted so a nested join collapses too. Residue: a directory held in a variable on
    another line (BASE = "old"; BASE + "/sub" or join(BASE, "sub")) spells no old path on the use
    line, and resolving it would need tracking assignments and rebindings across the file.
    """
    inside: set[int] = set()
    for opening in re.finditer(r"(?<![A-Za-z0-9_])join\w*\(", text):
        depth = 0
        for index in range(opening.end() - 1, len(text)):
            if text[index] == "(":
                depth += 1
            elif text[index] == ")":
                depth -= 1
                if depth == 0:
                    break
            elif text[index] == ",":
                inside.add(index)
    parts: list[str] = []
    after_comma = False
    for index, char in enumerate(text):
        if index in inside:
            parts.append("/")
            after_comma = True
        elif after_comma and char == " ":
            continue
        else:
            after_comma = False
            parts.append(char)
    return "".join(parts)


def _joined(line: str) -> str:
    """A line with quotes dropped and quoted joins collapsed, so "old" / "sub" reads as old/sub."""
    text = line.replace('"', "").replace("'", "").replace("\\", "/")
    collapsed = re.sub(r"\s+/\s+", "/", text).replace(")/", "/").replace("(/", "/")
    return _join_commas(collapsed)


def _path_spans(text: str, needle: str) -> list[tuple[int, int]]:
    """Spans where text spells needle as a whole path. A slash-less needle counts only under a
    checkout-root qualifier ($REPO/..., REPO/...): a file named by its basename alone, or built
    under a fixture root, is named all over, often rightly."""
    if "/" in needle:
        pattern = rf"(?<![A-Za-z0-9_.\-]){re.escape(needle)}(?![A-Za-z0-9_.\-])"
        return [match.span() for match in re.finditer(pattern, text)]
    pattern = r"(?:\$REPO/|\$\{REPO\}/|\$repo/|\$\{repo\}/|[A-Z_][A-Z0-9_]*/)" \
        + rf"({re.escape(needle)})(?![A-Za-z0-9_.\-])"
    return [match.span(1) for match in re.finditer(pattern, text)]


def _needle_hit(text: str, needle: str, new: str) -> bool:
    """Whether text spells needle as a whole path, outside any spelling of new that contains it."""
    if needle not in text:
        return False
    fresh = _path_spans(text, new)
    return any(not any(start < fresh_end and fresh_start < end for fresh_start, fresh_end in fresh)
               for start, end in _path_spans(text, needle))


def _dir_hit(text: str, gone_dir: str, new_dir: str) -> bool:
    """Whether text spells a gone directory as a path (oldlib/*.sh, oldlib/$name)."""
    fresh = [m.span() for m in re.finditer(rf"(?<![A-Za-z0-9_.\-]){re.escape(new_dir)}/", text)]
    for match in re.finditer(rf"(?<![A-Za-z0-9_.\-]){re.escape(gone_dir)}/", text):
        if not any(match.start() < end and start < match.end() for start, end in fresh):
            return True
    return "/" in gone_dir and _needle_hit(text, gone_dir, new_dir)


def _stale_hit(line: str, old: str, new: str, gone_dir: str | None) -> bool:
    """Whether line still spells old, or a gone old directory (a glob or loop variable over it)."""
    text = _joined(line)
    return _needle_hit(text, old, new) \
        or (gone_dir is not None and _dir_hit(text, gone_dir, Path(new).parent.as_posix()))


def _stale_in_file(root: Path, rel: str, renamed: list[tuple[str, str]], gone_dirs: set[str]) -> list[Finding]:
    path = root / rel
    if path.is_symlink():
        # The target is the file's whole content for this sweep, at line 1.
        try:
            lines = [os.readlink(path)]
        except OSError:
            return []
    else:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return []
        if "\0" in text:
            return []
        lines = text.splitlines()
    found = []
    for lineno, line in enumerate(lines, 1):
        for old, new in renamed:
            parent = Path(old).parent.as_posix()
            if rel != new and _stale_hit(line, old, new, parent if parent in gone_dirs else None):
                found.append(Finding(rel, lineno, "STALE-PATH",
                                     f"stale reference to {old}, renamed to {new}; update it"))
    return found


def stale_findings(root: Path, staged: bool, base: str) -> list[Finding]:
    """References to renamed files' old paths across the tracked tree, as on disk.

    The destination file is exempt for its own rename (it may name where it came from) and
    docs/decisions/ is exempt (dated records are history). A directory spelling only counts
    when no tracked file remains under it, so a glob over a partly moved directory still passes.
    Contents are read as on disk in both modes; the rename diff alone is mode-scoped.
    """
    renamed = renames(root, staged, base)
    if not renamed:
        return []
    proc = _git(root, "ls-files", "-z")
    if proc is None or proc.returncode != 0:
        raise ToolFailed(f"edit-check: git ls-files failed in {root}: {_git_detail(proc)}")
    tracked = [p for p in proc.stdout.split("\0") if p]
    gone = {parent for old, _ in renamed if (parent := Path(old).parent.as_posix()) != "."
            and not any(p.startswith(parent + "/") for p in tracked)}
    found: list[Finding] = []
    for rel in tracked:
        if not _dated_record(rel):
            found += _stale_in_file(root, rel, renamed, gone)
    return sorted(found, key=lambda f: (f.path, f.line, f.message))


def _moved_findings(paths: list[Path], staged: bool, base: str) -> tuple[list[Finding], list[str]]:
    """The stale-path sweep for each checkout the given paths (or the cwd) belong to, once each,
    and one line per broken git probe, so a failed sweep exits nonzero like _file_findings."""
    roots: list[Path] = []
    for path in paths:
        located = locate(path)
        if located is not None and located[0] not in roots:
            roots.append(located[0])
    if not roots and (root := _repo_root(Path.cwd())) is not None:
        roots = [root]
    found: list[Finding] = []
    failures: list[str] = []
    for sweep_root in roots:
        try:
            found += stale_findings(sweep_root, staged, base)
        except ToolFailed as exc:
            if str(exc) not in failures:
                failures.append(str(exc))
    return found, failures
