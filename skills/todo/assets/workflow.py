import argparse
import copy
import json
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, replace
from html import escape
from pathlib import Path
from typing import Any

ASSETS = Path(__file__).resolve().parent
# Catppuccin Mocha roles this asset draws with, copied from theme/palette.json. Inlined so the
# template renders where it is copied; keep them in step with the palette.
COLORS = {
    "base": "#1e1e2e", "mantle": "#181825", "overlay0": "#6c7086",
    "text": "#cdd6f4", "subtext0": "#a6adc8", "subtext1": "#bac2de",
    "blue": "#89b4fa", "sky": "#89dceb", "mauve": "#cba6f7",
    "green": "#a6e3a1", "red": "#f38ba8",
    "teal": "#94e2d5", "pink": "#f5c2e7", "peach": "#fab387",
}
WIDTH, HEIGHT, FPS = 1440, 1200, 10
SVG = "{http://www.w3.org/2000/svg}"
ET.register_namespace("", SVG[1:-1])
TICKET_COLORS = ("teal", "pink", "peach")


@dataclass(frozen=True)
class Scene:
    title: str = "Plan independent work"
    detail: str = "T1 and T2 have disjoint files. T3 waits for both to land."
    command: str = "Read the plan and acceptance criteria; ask the helper for current state."
    parent: str = "choose the first wave"
    progress: tuple[str, str, str] = ("READY", "READY", "WAITING")
    workers: tuple[str, str, str] = ("not created", "not created", "not created")
    feature: int = 0
    archived: int = 0
    failed_log: bool = False
    scratch: str = "no candidate"
    reviewer: str = "waiting"
    gate: str = "waiting"
    routes: tuple[str, ...] = ()
    active: tuple[int, ...] = ()
    duration: float = 3


