#!/usr/bin/env python3
"""Merge-queue planner: order open pull requests, build one local integration branch, validate it, and
print the merge commands for the owner.

It never merges. A merge is the owner's action (AGENTS.md: an agent merges only when the user says
"merge #N" in that turn), so `plan` prints the ordered `gh pr merge --merge <n>` commands and stops.

Usage:
  merge_queue.py plan [--include N,...] [--exclude N,...] [--base origin/main]
                      [--strict] [--strict-runner PATH] [--budget PATH]

`plan` reads the open pull requests with `gh pr list` (at most 1000; narrow with --include/--exclude),
orders them bottom-up by stack (a pull whose base is another pull's head comes after it; independent
pulls by number), and builds a scratch worktree under .worktrees/ on
`<base>-merge-batch-<timestamp>`. Each pull is merged with --no-ff. A pull whose base is a pull that
was left out (draft, filtered) or aborted is aborted too: its head carries the other pull's commits,
so merging it would land them anyway. On a conflict it classifies each file:

  mechanical  a plain line merge of both sides (`git merge-file`) is tried and kept only when it
              merges cleanly, with no markers
  semantic    that merge conflicts, or a derived-file resolver refuses, so that pull is aborted,
              its files and the reason are recorded, and the next pull is tried

A derived file has a resolver, keyed by its name, that the queue owns instead of aborting:
hub-budget.toml keeps the base entries (a cap never rises and a classified count is never stored) and
re-adds the planned classified entries a side adds for paths that side's tree holds (plan-less ones are
derived at gate time, not spliced); suite-budget.toml keeps the lower
numeric value of each ceiling on both sides, and base for everything else. A resolved file is recorded
as `mechanical (derived-file resolver: <path>)`, distinct from a plain line merge.

A resolution keeps the file a file (a symlink path or a symlink stage is refused) and the ours stage's
executable bit.

After the merges and before validation, the batch's coupling measures are reconciled against the
ceilings recorded at its base (folder ceilings, or `[nccd_packages]` prod and internal ceilings
measured in package mode when the budget carries those instead). A measure BELOW its ceiling gets one commit lowering exactly those
ceilings to the measured 2dp value, because a ceiling above today's measure blocks every later push;
a measure ABOVE its ceiling is never raised, and fails validation naming the folder and the pulls whose
files read there. Each such entry names the pulls that caused the drop, so the owner knows the ceiling
change belongs with the batch.

The final tree is validated once: `coupling.py --against <base>` (and `--budget PATH` when given),
or `coupling.py --packages --budget PATH` when the budget carries package ceilings and no folder
ceilings,
then `impact.py run` scoped to the units the merged tree reaches. `--strict` also runs the full suite
through the batch worktree's own runner: the repo rule is that `tests/run.sh --strict` runs at most
once per PR, before the merge, and only when the user asks for it (AGENTS.md, Tests). The runner is
injected (`--strict-runner`, or `dt merge-queue` passes the repo's), because lib/ names no other
folder, and the run goes through longrun.sh with the host-wide `strict` slots.

Exit codes: 0 every pull merged and validated, 1 validation failed, 2 a conflict aborted a pull,
3 usage or environment. A returned plan keeps its worktree for inspection; one that raises removes
the worktree and its branch, and the refs/merge-queue scratch refs are always removed.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import re
import shlex
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NoReturn

sys.path.insert(0, str(Path(__file__).resolve().parent))
import coupling
import impact

GIT_TIMEOUT = 120
GH_TIMEOUT = 120
VALIDATE_TIMEOUT = 3600
WORKTREES = ".worktrees"
PR_FIELDS = "number,headRefName,baseRefName,isDraft,title"
# gh lists one page; a plan that cannot see every open pull must refuse rather than order a partial stack.
PR_LIMIT = 1000
LOGRUN = re.compile(r"log=\S+")
# Derived files the queue resolves itself, by file name, so every folder's file matches.
HUB_BUDGET = "hub-budget.toml"
SUITE_BUDGET = "suite-budget.toml"
SECTION = re.compile(r"^\s*(hub|dirs)\s*=\s*\[")
NUMBER = re.compile(r"^(\s*[^=#\s][^=#]*=\s*)([-+]?\d+(?:\.\d+)?)(.*)$")


class QueueError(Exception):
    """The plan cannot be built: a bad argument, a missing tool, or a repository it cannot read."""


class QueueParser(argparse.ArgumentParser):
    """Argparse that reports a usage error as QueueError, so the plan's documented exit 3 holds."""

    def error(self, message: str) -> NoReturn:
        raise QueueError(message)


def git(root: Path, *args: str, check: bool = True, timeout: float = GIT_TIMEOUT) -> subprocess.CompletedProcess[str]:
    """Run git in `root`; a failure raises when `check`, else its result comes back for the caller to judge."""
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=timeout,
                          env=impact.cleaned_env())
    if check and done.returncode:
        raise QueueError(f"git {' '.join(args)} failed in {root}: {done.stderr.strip()[:300]}")
    return done


