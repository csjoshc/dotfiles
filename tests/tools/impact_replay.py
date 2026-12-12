#!/usr/bin/env python3
"""Replay past merges with and without listing sensitivity, and write the evidence.

  uv run python tests/tools/impact_replay.py [--out REPLAY.md] [--count 20] [--before YYYY-MM-DD]

Selects the newest merged pull requests (`gh pr list --state merged`; `--before` optionally bounds mergedAt),
and for each one counts the units its own diff would rerun under each arm, on today's newest records mapped
by unit name. Two arms isolate the listing rule, the one selector addition still live: whole+listing (the
production shape: any changed read, or a listing the diff made sensitive) against whole-only (changed reads
alone, listings ignored). Whole+listing minus whole-only is therefore the listing rule's own number.

Line precision was retired after the 2026-12-11 replay under this script's predecessor (three arms): the line
arm avoided 5 of 5753 whole-file selections (0.1%), median 0 per PR, largest single-PR saving 3 unit runs,
with no demonstrated hotspot, so the judge, its executed-line records and the coverage capture behind them
were deleted. This script no longer computes line arms.

Methodology limits, stated in the output because they bound what this can prove. Exact replay is not attempted:
the replay maps today's newest records by unit name onto each merge tree's unit universe, so one record basis
covers every replayed PR. Today's reads stand in for the reads at merge time (files have moved since); units
with no current record are skipped by `today_records` and units added after a merge are out of scope, both
shown in the matched/unmatched coverage; inside units count only through their top-level unit. A spot check
below compares `impact.stale_units` at the newest merge tree against its era records.
"""

import argparse
import datetime
import json
import statistics
import subprocess
import sys
import tomllib
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "lib/tools"))
import impact  # noqa: E402  # link-ok: base package owns the repository tooling

sys.path.insert(0, str(REPO / "tests/tools"))


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True,
                          env=impact.cleaned_env()).stdout


def merged_prs(root: Path, count: int, before: str, fetch: int) -> list[dict]:
    out = subprocess.run(["gh", "pr", "list", "--state", "merged", "--limit", str(fetch),
                          "--json", "number,title,mergedAt,mergeCommit"],
                         cwd=root, check=True, capture_output=True, text=True, env=impact.cleaned_env()).stdout
    prs = [pr for pr in json.loads(out) if not before or (pr["mergedAt"] or "") < before]
    prs.sort(key=lambda pr: pr["mergedAt"] or "", reverse=True)
    return prs[:count]


def today_records(root: Path) -> tuple[dict[str, str], dict[str, dict]]:
    """Today's units by name, each with its newest record's file reads and listings."""
    config = tomllib.loads(impact.settings(root) or "")
    units = impact.units(config, sorted(impact.blobs(root)))
    store = impact.Store(root, config)
    info: dict[str, dict] = {}
    for name, command in sorted(units.items()):
        records = store.records(name, command)
        if not records:
            continue
        inputs = records[0].get("inputs", {})
        info[name] = {
            "reads": {path for path in inputs if not path.endswith("/") and path != impact.NAMES},
            "listings": [path for path in inputs if path.endswith("/") or path == impact.NAMES],
        }
    return units, info


class Trees(NamedTuple):
    """One merge's two sides: file blobs and states at the first parent and at the merge."""

    parent: dict
    merge: dict
    parent_state: dict
    merge_state: dict

    @property
    def listing_moved(self) -> bool:
        return set(self.parent) != set(self.merge)


def _listing_stale(record: dict, reads: set[str], trees: Trees) -> bool:
    if not trees.listing_moved:
        return False
    return any(trees.parent_state.get(folder) != trees.merge_state.get(folder)
               and impact.listing_sensitive(folder, reads, sorted(trees.parent), sorted(trees.merge))
               for folder in record["listings"])