def storyboard() -> list[Scene]:
    scenes = [Scene(duration=4, routes=("scope",))]

    def step(title: str, detail: str, parent: str, **changes: Any) -> None:
        scenes.append(replace(scenes[-1], title=title, detail=detail, parent=parent,
                              routes=(), active=(), duration=3, **changes))

    step("Dispatch two isolated workers",
         "The helper prepares branches and briefs. The orchestrator launches the builders.",
         "dispatch T1 + T2", command="Helper: dispatch T1 T2  /  Orchestrator: send each agent its brief",
         progress=("BUILD", "BUILD", "WAITING"), workers=("created at base", "created at base", "not created"))
    scenes[-1] = replace(scenes[-1], routes=("dispatch1", "dispatch2"))
    step("Build in parallel", "Each agent writes code and tests only in its bound worktree.",
         "wait for results", command="Builders: red tests > implementation > green tests > local commit",
         workers=("code + tests", "code + tests", "not created"))
    scenes[-1] = replace(scenes[-1], active=(0, 1))
    step("Results return to the hub",
         "Builders return commits and evidence. The orchestrator asks a separate agent to review.",
         "request independent review", command="Record RESULT lines > send review brief > record returned verdicts",
         progress=("REVIEW", "REVIEW", "WAITING"),
         workers=("commit + report", "commit + report", "not created"), reviewer="review T1 + T2")
    scenes[-1] = replace(scenes[-1], routes=("review1", "review2"))
    step("Reviewed code enters the landing lane",
         "Both reviews pass. T1's reviewed commit is combined with the current feature in scratch.",
         "prepare + test candidate", command="Helper: land T1 prepares scratch  /  Agent: run combined checks",
         progress=("LANDING", "VERIFIED", "WAITING"), scratch="T1: checks running",
         reviewer="T1 + T2 VERIFIED")
    scenes[-1] = replace(scenes[-1], routes=("candidate1",))
    step("Promote only the tested tree",
         "The exact passing log permits a fast-forward. Review alone never advances the feature.",
         "return passing log", command="Helper: land T1 --log <passing-log>  /  ff-only promotion",
         feature=1, scratch="T1: PASS")
    scenes[-1] = replace(scenes[-1], routes=("promote",))
    step("Retain evidence before cleanup",
         "The helper archives evidence, removes safe worker/scratch checkouts, then records COMPLETE.",
         "confirm T1 completion", command="Archive > guarded cleanup > COMPLETE; durable records remain in primary",
         progress=("COMPLETE", "VERIFIED", "WAITING"), workers=("removed", "commit + report", "not created"),
         archived=1, scratch="no candidate")
    scenes[-1] = replace(scenes[-1], routes=("archive",))
    step("T2 passes alone, fails combined",
         "The failed candidate does not advance the feature. Its failure returns to the orchestrator.",
         "inspect failed check", command="Agent: combined checks FAIL  /  Feature remains at tested T1",
         progress=("COMPLETE", "LANDING", "WAITING"), scratch="T1 + T2: FAIL")
    scenes[-1] = replace(scenes[-1], routes=("candidate2", "failure"))
    step("Keep the failed attempt",
         "The helper retains the failed log and T2's worker, and removes only safe failed scratch.",
         "record failed landing", command="Helper: land T2 --log <failed-log>  /  preserve evidence and worker",
         progress=("COMPLETE", "RETRY", "WAITING"), failed_log=True, scratch="failed scratch removed",
         workers=("removed", "preserved for retry", "not created"))
    scenes[-1] = replace(scenes[-1], routes=("archive", "failure"))
    step("Resume through the hub",
         "After required approval, rebase T2 onto the feature; dispatch --gone checks the new base.",
         "apply approved recovery", command="Agent: approved rebase  /  Helper: dispatch T2 --gone",
         progress=("COMPLETE", "BUILD", "WAITING"), workers=("removed", "resumed at T1", "not created"),
         reviewer="waiting")
    scenes[-1] = replace(scenes[-1], routes=("dispatch2",))
    step("Correct the bounded task",
         "The builder uses the retained failure, fixes only T2's files and returns fresh evidence.",
         "wait for correction", command="Builder: correction > tests > local commit + report",
         workers=("removed", "correcting + testing", "not created"))
    scenes[-1] = replace(scenes[-1], active=(1,))
    step("Review the correction",
         "The corrected result goes back to the orchestrator and then to an independent reviewer.",
         "request fresh review", command="Record corrected RESULT > send review brief > record new verdict",
         progress=("COMPLETE", "REVIEW", "WAITING"), workers=("removed", "corrected commit", "not created"),
         reviewer="review corrected T2")
    scenes[-1] = replace(scenes[-1], routes=("review2",))
    step("Retest the corrected combination",
         "The new reviewed commit is tested against the current feature, not the old base.",
         "test fresh candidate", command="Helper prepares new scratch  /  Agent runs fresh combined checks",
         progress=("COMPLETE", "LANDING", "WAITING"), reviewer="corrected T2 VERIFIED",
         scratch="T1 + corrected T2: checks")
    scenes[-1] = replace(scenes[-1], routes=("candidate2",))
    step("Land T2; keep both attempts",
         "Passing evidence permits promotion and cleanup. The earlier failed log remains available.",
         "return passing log", command="Helper: promote > archive > cleanup > COMPLETE",
         progress=("COMPLETE", "COMPLETE", "READY"), workers=("removed", "removed", "not created"),
         feature=2, archived=2, scratch="passed scratch removed")
    scenes[-1] = replace(scenes[-1], routes=("promote", "archive"))
    step("Unblock the dependent ticket",
         "Only now does T3 receive a worker. Its base already contains the landed T1 and T2.",
         "dispatch dependent T3", command="Orchestrator selects next wave  /  Helper: dispatch T3",
         progress=("COMPLETE", "COMPLETE", "BUILD"), workers=("removed", "removed", "base: T1 + T2"),
         scratch="no candidate", reviewer="waiting")
    scenes[-1] = replace(scenes[-1], routes=("dispatch3",))
    step("Build against integrated behavior",
         "The CLI builder uses the integrated modules, writes its tests and commits locally.",
         "wait for T3 result", command="T3 builder: red > green > local commit + report",
         workers=("removed", "removed", "CLI code + tests"))
    scenes[-1] = replace(scenes[-1], active=(2,))
    step("Return and review T3",
         "The same hub-and-spoke loop applies to dependent work. Builders do not approve themselves.",
         "request T3 review", command="T3 result > orchestrator > review brief > independent verdict",
         progress=("COMPLETE", "COMPLETE", "REVIEW"), workers=("removed", "removed", "commit + report"),
         reviewer="review T3")
    scenes[-1] = replace(scenes[-1], routes=("review3",))
    step("Test the final candidate",
         "T3 is VERIFIED. The combined candidate must pass before the feature can move again.",
         "test T3 candidate", command="Helper: land T3 prepares scratch  /  Agent: covering checks",
         progress=("COMPLETE", "COMPLETE", "LANDING"), reviewer="T3 VERIFIED", scratch="T1 + T2 + T3: checks")
    scenes[-1] = replace(scenes[-1], routes=("candidate3",))
    step("Complete the ticket lifecycle",
         "All three reports survive their workers. The feature contains only tested combinations.",
         "finish ticket landing", command="Passing log > promotion > archival > cleanup > COMPLETE",
         progress=("COMPLETE", "COMPLETE", "COMPLETE"), workers=("removed", "removed", "removed"),
         feature=3, archived=3, scratch="all scratch removed")
    scenes[-1] = replace(scenes[-1], routes=("promote", "archive"))
    step("Ask a separate agent to gate the result",
         "The orchestrator sends the integrated feature to a gate agent, which returns its verdict.",
         "request final gate", command="Gate brief > independent integration checks > actual GATE outcome", gate="checking")
    scenes[-1] = replace(scenes[-1], routes=("gate",))
    step("Ready for a pull request",
         "Primary stayed on main. Publishing and merging require separate authorization.",
         "report ready for PR", command="Gate PASS / feature ready / evidence retained / no automatic push or merge",
         gate="PASS")
    scenes[-1] = replace(scenes[-1], duration=6)
    return scenes


