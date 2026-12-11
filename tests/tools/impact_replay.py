#!/usr/bin/env python3
"""Replay past merges under the whole-file, line-only and line+listing staleness rules, and write the evidence.

  uv run python tests/tools/impact_replay.py [--out REPLAY.md] [--count 20] [--before YYYY-MM-DD]

Selects the newest merged pull requests (`gh pr list --state merged`; `--before` optionally bounds mergedAt),
and for each one counts the units its own diff would rerun under each rule. The counts are deterministic
quantities - units selected, files read, unit runs avoided - never wall times, which vary by machine and load.

Three arms isolate the two selector additions. Whole-file selects on any changed read or a sensitive listing.
Line-only (the listing ablation) selects only on line-judged changed reads, ignoring listings. Line+listing -
the production shape - selects on either. Line+listing minus line-only is therefore the listing rule's own
number, and whole-file minus line+listing is the line rule's saving with listings kept. Line pairs are split
by file kind: Python (`.py`) and JS/TS (`.js`, `.jsx`, `.ts`, `.tsx`), the suffixes in `impact.LINE_SUFFIXES`.

Methodology limits, stated in the output because they bound what this can prove. Exact replay is not attempted:
the replay maps today's newest records by unit name onto each merge tree's unit universe, so one record basis
covers every replayed PR. Today's reads stand in for the reads at merge time and today's executed lines are
read as if they were the merge tree's line numbers (files have moved and grown since); units with no current
record are skipped by `today_records` and units added after a merge are out of scope, both shown in the
matched/unmatched coverage; inside units count only through their top-level unit. Spot checks below compare
the cached line judge against `impact._line_unchanged`, and `impact.stale_units` at one merge tree against
its era records.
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


class LineJudge:
    """`impact._line_unchanged` with its git diffs and blob texts cached: a replay asks about the same blob pairs
    for hundreds of units, and the cache changes no verdict (spot-checked against the original in main)."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.texts: dict[str, str | None] = {}
        self.diffs: dict[tuple[str, str], tuple[str, bool] | None] = {}

    def _text(self, sha: str) -> str | None:
        if sha not in self.texts:
            self.texts[sha] = impact._blob_text(self.root, sha)
        return self.texts[sha]

    def unchanged(self, path: str, was: str, now: str, executed: object) -> bool:
        if executed is None or impact._file_suffix(path) not in impact.LINE_SUFFIXES:
            return False
        old_mode, _, old_sha = was.partition(":")
        new_mode, _, new_sha = now.partition(":")
        if old_mode != new_mode:
            return False
        key = (old_sha, new_sha)
        if key not in self.diffs:
            old, new = self._text(old_sha), self._text(new_sha)
            if old is None or new is None:
                self.diffs[key] = None
            else:
                diff = subprocess.run(["git", "-C", str(self.root), "diff", "--unified=0", "--no-color",
                                       "--no-ext-diff", "--no-textconv", old_sha, new_sha],
                                      capture_output=True, text=True, check=False, env=impact.cleaned_env())
                self.diffs[key] = (diff.stdout, impact._compiles(path, new)) if diff.returncode == 0 else None
        found = self.diffs[key]
        if found is None:
            return False
        return impact.affected_lines(found[0], executed, found[1]) == []  # type: ignore[arg-type]


def merged_prs(root: Path, count: int, before: str, fetch: int) -> list[dict]:
    out = subprocess.run(["gh", "pr", "list", "--state", "merged", "--limit", str(fetch),
                          "--json", "number,title,mergedAt,mergeCommit"],
                         cwd=root, check=True, capture_output=True, text=True, env=impact.cleaned_env()).stdout
    prs = [pr for pr in json.loads(out) if not before or (pr["mergedAt"] or "") < before]
    prs.sort(key=lambda pr: pr["mergedAt"] or "", reverse=True)
    return prs[:count]


def today_records(root: Path) -> tuple[dict[str, str], dict[str, dict]]:
    """Today's units by name, each with its newest record's reads, listings, line union and lines flag."""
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
            "union": impact._line_union(records),
            "newest_has_lines": bool(records[0].get("lines")),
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


