import argparse
import json
import math
import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, replace
from html import escape
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
COLORS = json.loads((ROOT / "theme/palette.json").read_text(encoding="utf-8"))["catppuccin_mocha"]
WIDTH, HEIGHT, FPS = 1360, 850, 10
TICKET_COLORS = ("teal", "pink", "peach")
TICKET_NAMES = ("T1  Input", "T2  Output", "T3  CLI")
WORKER_X = (354, 677, 1000)


@dataclass(frozen=True)
class Scene:
    title: str = "Plan independent work"
    detail: str = "T1 and T2 have disjoint files. T3 waits for both to land."
    command: str = "Orchestrator: choose the wave  /  Helper: status"
    parent: str = "choose independent work"
    progress: tuple[str, str, str] = ("READY", "READY", "WAITING")
    workers: tuple[str, str, str] = ("not dispatched", "not dispatched", "waiting on T1 + T2")
    feature: int = 0
    archived: int = 0
    failed_log: bool = False
    scratch: str = "no candidate"
    reviewer: str = "independent from builders"
    gate: str = "waits for all tickets"
    routes: tuple[str, ...] = ()
    active: tuple[int, ...] = ()
    duration: float = 3.0


def storyboard() -> list[Scene]:
    scenes = [Scene(duration=4)]

    def step(title: str, detail: str, command: str, **changes: Any) -> None:
        scenes.append(replace(scenes[-1], title=title, detail=detail, command=command,
                              routes=(), active=(), duration=3.0, **changes))

    step("Dispatch two isolated workers",
         "The helper cuts both workers from the feature tip and records ownership.",
         "Orchestrator calls helper: dispatch T1 T2",
         parent="dispatch T1 + T2", progress=("BUILD", "BUILD", "WAITING"),
         workers=("assigned branch + base", "assigned branch + base", "waiting on T1 + T2"))
    scenes[-1] = replace(scenes[-1], routes=("dispatch1", "dispatch2"))
    step("Build in parallel",
         "Two native agents write code and tests. Neither edits the other's checkout.",
         "Builders: red tests  >  implementation  >  green tests  >  local commit",
         parent="wait for builder results", workers=("code + tests", "code + tests", "waiting on T1 + T2"))
    scenes[-1] = replace(scenes[-1], active=(0, 1))
    step("Review before landing",
         "A separate reviewer checks each diff, acceptance criterion and retained test log.",
         "Orchestrator: record results  >  brief review  >  record verdicts",
         parent="request independent review", progress=("REVIEW", "REVIEW", "WAITING"),
         workers=("commit + report", "commit + report", "waiting on T1 + T2"),
         reviewer="review T1 + T2")
    scenes[-1] = replace(scenes[-1], routes=("review1", "review2"))
    step("Test T1 in a scratch candidate",
         "Both reviews pass. The agent tests T1 with the current feature in a separate checkout.",
         "Helper: land T1 prepares scratch  /  Agent: run covering checks",
         parent="prepare and test candidate", progress=("LANDING", "VERIFIED", "WAITING"), scratch="T1: checks running",
         workers=("reviewed commit", "reviewed commit", "waiting on T1 + T2"),
         reviewer="T1 + T2 VERIFIED")
    scenes[-1] = replace(scenes[-1], routes=("candidate1",))
    step("Promote only the tested tree",
         "An exact passing log permits a fast-forward. Review alone never moves the feature.",
         "Orchestrator returns passing log  /  Helper: ff-only promotion",
         parent="return the passing log", feature=1, scratch="T1: PASS")
    scenes[-1] = replace(scenes[-1], routes=("promote",))
    step("Archive before cleanup",
         "Evidence stays in primary. Guarded cleanup removes T1's worker and scratch; COMPLETE is last.",
         "Helper: retain report + log  >  guarded cleanup  >  COMPLETE",
         parent="confirm T1 completion", progress=("COMPLETE", "VERIFIED", "WAITING"), archived=1, scratch="no candidate",
         workers=("cleaned after archival", "reviewed commit", "waiting on T1 + T2"))
    scenes[-1] = replace(scenes[-1], routes=("archive",))
    step("T2 passes alone, fails combined",
         "The combined candidate fails a check. The feature still contains only tested T1.",
         "Helper: land T2 prepares scratch  /  Agent: combined checks FAIL",
         parent="inspect the failed check", progress=("COMPLETE", "LANDING", "WAITING"), scratch="T1 + T2: FAIL")
    scenes[-1] = replace(scenes[-1], routes=("candidate2",))
    step("Retain the failed attempt",
         "The helper archives failure evidence, removes safe scratch and preserves T2's worker.",
         "Orchestrator returns failed log  /  Helper: eject candidate; keep feature unchanged",
         parent="record the failed landing",
         progress=("COMPLETE", "RETRY", "WAITING"), failed_log=True, scratch="failed scratch removed",
         workers=("cleaned after archival", "preserved for correction", "waiting on T1 + T2"))
    scenes[-1] = replace(scenes[-1], routes=("archive",))
    step("Resume on the current base",
         "After required approval, rebase T2 onto the feature. The helper checks the new base.",
         "Agent: approved rebase  /  Helper: dispatch T2 --gone",
         parent="apply approved recovery", progress=("COMPLETE", "BUILD", "WAITING"),
         workers=("cleaned after archival", "resumed at T1", "waiting on T1 + T2"),
         reviewer="await corrected result")
    scenes[-1] = replace(scenes[-1], routes=("dispatch2",))
    step("Correct the bounded task",
         "The builder uses the retained failure, fixes only T2's files and returns fresh evidence.",
         "Builder: correction  >  tests  >  local commit + report",
         parent="wait for the correction",
         workers=("cleaned after archival", "correcting code + tests", "waiting on T1 + T2"))
    scenes[-1] = replace(scenes[-1], active=(1,))
    step("Review the correction",
         "Changed code requires a fresh independent review. An old verdict is not reused.",
         "Orchestrator: record result  >  brief review T2  >  record verdict",
         parent="request a fresh review", progress=("COMPLETE", "REVIEW", "WAITING"),
         workers=("cleaned after archival", "corrected commit + report", "waiting on T1 + T2"),
         reviewer="review corrected T2")
    scenes[-1] = replace(scenes[-1], routes=("review2",))
    step("Retest the corrected combination",
         "The new reviewed commit is tested against the current feature, not the old base.",
         "Helper: land T2 prepares scratch  /  Agent: fresh combined checks",
         parent="test the fresh candidate", progress=("COMPLETE", "LANDING", "WAITING"), reviewer="corrected T2 VERIFIED",
         scratch="T1 + corrected T2: checks")
    scenes[-1] = replace(scenes[-1], routes=("candidate2",))
    step("Land T2 and retain both attempts",
         "A passing log permits promotion, archival and guarded cleanup. The failed log survives.",
         "Helper: promote  >  archive  >  clean worker + scratch  >  COMPLETE",
         parent="return the passing log", progress=("COMPLETE", "COMPLETE", "READY"), feature=2, archived=2,
         workers=("cleaned after archival", "cleaned after archival", "ready to dispatch"),
         scratch="passed scratch removed")
    scenes[-1] = replace(scenes[-1], routes=("promote", "archive"))
    step("Unblock the dependent ticket",
         "T3 starts only after both dependencies land. Its worker begins at the integrated tip.",
         "Orchestrator chooses next wave  /  Helper: dispatch T3",
         parent="dispatch dependent T3", progress=("COMPLETE", "COMPLETE", "BUILD"), scratch="no candidate",
         workers=("cleaned after archival", "cleaned after archival", "base: T1 + T2"),
         reviewer="await T3 result")
    scenes[-1] = replace(scenes[-1], routes=("dispatch3",))
    step("Build against integrated behavior",
         "The CLI builder uses the landed modules, writes its own tests and commits locally.",
         "T3 builder: red  >  green  >  commit + report",
         parent="wait for T3's result", workers=("cleaned after archival", "cleaned after archival", "CLI code + tests"))
    scenes[-1] = replace(scenes[-1], active=(2,))
    step("Review T3 independently",
         "The same review boundary applies to dependent work. No builder approves its own changes.",
         "Orchestrator: record T3 result  >  brief review  >  record verdict",
         parent="request T3 review", progress=("COMPLETE", "COMPLETE", "REVIEW"), reviewer="review T3",
         workers=("cleaned after archival", "cleaned after archival", "commit + report"))
    scenes[-1] = replace(scenes[-1], routes=("review3",))
    step("Test the final candidate",
         "T3 is VERIFIED. The agent checks the combined tree before the helper can promote it.",
         "Helper: land T3 prepares scratch  /  Agent: covering checks",
         parent="test the T3 candidate", progress=("COMPLETE", "COMPLETE", "LANDING"), reviewer="T3 VERIFIED",
         scratch="T1 + T2 + T3: checks")
    scenes[-1] = replace(scenes[-1], routes=("candidate3",))
    step("Finish the ticket lifecycle",
         "The passing candidate advances the feature. All three reports outlive their workers.",
         "Helper: passing log  >  promote  >  archive  >  cleanup  >  COMPLETE",
         parent="finish the ticket landing", progress=("COMPLETE", "COMPLETE", "COMPLETE"), feature=3, archived=3,
         workers=("cleaned after archival", "cleaned after archival", "cleaned after archival"),
         scratch="all scratch removed")
    scenes[-1] = replace(scenes[-1], routes=("promote", "archive"))
    step("Run the independent final gate",
         "A separate gate agent checks the integrated feature and records its actual outcome.",
         "Orchestrator: brief gate  /  Gate agent: integration checks + evidence",
         parent="spawn the independent gate", gate="checking integrated feature")
    scenes[-1] = replace(scenes[-1], routes=("gate",))
    step("Ready for a pull request",
         "Primary stayed on main. Evidence survives. Publishing and merging need separate authorization.",
         "Gate: PASS  /  Feature ready for PR  /  No automatic push or merge",
         parent="report ready for PR", gate="PASS")
    scenes[-1] = replace(scenes[-1], duration=6)
    return scenes


