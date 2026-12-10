from __future__ import annotations

import os
import subprocess
from collections.abc import Iterator
from pathlib import Path

from .header import MAX_PATH_DEPTH, PATCH_KEYS, PATCH_PATH, PATH_KEYS, PROBE_TIMEOUT, ToolFailed


def _named_paths(value: object, depth: int = 0) -> Iterator[str]:
    """Strings under a path key and items of a `paths` list, in order, searched MAX_PATH_DEPTH levels deep."""
    if depth > MAX_PATH_DEPTH:
        return
    if isinstance(value, list):
        for item in value:
            yield from _named_paths(item, depth + 1)
        return
    if not isinstance(value, dict):
        return
    for key, item in value.items():
        if key in PATH_KEYS and isinstance(item, str):
            yield item
        elif key == "paths" and isinstance(item, list):
            yield from (name for name in item if isinstance(name, str))
        yield from _named_paths(item, depth + 1)


def edited_paths(payload: dict) -> list[Path]:
    """Every file the tool call names, resolved against the payload cwd, in order, once each."""
    args = payload.get("tool_input")
    if not isinstance(args, dict):
        return []
    base = Path(str(payload.get("cwd") or os.getcwd()))
    names = [name for name in _named_paths(args) if name]
    patch_keys = (*PATCH_KEYS, "command") if payload.get("tool_name") == "apply_patch" else PATCH_KEYS
    for key in patch_keys:
        if isinstance(value := args.get(key), str):
            names += PATCH_PATH.findall(value)
    return list(dict.fromkeys(base / name for name in names))


def changed_lines(diff: str) -> set[int]:
    """New-side line numbers from `git diff -U0` hunk headers; a count of 0 is a pure deletion."""
    import unified  # here: a top-level import would grow the import closure test trees reach
    lines: set[int] = set()
    for _old_start, _old_count, start, count in unified.headers(diff):
        lines.update(range(start, start + count))
    return lines


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str] | None:
    """A git probe; None when git cannot run or answer in time, which skips the file."""
    try:
        return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True,
                              timeout=PROBE_TIMEOUT, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None


def locate(path: Path) -> tuple[Path, Path] | None:
    """(repo root, path relative to it), or None outside a git work tree."""
    path = path.resolve()
    proc = _git(path.parent, "rev-parse", "--show-toplevel")
    if proc is None or proc.returncode != 0:
        return None
    root = Path(proc.stdout.strip()).resolve()
    return root, path.relative_to(root)


def diff_paths(root: Path, path: str, *refs: str) -> list[str]:
    """The pathspec for a -U0 diff of path: with its rename or copy source, so git pairs them.

    A pathspec of the new path alone hides the source, and git mv would then mark every line changed.
    """
    found = _git(root, "diff", *refs, "-M", "-C", "--name-status", "--diff-filter=RC", "--no-color")
    for line in found.stdout.splitlines() if found and found.returncode == 0 else []:
        fields = line.split("\t")
        if len(fields) == 3 and fields[2] == path:
            return [fields[1], path]
    return [path]


def lines_changed(root: Path, rel: Path, base: str = "HEAD") -> set[int] | None:
    """Lines changed against base; None means every line (untracked file or no HEAD yet)."""
    path = rel.as_posix()
    tracked = _git(root, "ls-files", "--error-unmatch", "--", path)
    if not tracked or tracked.returncode != 0:
        return None
    # Without a HEAD this exits 128, so a staged file in an unborn repo counts every line.
    diff = _git(root, "diff", "-U0", "-M", "-C", "--no-color", "--no-ext-diff", "--no-textconv", base, "--",
                *diff_paths(root, path, base))
    return changed_lines(diff.stdout) if diff and diff.returncode == 0 else None


def staged_source(root: Path, rel: Path) -> tuple[str, set[int]] | None:
    """The staged text of rel and its lines changed against HEAD; None when rel has no staged change."""
    path = rel.as_posix()
    diff = _git(root, "diff", "--cached", "-U0", "-M", "-C", "--no-color", "--no-ext-diff", "--no-textconv", "--",
                *diff_paths(root, path, "--cached"))
    changed = changed_lines(diff.stdout) if diff and diff.returncode == 0 else None
    if changed == set():
        return None
    show = _git(root, "show", f":{path}")
    if changed is None or show is None or show.returncode != 0:
        raise ToolFailed(f"edit-check: git could not read the staged {path}")
    return show.stdout, changed


def _index_text(root: Path, path: str) -> str | None:
    """The staged text of path, None when the index does not hold it."""
    proc = _git(root, "show", f":{path}")
    return proc.stdout if proc is not None and proc.returncode == 0 else None