def graphs() -> dict[str, dict[str, str]]:
    c = COLORS
    defaults = (
        f'node [fontname="DejaVu Sans", fontsize=18, style=filled, fillcolor="{c["mantle"]}", '
        f'color="{c["overlay0"]}", fontcolor="{c["text"]}", penwidth=1.8, margin=".18,.12"];'
        f'edge [fontname="DejaVu Sans", fontsize=12, color="{c["overlay0"]}", '
        f'fontcolor="{c["subtext0"]}", arrowsize=.7, penwidth=1.3];'
    )
    hub = [
        'digraph Hub { graph [bgcolor="transparent", overlap=false, splines=true, '
        'sep="+18", start=16, outputorder=edgesfirst];', defaults,
        f'orch [id=orch, shape=circle, width=2.7, color="{c["blue"]}", fontsize=22, '
        'label="ORCHESTRATOR\\nAGENT\\none per session"];',
        f'helper [id=helper, shape=hexagon, width=2.5, color="{c["sky"]}", '
        'label="HELPER\\nSCRIPT\\nGit + records"];',
        f'reviewer [id=reviewer, shape=circle, width=1.9, color="{c["mauve"]}", '
        'label="REVIEWER\\nAGENT\\nVERIFIED"];',
        f'gate [id=gate, shape=circle, width=1.7, color="{c["mauve"]}", label="FINAL GATE\\nAGENT\\nwaiting"];',
        f'records [id=records, shape=cylinder, width=3.6, fontsize=14, color="{c["green"]}", '
        'label="PRIMARY · main\\nT1 COMPLETE / T2 COMPLETE\\nT3 COMPLETE\\n3/3 archived · failure retained"];',
        'orch -> helper [id=script, dir=both, xlabel="call / state", len=3.0];',
        'orch -> reviewer [id=review, dir=both, xlabel="brief / verdict", len=2.7];',
        'orch -> gate [id=gateflow, dir=both, xlabel="brief / verdict", len=2.6];',
        'records -> orch [id=scope, xlabel="plan + scope", len=2.6];',
        'helper -> records [id=record, dir=both, xlabel="read / record", len=2.5];',
    ]
    for i, color in enumerate(TICKET_COLORS, 1):
        hub += [
            f'b{i} [id=b{i}, shape=circle, width=1.9, color="{c[color]}", label="BUILDER · T{i}\\nAGENT\\nCOMPLETE"];',
            f'w{i} [id=w{i}, shape=folder, width=2.5, fontsize=14, color="{c[color]}", '
            f'label="T{i} worktree\\ncode + disposable scratch"];',
            f'orch -> b{i} [id=task{i}, dir=both, xlabel="brief / result", len=2.5];',
            f'b{i} -> w{i} [id=bind{i}, dir=none, style=dotted, label="bound to", len=1.6];',
        ]
    hub.append("}")
    lane = [
        'digraph Lane { graph [rankdir=LR, bgcolor="transparent", ranksep=.55, nodesep=.35, outputorder=edgesfirst];',
        defaults,
        f'commit [id=commit, shape=note, color="{c["blue"]}", label="REVIEWED COMMIT\\ncode artifact"];',
        'scratch [id=scratch, shape=folder, width=3.1, label="SCRATCH WORKTREE\\nT1 + corrected T2: checks\\nagent runs combined checks"];',
        f'feature [id=feature, shape=folder, color="{c["green"]}", width=3.0, '
        'label="FEATURE WORKTREE\\nbase + T1 + T2 + T3\\nonly tested combinations"];',
        f'archive [id=archive, shape=cylinder, color="{c["sky"]}", '
        'label="ARCHIVE + CLEANUP\\n3/3 retained in primary\\nCOMPLETE recorded last"];',
        f'back [id=back, shape=plaintext, fontcolor="{c["red"]}", label="RETURN TO HUB\\nfailure + retained log"];',
        'commit -> scratch [id=pick, label="reviewed pick"];',
        f'scratch -> feature [id=promote, label="PASS: ff-only", color="{c["green"]}", fontcolor="{c["green"]}"];',
        f'scratch -> back [id=fail, label="FAIL", color="{c["red"]}", fontcolor="{c["red"]}"];',
        'feature -> archive [id=retain, label="retain, then clean"];',
        "}",
    ]
    return {"hub": {"dot": "\n".join(hub), "engine": "neato"},
            "lane": {"dot": "\n".join(lane), "engine": "dot"}}