def rect(x: float, y: float, w: float, h: float, fill: str = "mantle",
         stroke: str = "surface1", opacity: float = 1) -> str:
    return (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" '
            f'fill="{COLORS[fill]}" stroke="{COLORS[stroke]}" opacity="{opacity}"/>')


def text(x: float, y: float, value: str, size: int = 16, color: str = "text",
         weight: int = 400) -> str:
    return (f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" '
            f'fill="{COLORS[color]}">{escape(value)}</text>')


def route(points: Sequence[tuple[float, float]], color: str, t: float) -> str:
    distance = [math.dist(a, b) for a, b in zip(points, points[1:], strict=False)]
    remaining = t * sum(distance)
    x, y = points[-1]
    for a, b, length in zip(points, points[1:], distance, strict=False):
        if remaining <= length:
            ratio = remaining / length
            x, y = a[0] + (b[0] - a[0]) * ratio, a[1] + (b[1] - a[1]) * ratio
            break
        remaining -= length
    path = " ".join(f"{x},{y}" for x, y in points)
    return (f'<polyline points="{path}" fill="none" stroke="{COLORS[color]}" '
            f'stroke-width="2" opacity=".55"/>'
            f'<circle cx="{x}" cy="{y}" r="12" fill="{COLORS[color]}" opacity=".15"/>'
            f'<circle cx="{x}" cy="{y}" r="5" fill="{COLORS[color]}"/>')


