#!/usr/bin/env python3
"""Mutation testing for this repo's suites: does a test fail when the code is wrong?

A mutant is one small change to one source line: a swapped comparison, a flipped
boolean, an emptied string. Each mutant runs the tests that a test-impact record
says read that file, and the verdict is killed (a test failed), survived (every
test passed) or invalid, timeout, inconclusive (its command failed unmutated).
A kill rate is never quoted alone: the report prints every denominator beside it.

Test selection comes from test-impact's passing records, never from a guess: the
files a unit's last passing run read, ranked so a focused test beats a whole-tree
scan. A source file no recorded unit read is listed as such, and none of its
mutants run.

A mutant's identity hashes its file's blob id and its reader command, so a
resumed run never reuses a verdict from other content or another command.

Mutants are applied in throwaway git clones (slots), one per worker, so the
checkout is never modified. Every test command must pass unmutated first: a
command that fails on clean code marks its mutants inconclusive, not killed.

Usage:
  python3 -B lib/tools/mutation.py plan --config FILE [--area NAME] [--limit N]
  python3 -B lib/tools/mutation.py run --config FILE --area NAME [--limit N]
  python3 -B lib/tools/mutation.py report RESULTS.jsonl...

The config is passed in, never spelled here: it names areas (source globs, a
language, a mutant cap per file) and the run settings. See tests/mutation.toml.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import random
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import tomllib
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import impact

CMP_SWAP = {ast.Eq: ast.NotEq, ast.NotEq: ast.Eq, ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE,
            ast.GtE: ast.Gt, ast.In: ast.NotIn, ast.NotIn: ast.In, ast.Is: ast.IsNot, ast.IsNot: ast.Is}
BIN_SWAP = {ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.Add, ast.Div: ast.Mult, ast.FloorDiv: ast.Div,
            ast.Mod: ast.Mult, ast.Pow: ast.Mult, ast.BitAnd: ast.BitOr, ast.BitOr: ast.BitAnd}
SHELL_OPS = [
    ("cmp_eq", re.compile(r"==(?!=)"), "!="), ("cmp_ne", re.compile(r"!=(?!=)"), "=="),
    ("and_or", re.compile(r"&&"), "||"), ("or_and", re.compile(r"(?<!\|)\|(?!\|)"), "&&"),
    ("exit01", re.compile(r"\bexit 0\b"), "exit 1"), ("exit10", re.compile(r"\bexit 1\b"), "exit 0"),
    ("ret01", re.compile(r"\breturn 0\b"), "return 1"), ("ret10", re.compile(r"\breturn 1\b"), "return 0"),
    ("test_eq", re.compile(r"-eq\b"), "-ne"), ("test_ne", re.compile(r"-ne\b"), "-eq"),
    ("test_lt", re.compile(r"-lt\b"), "-ge"), ("test_ge", re.compile(r"-ge\b"), "-lt"),
    ("not_remove", re.compile(r"(\b(?:if|elif|while|until) )! "), r"\1"),
    ("not_add", re.compile(r"(\b(?:if|elif|while) )(\[|[^\s!])"), r"\1! \2"),
]
PS_OPS = [
    ("cmp_eq", re.compile(r"-eq\b"), "-ne"), ("cmp_ne", re.compile(r"-ne\b"), "-eq"),
    ("cmp_lt", re.compile(r"-lt\b"), "-ge"), ("cmp_ge", re.compile(r"-ge\b"), "-lt"),
    ("cmp_gt", re.compile(r"-gt\b"), "-le"), ("cmp_le", re.compile(r"-le\b"), "-gt"),
    ("and_or", re.compile(r"-and\b"), "-or"), ("or_and", re.compile(r"-or\b"), "-and"),
    ("true_false", re.compile(r"\$true\b"), "$false"), ("false_true", re.compile(r"\$false\b"), "$true"),
    ("exit01", re.compile(r"\bexit 0\b"), "exit 1"), ("exit10", re.compile(r"\bexit 1\b"), "exit 0"),
]
JS_OPS = [
    ("eq3", re.compile(r"===(?!=)"), "!=="), ("ne3", re.compile(r"!==(?!==)"), "==="),
    ("eq2", re.compile(r"(?<![=!<>])==(?!=)"), "!="), ("ne2", re.compile(r"!=(?!=)"), "=="),
    ("and_or", re.compile(r"&&"), "||"), ("or_and", re.compile(r"(?<!\|)\|(?!\|)"), "&&"),
    ("ge_le", re.compile(r">="), "<="), ("le_ge", re.compile(r"<="), ">="),
    ("gt_lt", re.compile(r">(?![>=])"), "<"), ("lt_gt", re.compile(r"<(?![<=])"), ">"),
    ("true_false", re.compile(r"\btrue\b"), "false"), ("false_true", re.compile(r"\bfalse\b"), "true"),
    ("plus_minus", re.compile(r"(?<![+=>])\+(?![+=>])"), "-"), ("minus_plus", re.compile(r"(?<![-+])-(?![->])"), "+"),
]
LUA_OPS = [
    ("eq_ne", re.compile(r"==(?!=)"), "~="), ("ne_eq", re.compile(r"~=(?!=)"), "=="),
    ("and_or", re.compile(r"\band\b"), "or"), ("or_and", re.compile(r"\bor\b"), "and"),
    ("le_ge", re.compile(r"<="), ">="), ("ge_le", re.compile(r">="), "<="),
    ("lt_gt", re.compile(r"<(?![<=])"), ">"), ("gt_lt", re.compile(r">(?![>=])"), "<"),
    ("true_false", re.compile(r"\btrue\b"), "false"), ("false_true", re.compile(r"\bfalse\b"), "true"),
    ("not_remove", re.compile(r"\bnot\s+"), ""),
    ("plus_minus", re.compile(r"\+(?!\+)"), "-"), ("minus_plus", re.compile(r"-(?![->])"), "+"),
]
LANGUAGES: dict[str, list[tuple[str, re.Pattern[str], str]]] = {
    "shell": SHELL_OPS, "ps1": PS_OPS, "js": JS_OPS, "lua": LUA_OPS}
COMMENT_LINE = {"shell": ("#",), "ps1": ("#", "//"), "js": ("//", "*"), "lua": ("--",)}


# ---------- python mutants ----------

def _constant_mutant(node: ast.Constant, idx: int, docs: set[int]) -> dict | None:
    value = node.value
    if isinstance(value, bool):
        return {"op": "bool_const", "line": node.lineno, "payload": {"idx": idx}, "desc": f"{value}->{not value}"}
    if isinstance(value, int):
        return {"op": "int_const", "line": node.lineno, "payload": {"idx": idx}, "desc": f"{value}->{value + 1}"}
    if isinstance(value, str) and value and id(node) not in docs:
        return {"op": "str_empty", "line": node.lineno, "payload": {"idx": idx}, "desc": f"str{len(value)}->empty"}
    return None


def _node_mutants(node: ast.AST, idx: int, docs: set[int]) -> list[dict]:
    line = getattr(node, "lineno", 0)

    def one(op: str, desc: str) -> list[dict]:
        return [{"op": op, "line": line, "payload": {"idx": idx}, "desc": desc}]

    if isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in CMP_SWAP:
        return one("cmp", f"{type(node.ops[0]).__name__}->{CMP_SWAP[type(node.ops[0])].__name__}")
    if isinstance(node, ast.BoolOp):
        return one("boolop", f"{type(node.op).__name__}->{'Or' if isinstance(node.op, ast.And) else 'And'}")
    if isinstance(node, (ast.BinOp, ast.AugAssign)) and type(node.op) in BIN_SWAP:
        kind = "binop" if isinstance(node, ast.BinOp) else "augassign"
        return one(kind, f"{type(node.op).__name__}->{BIN_SWAP[type(node.op)].__name__}")
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return one("not_remove", "not removed")
    if isinstance(node, ast.Constant):
        found = _constant_mutant(node, idx, docs)
        return [found] if found else []
    if isinstance(node, ast.Return) and node.value is not None and not (
            isinstance(node.value, ast.Constant) and node.value.value is None):
        return one("return_none", "return None")
    return []


def py_mutants(text: str) -> list[dict]:
    """Each single-site mutant of `text` as {op, line, desc, payload}; payload indexes ast.walk."""
    nodes = list(ast.walk(ast.parse(text)))
    docs = {id(holder.body[0].value) for holder in nodes
            if isinstance(holder, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and holder.body and isinstance(holder.body[0], ast.Expr) and isinstance(holder.body[0].value, ast.Constant)}
    return [mutant for idx, node in enumerate(nodes) for mutant in _node_mutants(node, idx, docs)]


def _replace_node(tree: ast.AST, node: ast.AST, replacement: ast.AST) -> None:
    for parent in ast.walk(tree):
        for field, value in ast.iter_fields(parent):
            if isinstance(value, list):
                for i, item in enumerate(value):
                    if item is node:
                        value[i] = replacement
                        return
            elif value is node:
                setattr(parent, field, replacement)
                return
    raise ValueError("not_remove: parent not found")


def py_apply(text: str, payload: dict) -> str:
    tree = ast.parse(text)
    node = list(ast.walk(tree))[payload["idx"]]
    op = payload.get("op")
    if op == "cmp":
        node.ops[0] = CMP_SWAP[type(node.ops[0])]()
    elif op == "boolop":
        node.op = ast.Or() if isinstance(node.op, ast.And) else ast.And()
    elif op in ("binop", "augassign"):
        node.op = BIN_SWAP[type(node.op)]()
    elif op == "not_remove":
        _replace_node(tree, node, node.operand)
    elif op == "bool_const":
        node.value = not node.value
    elif op == "int_const":
        node.value += 1
    elif op == "str_empty":
        node.value = ""
    elif op == "return_none":
        node.value = ast.Constant(value=None)
    else:
        raise ValueError(f"unknown op {op}")
    return ast.unparse(tree) + "\n"


# ---------- token mutants ----------

def in_string(line: str, pos: int) -> bool:
    """Rough check that `pos` falls inside a quote; regex mutators are not parsers."""
    for quote in ("'", '"', "`"):
        if len(re.findall(rf"(?<!\\){quote}", line[:pos])) % 2:
            return True
    return False


def token_mutants(text: str, language: str) -> list[dict]:
    """Each single-span mutant of `text`: {op, line, desc, payload: {start, end, new}}."""
    ops = LANGUAGES[language]
    comment = COMMENT_LINE.get(language, ())
    out: list[dict] = []
    offset = 0
    for lineno, line in enumerate(text.splitlines(keepends=True), 1):
        stripped = line.lstrip()
        if any(stripped.startswith(mark) for mark in comment):
            offset += len(line)
            continue
        for opname, rx, repl in ops:
            for m in rx.finditer(line):
                if in_string(line, m.start()):  # every token language: an operator inside a literal is not an operator
                    continue
                if opname == "not_remove":
                    new = m.group(1)
                elif opname == "not_add":
                    new = m.group(1) + "! " + m.group(2)
                else:
                    new = repl
                out.append({"op": opname, "line": lineno, "desc": f"{opname}: {m.group(0)!r}->{new!r}",
                            "payload": {"start": offset + m.start(), "end": offset + m.end(), "new": new}})
        offset += len(line)
    return out


def token_apply(text: str, payload: dict) -> str:
    a, b = payload["start"], payload["end"]
    return text[:a] + payload["new"] + text[b:]


# ---------- planning ----------

def mutants_for(path: Path, language: str) -> list[dict]:
    text = path.read_text(errors="ignore")
    return py_mutants(text) if language == "python" else token_mutants(text, language)


def stratified(mutants: list[dict], cap: int, seed: int) -> list[dict]:
    """At most `cap` mutants, round-robin over operators so one cheap op cannot fill the cap."""
    by_op: dict[str, list[dict]] = defaultdict(list)
    for m in mutants:
        by_op[m["op"]].append(m)
    rng = random.Random(seed)
    for group in by_op.values():
        rng.shuffle(group)
    out: list[dict] = []
    ops = sorted(by_op)
    while len(out) < cap and any(by_op[o] for o in ops):
        for op in ops:
            if by_op[op] and len(out) < cap:
                out.append(by_op[op].pop())
    return sorted(out, key=lambda m: m["line"])


def readers_by_file(root: Path) -> dict[str, list[dict]]:
    """Every source file's reader units from test-impact's newest passing records, ranked:
    a unit with coverage lines first, then the most specific (fewest recorded inputs),
    then the fastest."""
    text = impact.settings(root, None)
    if text is None:
        raise SystemExit("mutation: no test-impact.toml in this checkout; selection needs its records")
    config = tomllib.loads(text)
    files = sorted(impact.blobs(root, "HEAD"))
    store = impact.Store(root, config)
    found: dict[str, list[dict]] = defaultdict(list)
    for inside in [None, *impact.subscopes(config)]:
        for name, command in impact.units(config, files, inside).items():
            records = store.records(name, command)
            if not records:
                continue
            record = records[0]
            seconds = record.get("seconds")
            for read in record.get("inputs") or ():
                found[read].append({"unit": name, "command": command, "seconds": seconds,
                                    "n_inputs": len(record.get("inputs") or {}),
                                    "has_lines": bool(record.get("lines"))})
    # The same unit can arrive from several subscopes; one (unit, command) per file is one reader.
    unique: dict[str, list[dict]] = {}
    for path, readers in found.items():
        by_pair: dict[tuple[str, str], dict] = {}
        for reader in readers:
            by_pair.setdefault((reader["unit"], reader["command"]), reader)
        unique[path] = rank_readers(list(by_pair.values()))
    return unique


def rank_readers(readers: list[dict]) -> list[dict]:
    """A unit with coverage lines first, then the most specific, then the fastest: a focused
    test beats a whole-tree scan that happened to read the file."""
    return sorted(readers, key=lambda r: (not r["has_lines"], r["n_inputs"], r["seconds"] or float("inf")))


def argv_for(command: str, scratch: str, unit: str) -> list[str]:
    """The unit command as argv, run through a shell exactly as test-impact runs it (shell=True there):
    guessing argv from the command text silently diverges on globs, suffixes and env prefixes."""
    filled = command.replace("{file}", shlex.quote(unit)).replace("{scratch}", shlex.quote(scratch))
    return ["bash", "-c", filled]


def plan_area(root: Path, area: dict, readers: dict[str, list[dict]], general: dict, limit: int | None) -> tuple[list[dict], dict]:
    blobs = impact.blobs(root, "HEAD")
    files = sorted(blobs)
    picked_files = [f for f in files
                    if any(impact.match(f, glob) for glob in area["paths"])
                    and not any(impact.match(f, glob) for glob in area.get("exclude", ()))]
    cap = int(area.get("cap", 12))
    per_file = int(general.get("readers_per_file", 3))
    max_seconds = float(general.get("max_reader_seconds", 60))
    # Mutants are cut from the file on disk but run in a slot cloned at HEAD: an uncommitted edit
    # would shift every offset and mutate the wrong span, so a dirty file is refused, not guessed.
    dirty = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--", *picked_files],  # scan-ok: the pathspec is exactly the planned files
                           capture_output=True, text=True, env=impact.cleaned_env())
    if dirty.stdout.strip():
        raise SystemExit(f"mutation: {dirty.stdout.splitlines()[0].strip()} differs from HEAD; commit or stash first")
    specs, no_reader, unparseable = [], [], []
    for f in picked_files:
        # An unmeasured reader is not evidence of speed: the config excludes slow readers, so it excludes unrecorded ones too.
        usable = [r for r in readers.get(f, []) if r["seconds"] is not None and r["seconds"] <= max_seconds]
        if not usable:
            no_reader.append(f)
            continue
        chosen = usable[:per_file]
        path = root / f
        try:
            mutants = stratified(mutants_for(path, area["language"]), cap, int(general.get("seed", 7)))
        except SyntaxError:
            unparseable.append(f)  # listed, not silently absent from every denominator
            continue
        for m in mutants:
            for reader in chosen:
                specs.append({"sid": hashlib.sha1(
                    f"{area['name']}:{f}@{blobs[f]}:{m['op']}:{m['line']}:{m['payload']}:{reader['command']}".encode()).hexdigest()[:12],
                    "area": area["name"], "language": area["language"], "file": f, "op": m["op"],
                    "line": m["line"], "desc": m["desc"], "payload": m["payload"],
                    "via": reader["unit"], "command": reader["command"],
                    "validate": area.get("validate")})
        if limit and len(specs) >= limit:
            break
    if limit:
        specs = specs[:limit]
    distinct = {(s["file"], s["op"], s["line"], s["desc"], json.dumps(s["payload"], sort_keys=True)) for s in specs}
    stats = {"files": len(picked_files), "files_no_reader": len(no_reader), "mutants": len(distinct),
             "specs": len(specs), "no_reader": no_reader, "unparseable": unparseable}
    return specs, stats


# ---------- execution ----------

SLOT: Path | None = None
SLOT_SCRATCH: Path | None = None
GENERAL: dict = {}
KEEP: list[str] = []


def _clone_slot(slot: Path, root: Path, keep: list[str]) -> None:
    if slot.exists():
        shutil.rmtree(slot)
    subprocess.run(["git", "clone", "-q", "--shared", str(root), str(slot)], check=True)
    subprocess.run(["git", "-C", str(slot), "checkout", "-q", "HEAD"], check=True)
    for entry in keep:
        source = root / entry
        if source.exists() and not (slot / entry).exists():
            (slot / entry).parent.mkdir(parents=True, exist_ok=True)
            (slot / entry).symlink_to(source)
    (slot / ".mutation").mkdir(parents=True, exist_ok=True)


def slot_init(root: str, scratch: str, keep: list[str], general: dict) -> None:
    global SLOT, SLOT_SCRATCH, GENERAL, KEEP
    GENERAL, KEEP = general, keep
    index = 0
    try:
        import multiprocessing as mp
        index = mp.current_process()._identity[0] - 1
    except Exception:
        pass
    SLOT = Path(scratch) / f"slot{index}"
    SLOT_SCRATCH = Path(scratch)
    _clone_slot(SLOT, Path(root), keep)


def run_argv(argv: list[str], cwd: Path, timeout: float, env: dict[str, str]) -> tuple[int | str, str]:
    try:
        proc = subprocess.Popen(argv, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, start_new_session=True)
    except OSError as error:
        return f"error:{type(error).__name__}", str(error)[:300]
    try:
        out, err = proc.communicate(timeout=timeout)
        return proc.returncode, (out + err)[-1500:]
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)  # the whole session: a test's children die too
        except OSError:
            pass
        proc.communicate()
        return "timeout", ""


def test_env(slot: Path, keep: list[str]) -> dict[str, str]:
    env = impact.cleaned_env()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if ".venv" in keep:
        env["UV_PROJECT_ENVIRONMENT"] = str(slot / ".venv")
    return env


def validate(path: Path, language: str, spec: dict, slot: Path, env: dict[str, str]) -> bool:
    """Whether a mutant still parses; an unparsable one is invalid, never a kill."""
    custom = spec.get("validate")
    if custom:
        argv = [part.replace("{file}", str(path)) for part in custom]
        return run_argv(argv, slot, 60, env)[0] == 0
    if language == "python":
        try:
            compile(path.read_text(), str(path), "exec")
            return True
        except SyntaxError:
            return False
    if language == "shell":
        interp = "zsh" if path.suffix == ".zsh" else "bash"
        return shutil.which(interp) is not None and run_argv([interp, "-n", str(path)], slot, 60, env)[0] == 0
    if language == "lua":
        if shutil.which("luac"):
            return run_argv(["luac", "-p", str(path)], slot, 60, env)[0] == 0
        if shutil.which("lua"):
            return run_argv(["lua", "-e", f'assert(loadfile("{path}"))'], slot, 60, env)[0] == 0
        return True  # no lua interpreter here: the test run classifies it, as for jsx
    if language == "js" and path.suffix in (".js", ".mjs") and shutil.which("node"):
        return run_argv(["node", "--check", str(path)], slot, 60, env)[0] == 0
    if language == "ps1" and shutil.which("pwsh"):
        script = ("$e=$null; [void][System.Management.Automation.Language.Parser]::ParseFile("
                  f"'{path}', [ref]$null, [ref]$e); if ($e.Count) {{ exit 1 }}")
        return run_argv(["pwsh", "-NoProfile", "-Command", script], slot, 60, env)[0] == 0
    return True  # no validator for this language: the test run classifies it


def verdict(rc: int | str) -> str:
    if rc == "timeout":
        return "timeout"
    if isinstance(rc, str):
        return "error"
    return "survived" if rc == 0 else "killed"


def baseline(spec: dict) -> dict:
    """Run a spec's command unmutated: a command that fails on clean code proves nothing about a mutant."""
    timeout = float(GENERAL.get("baseline_timeout", 300))
    assert SLOT is not None and SLOT_SCRATCH is not None
    scratch = str(SLOT_SCRATCH / f"base-{spec['sid']}")
    Path(scratch).mkdir(parents=True, exist_ok=True)
    argv = argv_for(spec["command"], scratch, spec["via"])
    env = test_env(SLOT, KEEP)
    started = time.time()
    rc, detail = run_argv(argv, SLOT, timeout, env)
    return {"key": baseline_key(spec), "ok": rc == 0, "rc": str(rc), "secs": round(time.time() - started, 1),
            "detail": detail[-400:]}


