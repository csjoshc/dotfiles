"""OMP: the merge-gate extension link this repo owns under the agent directory."""
from __future__ import annotations

from common import ADAPTERS, Context, Result, link


def run(ctx: Context, parts: set[str]) -> list[Result]:
    if "gate" not in parts:
        return []
    root = ctx.root("omp")
    return [link(ctx, "omp.gate", ADAPTERS / "omp" / "merge-gate.ts", root / "extensions" / "merge-gate.ts", root)]


PARTS = ("gate",)