def replay_pr(root: Path, pr: dict, today: dict[str, dict]) -> dict:
    """Units this merge's own diff (first parent to merge) reruns under each arm, on today's records.

    Whole+listing: any changed read or a sensitive listing (production). Whole-only: changed reads alone
    (the ablation arm). So whole_only <= whole always holds.
    """
    merge = pr["mergeCommit"]["oid"]
    parent = git(root, "rev-list", "--parents", "-n", "1", merge).split()[1]
    config = tomllib.loads(impact.settings(root, merge) or "")
    found_merge = impact.blobs(root, merge)
    found_parent = impact.blobs(root, parent)
    units_merge = impact.units(config, sorted(found_merge))
    trees = Trees(found_parent, found_merge, impact.state(found_parent), impact.state(found_merge))
    changed = {path for path in set(found_parent) | set(found_merge) if found_parent.get(path) != found_merge.get(path)}
    whole_listing: set[str] = set()
    whole_only: set[str] = set()
    matched = unmatched = 0
    listing_detail: str | None = None
    for name in sorted(units_merge):
        record = today.get(name)
        if record is None:
            unmatched += 1
            continue
        matched += 1
        reads = set(record["reads"])
        if name in found_merge or name in found_parent:
            reads.add(name)
        hits = sorted(reads & changed)
        listing_stale = _listing_stale(record, reads, trees)
        if not hits and not listing_stale:
            continue
        if hits:
            whole_only.add(name)
            whole_listing.add(name)
        if listing_stale:
            whole_listing.add(name)
            if not hits and listing_detail is None:
                listing_detail = name
    return {
        "number": pr["number"], "merged": (pr["mergedAt"] or "")[:10], "merge": merge[:9],
        "title": pr["title"], "files": len(changed), "units": len(units_merge),
        "matched": matched, "unmatched": unmatched,
        "whole": len(whole_listing), "whole_only": len(whole_only),
        "listing_added": len(whole_listing) - len(whole_only),
        "listing_detail": listing_detail,
    }


LISTING_CAVEATS = [
    "a suffix class of one file confers nothing, so a globber that was its directory's only reader of a suffix "
    "misses the first matching addition there (a one-entry directory still reruns: opening its only entry is "
    "opening every entry)",
    "`:names` misses most additions for a unit that asserted over the name list while opening only unrelated "
    "files, because the snapshot cannot tell it from an incidental index reader",
    "a subtree the unit never entered for a suffix is invisible to its parent listing for that suffix, so an "
    "addition inside it does not rerun the unit through that listing (its own `dir/` input may)",
]