def baseline_key(spec: dict) -> str:
    return json.dumps([spec["command"], spec["via"]])


def timeout_for(seconds: float, general: dict) -> float:
    mult = float(general.get("timeout_multiplier", 3.0))
    const = float(general.get("timeout_constant", 5.0))
    cap = float(general.get("max_timeout", 300))
    return min(cap, max(30.0, mult * seconds + const))


def execute(spec: dict, base_seconds: float) -> dict:
    started = time.time()
    assert SLOT is not None and SLOT_SCRATCH is not None
    target = SLOT / spec["file"]
    pristine = target.read_bytes()
    result = {"sid": spec["sid"], "area": spec["area"], "file": spec["file"], "op": spec["op"],
              "line": spec["line"], "desc": spec["desc"], "payload": spec["payload"], "via": spec["via"]}
    try:
        text = pristine.decode(errors="ignore")
        if spec["language"] == "python":
            target.write_text(py_apply(text, {**spec["payload"], "op": spec["op"]}))
        else:
            target.write_text(token_apply(text, spec["payload"]))
        env = test_env(SLOT, KEEP)
        scratch = str(SLOT_SCRATCH / spec["sid"])
        Path(scratch).mkdir(parents=True, exist_ok=True)
        if not validate(target, spec["language"], spec, SLOT, env):
            verdict_name, detail = "invalid", ""
        else:
            argv = argv_for(spec["command"], scratch, spec["via"])
            rc, detail = run_argv(argv, SLOT, timeout_for(base_seconds, GENERAL), env)
            verdict_name = verdict(rc)
    except Exception as error:  # a driver bug must not lose the row
        verdict_name, detail = f"error:{type(error).__name__}", str(error)[:300]
    finally:
        target.write_bytes(pristine)
    result.update(verdict=verdict_name, secs=round(time.time() - started, 2), detail=detail[-400:])
    return result