def load_layout() -> dict[str, ET.Element]:
    result = subprocess.run(["node", str(ASSETS / "graphviz.mjs")], input=json.dumps(graphs()),
                            capture_output=True, text=True, check=True)
    return {name: ET.fromstring(svg) for name, svg in json.loads(result.stdout).items()}


def element(root: ET.Element, identity: str) -> ET.Element:
    found = root.find(f".//*[@id='{identity}']")
    if found is None:
        raise ValueError(f"missing Graphviz element: {identity}")
    return found


def labels(root: ET.Element, identity: str, values: list[str]) -> None:
    fields = element(root, identity).findall(f"{SVG}text")
    if len(fields) != len(values):
        raise ValueError(f"unexpected Graphviz label shape: {identity}")
    for field, value in zip(fields, values, strict=True):
        field.text = value


def highlight(root: ET.Element, identity: str, color: str, width: float = 3.5) -> None:
    group = element(root, identity)
    group.set("opacity", "1")
    for shape in group:
        if shape.tag in {f"{SVG}ellipse", f"{SVG}polygon", f"{SVG}path"}:
            shape.set("stroke", COLORS[color])
            shape.set("stroke-width", str(width))


def flow(root: ET.Element, identity: str, color: str, t: float, reverse: bool = False) -> None:
    group = element(root, identity)
    path = group.find(f"{SVG}path")
    if path is None:
        raise ValueError(f"missing Graphviz path: {identity}")
    commands = re.findall(r"[A-Za-z]", path.attrib["d"])
    if commands != ["M", "C"]:
        raise ValueError(f"unsupported Graphviz curve: {path.attrib['d']}")
    numbers = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", path.attrib["d"])]
    points = list(zip(numbers[::2], numbers[1::2], strict=True))
    segments = (len(points) - 1) // 3
    progress = min(max(1 - t if reverse else t, 0), .999999) * segments
    segment = int(progress)
    u = progress - segment
    a, b, c, d = points[segment * 3:segment * 3 + 4]
    x, y = [(1-u)**3*a[k] + 3*(1-u)**2*u*b[k] + 3*(1-u)*u*u*c[k] + u**3*d[k] for k in (0, 1)]
    highlight(root, identity, color, 2.5)
    for radius, opacity in ((11, .18), (4.5, 1)):
        ET.SubElement(group, f"{SVG}circle", cx=str(x), cy=str(y), r=str(radius),
                      fill=COLORS[color], opacity=str(opacity))


