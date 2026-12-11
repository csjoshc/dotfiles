#!/usr/bin/env python3
"""Hub budget counts, derived from the newest records instead of stored per branch.

A `classified` entry in a folder's hub-budget.toml documents a file many test units read.
Its reader count is a measurement: every branch that adds a reader would edit the same line,
so two branches always conflict. This tool prints that count from the records at a tree, and
`sync` drops it from the stored entries, leaving the path, the kind and the reason (and a
cap's human-owned ceiling) in the file a branch merges.

  python3 -B hub_budget.py counts [--tree REV] [--json]
  python3 -B hub_budget.py sync [PATH ...] [--dry-run] [--check]

`counts` reads the merged budget of the tree (`push_gate.hub_budget_at`, so a path listed in
two folders' files is refused as the gate refuses it) and the reader counts of the same tree
(`impact.reader_counts`, `impact.dir_reader_counts`, both newest-record based, over one captured
basis by default - the same flag the gates read, so the report and the gate judge one vintage; a
record corrupt at capture refuses by name instead of silently dropping its reads). A cap entry
prints its ceiling beside the count; a classified entry prints the count alone. A file or
listing past the limit with no entry gets a derived row instead: its disposition category
(`scan`/`runtime`/`listing`, from reader breadth) is computed, never stored - those are the
hubs the gate lets stand because they were already hubs at its base. Exit 1 when a
cap is over its ceiling, so `counts` doubles as the report the gate names.

`sync` rewrites only the named budget files (default: every tracked hub-budget.toml) and only
removes `readers` from classified entries: a cap's ceiling is a human decision and is never
touched, never raised. With --check it writes nothing and exits 1 when a classified entry
still stores a count, which is the state that makes two branches conflict.

The work lives in push_gate.py, beside the budget format it reads and writes, so the tests
that already import that module cover it; this file is the command line.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import impact
import push_gate


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="hub_budget.py", description=__doc__.splitlines()[0])
    verbs = parser.add_subparsers(dest="verb", required=True)
    counts = verbs.add_parser("counts", help="print each budget entry's derived reader count")
    counts.add_argument("--tree", default="HEAD", help="the commit to count (default: HEAD)")
    counts.add_argument("--json", action="store_true", help="print rows as JSON")
    keep = verbs.add_parser("sync", help="drop stored counts from classified entries")
    keep.add_argument("paths", nargs="*", help="budget files to rewrite (default: every tracked one)")
    keep.add_argument("--dry-run", action="store_true", help="print what would change; write nothing")
    keep.add_argument("--check", action="store_true", help="write nothing; exit 1 if a count is stored")
    args = parser.parse_args(argv)
    root = Path(subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                               check=True, env=impact.cleaned_env()).stdout.strip())
    if args.verb == "counts":
        # One capture for both count halves: a report whose numbers came from two record
        # vintages would print a hub total no single store ever held.
        gate = push_gate.PinnedGate(root, push_gate.pinned_mode(), lambda rev: (rev,))
        basis = gate.basis_for(args.tree)
        if basis is not None:
            print(f"hub_budget: {basis.describe()}", file=sys.stderr)
        try:
            found = push_gate.hub_rows(root, args.tree, basis)
        except ValueError as error:
            print(f"hub_budget: {error}", file=sys.stderr)
            return 2
        if found and not any(row["readers"] for row in found):
            # Every count is derived from held records: none means the tree has never run its units.
            print("hub_budget: no reader records for this tree, so every count is 0 (run test-impact first)",
                  file=sys.stderr)
        print(json.dumps(found, indent=2) if args.json else push_gate.render_hub_rows(found))
        over = [row for row in found if row["kind"] == "cap" and row["ceiling"] is not None
                and row["readers"] > row["ceiling"]]
        for row in over:
            print(f"over cap: {row['path']} has {row['readers']} readers, ceiling {row['ceiling']}",
                  file=sys.stderr)
        return 1 if over else 0
    try:
        result = push_gate.hub_sync(root, args.paths, args.check or args.dry_run)
    except ValueError as error:
        print(f"hub_budget: {error}", file=sys.stderr)
        return 2
    for relative, changed in result.items():
        verb = "would drop" if args.dry_run or args.check else "dropped"
        print(f"{relative}: {verb} {len(changed)} classified count(s)")
    if args.check and result:
        print("hub_budget: classified entries still store counts; run `hub_budget.py sync` "
              "so two branches adding a reader edit no line", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