def gh(root: Path, *args: str, timeout: float = GH_TIMEOUT) -> subprocess.CompletedProcess[str]:
    """Run gh in `root`: unlike git it has no -C flag, so the checkout is its working directory."""
    return subprocess.run(["gh", *args], cwd=str(root), capture_output=True, text=True, timeout=timeout,
                          env=impact.cleaned_env())


def checkout_root(where: Path) -> Path:
    """The top of the checkout `where` sits in."""
    done = subprocess.run(["git", "-C", str(where), "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                          timeout=GIT_TIMEOUT, env=impact.cleaned_env())
    if done.returncode:
        raise QueueError(f"not inside a git checkout: {where}")
    return Path(done.stdout.strip())


def open_prs(root: Path) -> list[dict[str, Any]]:
    """Every open pull request, as gh lists it, or a refusal when the page may be cut short."""
    done = gh(root, "pr", "list", "--state", "open", "--json", PR_FIELDS, "--limit", str(PR_LIMIT))
    if done.returncode:
        raise QueueError(f"gh pr list failed: {done.stderr.strip()[:300] or done.stdout.strip()[:300]}")
    try:
        pulls = json.loads(done.stdout or "[]")
    except ValueError as error:
        raise QueueError(f"gh pr list printed no pull request list: {error}") from error
    if not isinstance(pulls, list):
        raise QueueError("gh pr list printed something other than a list")
    if len(pulls) >= PR_LIMIT:
        raise QueueError(f"gh listed {len(pulls)} open pull requests, the whole page, so more may exist; "
                         f"narrow the batch with --include or --exclude")
    return pulls


def ordered(pulls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Bottom-up by stack, then by number: a pull waits for the open pull its base is the head of."""
    remaining = {pull["number"]: pull for pull in pulls}
    result: list[dict[str, Any]] = []
    while remaining:
        heads = {pull["headRefName"] for pull in remaining.values()}
        ready = sorted((pull for pull in remaining.values() if pull["baseRefName"] not in heads),
                       key=lambda pull: pull["number"])
        if not ready:
            cycle = ", ".join(f"#{number} {pull['headRefName']} <- {pull['baseRefName']}"
                              for number, pull in sorted(remaining.items()))
            raise QueueError(f"the open pull requests form a cycle, so no stack order exists: {cycle}")
        for pull in ready:
            result.append(pull)
            del remaining[pull["number"]]
    return result


def selected(pulls: list[dict[str, Any]], include: set[int], exclude: set[int]
             ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(the pulls to plan, the pulls left out with a reason). Include limits, exclude removes, drafts wait."""
    kept, left = [], []
    for pull in pulls:
        if include and pull["number"] not in include:
            left.append({**pull, "reason": "not in --include"})
        elif pull["number"] in exclude:
            left.append({**pull, "reason": "in --exclude"})
        elif pull["isDraft"]:
            left.append({**pull, "reason": "draft"})
        else:
            kept.append(pull)
    return kept, left


def batch_name(root: Path, base_name: str, stamp: str) -> tuple[Path, str]:
    """A worktree path and branch no earlier batch holds, together: a free path with a taken branch still clashes."""
    count = 1
    while True:
        suffix = stamp if count == 1 else f"{stamp}-{count}"
        worktree = root / WORKTREES / f"merge-batch-{suffix}"
        branch = f"{base_name}-merge-batch-{suffix}"
        taken = worktree.exists() or git(root, "rev-parse", "--verify", f"refs/heads/{branch}",
                                        check=False).returncode == 0
        if not taken:
            return worktree, branch
        count += 1


def inside(root: Path, worktree: Path, path: Path | None) -> Path | None:
    """The same path inside the batch worktree: a caller's checkout path maps onto it by its relative part."""
    if path is None:
        return None
    path = Path(path)
    if not path.is_absolute():
        return worktree / path
    try:
        return worktree / path.relative_to(root)
    except ValueError:
        return path


def stage(worktree: Path, number: int, path: str) -> bytes | None:
    """One merge stage of a conflicted file (1 base, 2 ours, 3 theirs), or None when it has none."""
    done = subprocess.run(["git", "-C", str(worktree), "show", f":{number}:{path}"], capture_output=True,
                          timeout=GIT_TIMEOUT, env=impact.cleaned_env())
    return done.stdout if done.returncode == 0 else None


def stage_modes(worktree: Path, path: str) -> dict[int, str]:
    """Each merge stage's file mode, keyed by stage: 120000 marks a symlink no line merge may replace."""
    done = subprocess.run(["git", "-C", str(worktree), "ls-files", "-u", "--", path], capture_output=True,  # scan-ok: one conflicted path is the pathspec
                          text=True, timeout=GIT_TIMEOUT, env=impact.cleaned_env())
    found = {}
    for line in done.stdout.splitlines():
        meta = line.split("\t", 1)[0].split()
        if len(meta) >= 3 and meta[2].isdigit():
            found[int(meta[2])] = meta[0]
    return found


def take_both(worktree: Path, path: str) -> bool:
    """Resolve one conflicted file by a plain line merge of both sides; False when it conflicts or cannot be
    written as the same kind of file. `git merge-file` is the proof: it merges only disjoint changes."""
    target = worktree / path
    if target.is_symlink():
        return False
    modes = stage_modes(worktree, path)
    if "120000" in modes.values():
        return False
    base, ours, theirs = (stage(worktree, number, path) for number in (1, 2, 3))
    if base is None or ours is None or theirs is None:
        return False
    with tempfile.TemporaryDirectory() as scratch:
        files = []
        # merge-file takes <current> <base> <other>: ours is the file it writes the result into.
        for name, blob in (("ours", ours), ("base", base), ("theirs", theirs)):
            written = Path(scratch) / name
            written.write_bytes(blob)
            files.append(str(written))
        done = subprocess.run(["git", "merge-file", *files], capture_output=True, timeout=GIT_TIMEOUT,
                              env=impact.cleaned_env())
        merged = Path(files[0]).read_bytes()
    if done.returncode or b"<<<<<<<" in merged or b">>>>>>>" in merged:
        return False
    target.write_bytes(merged)
    mode = modes.get(2) or modes.get(3) or "100644"
    current = target.stat().st_mode
    target.chmod(current | 0o111 if mode == "100755" else current & ~0o111)
    return True


def hub_sections(text: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """One budget text's hub and dirs entries, parsed by push_gate's own reader so the shapes agree."""
    import push_gate  # same folder; imported here so a plan that reads no budget pays nothing
    return push_gate.hub_entries(text), push_gate.dir_entries(text)


def tree_files(worktree: Path, rev: str) -> set[str]:
    """Every path in one side's tree (HEAD is ours, MERGE_HEAD the pull), or nothing when it cannot list."""
    done = git(worktree, "ls-tree", "-r", "--name-only", rev, check=False)
    return set(done.stdout.splitlines()) if done.returncode == 0 else set()


def present(names: set[str], section: str, path: str) -> bool:
    """Whether a budget entry's subject exists in a side's tree: a file, a listing, or the name list."""
    if section == "dirs":
        if path in (impact.NAMES, "./"):
            return True
        return any(name.startswith(path) for name in names)
    return path in names


def splice_entries(text: str, section: str, new_lines: list[str]) -> str:
    """Append rendered entry lines to one section, keeping every base line as it was. An absent section
    is added at the end; an inline list, which has no line to splice into, keeps the base text."""
    if not new_lines:
        return text
    lines = text.splitlines(keepends=True)
    header = next((index for index, line in enumerate(lines)
                   if (match := SECTION.match(line)) and match[1] == section), None)
    if header is None:
        if text and not text.endswith("\n"):
            text += "\n"
        return text + f"{section} = [\n" + "".join(new_lines) + "]\n"
    end = next((index for index in range(header + 1, len(lines)) if lines[index].strip() == "]"), None)
    if end is None:
        return text
    lines[end:end] = [line if line.endswith("\n") else line + "\n" for line in new_lines]
    return "".join(lines)


def hub_recount(target: Path) -> str:
    """Drop any stored classified count the base still carries; the gate derives the real counts."""
    try:
        import push_gate
    except ImportError:  # not in this checkout: say so rather than pretend a count was refreshed
        return "counts left to the gate (push_gate unavailable in-process)"
    changed = push_gate.hub_sync_file(target, check=False)
    return (f"dropped {len(changed)} stored classified count(s); the gate derives them" if changed
            else "no stored classified count; the gate derives them")


def merge_hub_side(text: str, blob: bytes, rev: str, worktree: Path,
                   known: dict[str, set[str]]) -> tuple[str | None, int, int]:
    """One side's entries spliced into a base text: (text, added, skipped-caps), or no text when the
    side does not parse. A path the base (or the other side) already listed is left as base had it."""
    import push_gate  # push_gate's own writer renders each entry, below
    try:
        sides = hub_sections(blob.decode())
    except (UnicodeDecodeError, ValueError):
        return None, 0, 0
    names = tree_files(worktree, rev)
    added = skipped = 0
    for section, entries in zip(("hub", "dirs"), sides, strict=True):
        fresh = []
        for entry in entries:
            if entry["path"] in known[section]:
                continue
            known[section].add(entry["path"])
            if entry["kind"] != "classified":
                skipped += 1
                continue
            if not str(entry.get("plan", "")).strip():
                continue  # a plan-less classified entry is a derived disposition, not policy to splice
            if not present(names, section, entry["path"]):
                continue
            # Stripped of `readers`, a classified entry never stores its derived count (this loop
            # only ever adds classified entries).
            fresh.append(push_gate._hub_section_lines([{key: value for key, value in entry.items()
                                                        if key != "readers"}])[0])
        text = splice_entries(text, section, sorted(fresh))
        added += len(fresh)
    return text, added, skipped


def resolve_hub_budget(worktree: Path, path: str) -> dict[str, Any] | None:
    """Resolve a conflicted hub-budget.toml from the base: keep its entries (a cap is human-owned and
    may not rise), then re-add each side's classified entry carrying a plan for a path that side's tree
    holds. A side's cap entry, cap-to-classified conversion and plan-less classified entry (a derived
    disposition, not policy) are skipped, and no classified entry stores a count."""
    base, ours, theirs = (stage(worktree, number, path) for number in (1, 2, 3))
    if base is None or ours is None or theirs is None:
        return None
    try:
        text = base.decode()
        found = hub_sections(text)
    except (UnicodeDecodeError, ValueError):
        return None
    known = {"hub": {entry["path"] for entry in found[0]}, "dirs": {entry["path"] for entry in found[1]}}
    added = skipped = 0
    for blob, rev in ((ours, "HEAD"), (theirs, "MERGE_HEAD")):
        merged, more_added, more_skipped = merge_hub_side(text, blob, rev, worktree, known)
        if merged is None:
            return None
        text, added, skipped = merged, added + more_added, skipped + more_skipped
    try:
        hub_sections(text)
    except ValueError:
        return None
    target = worktree / path
    target.write_text(text)
    note = hub_recount(target)
    return {"path": path, "marker": f"mechanical (derived-file resolver: {path})",
            "detail": f"kept base; re-added {added} entr{'y' if added == 1 else 'ies'}, "
                      f"skipped {skipped} cap change(s); {note}"}


def numeric_keys(text: str) -> dict[str, float]:
    """Each key assigned a number in a budget text; a comment or a non-numeric value is left out."""
    found = {}
    for line in text.splitlines():
        name, sep, tail = line.partition("=")
        if not sep or line.lstrip().startswith("#"):
            continue
        try:
            found[name.strip()] = float(tail.split("#", 1)[0].strip())
        except ValueError:
            continue
    return found


def resolve_suite_budget(worktree: Path, path: str) -> dict[str, Any] | None:
    """Resolve a conflicted suite-budget.toml: per key, the lower number either side carries (a ceiling
    only falls); every non-numeric line, and a key only a side has, stays as the base wrote it."""
    base, ours, theirs = (stage(worktree, number, path) for number in (1, 2, 3))
    if base is None or ours is None or theirs is None:
        return None
    try:
        text = base.decode()
        sides = [numeric_keys(blob.decode()) for blob in (ours, theirs)]
    except UnicodeDecodeError:
        return None
    known = numeric_keys(text)
    lowered = 0
    out = []
    for line in text.splitlines(keepends=True):
        match = NUMBER.match(line)
        key = line.partition("=")[0].strip()
        if match and key in known:
            values = [side[key] for side in sides if key in side]
            low = min(values) if values else known[key]
            if low < known[key]:
                lowered += 1
            line = f"{match[1]}{low:g}{match[3]}"
        out.append(line)
    (worktree / path).write_text("".join(out))
    return {"path": path, "marker": f"mechanical (derived-file resolver: {path})",
            "detail": f"per key the lower side; {lowered} ceiling(s) lowered; non-numeric lines kept from base"}


# Checked by file name, in this order. A resolver returns the resolution record, or None to abort.
DERIVED_FILES: tuple[tuple[str, Callable[[Path, str], dict[str, Any] | None]], ...] = (
    (HUB_BUDGET, resolve_hub_budget),
    (SUITE_BUDGET, resolve_suite_budget),
)


def resolver_for(path: str) -> Callable[[Path, str], dict[str, Any] | None] | None:
    """The derived-file resolver for this path, or None: matched by file name, so any folder's file works."""
    name = path.rsplit("/", 1)[-1]
    return next((resolve for pattern, resolve in DERIVED_FILES if fnmatch.fnmatchcase(name, pattern)), None)


def classify_conflicts(worktree: Path, conflicted: list[str]
                       ) -> tuple[list[str], list[str], list[dict[str, Any]]]:
    """Split conflicted paths into (semantic aborts, plain line merges, derived-file resolutions)."""
    semantic: list[str] = []
    disjoint: list[str] = []
    resolved: list[dict[str, Any]] = []
    for path in conflicted:
        resolve = resolver_for(path)
        if resolve is not None:
            entry = resolve(worktree, path)
            if entry is None:
                semantic.append(path)
            else:
                resolved.append(entry)
        else:
            disjoint.append(path)  # a candidate for take_both; merge-file refusing it makes it semantic there
    return semantic, disjoint, resolved


def merge_one(worktree: Path, pull: dict[str, Any], head: str) -> dict[str, Any]:
    """Merge one pull with --no-ff, resolving mechanical and derived-file conflicts and aborting a semantic one."""
    number, title = pull["number"], pull.get("title", "")
    done = git(worktree, "merge", "--no-ff", "--no-edit", "-m",
               f"Merge pull request #{number}: {title}", head, check=False)
    if done.returncode == 0:
        return {"number": number, "title": title, "head": head, "status": "merged",
                "merge_commit": git(worktree, "rev-parse", "HEAD").stdout.strip()}
    if done.returncode != 1:
        git(worktree, "merge", "--abort", check=False)
        return {"number": number, "title": title, "head": head, "status": "aborted", "files": [],
                "reason": (done.stderr.strip() or done.stdout.strip() or "git merge failed")[:300]}
    conflicted = [name for name in git(worktree, "diff", "--name-only", "--diff-filter=U").stdout.splitlines() if name]
    semantic, disjoint, resolved = classify_conflicts(worktree, conflicted)
    if semantic:
        git(worktree, "merge", "--abort", check=False)
        return {"number": number, "title": title, "head": head, "status": "aborted", "files": semantic,
                "reason": "semantic conflict: both sides change the same lines of these files"}
    unresolved = [path for path in disjoint if not take_both(worktree, path)]
    if unresolved:
        git(worktree, "merge", "--abort", check=False)
        return {"number": number, "title": title, "head": head, "status": "aborted", "files": unresolved,
                "reason": "semantic conflict: a plain merge of both sides still conflicts"}
    for path in conflicted:
        git(worktree, "add", "--", path)
    committed = git(worktree, "commit", "--no-edit", check=False)
    if committed.returncode:
        git(worktree, "merge", "--abort", check=False)
        return {"number": number, "title": title, "head": head, "status": "aborted", "files": conflicted,
                "reason": (committed.stderr.strip() or "the resolved merge did not commit")[:300]}
    return {"number": number, "title": title, "head": head, "status": "merged",
            "mechanical": disjoint, "resolved": resolved,
            "merge_commit": git(worktree, "rev-parse", "HEAD").stdout.strip()}


def merge_pull(root: Path, worktree: Path, pull: dict[str, Any]) -> dict[str, Any]:
    """Fetch one pull's head (refs/pull first, then its branch) and merge it; a failed fetch aborts only it."""
    number = pull["number"]
    target = f"refs/merge-queue/pr-{number}"
    fetched = git(root, "fetch", "-q", "--no-tags", "origin", f"+refs/pull/{number}/head:{target}", check=False)
    if fetched.returncode:
        fetched = git(root, "fetch", "-q", "--no-tags", "origin",
                      f"+refs/heads/{pull['headRefName']}:{target}", check=False)
    if fetched.returncode:
        return {"number": number, "title": pull.get("title", ""), "head": "", "status": "aborted", "files": [],
                "reason": f"cannot fetch {pull['headRefName']} (neither refs/pull/{number}/head nor the branch): "
                          f"{fetched.stderr.strip()[:200]}"}
    head = git(root, "rev-parse", target).stdout.strip()
    return merge_one(worktree, pull, head)


def base_budget(root: Path, base: str, budget: Path | None) -> str | None:
    """The budget text at the base commit, or the file itself when it lives outside the checkout."""
    if budget is None:
        return None
    path = Path(budget)
    if not path.is_absolute():
        path = root / path
    try:
        relative = path.relative_to(root).as_posix()
    except ValueError:
        return path.read_text() if path.is_file() else None
    shown = git(root, "show", f"{base}:{relative}", check=False)
    return shown.stdout if shown.returncode == 0 else None


def ceilings(text: str | None) -> tuple[float | None, dict[str, float]]:
    """The repo-wide and per-folder NCCD ceilings of a budget text, parsed by coupling's own reader."""
    if text is None:
        return None, {}
    with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as handle:
        handle.write(text)
        scratch = Path(handle.name)
    try:
        return coupling.nccd_budget(scratch)
    finally:
        scratch.unlink()


def package_ceilings(text: str | None) -> tuple[float | None, dict[str, float]]:
    """The `[nccd_packages]` ceilings of a budget text (prod plus per-package internal caps),
    parsed by coupling's own reader; an unreadable text names none, for the caller to fall back."""
    if not text:
        return None, {}
    try:
        return coupling.budget_packages_from_text(text)
    except ValueError:
        return None, {}


def contributing(worktree: Path, merged: list[dict[str, Any]], name: str) -> list[int]:
    """The merged pulls whose own merge changed a file of `name` (`repo` means any file)."""
    everything = [line for line in git(worktree, "ls-tree", "-r", "--name-only", "HEAD").stdout.splitlines() if line]
    targets = set(everything) if name == "repo" else {path for path in everything if path.startswith(name + "/")}
    found = []
    for pull in merged:
        commit = pull.get("merge_commit")
        if not commit:
            continue
        changed = git(worktree, "diff", "--name-only", f"{commit}^1", commit, check=False).stdout.splitlines()
        if targets & set(changed):
            found.append(pull["number"])
    return found


def rewritten(text: str, lowered: dict[str, float]) -> str:
    """The budget text with exactly these ceilings lowered, keeping its spacing, comments and line endings."""
    out = []
    section = ""
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        if stripped.startswith("["):
            section = stripped[1:].split("]", 1)[0].strip()
            out.append(line)
            continue
        name, sep, tail = line.partition("=")
        key = name.strip()
        if section == "nccd_packages":
            try:
                key = coupling._pkg_budget_key(key, "budget")
            except ValueError:
                pass
        wanted = (lowered.get(key) if section in ("nccd_folders", "nccd_packages")
                  else lowered.get("repo") if key == "max_nccd" else None)
        if not sep or wanted is None:
            out.append(line)
            continue
        _value, hashmark, comment = tail.partition("#")
        ending = "\n" if line.endswith("\n") else ""
        note = f"  #{comment.strip()}" if hashmark and comment.strip() else ""
        out.append(f"{name}= {wanted:.2f}{note}{ending}")
    return "".join(out)


def reconcile(root: Path, worktree: Path, base: str, merged: list[dict[str, Any]],
              budget: Path | None) -> dict[str, Any]:
    """Judge the batch's coupling measures against the base ceilings: lower those the batch fell below in
    one commit, and report any it rose above (never raise one). A ceiling left above today's measure blocks
    every later push, so the batch that lowered the measure owns the drop."""
    outcome: dict[str, Any] = {"commit": None, "lowered": {}, "raised": {}}
    batch = inside(root, worktree, budget)
    if batch is None or not merged:
        return outcome
    ceiling, caps = ceilings(base_budget(root, base, budget))
    if ceiling is not None or caps:
        _added, _was, now, _was_folders, now_folders = coupling.against(worktree, base, batch)
        measured = {"repo": round(now[1], 2)} if ceiling is not None else {}
        measured |= {name: round(value, 2) for name, value in now_folders.items()}
        limits = {"repo": ceiling, **caps}
    else:
        # The enforced ruler is package mode: prod graph plus the capped packages' internal graphs.
        prod_cap, pkg_caps = package_ceilings(base_budget(root, base, budget))
        if prod_cap is None:
            return outcome
        found = coupling.package_report(coupling.checkout(worktree))
        measured = {"prod": round(found["prod"]["nccd"], 2)}
        measured |= {name: round(found["internal"][name]["nccd"], 2)
                     for name in pkg_caps if name in found["internal"]}
        limits = {"prod": prod_cap, **pkg_caps}
    for name, value in sorted(measured.items()):
        cap = limits.get(name)
        if cap is None:
            continue
        pulls = contributing(worktree, merged, "repo" if name in ("repo", "prod") else name)
        if value > cap:
            outcome["raised"][name] = {"ceiling": cap, "measured": value, "pulls": pulls}
        elif value < cap:
            outcome["lowered"][name] = {"ceiling": cap, "measured": value, "pulls": pulls}
    if outcome["raised"] or not outcome["lowered"]:
        return outcome
    try:
        batch.relative_to(worktree)
    except ValueError:
        # The budget lives outside the batch: report the drop, never rewrite the caller's file.
        return outcome
    text = batch.read_text()
    batch.write_text(rewritten(text, {name: entry["measured"] for name, entry in outcome["lowered"].items()}))
    git(worktree, "add", "--", str(batch))
    named = "; ".join(f"{name} {entry['ceiling']:g} -> {entry['measured']:.2f}"
                      for name, entry in sorted(outcome["lowered"].items()))
    pulls = sorted({number for entry in outcome["lowered"].values() for number in entry["pulls"]})
    message = ("chore(merge-queue): lower the coupling ceilings the batch lowered\n\n"
               f"The combined batch tree measures {named}, below the ceilings recorded on its base. "
               "A ceiling left above today's measure blocks every later push, so it moves down with the "
               "measure; the pulls whose files read there are "
               + (", ".join(f"#{number}" for number in pulls) or "none named") + ".")
    # Scratch-only: this commit lives and dies in the batch worktree, so the installed hooks are skipped.
    git(worktree, "-c", "user.name=merge-queue", "-c", "user.email=merge-queue@localhost",
        "commit", "-q", "--no-verify", "-m", message)
    outcome["commit"] = git(worktree, "rev-parse", "HEAD").stdout.strip()
    return outcome


def ceiling_failure(outcome: dict[str, Any]) -> dict[str, Any]:
    """The validation entry for a batch that rose above a ceiling, naming the folder and its pulls."""
    named = "; ".join(f"{name}: {entry['measured']:.2f} > ceiling {entry['ceiling']:g} "
                      f"(pull(s) {', '.join(f'#{number}' for number in entry['pulls']) or 'none named'})"
                      for name, entry in sorted(outcome["raised"].items()))
    return {"name": "coupling ceilings", "ok": False, "code": 1,
            "detail": f"the batch rose above a recorded ceiling, so no ceiling is raised: {named}"}


def validate_coupling(worktree: Path, base: str, budget: Path | None) -> dict[str, Any]:
    """The tree's coupling: with a package-mode budget (no folder ceilings) the enforced ruler,
    `coupling.py --packages --budget`; otherwise the folder graph against the base, with its
    folder ceilings when a budget names them."""
    tool = str(Path(__file__).with_name("coupling.py"))
    command = [sys.executable, "-B", tool, "--against", base]
    if budget:
        text = budget.read_text() if budget.is_file() else ""
        ceiling, caps = ceilings(text)
        prod_cap, _pkg_caps = package_ceilings(text)
        if prod_cap is not None and ceiling is None and not caps:
            command = [sys.executable, "-B", tool, "--packages", "--budget", str(budget)]
        else:
            command += ["--budget", str(budget)]
    done = subprocess.run(command, cwd=str(worktree), capture_output=True, text=True, timeout=VALIDATE_TIMEOUT,
                         env=impact.cleaned_env())
    tail = "\n".join((done.stdout + done.stderr).splitlines()[-20:])
    return {"name": "coupling", "ok": done.returncode == 0, "code": done.returncode, "detail": tail}


def validate_impact(worktree: Path) -> dict[str, Any]:
    """Run the units the merged tree makes stale; their records are the evidence the push gate reads."""
    command = [sys.executable, "-B", str(Path(__file__).with_name("impact.py")), "run"]
    done = subprocess.run(command, cwd=str(worktree), capture_output=True, text=True, timeout=VALIDATE_TIMEOUT,
                         env=impact.cleaned_env())
    tail = "\n".join((done.stdout + done.stderr).splitlines()[-20:])
    return {"name": "impact", "ok": done.returncode == 0, "code": done.returncode, "detail": tail}


def strict_check(worktree: Path, runner: Path) -> dict[str, Any]:
    """The owner-authorized full run, through longrun.sh and the host-wide strict slots."""
    started = subprocess.run([str(impact.LONGRUN), "start", "strict", "--serial", "strict:2", "--",
                              str(runner), "--strict"], cwd=str(worktree), capture_output=True, text=True,
                             timeout=GIT_TIMEOUT, env=impact.cleaned_env())
    found = LOGRUN.search(started.stdout)
    if not found:
        return {"name": "strict", "ok": False, "code": 3,
                "detail": f"longrun did not start the strict run: {(started.stderr or started.stdout).strip()[:300]}"}
    # The line is shell-quoted (a path may hold spaces), so unquote it as the shell would.
    try:
        log = shlex.split(found[0])[0].partition("=")[2]
    except ValueError:
        return {"name": "strict", "ok": False, "code": 3, "detail": f"cannot read the log path: {found[0][:300]}"}
    try:
        waited = subprocess.run([str(impact.LONGRUN), "wait", log, "--max", "0"], cwd=str(worktree),
                               capture_output=True, text=True, timeout=VALIDATE_TIMEOUT, env=impact.cleaned_env())
    except subprocess.TimeoutExpired:
        return {"name": "strict", "ok": False, "code": 124, "detail": f"strict run {log} did not finish in time"}
    return {"name": "strict", "ok": waited.returncode == 0, "code": waited.returncode, "detail": f"strict run {log}"}


@dataclass
class Request:
    """What one plan asks for: the base, the pull numbers to take or leave, and the optional long checks."""

    base: str = "origin/main"
    include: set[int] = field(default_factory=set)
    exclude: set[int] = field(default_factory=set)
    strict: bool = False
    strict_runner: Path | None = None
    budget: Path | None = None
    stamp: str | None = None


def run_batch(root: Path, worktree: Path, queue: list[dict[str, Any]],
              left: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Merge the ordered pulls; a pull stacked on one left out or aborted is aborted rather than landing it."""
    merged: list[dict[str, Any]] = []
    aborted: list[dict[str, Any]] = []
    blocked = {pull["headRefName"]: f"#{pull['number']} is left out ({pull['reason']})" for pull in left}
    for pull in queue:
        if pull["baseRefName"] in blocked:
            aborted.append({"number": pull["number"], "title": pull.get("title", ""), "head": "",
                            "status": "aborted", "files": [],
                            "reason": f"its base {pull['baseRefName']} did not merge: {blocked[pull['baseRefName']]}"})
            blocked[pull["headRefName"]] = f"#{pull['number']} depends on a pull that did not merge"
            continue
        outcome = merge_pull(root, worktree, pull)
        (merged if outcome["status"] == "merged" else aborted).append(outcome)
        if outcome["status"] != "merged":
            blocked[pull["headRefName"]] = f"#{pull['number']} did not merge"
    return merged, aborted


def validate_batch(root: Path, worktree: Path, base: str, merged: list[dict[str, Any]],
                   request: Request) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Reconcile the ceilings, then validate the batch tree (coupling, scoped impact, requested strict)."""
    reconciled = reconcile(root, worktree, base, merged, request.budget)
    validation: list[dict[str, Any]] = []
    if reconciled["raised"]:
        validation.append(ceiling_failure(reconciled))
    if merged:
        validation.append(validate_coupling(worktree, base, inside(root, worktree, request.budget)))
        validation.append(validate_impact(worktree))
        runner = inside(root, worktree, request.strict_runner)
        if request.strict:
            if all(check["ok"] for check in validation) and runner is not None:
                validation.append(strict_check(worktree, runner))
            else:
                validation.append({"name": "strict", "ok": None, "code": None,
                                   "detail": "not run: an earlier check failed"})
    return reconciled, validation


def plan(root: Path, request: Request | None = None) -> dict[str, Any]:
    """The whole plan as data: what merged, what aborted, the validation, and the owner's merge commands."""
    root = Path(root)
    request = request or Request()
    if not impact.primary(root):
        raise QueueError(f"{root} is a linked worktree; run the plan from the primary checkout")
    if request.strict and request.strict_runner is None:
        raise QueueError("--strict needs the suite runner: pass --strict-runner, or run `dt merge-queue`")
    pulls, left = selected(open_prs(root), request.include, request.exclude)
    queue = ordered(pulls)
    base_sha = git(root, "rev-parse", "--verify", f"{request.base}^{{commit}}").stdout.strip()
    stamp = request.stamp or datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    worktree, branch = batch_name(root, request.base.rsplit("/", 1)[-1], stamp)
    (root / WORKTREES).mkdir(exist_ok=True)
    git(root, "worktree", "add", "-q", "-b", branch, str(worktree), base_sha)
    targets = [f"refs/merge-queue/pr-{pull['number']}" for pull in queue]
    try:
        merged, aborted = run_batch(root, worktree, queue, left)
        reconciled, validation = validate_batch(root, worktree, base_sha, merged, request)
        if aborted:
            code = 2
        elif any(check["ok"] is False for check in validation):
            code = 1
        else:
            code = 0
        result = {"base": request.base, "base_commit": base_sha, "branch": branch, "worktree": str(worktree),
                  "merged": merged, "aborted": aborted, "left_out": left, "reconcile": reconciled,
                  "validation": validation,
                  "commands": [f"gh pr merge --merge {pull['number']}" for pull in merged], "exit": code}
    except BaseException:
        git(root, "worktree", "remove", "--force", str(worktree), check=False)
        git(root, "branch", "-D", branch, check=False)
        raise
    finally:
        for target in targets:
            git(root, "update-ref", "-d", target, check=False)
    return result


def summary(result: dict[str, Any]) -> str:
    """The human half of the output: what merged, what aborted, the validation, and the owner's commands."""
    rows = [f"merge-queue: {result['base']} ({result['base_commit'][:12]}), "
            f"{len(result['merged'])} merged, {len(result['aborted'])} aborted"]
    rows += [f"  merged #{pull['number']} {pull['title']}" for pull in result["merged"]]
    rows += [f"  resolved #{pull['number']} {entry['marker']}: {entry['detail']}"
             for pull in result["merged"] for entry in pull.get("resolved", [])]
    rows += [f"  aborted #{pull['number']} ({pull['reason']}): {', '.join(pull['files']) or 'no file named'}"
             for pull in result["aborted"]]
    rows += [f"  left out #{pull['number']}: {pull['reason']}" for pull in result["left_out"]]
    reconciled = result["reconcile"]
    rows += [f"  lowered ceiling {name} {entry['ceiling']:g} -> {entry['measured']:.2f} "
             f"(pull(s) {', '.join(f'#{number}' for number in entry['pulls']) or 'none named'})"
             for name, entry in sorted(reconciled["lowered"].items())]
    rows += [f"  ABOVE ceiling {name} {entry['measured']:.2f} > {entry['ceiling']:g} "
             f"(pull(s) {', '.join(f'#{number}' for number in entry['pulls']) or 'none named'})"
             for name, entry in sorted(reconciled["raised"].items())]
    if reconciled["commit"]:
        rows.append(f"  reconciliation commit {reconciled['commit'][:12]}")
    rows += [f"  {check['name']}: {'pass' if check['ok'] else 'fail' if check['ok'] is False else 'not run'}"
             f"{' (' + check['detail'].splitlines()[-1] + ')' if check['detail'] else ''}"
             for check in result["validation"]]
    if result["commands"]:
        rows.append("the owner runs these, in order; this plan runs none of them:")
        rows += [f"  {command}" for command in result["commands"]]
    rows.append(f"worktree: {result['worktree']}")
    return "\n".join(rows)


def parser(prog: str = "dt merge-queue") -> argparse.ArgumentParser:
    """The plan command's parser, shared by the script and `dt merge-queue`."""
    top = QueueParser(prog=prog, description="Order open pull requests, validate one integration branch, "
                                             "and print the merge commands for the owner.")
    verbs = top.add_subparsers(dest="action", required=True)
    run = verbs.add_parser("plan", help="build and validate one integration branch",
                           description="Build and validate one integration branch; never merge.")
    run.add_argument("--include", type=numbers, default=set(), metavar="N,...", help="only these pull numbers")
    run.add_argument("--exclude", type=numbers, default=set(), metavar="N,...", help="never these pull numbers")
    run.add_argument("--base", default="origin/main", help="the branch the batch merges onto (default: origin/main)")
    run.add_argument("--strict", action="store_true",
                     help="also run the full suite; the owner must authorize it before the merge")
    run.add_argument("--strict-runner", type=Path, metavar="PATH",
                     help="the suite runner --strict starts (dt merge-queue supplies the repo's)")
    run.add_argument("--budget", type=Path, metavar="PATH", help="the NCCD ceiling file coupling reads")
    return top


def numbers(text: str) -> set[int]:
    """A comma-separated pull-number list, as --include and --exclude take it."""
    try:
        return {int(part) for part in text.split(",") if part.strip()}
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"pull numbers, comma separated: {text!r}") from error


def main(argv: list[str], strict_runner: Path | None = None, budget: Path | None = None) -> int:
    """Parse, plan, print JSON on stdout and the summary on stderr; returns the plan's exit code."""
    try:
        args = parser().parse_args(argv)
    except QueueError as error:
        print(f"merge-queue: {error}", file=sys.stderr)
        return 3
    try:
        repo = checkout_root(Path.cwd())
        result = plan(repo, Request(args.base, args.include, args.exclude, args.strict,
                                    args.strict_runner or strict_runner, args.budget or budget))
    except QueueError as error:
        print(f"merge-queue: {error}", file=sys.stderr)
        return 3
    except (OSError, subprocess.TimeoutExpired) as error:
        print(f"merge-queue: {error}", file=sys.stderr)
        return 3
    print(json.dumps(result, indent=2))
    print(summary(result), file=sys.stderr)
    return result["exit"]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