def embed(root: ET.Element, x: float, y: float, width: float, height: float) -> str:
    root.set("x", str(x))
    root.set("y", str(y))
    root.set("width", str(width))
    root.set("height", str(height))
    root.set("preserveAspectRatio", "xMidYMid meet")
    return ET.tostring(root, encoding="unicode")


def text(x: int, y: int, value: str, size: int = 18, color: str = "text", weight: int = 400) -> str:
    return (f'<text x="{x}" y="{y}" font-family="DejaVu Sans, sans-serif" font-size="{size}" '
            f'font-weight="{weight}" fill="{COLORS[color]}">{escape(value)}</text>')


def frame(scene: Scene, index: int, count: int, t: float, layout: dict[str, ET.Element]) -> str:
    hub, lane = copy.deepcopy(layout["hub"]), copy.deepcopy(layout["lane"])
    labels(hub, "records", ["PRIMARY · main", f"T1 {scene.progress[0]} / T2 {scene.progress[1]}",
                          f"T3 {scene.progress[2]}",
                          f"{scene.archived}/3 archived" + (" · failure retained" if scene.failed_log else "")])
    review_status = "VERIFIED" if "VERIFIED" in scene.reviewer else (
        "reviewing" if scene.reviewer != "waiting" else "waiting"
    )
    labels(hub, "reviewer", ["REVIEWER", "AGENT", review_status])
    labels(hub, "gate", ["FINAL GATE", "AGENT", scene.gate])
    for i, (progress, worker, color) in enumerate(zip(scene.progress, scene.workers, TICKET_COLORS, strict=True), 1):
        labels(hub, f"b{i}", [f"BUILDER · T{i}", "AGENT", progress])
        labels(hub, f"w{i}", [f"T{i} worktree", worker])
        if worker in {"not created", "removed"}:
            for identity in (f"b{i}", f"w{i}", f"bind{i}"):
                element(hub, identity).set("opacity", ".35")
        if i - 1 in scene.active:
            highlight(hub, f"b{i}", color, 3 + 2 * t)
            flow(hub, f"bind{i}", color, t)
    labels(lane, "scratch", ["SCRATCH WORKTREE", scene.scratch, "agent runs combined checks"])
    labels(lane, "feature", ["FEATURE WORKTREE", "base" + "".join(f" + T{i+1}" for i in range(scene.feature)),
                             "only tested combinations"])
    labels(lane, "archive", ["ARCHIVE + CLEANUP", f"{scene.archived}/3 retained in primary", "COMPLETE recorded last"])
    failed = "failure" in scene.routes
    if not failed:
        element(lane, "fail").set("opacity", ".2")
        element(lane, "back").set("opacity", ".2")
    for name in scene.routes:
        if name == "scope":
            flow(hub, "scope", "blue", t)
        elif name.startswith("dispatch"):
            i = int(name[-1])
            if t < .3:
                flow(hub, "script", "sky", t / .3)
            elif t < .5:
                flow(hub, "script", "sky", (t - .3) / .2, reverse=True)
            else:
                flow(hub, f"task{i}", TICKET_COLORS[i-1], (t - .5) * 2)
        elif name.startswith("review"):
            i = int(name[-1])
            if t < .35:
                flow(hub, f"task{i}", TICKET_COLORS[i-1], t / .35, reverse=True)
            else:
                flow(hub, "review", "mauve", (t-.35)/.3 if t < .65 else (t-.65)/.35, reverse=t >= .65)
                highlight(hub, "reviewer", "mauve")
        elif name.startswith("candidate"):
            flow(hub, "script", "sky", t)
            flow(lane, "pick", TICKET_COLORS[int(name[-1])-1], t)
        elif name == "promote":
            flow(lane, "promote", "green", t)
            highlight(lane, "feature", "green")
        elif name == "archive":
            if scene.progress[1] != "RETRY":
                flow(lane, "retain", "sky", t)
            flow(hub, "record", "blue", t)
        elif name == "failure":
            flow(lane, "fail", "red", t)
            flow(hub, "script", "red", t, reverse=True)
            highlight(hub, "orch", "red")
            highlight(lane, "scratch", "red")
        elif name == "gate":
            flow(hub, "gateflow", "mauve", t * 2 if t < .5 else (t-.5)*2, reverse=t >= .5)
            highlight(hub, "gate", "mauve")
            highlight(lane, "feature", "green")
    return "".join([
        f'<svg xmlns="{SVG[1:-1]}" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}">',
        f'<rect width="{WIDTH}" height="{HEIGHT}" fill="{COLORS["base"]}"/>',
        text(42, 35, "PARALLEL WORKTREE DELIVERY", 14, "blue", 700),
        text(42, 78, "One hub per session. Many agents. One tested exit lane.", 31, weight=700),
        text(42, 110, "Other sessions have their own orchestrators and worktrees. Primary stays on main.", 17, "subtext1"),
        text(42, 142, "COORDINATION LOOP", 13, "blue", 700),
        text(320, 142, f"Orchestrator: {scene.parent}", 17, "blue"),
        embed(hub, 38, 154, WIDTH - 76, 620),
        text(42, 800, "TESTED LANDING LANE", 14, "green", 700),
        text(345, 800, "Results return to the hub. Reviewed commits enter this lane.", 16, "subtext1"),
        embed(lane, 38, 818, WIDTH - 76, 185),
        f'<rect x="32" y="1032" width="{WIDTH-64}" height="120" rx="14" fill="{COLORS["mantle"]}"/>',
        text(50, 1064, f"{index+1:02d}/{count:02d}", 18, "blue", 700),
        text(132, 1064, scene.title, 24, weight=700),
        text(50, 1100, scene.detail, 17),
        text(50, 1132, scene.command, 15, "sky"),
        text(42, 1180, "Circles: agents · Hexagon: helper script · Folders: worktrees · Cylinders: durable records", 13, "subtext1"),
        text(42, 1198, "Illustrative states and timing. Sources: references/auto-driver.md + scripts/todo.py. Layout: Graphviz.", 11, "subtext0"),
        "</svg>",
    ])