def run(config: dict, config_path: Path, area_name: str, limit: int | None) -> int:
    root = Path(subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                               check=True, env=impact.cleaned_env()).stdout.strip())
    general = config.get("general", {})
    areas = {a["name"]: a for a in config.get("area", [])}
    if area_name not in areas:
        raise SystemExit(f"mutation: no area {area_name!r}; have {', '.join(sorted(areas))}")
    area = areas[area_name]
    readers = readers_by_file(root)
    specs, stats = plan_area(root, area, readers, general, limit)
    print(f"{area_name}: {stats['files']} files, {stats['mutants']} mutants ({stats['specs']} runs), "
          f"{stats['files_no_reader']} files with no recorded reader")
    for f in stats["no_reader"][:20]:
        print(f"  no reader: {f}")
    for f in stats["unparseable"][:20]:
        print(f"  unparseable: {f}")
    results_dir = root / general.get("results", ".agent-local/mutation")
    results_dir.mkdir(parents=True, exist_ok=True)
    specs_path = results_dir / f"{area_name}.specs.jsonl"
    out_path = results_dir / f"{area_name}.results.jsonl"
    specs_path.write_text("".join(json.dumps(s) + "\n" for s in specs))
    done = set()
    if out_path.exists():
        done = {json.loads(line)["sid"] for line in out_path.read_text().splitlines() if line.strip()}
    specs = [s for s in specs if s["sid"] not in done]
    jobs = int(general.get("jobs", 4))
    keep = list(general.get("keep", []))
    scratch = tempfile.mkdtemp(prefix="mutation-")
    print(f"scratch {scratch}, {len(specs)} mutants to run")
    with ProcessPoolExecutor(max_workers=jobs, initializer=slot_init,
                             initargs=(str(root), scratch, keep, general)) as pool:
        base: dict[str, dict] = {}
        unique: dict[str, dict] = {}
        for s in specs:
            unique.setdefault(baseline_key(s), s)
        for row in pool.map(baseline, unique.values(), chunksize=1):
            base[row["key"]] = row
        bad = sum(1 for row in base.values() if not row["ok"])
        print(f"baselines: {len(base)} commands, {bad} failing (their mutants are inconclusive)")
        todo = [s for s in specs if base[baseline_key(s)]["ok"]]
        with out_path.open("a") as out:
            for s in specs:
                if not base[baseline_key(s)]["ok"]:
                    row = {k: s[k] for k in ("sid", "area", "file", "op", "line", "desc", "payload", "via")}
                    row.update(verdict="inconclusive", secs=0, detail=base[baseline_key(s)]["detail"])
                    out.write(json.dumps(row) + "\n")
            for result in pool.map(execute, todo, [base[baseline_key(s)]["secs"] for s in todo], chunksize=1):
                out.write(json.dumps(result) + "\n")
                out.flush()
                print(f"{result['verdict']:10s} {result['file']}:{result['line']} {result['op']}", flush=True)
    shutil.rmtree(scratch, ignore_errors=True)
    print(f"results: {out_path}")
    return 0


