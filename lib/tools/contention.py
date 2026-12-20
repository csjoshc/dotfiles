#!/usr/bin/env python3
"""Contention ratchet: a shared-interface file may not appear or grow without a split plan.

The measurement in the blast-radius report ranks files by open-PR touches plus churn, which
needs the network and access times. This check needs neither: it judges the committed hub
budget, the repo's own declaration of which files many units share, against its base.

  python3 -B contention.py --staged [--base <rev>]

The default base is the merge-base of HEAD with origin/main, not origin/main's tip:
entries main gained after the branch point are main's, not the branch's, so they are
neither removals the branch must explain nor ceilings it may raise to. An explicit
`--base` is judged exactly as given, against that revision (the merge-of-main
exemption below still applies when it names origin/main, as before).

`--staged` judges the index, which has no commit of its own: the commit it will become
sits on HEAD, so its branch point is the same merge-base(HEAD, origin/main). A merge
in progress is the exception, because that prospective commit's second parent is
MERGE_HEAD, not HEAD's history: when MERGE_HEAD is an ancestor of origin/main the
index is judged against it, just as a completed merge commit is judged against its
main parent. Both merged-parent cases take precedence over the merge-base, which for
a merge commit is usually that same parent anyway.

Rules, each deterministic from the base tree's budget text and the index's:

- a NEW entry (file or listing) must carry `plan = "..."`, the stated split plan for a new
  shared interface; without it the check refuses and names the path.
- a cap that became classified (its ceiling loosened to a mere record) needs the same plan.
- a planned classification keeps a plan until it becomes a cap or the path retires.
- every cap ceiling is compared with the ceiling at the base, whatever the entry's kind did
  in between: a cap raised over two commits (cap -> classified -> cap) is refused like a
  cap raised in one, because the base still holds the old ceiling.
- an entry, or a whole budget file, may not be deleted while the path it lists still exists
  in the index tree: removal and re-add would otherwise reset a ceiling. A deletion that
  follows a path removed from the tree is allowed.

Exit 1 on a refused change, 0 when the budget did not grow, and 0 with a note when the base
commit is missing (an initial commit has nothing to grow from), like the other ratchets.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import impact
import push_gate

Entry = dict[tuple[str, str], tuple[str, dict[str, Any]]]


def git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                          env=impact.cleaned_env())


def budget_files(root: Path, rev: str) -> list[str]:
    """The hub-budget files of a revision (`HEAD`) or of the index (`:`)."""
    listed = (git(root, "ls-files", "--cached") if rev == ":" else git(root, "ls-tree", "-r", "--name-only", rev))
    if listed.returncode:
        return []
    return sorted(line for line in listed.stdout.splitlines() if line.endswith(push_gate.HUB_BUDGET))


def texts(root: Path, rev: str) -> dict[str, str]:
    """Every budget file's text at a revision or in the index, by path."""
    found = {}
    for path in budget_files(root, rev):
        spec = f":{path}" if rev == ":" else f"{rev}:{path}"
        shown = git(root, "show", spec)
        if shown.returncode == 0:
            found[path] = shown.stdout
    return found


def entries(found: dict[str, str]) -> Entry:
    """(section, path) -> (budget file, entry) over every budget text, refusing a path listed twice."""
    result: Entry = {}
    for name, text in sorted(found.items()):
        hubs, dirs = push_gate.hub_entries(text), push_gate.dir_entries(text)
        for section, listed in (("hub", hubs), ("dirs", dirs)):
            for entry in listed:
                # A lockfile or built asset is not an interface (push_gate's exclusion): its
                # entry is ignored there, so removing or adding one is no ceiling change here.
                if section == "hub" and push_gate.excluded_hub(str(entry["path"])):
                    continue
                key = (section, str(entry["path"]))
                if key in result:
                    raise ValueError(f"{push_gate.HUB_BUDGET}: {key[1]!r} is listed in both "
                                     f"{result[key][0]} and {name}")
                result[key] = (name, entry)
    return result


def still_present(key: tuple[str, str], files: set[str]) -> bool:
    """Whether the index tree still holds what a budget entry names: a file, a listing's files,
    or a listing that always exists (`./`, `:names`)."""
    section, path = key
    if section == "hub":
        return path in files
    if path in ("./", impact.NAMES):
        return True
    return not path.endswith("/") or any(name.startswith(path) for name in files)


def _new_problems(base: Entry, now: Entry) -> list[str]:
    """New entries with no stated split plan."""
    found = []
    for key, (name, entry) in sorted(now.items()):
        if key in base:
            continue
        if not str(entry.get("plan", "")).strip():
            found.append(f"{key[1]} is a new shared-interface {key[0]} entry in {name} with no split "
                         "plan; add plan = \"...\" saying how it splits, or narrow the read")
    return found