def render(output: Path) -> None:
    scenes, layout = storyboard(), load_layout()
    with tempfile.TemporaryDirectory(prefix="todo-workflow-") as directory:
        scratch = Path(directory)
        inputs = []
        for i, scene in enumerate(scenes):
            frames = int(scene.duration * FPS) if scene.routes or scene.active else 1
            for tick in range(frames):
                svg, png = scratch / "frame.svg", scratch / f"{i:02d}-{tick:02d}.png"
                svg.write_text(frame(scene, i, len(scenes), tick / max(1, frames-1), layout), encoding="utf-8")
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
            "-t", str(sum(s.duration for s in scenes)), "-fps_mode", "vfr", "-loop", "0", str(unoptimized),
        ], check=True)
        with output.open("xb") as stream:
            subprocess.run(["gifsicle", "-O3", "--careful", str(unoptimized)], stdout=stream, check=True)
    print(f"{output}: {output.stat().st_size:,} bytes, {sum(s.duration for s in scenes):g}s, {len(scenes)} scenes")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Render the /todo hub-and-spoke lifecycle with native Graphviz layout.",
        epilog="Run npm ci --prefix skills/todo/assets first. Requires Node, Python 3.12+, "
               "rsvg-convert, ffmpeg and gifsicle. Edit storyboard() and graphs(); no node coordinates are authored. "
               "Refuses an existing output. Does not run agents or Git operations.",
    )
    parser.add_argument("output", type=Path, help="New .gif path in an existing directory.")
    args = parser.parse_args()
    if args.output.suffix.lower() != ".gif" or not args.output.parent.is_dir() or args.output.exists():
        parser.error("choose a new .gif path in an existing directory")
    missing = [name for name in ("node", "rsvg-convert", "ffmpeg", "gifsicle") if not shutil.which(name)]
    if missing:
        parser.error("missing render tools: " + ", ".join(missing))
    render(args.output.resolve())


if __name__ == "__main__":
    main()