# ---------- report ----------

def mutant_verdicts(rows: list[dict]) -> list[str]:
    """One verdict per mutant: a mutant killed by any reader is killed, so several readers never
    split one mutant's result into a kill and a few survivors."""
    by_mutant: dict[tuple, list[str]] = defaultdict(list)
    for row in rows:
        by_mutant[(row["file"], row["op"], row["line"], row["desc"], json.dumps(row.get("payload"), sort_keys=True))].append(
            row["verdict"])
    verdicts = []
    for runs in by_mutant.values():
        if "killed" in runs:
            verdicts.append("killed")
        elif "timeout" in runs:
            verdicts.append("timeout")
        elif all(v == "survived" for v in runs):
            verdicts.append("survived")  # every reader ran clean and passed: the strong claim
        elif any(v.startswith("error") for v in runs):
            verdicts.append(next(v for v in runs if v.startswith("error")))  # a driver bug outranks a bad baseline
        elif "inconclusive" in runs:
            verdicts.append("inconclusive")
        elif all(v == "invalid" for v in runs):
            verdicts.append("invalid")
        else:
            verdicts.append("inconclusive")  # mixed invalid and survived: no reader proved anything clean
    return verdicts


def report(paths: list[str]) -> int:
    rows = []
    for path in paths:
        rows += [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]
    if not rows:
        print("mutation: no results")
        return 0
    valid = ("killed", "survived", "timeout")
    per_area: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        per_area[row.get("area", "?")].append(row)

    def line(name: str, group: list[dict]) -> tuple[str, Counter]:
        verdicts = mutant_verdicts(group)
        counts = Counter(verdicts)
        denom = sum(counts[v] for v in valid)
        pct = f"{100 * counts['killed'] / denom:.1f}%" if denom else "n/a"
        extra = ", ".join(f"{k} {counts[k]}" for k in sorted(counts) if k not in valid)
        text = (f"{name}: {len(verdicts)} mutants ({len(group)} runs), killed {counts['killed']}, "
                f"survived {counts['survived']}, timeout {counts['timeout']} -> kill {pct} of {denom} valid"
                + (f" ({extra})" if extra else ""))
        return text, counts

    print(line("all", rows)[0])
    for area, group in sorted(per_area.items()):
        print(line(f"  area {area}", group)[0])
        per_file: dict[str, list[dict]] = defaultdict(list)
        for r in group:
            per_file[r["file"]].append(r)
        ranked = []
        for f, g in per_file.items():
            counts = Counter(mutant_verdicts(g))
            denom = sum(counts[v] for v in valid)
            if denom and counts["survived"]:
                ranked.append((counts["killed"] / denom, f, dict(counts)))
        for pct, f, count_map in sorted(ranked)[:10]:
            print(f"    low {100 * pct:5.1f}% {f} {count_map}")
    return 0


