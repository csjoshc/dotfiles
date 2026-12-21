#!/usr/bin/env python3
"""Run a skill's evals with and without the skill installed.

Usage: run_evals.py <skill> [--model M] [--judge-model M] [--case ID] [--no-baseline]

Format: see skillsmith/references/evals.md. Costs tokens; run by hand.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from typing import NamedTuple

SKILLS_ROOT = Path(__file__).resolve().parents[2]
SUPPORT_DIRS = ("shared", "reviews", "standards")
TOOLS = "Read,Write,Edit,Glob,Grep,Skill,Bash(git:*),Bash(python3:*),Bash(ls:*),Bash(cat:*),Bash(grep:*),Bash(mkdir:*),Bash(mv:*)"


def claude(prompt: str, cwd: Path, model: str | None, *, stream: bool, tools: str | None) -> subprocess.CompletedProcess:
    # Prompt goes via stdin: --allowedTools is variadic and would swallow a positional prompt.
    cmd = ["claude", "-p", "--setting-sources", "project", "--permission-mode", "dontAsk", "--no-session-persistence"]
    cmd += ["--output-format", "stream-json", "--verbose"] if stream else ["--output-format", "json"]
    if tools:
        cmd += ["--allowedTools", tools]
    if model:
        cmd += ["--model", model]
    return subprocess.run(cmd, input=prompt, cwd=cwd, capture_output=True, text=True, timeout=900)


def stage_fixtures(case: dict, evals_dir: Path, run_dir: Path, group: str = "files") -> None:
    for rel in case.get(group, []):
        src = evals_dir / rel
        parts = Path(rel).parts
        dest = run_dir / Path(*parts[1:]) if parts and parts[0] == "files" else run_dir / src.name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)


def init_git(run_dir: Path) -> None:
    env_args = ["-c", "user.name=eval", "-c", "user.email=eval@example.com"]
    subprocess.run(["git", "init", "-q"], cwd=run_dir, check=True)
    subprocess.run(["git", "add", "-A"], cwd=run_dir, check=True)
    subprocess.run(["git", *env_args, "commit", "-q", "--allow-empty", "-m", "fixtures"], cwd=run_dir, check=True)


def parse_stream(stdout: str) -> tuple[str, list[str], bool]:
    """(final text, invoked skills, saw a result event); the flag separates a completed run
    that skipped a skill from a crashed or malformed run that never answered."""
    text, skills, saw_result = "", [], False
    for line in stdout.splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(ev, dict):
            continue
        if ev.get("type") == "result" and not ev.get("is_error"):
            text = ev.get("result") or text
            saw_result = True
        elif ev.get("type") == "assistant":
            for block in ev.get("message", {}).get("content", []):
                if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") == "Skill":
                    skills.append(str(block.get("input", {}).get("skill", "")))
    return text, skills, saw_result


def judge(case: dict, output: str, model: str | None) -> tuple[bool, list[dict]]:
    criteria = case["expected_behavior"]
    prompt = (
        "You are grading an AI assistant's output against a rubric. Judge only the listed criteria.\n\n"
        f"USER PROMPT:\n{case['prompt']}\n\nOUTPUT:\n{output}\n\nCRITERIA:\n"
        + "\n".join(f"{i + 1}. {c}" for i, c in enumerate(criteria))
        + '\n\nReply with only JSON: {"results":[{"n":1,"pass":true,"reason":"short"}]}'
    )
    with tempfile.TemporaryDirectory() as tmp:
        proc = claude(prompt, Path(tmp), model, stream=False, tools=None)
    if proc.returncode:
        return False, [{"n": 0, "pass": False, "reason": "judge failed"}]
    try:
        body = json.loads(proc.stdout).get("result", "")
        body = body[body.index("{"): body.rindex("}") + 1]
        results = json.loads(body)["results"]
    except (ValueError, KeyError, AttributeError, TypeError):
        return False, [{"n": 0, "pass": False, "reason": "judge returned unparseable output"}]
    if not isinstance(results, list) or not criteria or len(results) != len(criteria) or not all(
        isinstance(row, dict) and type(row.get("n")) is int and type(row.get("pass")) is bool
        for row in results
    ) or {row["n"] for row in results} != set(range(1, len(criteria) + 1)):
        return False, [{"n": 0, "pass": False, "reason": "invalid criterion results"}]
    return all(row["pass"] for row in results), results


def install_support_dirs(skills_dir: Path, source: Path) -> None:
    """Copy the shared folders skills link to (../shared, ../reviews, ../standards) so relative links resolve."""
    for name in SUPPORT_DIRS:
        d = source / name
        if d.is_dir():
            shutil.copytree(d, skills_dir / d.name, ignore=shutil.ignore_patterns("evals", "runs", "__pycache__", "*.pyc"), dirs_exist_ok=True)


class Trial(NamedTuple):
    skill: str
    runs: Path
    model: str | None = None
    judge_model: str | None = None


def run_case(trial: Trial, case: dict, variant: str, source: Path) -> dict:
    skill, runs_dir, model, judge_model = trial
    evals_dir = SKILLS_ROOT / skill / "evals"
    with tempfile.TemporaryDirectory() as tmp:
        run_dir = Path(tmp)
        stage_fixtures(case, evals_dir, run_dir)
        if variant != "without":
            dest = run_dir / ".claude" / "skills" / skill
            shutil.copytree(source / skill, dest, ignore=shutil.ignore_patterns("evals", "__pycache__"))
            install_support_dirs(run_dir / ".claude" / "skills", source)
        init_git(run_dir)
        if "setup" in case:
            subprocess.run(case["setup"], shell=True, cwd=run_dir, check=True)
        tools = TOOLS + (",Agent,Task,AskUserQuestion" if skill == "challenge" else "")
        proc = claude(case["prompt"], run_dir / case.get("cwd", ""), model, stream=True, tools=tools)
        output, invoked, saw_result = parse_stream(proc.stdout)
        (run_dir / "output.txt").write_text(output)
        (runs_dir / f"{case['id']}-{variant}.jsonl").write_text(proc.stdout)
        (runs_dir / f"{case['id']}-{variant}.txt").write_text(output)
        # A failed or unanswered run is a failed case, never a pass by absence of evidence.
        if proc.returncode != 0:
            detail = (proc.stderr or "").strip()[-200:]
            return {"pass": False, "detail": f"model run failed exit={proc.returncode}: {detail}"}
        if not saw_result:
            return {"pass": False, "detail": "model run returned no result event"}

        if case["type"] == "trigger":
            fired = skill in invoked
            return {"pass": fired == case["should_trigger"], "detail": f"invoked={fired}"}

        stage_fixtures(case, evals_dir, run_dir, "graders")
        (run_dir / "trace.jsonl").write_text(proc.stdout)
        check_ok, check_note = None, "judge only (advisory)"
        if "check" in case:
            res = subprocess.run(case["check"]["cmd"], shell=True, cwd=run_dir, capture_output=True, text=True)
            check_ok = res.returncode == case["check"].get("expect_exit", 0)
            check_note = f"check={'ok' if check_ok else 'FAIL'}"
        judged_ok, results = judge(case, output, judge_model or model)
        (runs_dir / f"{case['id']}-{variant}.grades.json").write_text(json.dumps(results))
        failed = [str(r.get("n")) for r in results if not r.get("pass")]
        note = " ".join(x for x in (check_note, f"failed criteria: {','.join(failed)}" if failed else "") if x)
        return {"pass": judged_ok and check_ok is not False, "detail": note,
                "check_passed": check_ok, "judge_passed": judged_ok}


def usage(trace: Path) -> dict:
    for line in reversed(trace.read_text().splitlines()):
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("type") == "result":
            return {"subject_usd": event.get("total_cost_usd"), "usage": event.get("usage")}
    return {}


def runnable_cases(cases: list[dict], root: Path) -> list[dict]:
    with (root / "results.jsonl").open("a") as out:
        for case in cases:
            if reason := case.get("native_only"):
                print(case["id"], "UNTESTED", reason, flush=True)
                print(json.dumps({"case": case["id"], "variant": "native", "pass": None, "detail": reason}), file=out)
    return [case for case in cases if not case.get("native_only")]


def variants_for(case: dict, base: Path | None, no_baseline: bool) -> list[tuple[str, Path]]:
    variants = [("with", SKILLS_ROOT)]
    if base:
        variants.append(("base", base))
    elif case["type"] == "behavior" and not no_baseline:
        variants.append(("without", SKILLS_ROOT))
    return variants


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("skill")
    ap.add_argument("--model")
    ap.add_argument("--judge-model")
    ap.add_argument("--case")
    ap.add_argument("--no-baseline", action="store_true", help="skip the without-skill runs")
    ap.add_argument("--base-ref", help="compare the same fixtures against skills from this Git revision")
    ap.add_argument("--trials", type=int, default=1)
    args = ap.parse_args()
    if args.trials < 1 or (args.base_ref and args.no_baseline):
        ap.error("use positive trials and only one baseline mode")

    evals_dir = SKILLS_ROOT / args.skill / "evals"
    spec = json.loads((evals_dir / "evals.json").read_text())
    cases = [c for c in spec["cases"] if args.case is None or c["id"] == args.case]
    if not cases or len({c["id"] for c in cases}) != len(cases):
        ap.error("expected at least one case with unique ids")
    runs = evals_dir / "runs"
    runs.mkdir(exist_ok=True)
    root = Path(tempfile.mkdtemp(dir=runs, prefix=time.strftime("%Y%m%d-%H%M%S-")))
    print(f"Outputs: {root}", flush=True)
    cases = runnable_cases(cases, root)
    if not cases:
        return 2
    with tempfile.TemporaryDirectory() as tmp:
        base = None
        if args.base_ref:
            archive = Path(tmp) / "skills.zip"
            subprocess.run(["git", "archive", "--format=zip", "-o", str(archive),
                            args.base_ref, "skills"], cwd=SKILLS_ROOT.parent, check=True)
            with zipfile.ZipFile(archive) as bundle:
                bundle.extractall(tmp)
            base = Path(tmp) / "skills"
        failures = 0
        for trial in range(1, args.trials + 1):
            folder = root / str(trial)
            folder.mkdir()
            for case in cases:
                for label, source in variants_for(case, base, args.no_baseline):
                    config = Trial(args.skill, folder, args.model, args.judge_model)
                    result = run_case(config, case, label, source)
                    failures += int(label == "with" and not result["pass"])
                    trace = folder / f"{case['id']}-{label}.jsonl"
                    row = dict(result, **usage(trace), case=case["id"], variant=label, trial=trial,
                               model=args.model, judge_model=args.judge_model or args.model,
                               base_ref=args.base_ref, should_trigger=case.get("should_trigger"))
                    with (root / "results.jsonl").open("a") as out:
                        print(json.dumps(row), file=out)
                    print(trial, case["id"], label, "pass" if result["pass"] else "FAIL",
                          result["detail"], flush=True)
        return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