def _judge_hits(record: dict, hits: list[str], trees: Trees, judge: LineJudge,
                samples: list[tuple[str, str, str, object]]) -> tuple[bool, int, int, int, int]:
    """Whether any hit selects the unit at line level, with held/total pairs split Python against JS/TS."""
    affected = py_held = py_total = js_held = js_total = 0
    for path in hits:
        executed = record["union"].get(path)
        if path in trees.parent and path in trees.merge and executed is not None \
                and impact._file_suffix(path) in impact.LINE_SUFFIXES:
            unchanged = judge.unchanged(path, trees.parent[path], trees.merge[path], executed)
            if impact._file_suffix(path) == ".py":
                py_total += 1
                py_held += unchanged
            else:
                js_total += 1
                js_held += unchanged
            affected += not unchanged
            if len(samples) < 3:
                samples.append((path, trees.parent[path], trees.merge[path], executed))
        else:
            affected += 1
    return bool(affected), py_held, py_total, js_held, js_total


def replay_pr(root: Path, pr: dict, today: dict[str, dict], judge: LineJudge) -> dict:
    """Units this merge's own diff (first parent to merge) reruns under each arm, on today's records.

    Whole-file: any changed read or a sensitive listing. Line-only: line-judged changed reads alone, listings
    ignored (the ablation arm). Line+listing: either. So line_only <= line_listing <= whole always holds.
    """
    merge = pr["mergeCommit"]["oid"]
    parent = git(root, "rev-list", "--parents", "-n", "1", merge).split()[1]
    config = tomllib.loads(impact.settings(root, merge) or "")
    found_merge = impact.blobs(root, merge)
    found_parent = impact.blobs(root, parent)
    units_merge = impact.units(config, sorted(found_merge))
    trees = Trees(found_parent, found_merge, impact.state(found_parent), impact.state(found_merge))
    changed = {path for path in set(found_parent) | set(found_merge) if found_parent.get(path) != found_merge.get(path)}
    whole: set[str] = set()
    line_only: set[str] = set()
    line_listing: set[str] = set()
    matched = unmatched = with_lines = 0
    py_held = py_total = js_held = js_total = 0
    saved_detail: tuple[str, list[str]] | None = None
    samples: list[tuple[str, str, str, object]] = []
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
        whole.add(name)
        if record["newest_has_lines"]:
            with_lines += 1
        hits_stale, p_held, p_total, j_held, j_total = _judge_hits(record, hits, trees, judge, samples)
        py_held += p_held
        py_total += p_total
        js_held += j_held
        js_total += j_total
        if hits_stale:
            line_only.add(name)
        if listing_stale or hits_stale:
            line_listing.add(name)
        elif saved_detail is None:
            saved_detail = (name, hits)
    return {
        "number": pr["number"], "merged": (pr["mergedAt"] or "")[:10], "merge": merge[:9],
        "title": pr["title"], "files": len(changed), "units": len(units_merge),
        "matched": matched, "unmatched": unmatched, "with_lines": with_lines,
        "whole": len(whole), "line_only": len(line_only), "line_listing": len(line_listing),
        "saved": len(whole) - len(line_listing), "listing_added": len(line_listing) - len(line_only),
        "py_held": py_held, "py_total": py_total, "js_held": js_held, "js_total": js_total,
        "saved_detail": saved_detail, "samples": samples,
    }