# ---------- CLI ----------

def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="mutation", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("plan", help="list each area's files, mutants and files with no reader")
    p.add_argument("--config", required=True)
    p.add_argument("--area")
    p.add_argument("--limit", type=int)
    r = sub.add_parser("run", help="plan one area, baseline its commands, run its mutants")
    r.add_argument("--config", required=True)
    r.add_argument("--area", required=True)
    r.add_argument("--limit", type=int)
    rep = sub.add_parser("report", help="summarize results JSONL files")
    rep.add_argument("results", nargs="+")
    args = parser.parse_args(argv)
    if args.action == "report":
        return report(args.results)
    config = tomllib.loads(Path(args.config).read_text())
    if args.action == "plan":
        root = Path(subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                                   check=True, env=impact.cleaned_env()).stdout.strip())
        general = config.get("general", {})
        readers = readers_by_file(root)
        for area in config.get("area", []):
            if args.area and area["name"] != args.area:
                continue
            specs, stats = plan_area(root, area, readers, general, args.limit)
            ops = Counter(s["op"] for s in specs)
            print(f"{area['name']}: {stats['files']} files, {stats['mutants']} mutants ({stats['specs']} runs), "
                  f"{stats['files_no_reader']} files with no recorded reader, ops {dict(sorted(ops.items()))}")
            for f in stats["no_reader"][:20]:
                print(f"  no reader: {f}")
            for f in stats["unparseable"][:20]:
                print(f"  unparseable: {f}")
        return 0
    return run(config, Path(args.config), args.area, args.limit)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