def _ceiling_problems(base: Entry, now: Entry, base_ref: str) -> list[str]:
    """A loosened cap and a cap raised over its base ceiling, whatever kind did it in between."""
    found = []
    for key, (_name, entry) in sorted(now.items()):
        was = base.get(key)
        if was is None:
            continue
        old = was[1]
        plan = str(entry.get("plan", "")).strip()
        if old["kind"] == "cap" and entry["kind"] != "cap" and not plan:
            found.append(f"{key[1]} went from a cap to a classified entry with no split plan; a ceiling "
                         "loosens only with plan = \"...\" in the same change")
        if old["kind"] == "classified" and old.get("plan") and entry["kind"] == "classified" and not plan:
            found.append(f"{key[1]} lost its split plan; update the plan or set a reader cap")
        ceiling = old.get("readers")
        if entry["kind"] == "cap" and ceiling is not None and entry.get("readers", 0) > ceiling:
            found.append(f"{key[1]} raises its cap {ceiling} -> {entry.get('readers')} against {base_ref}; "
                         "a ceiling only falls: split the file, or lower another entry")
    return found


def _removal_problems(base: Entry, now: Entry, files: set[str], base_texts: dict[str, str],
                      now_texts: dict[str, str]) -> list[str]:
    """Entries and whole budget files deleted while what they name still exists in the tree.

    A classified entry with no plan is not policy - its disposition is derived from the records
    at gate time - so removing one resets no ceiling and is allowed. A cap, or a classified entry
    carrying a plan, is policy: removing it while its path exists still resets its ceiling."""
    def is_policy(key: tuple[str, str]) -> bool:
        entry = base[key][1]
        return entry["kind"] == "cap" or bool(str(entry.get("plan", "")).strip())

    found = []
    deleted = sorted(set(base_texts) - set(now_texts))
    for name in deleted:
        lost = [key for key in entries({name: base_texts[name]})
                if key not in now and is_policy(key) and still_present(key, files)]
        if lost:
            found.append(f"{name} is deleted while {lost[0][1]!r} still exists; deleting and "
                         "re-adding a budget file would reset its ceilings")
    for key, (name, _entry) in sorted(base.items()):
        if key in now or name in deleted or not is_policy(key):
            continue
        if still_present(key, files):
            found.append(f"{key[1]} is removed from {name} but still exists; deleting and re-adding "
                         "an entry would reset its ceiling")
    return found


def problems(base: Entry, now: Entry, files: set[str], base_texts: dict[str, str],
             now_texts: dict[str, str], base_ref: str) -> list[str]:
    """Why the shared-interface set grew, loosened or lost a ceiling against the base, or []."""
    return (_new_problems(base, now) + _ceiling_problems(base, now, base_ref)
            + _removal_problems(base, now, files, base_texts, now_texts))


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="contention.py", description=__doc__.splitlines()[0])
    parser.add_argument("--staged", action="store_true", help="judge the index against --base")
    parser.add_argument("--base", default=None,
                        help="the revision to compare with (default: the merge-base of HEAD "
                             "with origin/main)")
    args = parser.parse_args(argv)
    root = Path(git(Path.cwd(), "rev-parse", "--show-toplevel").stdout.strip())
    # Imported here, so a test that imports this module to check a budget reaches no git helper
    # and the import-closure ratchet does not grow by testing it.
    import merge_base

    requested = args.base or merge_base.MAIN
    if git(root, "rev-parse", "--verify", requested).returncode:
        print(f"contention: no {requested} commit to compare with; nothing to ratchet", file=sys.stderr)
        return 0
    # A merge of main in carries main's own budget; judge it against the main it merged, not a
    # newer origin/main whose entries the merge cannot have. This applies to the default and
    # to an explicit origin/main, as before; any other explicit --base is left alone.
    merged = None
    if requested == merge_base.MAIN:
        merged = merge_base.staged_main_parent(root) if args.staged else merge_base.main_parent(root)
    if merged:
        base_ref = merged
    elif args.base is None:
        # No common ancestor (unrelated histories) has no branch point to judge from, so the
        # tip is the fallback, as before the default moved to the merge-base.
        base_ref = merge_base.merge_base(root) or merge_base.MAIN
    else:
        base_ref = requested
    target = ":" if args.staged else "HEAD"
    try:
        base_texts, now_texts = texts(root, base_ref), texts(root, target)
        base, now = entries(base_texts), entries(now_texts)
        files = set((git(root, "ls-files") if args.staged else
                     git(root, "ls-tree", "-r", "--name-only", "HEAD")).stdout.splitlines())
        found = problems(base, now, files, base_texts, now_texts, base_ref)
    except ValueError as error:
        print(f"contention: {error}", file=sys.stderr)
        return 1
    for problem in found:
        print(f"contention: {problem}", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