def frame(scene: Scene, index: int, count: int, t: float) -> str:
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" '
        f'viewBox="0 0 {WIDTH} {HEIGHT}"><g font-family="DejaVu Sans, sans-serif">',
        rect(0, 0, WIDTH, HEIGHT, "base", "base"),
        text(30, 35, "PARALLEL WORKTREE DELIVERY", 14, "blue", 700),
        text(30, 77, "One project. Parallel builders. One tested feature.", 31, weight=700),
        text(1130, 35, "ILLUSTRATIVE · LOCAL", 13, "subtext0"),
        rect(30, 104, 1300, 67),
        text(48, 130, "PRIMARY CHECKOUT", 12, "subtext0", 700),
        text(48, 153, "main stays checked out", 18, "green", 700),
        text(385, 132, "Other feature sessions can own separate worktree sets.", 16, "subtext1"),
        text(385, 155, "This story follows one session. No branch switching in primary.", 14, "subtext0"),
        rect(30, 192, 286, 466),
        text(48, 222, "Durable records", 21, weight=700),
        text(48, 248, "primary/.agent-local/", 15, "subtext0"),
        text(48, 277, "DAG: T1 + T2  >  T3  >  Gate", 14, "blue"),
        rect(334, 192, 996, 466, "base"),
        text(354, 219, "SESSION OWNERSHIP", 12, "subtext0", 700),
        text(802, 219, "Worktree boxes are peer checkouts, not nested repos.", 12, "subtext0"),
        rect(354, 236, 285, 56, stroke="blue"),
        text(370, 259, "ORCHESTRATOR", 12, "blue", 700),
        text(370, 281, scene.parent, 16),
        rect(677, 236, 285, 56, stroke="sky"),
        text(693, 259, "DETERMINISTIC HELPER", 12, "sky", 700),
        text(693, 281, "Git + ticket bookkeeping", 16),
        rect(1000, 236, 310, 56, stroke="mauve"),
        text(1016, 259, "INDEPENDENT REVIEWER", 12, "mauve", 700),
        text(1016, 281, scene.reviewer, 15),
    ]
    for i, (name, progress, worker, x) in enumerate(
        zip(TICKET_NAMES, scene.progress, scene.workers, WORKER_X, strict=True)
    ):
        color = TICKET_COLORS[i]
        parts += [text(48, 324 + i * 56, name, 17, color, 700),
                  text(171, 324 + i * 56, progress, 14, "green" if progress == "COMPLETE" else "subtext1")]
        absent = worker.startswith(("not ", "waiting", "ready", "cleaned"))
        parts += [rect(x, 324, 310 if i == 2 else 285, 134, stroke="surface1" if absent else color),
                  text(x + 16, 352, name, 19, "subtext0" if absent else color, 700),
                  text(x + 16, 380, f".worktrees/{('input', 'output', 'cli')[i]}", 15, "subtext0"),
                  text(x + 16, 413, worker, 16, "subtext0" if absent else "text"),
                  text(x + 16, 440, "no active writer" if absent else "worker source + local scratch", 12, "subtext0")]
        if i in scene.active:
            for j in range(3):
                parts.append(f'<circle cx="{x + 240 + j * 10}" cy="350" r="3" '
                             f'fill="{COLORS[color]}" opacity="{.35 + .65 * ((t * 3 + j / 3) % 1)}"/>')
    parts += [
        text(48, 507, "RETAINED EVIDENCE", 12, "subtext0", 700),
        text(48, 537, f"{scene.archived}/3 landed reports + logs", 17, "green" if scene.archived else "subtext0"),
        text(48, 566, "Failed T2 log retained" if scene.failed_log else "Failures stay here too", 15,
             "red" if scene.failed_log else "subtext0"),
        text(48, 607, "Survives worker cleanup.", 15, "subtext1"),
        text(48, 633, "Tickets never move to workers.", 13, "subtext0"),
        text(354, 494, "SERIAL LANDING · REVIEWED PATCH + CURRENT FEATURE", 12, "subtext0", 700),
        rect(354, 514, 310, 126, stroke="red" if "FAIL" in scene.scratch else "surface1"),
        text(370, 541, "DETACHED SCRATCH", 12, "subtext0", 700),
        text(370, 576, scene.scratch, 16, "red" if "FAIL" in scene.scratch else "text"),
        text(370, 608, "Agent runs tests here", 14, "subtext0"),
        rect(715, 514, 285, 126, stroke="green"),
        text(731, 541, "FEATURE WORKTREE", 12, "green", 700),
        text(731, 576, "tip: base" + "".join(f" + T{i + 1}" for i in range(scene.feature)), 18, weight=700),
        text(731, 608, "advances only on passing logs", 14, "subtext0"),
        rect(1045, 514, 265, 126, stroke="green" if scene.gate == "PASS" else "surface1"),
        text(1061, 541, "FINAL GATE AGENT", 12, "mauve", 700),
        text(1061, 576, scene.gate, 16, "green" if scene.gate == "PASS" else "text"),
        text(1061, 608, "not an implementation author", 13, "subtext0"),
    ]
    for name in scene.routes:
        if name.startswith("dispatch"):
            i = int(name[-1]) - 1
            points = [(819, 292), (819, 308), (WORKER_X[i] + 140, 308), (WORKER_X[i] + 140, 324)]
            color = TICKET_COLORS[i]
        elif name.startswith("review"):
            i = int(name[-1]) - 1
            points = [(WORKER_X[i] + 140, 324), (WORKER_X[i] + 140, 308), (1155, 308), (1155, 292)]
            color = "mauve"
        elif name.startswith("candidate"):
            i = int(name[-1]) - 1
            points = [(WORKER_X[i] + 140, 458), (WORKER_X[i] + 140, 470), (344, 470), (344, 560), (354, 560)]
            color = TICKET_COLORS[i]
        elif name == "promote":
            points, color = [(664, 576), (715, 576)], "green"
        elif name == "archive":
            points, color = [(354, 576), (334, 576), (334, 673), (300, 673), (300, 550), (280, 550)], "blue"
        else:
            points, color = [(1000, 576), (1045, 576)], "mauve"
        parts.append(route(points, color, t))
    if any(name.startswith(("dispatch", "candidate")) or name in {"archive", "promote"} for name in scene.routes):
        parts.append(route([(639, 263), (677, 263)], "blue", t))
    parts += [
        rect(30, 690, 1300, 124),
        text(48, 723, f"{index + 1:02d}/{count:02d}", 18, "blue", 700),
        text(124, 723, scene.title, 24, weight=700),
        text(48, 757, scene.detail, 18),
        text(48, 790, scene.command, 15, "sky"),
        text(30, 839, "Dots = code or messages, not moving tickets. Timing and states are illustrative.", 12, "subtext0"),
        text(823, 839, "Source: references/auto-driver.md + scripts/todo.py", 12, "subtext0"),
        "</g></svg>",
    ]
    return "".join(parts)