def decision_sentence(rows: list[dict]) -> str:
    """Keep/narrow listing sensitivity from the arm totals: material at 1% or more of selections.

    Below 1% an arm changes almost no selection in the window, so dropping its listing trigger would cost
    almost nothing there; at or above 1% dropping it would change a run in every hundred selections, and
    for listings those are exactly the units at risk of a missed selection.
    """
    whole = sum(row["whole"] for row in rows)
    listing_added = sum(row["listing_added"] for row in rows)
    pct = f"{listing_added * 100 / whole:.1f}%" if whole else "0.0%"
    historical = ("Line precision was retired after the 2026-12-11 replay (5 of 5753 whole-file selections "
                  "avoided, median 0, largest single-PR saving 3), so this replay ablates listing "
                  "sensitivity only.")
    if whole and listing_added * 100 >= whole:
        return (f"Decision: keep listing sensitivity - it adds {listing_added} of {whole} selections "
                f"({pct}) in this window. {historical}")
    return (f"Decision: narrow listing sensitivity - it adds only {listing_added} of {whole} selections "
            f"({pct}) in this window. {historical}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Replay merged PRs with and without listing sensitivity.")
    parser.add_argument("--root", default=".", help="checkout to read (default: this script's repository)")
    parser.add_argument("--out", default="REPLAY.md", help="markdown evidence file (default: REPLAY.md in the root)")
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--before", default="", help="only PRs merged before this date (YYYY-MM-DD); empty is newest")
    parser.add_argument("--fetch", type=int, default=300, help="merged PRs to fetch from gh before filtering")
    args = parser.parse_args(argv)
    root = Path(args.root)
    if not (root / ".git").exists() and not (root / "lib/tools/impact.py").exists():
        root = REPO
    root = root.resolve()

    _units_today, today = today_records(root)
    rows = [replay_pr(root, pr, today) for pr in merged_prs(root, args.count, args.before, args.fetch)]

    # Spot check: the era basis at the newest merge - stale_units there over its own records.
    era_note = "not run"
    if rows:
        newest = rows[0]
        merge_full = git(root, "rev-parse", newest["merge"]).strip()
        era_stale = impact.stale_units(root, merge_full)
        era_note = (f"`impact.stale_units` at the newest replayed merge ({newest['merge']}) reports "
                    f"{len(era_stale) if era_stale is not None else 'no stale units'} stale units over the "
                    "era records. The replay maps today's records by name onto every merge tree instead, "
                    "so one record basis covers all replayed PRs; era records are not used.")

    whole_median = statistics.median(row["whole"] for row in rows)
    whole_only_median = statistics.median(row["whole_only"] for row in rows)
    listing_median = statistics.median(row["listing_added"] for row in rows)
    total_listing = sum(row["listing_added"] for row in rows)
    total_reads = sum(len(record["reads"]) for record in today.values())
    best = max(rows, key=lambda row: row["listing_added"], default=None)
    run_date = datetime.date.today().isoformat()
    selection = (f"the newest {args.count} merged PRs with mergedAt before {args.before}"
                 if args.before else f"the newest {args.count} merged PRs as of {run_date}, with no cutoff")

    lines = [
        "# Replay: whole-file staleness with and without listing sensitivity over past merges",
        "",
        "Generated by `uv run python tests/tools/impact_replay.py --out tests/tools/REPLAY.md` from current "
        "records; rerunning it regenerates this file. Counts are deterministic (units selected, files read); "
        "no wall times are reported, because they depend on the machine, not on the rule.",
        "",
        f"Run date: {run_date}. PRs replayed: {len(rows)}.",
        "",
        "## Method and limits",
        "",
        f"- Selection: {selection}, from "
        f"`gh pr list --state merged --limit {args.fetch}`, newest first.",
        "- Per PR, the diff is first parent to merge commit. Two arms count a unit from its newest record "
        "(mapped by unit name from today's records; a unit also reads its own file). Whole+listing (the "
        "production shape): it reads a changed file, or a listing the diff made sensitive. Whole-only (the "
        "ablation arm): changed reads alone, listings ignored.",
        "- Approximation: exact replay is not attempted (see the spot check for the era basis at the newest "
        "merge). Today's reads are mapped onto the merge trees by unit name; files have moved and grown "
        "since, and units added after a merge are excluded (the unmatched column). Inside units are counted "
        "only as their top-level unit. "
        f"Coverage at the mapping date: {len(today)} of {len(_units_today)} current units have a record, "
        f"totalling {total_reads} newest-record file reads; units with no record are skipped, and the per-PR "
        "matched/unmatched column shows that coverage at each merge tree.",
        "- Sample shape: read the medians with the per-PR counts, not alone. A window dominated by merges "
        "that touch hub files or the selector itself (pure insertions, file moves) selects most units by "
        "construction, and totals over such a window do not generalise to ordinary change traffic.",
        "",
        "## Summary (medians of counts over the replayed PRs)",
        "",
        f"- Whole+listing units selected per PR: median {whole_median:g}.",
        f"- Whole-only units selected per PR: median {whole_only_median:g}.",
        f"- Ablation - units added by listing sensitivity per PR (whole+listing minus whole-only): median "
        f"{listing_median:g}, total {total_listing} over {len(rows)} PRs. This is the listing rule's own "
        "number: units no changed file read selects, selected only because a changed listing is sensitive.",
        "",
        "## Per PR",
        "",
        "| PR | merged | merge | files | whole+listing | whole-only | added by listing | matched/unmatched units |",
        "|---:|---|---|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        lines.append(
            f"| {row['number']} | {row['merged']} | {row['merge']} | {row['files']} | {row['whole']} | "
            f"{row['whole_only']} | {row['listing_added']} | {row['matched']}/{row['unmatched']} |")
    lines += ["", "## Spot checks", "", f"- {era_note}"]
    if best is not None and best["listing_added"] and best["listing_detail"]:
        lines.append(
            f"- Largest listing addition: PR {best['number']} adds {best['listing_added']} unit selections; "
            f"for example {best['listing_detail']} reads no changed file and is selected only because a "
            "listing it read is sensitive to the diff.")
    lines += ["", "## Decision", ""]
    lines += [f"- Missed-selection caveat: {caveat}." for caveat in LISTING_CAVEATS]
    lines.append(f"- {decision_sentence(rows)}")
    lines.append("")
    text = "\n".join(lines)
    out = Path(args.out)
    if not out.is_absolute():
        out = root / out
    out.write_text(text)
    print(f"replay: {len(rows)} PRs, median whole+listing {whole_median:g}, median whole-only {whole_only_median:g}, "
          f"median added by listing {listing_median:g}, total added by listing {total_listing}; wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
