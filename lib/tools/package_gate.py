"""Judge the pushed commit or prospective merge tree against the base's package ceilings."""

import os
import sys
from pathlib import Path

import coupling
import push_gate

BUDGET = "suite-budget.toml"


def problems(root: Path, base: str, candidate: str) -> list[str]:
    """Read both budgets from git, even if neither revision is checked out."""
    before, after = f"{base}:{BUDGET}", f"{candidate}:{BUDGET}"
    budgets = coupling.blobs(root, [before, after])
    previous, limits = coupling.budget_packages_from_text(budgets[before] or "")
    ceiling, caps = coupling.budget_packages_from_text(budgets[after] or "")
    if ceiling is None:
        return [f"{BUDGET}: missing [nccd_packages] prod ceiling"]
    maximum = min(1.0, previous if previous is not None else 1.0)
    if ceiling > maximum:
        return [f"{BUDGET}: prod ceiling {ceiling:g} exceeds allowed {maximum:g}"]
    errors = [f"{BUDGET}: internal {name} ceiling cannot exceed {cap:g} or be removed"
              for name, cap in limits.items() if name not in caps or caps[name] > cap]
    if errors:
        return errors
    return graph_problems(root, candidate, ceiling, caps)


def graph(root: Path, candidate: str) -> dict:
    """Read a committed tree without following symlinks into the checkout."""
    repo = coupling.checkout(root, candidate)
    if not repo.files:
        raise ValueError(f"cannot read candidate tree {candidate}")
    texts = coupling.tree_texts(root, repo, candidate)
    # A tracked symlink has no source text. Never substitute the working copy for it.
    texts.update(dict.fromkeys(repo.files - texts.keys()))
    return coupling.package_report(repo, texts)


def graph_problems(root: Path, candidate: str, ceiling: float, caps: dict[str, float]) -> list[str]:
    try:
        report = graph(root, candidate)
    except ValueError as error:
        return [str(error)]
    prod = report["prod"]
    print(f"prod CCD {prod['ccd']}, NCCD {prod['nccd']:.4f}, ceiling {ceiling:g}", file=sys.stderr)
    errors = coupling.package_budget_problems(report, ceiling, caps, Path(BUDGET))
    if prod["cycles"]:
        errors.append(f"prod cycles: {prod['cycles']}")
    if prod["nccd"] > 1 and round(prod["nccd"], 2) == 1:
        errors.append(f"prod NCCD {prod['nccd']:.6f} exceeds 1 before rounding")
    return errors


def main(root: Path) -> int:
    if not push_gate.fetch_main(root):
        print("package gate: using local origin/main after fetch failed", file=sys.stderr)
    base = push_gate.git(root, "rev-parse", "--verify", "refs/remotes/origin/main^{commit}")
    candidate = os.environ.get("PRE_COMMIT_TO_REF") or os.environ.get("PRE_COMMIT_LOCAL_BRANCH") or "HEAD"
    errors = problems(root, base, push_gate.git(root, "rev-parse", "--verify", candidate + "^{tree}"))
    for error in errors:
        print(error, file=sys.stderr)
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main(Path.cwd()))