def render(output: Path) -> None:
    scenes = storyboard()
    with tempfile.TemporaryDirectory(prefix="todo-workflow-") as directory:
        scratch = Path(directory)
        inputs = []
        for i, scene in enumerate(scenes):
            frames = int(scene.duration * FPS) if scene.routes or scene.active else 1
            for tick in range(frames):
                svg, png = scratch / "frame.svg", scratch / f"{i:02d}-{tick:02d}.png"
                svg.write_text(frame(scene, i, len(scenes), tick / max(1, frames - 1)), encoding="utf-8")
                subprocess.run(["rsvg-convert", str(svg), "-o", str(png)], check=True)
                inputs += [f"file '{png.name}'", f"duration {scene.duration / frames}"]
        inputs.append(f"file '{png.name}'")
        playlist = scratch / "frames.txt"
        playlist.write_text("\n".join(inputs) + "\n", encoding="utf-8")
        unoptimized = scratch / "unoptimized.gif"
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-n", "-f", "concat", "-safe", "0",
            "-i", str(playlist), "-filter_complex",
            f"[0:v]fps={FPS},split[a][b];[a]palettegen[p];[b][p]paletteuse=dither=none",
            "-t", str(sum(s.duration for s in scenes)),
            "-fps_mode", "vfr", "-loop", "0", str(unoptimized),
        ], check=True)
        with output.open("xb") as stream:
            subprocess.run(["gifsicle", "-O3", "--careful", str(unoptimized)], stdout=stream, check=True)
    print(f"{output}: {output.stat().st_size:,} bytes, {sum(s.duration for s in scenes):g}s, {len(scenes)} scenes")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Render the illustrative /todo lifecycle in Catppuccin Mocha.",
        epilog="Requires Python 3.12+, librsvg (rsvg-convert), ffmpeg and gifsicle. Refuses an existing output. "
               "Edit storyboard() for content and frame() for layout; no agents or Git commands are run.",
    )
    parser.add_argument("output", type=Path, help="New .gif path; its parent directory must exist.")
    args = parser.parse_args()
    if args.output.suffix.lower() != ".gif" or not args.output.parent.is_dir() or args.output.exists():
        parser.error("choose a new .gif path in an existing directory")
    missing = [name for name in ("rsvg-convert", "ffmpeg", "gifsicle") if not shutil.which(name)]
    if missing:
        parser.error("missing render tools: " + ", ".join(missing))
    render(args.output.resolve())


if __name__ == "__main__":
    main()
