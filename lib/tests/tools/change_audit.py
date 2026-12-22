"""Compare committed trees for PR review. Exit 1 for complexity, cycle or NCCD growth."""
import argparse
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import complexity_ratchet  # noqa: E402
import impact  # noqa: E402


def complexity(root: Path, base: str, head: str) -> list[str]:
    import coupling

    problems = []
    paths = impact.git(root, "diff", "--name-only", "--no-renames", "-z", base, head)
    changed = [path for path in paths.split("\0") if complexity_ratchet._supported(path)]
    links = {ref: coupling.link_modes(root, "ls-tree", "-r", "-z", ref) for ref in (base, head)}
    sources = coupling.blobs(root, [f"{ref}:{path}" for ref in (base, head)
                                    for path in changed if path not in links[ref]])
    for path in changed:
        current = sources.get(f"{head}:{path}")
        if current is None:
            continue
        previous = sources.get(f"{base}:{path}") or ""
        before = complexity_ratchet.scores(path, previous, audit=True)
        for key, score in complexity_ratchet.scores(path, current, audit=True).items():
            if score > before.get(key, complexity_ratchet.COMPLEXITY_LIMIT):
                problems.append(f"{path} {key[0]}#{key[1]} complexity {before.get(key, 'new')} -> {score}")
    return problems


def graph_delta(label: str, before: dict, after: dict) -> list[str]:
    def count(graph):
        return graph.get("files", len(graph.get("nodes", [])))

    problems = []
    print(f"{label}: nodes {count(before)} -> {count(after)}, CCD {before['ccd']} -> {after['ccd']}, "
          f"NCCD {before['nccd']:.8f} -> {after['nccd']:.8f}")
    if after["nccd"] > before["nccd"]:
        problems.append(f"{label} NCCD increased")
    for cycle in after["cycles"]:
        if cycle not in before["cycles"]:
            problems.append(f"{label} new cycle {cycle}")
    for edge in after.get("edges", []):
        if edge not in before["edges"]:
            print(f"review {label} dependency {' -> '.join(edge)}")
    return problems


def coupling_delta(before: dict, after: dict) -> list[str]:
    problems = []
    for kind in ("prod", "dev"):
        problems.extend(graph_delta(kind, before[kind], after[kind]))
    old, new = before["internal"], after["internal"]
    for name in sorted(old.keys() ^ new.keys()):
        print(f"review changed package membership {name}")
    for name in sorted(new.keys() - old.keys()):
        problems.extend(f"{name} new cycle {cycle}" for cycle in new[name]["cycles"])
    for name in sorted(old.keys() & new.keys()):
        if old[name] != new[name]:
            problems.extend(graph_delta(name, old[name], new[name]))
    return problems


def recorded_reads(root: Path, tree: str, config: dict) -> dict[str, set[str]]:
    # Newest records can belong to another branch. Compare only runs valid for each tree.
    files = impact.blobs(root, tree)
    state = impact.state(files)
    store = impact.Store(root, config)
    reads = {}
    for name, command in impact.units(config, sorted(files)).items():
        record = impact.held(store.records(name, command), state, store, name)
        if record is not None:
            reads[name] = set(record["inputs"])
    return reads


def radius(root: Path, base: str, head: str) -> None:
    config = impact.settings(root, head)
    previous = impact.settings(root, base)
    if config is None or previous is None:
        print("unknown reach: no impact configuration")
        return
    parsed = tomllib.loads(config)
    old = recorded_reads(root, base, tomllib.loads(previous))
    new = recorded_reads(root, head, parsed)
    for unit in sorted(old.keys() & new.keys()):
        added = new[unit] - old[unit]
        if added:
            print(f"review added reads {unit}: {', '.join(sorted(added))}")
    files = impact.blobs(root, head)
    print(f"comparable reads: {len(old.keys() & new.keys())} of {len(impact.units(parsed, sorted(files)))} units")
    print(impact.revision_radius(root, base, parsed, impact.Store(root, parsed),
                                 impact.state(files), sorted(files), None))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="fixed comparison revision")
    parser.add_argument("heads", nargs="+")
    args = parser.parse_args()
    root = Path.cwd()
    base, *heads = [impact.git(root, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{tree}}").strip()
                    for ref in [args.base, *args.heads]]
    import package_gate

    before = package_gate.graph(root, base)
    failed = False
    for head in heads:
        print(f"base {base} head {head}", flush=True)
        issues = complexity(root, base, head)
        issues.extend(coupling_delta(before, package_gate.graph(root, head)))
        for issue in issues:
            print(f"regression: {issue}")
        failed |= bool(issues)
        radius(root, base, head)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