def difflib_appendix() -> list[str]:
    """The difflib oracle over the property cases: exact agreement, soundness violations, over-selections."""
    try:
        import impact_property_test as prop  # link-ok: same folder owns the generated cases
    except Exception as error:  # the appendix must not sink the replay it documents
        return [f"Difflib appendix unavailable: {type(error).__name__}: {error}"]
    agree = unsound = over = 0
    worst: list[str] = []
    for case in prop.CASES:
        affected = impact.affected_lines(prop.difflib_diff(case), prop._ranges(case.executed), case.parses)
        want = prop.expected_hold(case)
        if want is None:
            agree += affected is None
            continue
        if affected == [] and want is not True:
            unsound += 1
            worst.append(case.ident)
        elif (affected == []) == want:
            agree += 1
        else:
            over += 1
            worst.append(case.ident)
    return [
        f"Over the {len(prop.CASES)} property cases, a difflib-produced diff fed to the same parser agrees with the "
        f"site verdict on {agree}, over-selects on {over}, and is unsound (holds where the site reaches executed "
        f"lines or inserts into a file with executed lines) on {unsound}. The disagreements are "
        f"{', '.join(worst) or 'none'}: span deletions overlapping a repeated line and its anchor, where several "
        "alignments give the same resulting text. Difflib would not pass the property test unchanged; used as the "
        "diff producer it would need the same ambiguity guard git needs.",
    ]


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
    """Keep/narrow/delete from the arm totals: an arm is material at 1% or more of its arm's selections.

    Below 1% an arm changes almost no selection in the window, so keeping it whole-file (line) or dropping
    its listing trigger would cost almost nothing there; at or above 1% dropping it would change a run in
    every hundred selections, and for listings those are exactly the units at risk of a missed selection.
    """
    whole = sum(row["whole"] for row in rows)
    line_listing = sum(row["line_listing"] for row in rows)
    line_only = sum(row["line_only"] for row in rows)
    avoided = whole - line_listing
    listing_added = line_listing - line_only
    line_works = bool(whole) and avoided * 100 >= whole
    listing_works = bool(line_listing) and listing_added * 100 >= line_listing
    line_pct = f"{avoided * 100 / whole:.1f}%" if whole else "0.0%"
    listing_pct = f"{listing_added * 100 / line_listing:.1f}%" if line_listing else "0.0%"
    if line_works and listing_works:
        return (f"Decision: keep both arms - the line rule avoids {avoided} of {whole} whole-file selections "
                f"({line_pct}) and listing sensitivity adds {listing_added} selections beyond line-judged "
                f"reads ({listing_pct} of the line+listing arm), each material in this window.")
    if not line_works and not listing_works:
        return (f"Decision: delete both additions and keep whole-file only - the line rule avoids {avoided} of "
                f"{whole} whole-file selections ({line_pct}) and listing sensitivity adds {listing_added} "
                f"beyond line-only ({listing_pct}), each under 1% in this window.")
    if listing_works:
        largest = max((row["whole"] - row["line_listing"] for row in rows), default=0)
        return (f"Decision: retire the line arm and keep listing sensitivity - the line rule avoids only "
                f"{avoided} of {whole} whole-file selections ({line_pct}) in this window, with the largest "
                f"single-PR saving {largest} unit runs, so no demonstrated hotspot exists to narrow it to; "
                f"listing sensitivity adds {listing_added} selections beyond line-only ({listing_pct} of the "
                f"line+listing arm) and stays.")
    return (f"Decision: narrow - keep the line arm (it avoids {avoided} of {whole} whole-file selections, "
            f"{line_pct}) but narrow listing sensitivity, which adds only {listing_added} selections beyond "
            f"line-only ({listing_pct}) here.")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Replay merged PRs under whole-file, line-only and line+listing staleness.")
    parser.add_argument("--root", default=".", help="checkout to read (default: this script's repository)")
    parser.add_argument("--out", default="REPLAY.md", help="markdown evidence file (default: REPLAY.md in the root)")
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--before", default="", help="only PRs merged before this date (YYYY-MM-DD); empty is newest")
    parser.add_argument("--fetch", type=int, default=300, help="merged PRs to fetch from gh before filtering")
    parser.add_argument("--skip-difflib", action="store_true", help="omit the difflib appendix")
    args = parser.parse_args(argv)
    root = Path(args.root)
    if not (root / ".git").exists() and not (root / "lib/tools/impact.py").exists():
        root = REPO
    root = root.resolve()

    _units_today, today = today_records(root)
    judge = LineJudge(root)
    rows = [replay_pr(root, pr, today, judge) for pr in merged_prs(root, args.count, args.before, args.fetch)]

    # Spot check 1: the cached judge against impact's own on sampled pairs from the first PR that has any.
    checked = agreed = 0
    for row in rows:
        for path, was, now, executed in row["samples"]:
            checked += 1
            agreed += judge.unchanged(path, was, now, executed) == impact._line_unchanged(root, path, was, now, executed)  # type: ignore[arg-type]
        if checked >= 3:
            break

    # Spot check 2: the era basis at the newest merge - stale_units there, and how many era records carry lines.
    era_note = "not run"
    if rows:
        newest = rows[0]
        merge_full = git(root, "rev-parse", newest["merge"]).strip()
        era_config = tomllib.loads(impact.settings(root, merge_full) or "")
        era_units = impact.units(era_config, sorted(impact.blobs(root, merge_full)))
        era_store = impact.Store(root, era_config)
        era_with = sum(1 for name, command in era_units.items()
                       if (records := era_store.records(name, command)) and records[0].get("lines"))
        era_stale = impact.stale_units(root, merge_full)
        era_coverage = "yes" if "COVERAGE_FILE" in era_config.get("env", {}) else "no"
        era_note = (f"`impact.stale_units` at the newest replayed merge ({newest['merge']}) reports "
                    f"{len(era_stale) if era_stale is not None else 'no stale units'} stale units, and "
                    f"{era_with} of its {len(era_units)} era records carry executed lines (era [env] declares "
                    f"COVERAGE_FILE: {era_coverage}). The replay maps today's records by name onto every merge "
                    "tree instead, so one record basis covers all replayed PRs; era records are not used.")

    whole_median = statistics.median(row["whole"] for row in rows)
    line_only_median = statistics.median(row["line_only"] for row in rows)
    line_listing_median = statistics.median(row["line_listing"] for row in rows)
    saved_median = statistics.median(row["saved"] for row in rows)
    listing_median = statistics.median(row["listing_added"] for row in rows)
    total_saved = sum(row["saved"] for row in rows)
    total_listing = sum(row["listing_added"] for row in rows)
    py_held = sum(row["py_held"] for row in rows)
    py_total = sum(row["py_total"] for row in rows)
    js_held = sum(row["js_held"] for row in rows)
    js_total = sum(row["js_total"] for row in rows)
    total_reads = sum(len(record["reads"]) for record in today.values())
    with_lines_today = sum(1 for record in today.values() if record["newest_has_lines"])
    best = max(rows, key=lambda row: row["saved"], default=None)
    run_date = datetime.date.today().isoformat()
    py_pairs = (f"{py_held} of {py_total} hold at line level" if py_total
                else "none judged in this window (0 pairs)")
    js_pairs = (f"{js_held} of {js_total} hold at line level" if js_total
                else "none judged in this window (0 pairs)")
    selection = (f"the newest {args.count} merged PRs with mergedAt before {args.before}"
                 if args.before else f"the newest {args.count} merged PRs as of {run_date}, with no cutoff")

    lines = [
        "# Replay: whole-file, line-only and line+listing staleness over past merges",
        "",
        "Generated by `uv run python tests/tools/impact_replay.py --out tests/tools/REPLAY.md` from current "
        "records; rerunning it regenerates this file. Counts are deterministic (units selected, files read, "
        "unit runs avoided); no wall times are "
        "reported, because they depend on the machine, not on the rule.",
        "",
        f"Run date: {run_date}. PRs replayed: {len(rows)}.",
        "",
        "## Method and limits",
        "",
        f"- Selection: {selection}, from "
        f"`gh pr list --state merged --limit {args.fetch}`, newest first.",
        "- Per PR, the diff is first parent to merge commit. Three arms count a unit from its newest record "
        "(mapped by unit name from today's records; a unit also reads its own file). Whole-file: it reads a "
        "changed file, or a listing the diff made sensitive. Line-only (the ablation arm): line-judged changed "
        "reads alone, listings ignored. Line+listing (the production shape): line-judged reads or a sensitive "
        "listing. A changed code file present on both sides with an executed-line union is judged by the "
        "parent-to-merge diff: affected lines are computed by `impact.affected_lines`, so any insertion into a "
        "file with executed lines counts, as does a removal or rewrite of an executed line. Code files are "
        "Python (`.py`) and JS/TS (`.js`, `.jsx`, `.ts`, `.tsx`); pairs are reported split by that kind below. "
        "Added, deleted, other-suffix, mode-changed, unparseable and no-line-set files keep the whole-file "
        "judgement, as do listings in the arms that include them.",
        "- Approximation: exact replay is not attempted (see spot checks for the era basis at the newest merge). "
        "Today's reads and executed lines are mapped onto the merge trees by unit name; lines may have shifted "
        "since, files have moved, and units added after a merge are excluded (the unmatched column). Inside "
        "units are counted only as their top-level unit. "
        f"Coverage at the mapping date: {len(today)} of {len(_units_today)} current units have a record "
        f"({with_lines_today} with executed lines in their newest record), totalling "
        f"{total_reads} newest-record file reads; units with no record are skipped, and the per-PR "
        "matched/unmatched column shows that coverage at each merge tree.",
        "- Sample shape: read the medians with the per-PR counts and per-kind pair counts, not alone. A window "
        "dominated by merges that touch hub files or the selector itself (pure insertions, file moves) saves "
        "little by construction, and totals over such a window do not generalise to ordinary change traffic.",
        "",
        "## Summary (medians of counts over the replayed PRs)",
        "",
        f"- Whole-file units selected per PR: median {whole_median:g}.",
        f"- Line-only units selected per PR: median {line_only_median:g}.",
        f"- Line+listing units selected per PR: median {line_listing_median:g}.",
        f"- Unit runs avoided by the line rule per PR (whole-file minus line+listing): median {saved_median:g}, "
        f"total {total_saved} over {len(rows)} PRs "
        "(each avoided unit is at least one avoided run; batched units share a process start, so process starts "
        "avoided are at most the unit runs avoided and roughly one per non-batched unit). Medians are per column: "
        "most PRs avoid none, so the avoided median is 0 even where the whole-file and line+listing medians differ.",
        f"- Ablation - units added by listing sensitivity per PR (line+listing minus line-only): median "
        f"{listing_median:g}, total {total_listing} over {len(rows)} PRs. This is the listing rule's own number: "
        "units the line judgement alone would not select, selected only because a changed listing is sensitive.",
        f"- Changed Python (.py) file reads judged with a line set: {py_pairs} "
        "((unit, file) pairs the PR touched); a pair holding does not save the unit when another changed file "
        "in the same PR still selects it.",
        f"- Changed JS/TS file reads judged with a line set: {js_pairs} "
        "((unit, file) pairs the PR touched, `.js`/`.jsx`/`.ts`/`.tsx`); as with Python, a holding pair does "
        "not save the unit when another changed file in the same PR still selects it.",
        "",
        "## Per PR",
        "",
        "| PR | merged | merge | files | whole-file | line-only | line+listing | avoided by line | added by listing | "
        "python pairs held/total | js pairs held/total | matched/unmatched units |",
        "|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        lines.append(
            f"| {row['number']} | {row['merged']} | {row['merge']} | {row['files']} | {row['whole']} | "
            f"{row['line_only']} | {row['line_listing']} | {row['saved']} | {row['listing_added']} | "
            f"{row['py_held']}/{row['py_total']} | {row['js_held']}/{row['js_total']} | "
            f"{row['matched']}/{row['unmatched']} |")
    lines += ["", "## Spot checks", "", f"- Cached line judge against `impact._line_unchanged`: {agreed}/{checked} sampled pairs agree.",
              f"- {era_note}"]
    if best is not None and best["saved"] and best["saved_detail"]:
        unit, hits = best["saved_detail"]
        lines.append(
            f"- Largest saving: PR {best['number']} avoids {best['saved']} unit runs; for example {unit} reads "
            f"{', '.join(hits)} and every changed code file it reads holds at line level, so the line+listing "
            "rule selects it for none of them while the whole-file rule selects it for each.")
    lines += ["", "## Difflib oracle", ""]
    lines += difflib_appendix() if not args.skip_difflib else ["Skipped (--skip-difflib)."]
    lines += ["", "## Decision", ""]
    lines += [f"- Missed-selection caveat: {caveat}." for caveat in LISTING_CAVEATS]
    lines.append(f"- {decision_sentence(rows)}")
    lines.append("")
    text = "\n".join(lines)
    out = Path(args.out)
    if not out.is_absolute():
        out = root / out
    out.write_text(text)
    print(f"replay: {len(rows)} PRs, median whole {whole_median:g}, median line-only {line_only_median:g}, "
          f"median line+listing {line_listing_median:g}, median avoided {saved_median:g}, total avoided {total_saved}, "
          f"total added by listing {total_listing}; wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
