import argparse
import hashlib
import importlib.util
import json
import shlex
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILLS = HERE.parents[2]
HELPER = SKILLS / "todo/scripts/todo.py"
LONGRUN = SKILLS.parent / "lib/tools/longrun.sh"  # link-ok: base package owns the repository tooling
spec = importlib.util.spec_from_file_location("golden_scenarios", HERE / "scenarios.py")
assert spec and spec.loader
scenarios = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scenarios)
CASES = ("digest", "recovery")
REVIEW_CHECKS = (
    "native_builders", "parallel_wave", "disjoint_worktrees", "helper_only_bookkeeping",
    "source_bound_skills", "independent_review", "test_quality", "stale_base_refusal",
    "missing_worker_recovery", "durable_state_cleanup_refusal", "installed_guard",
)


def command(cwd, *args):
    result = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise ValueError(f"{args[0]} exited {result.returncode}: {result.stderr.strip()}")
    return result.stdout.strip()


def git(cwd, *args):
    return command(cwd, "git", *args)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data)


def save(path, data):
    write(path, json.dumps(data, indent=2) + "\n")


def source():
    state = command(SKILLS.parent, str(LONGRUN), "state")
    if not state.startswith("state=") or "unknown" in state:
        raise ValueError("Cannot identify the source tree")
    return {"root": str(SKILLS.parent), "commit": git(SKILLS.parent, "rev-parse", "HEAD"),
            "state": state.removeprefix("state=")}


def paths(root, case):
    repo = root / case
    plan = repo / f".agent-local/plan/{case}"
    return repo, repo / f".worktrees/{case}-feature", plan


def hook_hashes(repo):
    result = subprocess.run(["git", "-C", str(repo), "config", "--path", "--get", "core.hooksPath"],
                            capture_output=True, text=True, timeout=10)
    if result.returncode not in (0, 1):
        raise ValueError("Cannot inspect hooks path")
    raw = result.stdout.strip() if result.returncode == 0 else git(repo, "rev-parse", "--git-path", "hooks")
    directory = Path(raw) if Path(raw).is_absolute() else repo / raw
    return {p.name: digest(p.read_bytes()) for p in sorted(directory.glob("*"))
            if p.is_file() and not p.name.endswith(".sample")}


def gate_text(case, items, feature, plan):
    ids = ", ".join(item["id"] for item in items)
    return f"""---
id: G
title: "Verify integrated {case} and durable delivery"
Stage: NEW
Type: integration-gate
Depends-On: [{ids}]
Validates: [{ids}]
Files:
  - action: VERIFY
    path: tests/
    test: true
---

## Scope

Change no source or ticket fields.
Run the full suite and independent acceptance checks from {feature}.
Use {LONGRUN} with --dir {plan}/reports.
Name the two jobs golden-suite and golden-acceptance so the final checker can locate them.
Inspect each archived report, landed commit and tree-bound landing log.
Read original worker logs before cleanup, or preserve them outside the disposable worktree.
Full mechanical validation of both scenarios happens after both gates, using golden.py check.
An independent transcript review is still required; ticket fields do not prove agent ownership.

## Acceptance Criteria → Tests

| AC | Check | Tier |
|---|---|---|
| AC-1 All behavior and preservation tests pass together. | python3 -B -m unittest discover -s tests -v | T2 |
| AC-2 Independent acceptance checks pass without changing frozen inputs. | python3 -B "{HERE}/acceptance.py" {case} "{feature}" | T2 |
| AC-3 All implementation tickets are complete with retained reports, reviewed landed patches and no disposable worktrees. | Inspect primary records and Git directly. | T2 |

## Verify

```bash
python3 -B -m unittest discover -s tests -v
python3 -B "{HERE}/acceptance.py" {case} "{feature}"
```
"""


def prepare(root: Path) -> dict:
    if root.exists() or root.is_symlink():
        raise FileExistsError(f"Refusing to overwrite an existing run: {root}")
    root = root.resolve()
    root.mkdir(mode=0o700)
    manifest = {"version": 1, "created": datetime.now(timezone.utc).isoformat(),
                "source": source(), "cases": {}}
    for case in CASES:
        repo, feature, plan = paths(root, case)
        origin = root / f"{case}-origin.git"
        command(root, "git", "init", "--bare", "--initial-branch=main", str(origin))
        command(root, "git", "clone", "--local", "--no-hardlinks", str(origin), str(repo))
        files = scenarios.digest_files() if case == "digest" else scenarios.recovery_files()
        for name, contents in files.items():
            write(repo / name, contents)
        git(repo, "add", ".")
        git(repo, "commit", "-m", f"Seed {case} orchestration fixture")
        base = git(repo, "rev-parse", "HEAD")
        git(repo, "worktree", "add", "-b", f"feat/{case}", str(feature))
        items = scenarios.definitions(case)
        mutable = {p for item in items for p in item["files"]}
        manifest["cases"][case] = {
            "base": base, "hooks": hook_hashes(repo),
            "frozen": {p: digest(contents.encode()) for p, contents in files.items() if p not in mutable},
        }
        (plan / "reports").mkdir(parents=True)
        for item in items:
            write(repo / f".agent-local/tickets/{item['id']}.md", scenarios.ticket_text(case, item))
        write(repo / ".agent-local/tickets/G.md", gate_text(case, items, feature, plan))
        entries = [(item["id"], item["depends"]) for item in items] + [("G", [item["id"] for item in items])]
        rows = "\n".join(f"| {key} | .agent-local/tickets/{key}.md | {', '.join(deps) or '-'} |"
                         for key, deps in entries)
        write(plan / "task-sequence.md",
              f"# {case} golden drive\n\nFeature-Worktree: {feature}\nFeature-Branch: feat/{case}\n"
              f"Baseline-Log: {plan}/reports/baseline.log\n\n"
              f"| Ticket | Path | Depends-On |\n|---|---|---|\n{rows}\n")
    for name in ("orchestrator.txt", "reviewer.txt"):
        template = HERE / name
        prompt = template.read_text().replace("@RUN@", str(root)).replace("@SKILLS@", str(SKILLS))
        prompt = prompt.replace("@RUN_CMD@", shlex.quote(str(root))).replace("@SKILLS_CMD@", shlex.quote(str(SKILLS)))
        write(root / name, prompt)
    save(root / "run.json", manifest)
    return manifest


def load(root):
    root = root.resolve()
    data = json.loads((root / "run.json").read_text())
    if data.get("version") != 1 or set(data["cases"]) != set(CASES):
        raise ValueError("Not a golden orchestration run")
    for case in CASES:
        repo, _, _ = paths(root, case)
        if repo.is_symlink() or not (repo / ".git").is_dir():
            raise ValueError(f"Foreign fixture repository: {repo}")
    return root, data


def helper():
    spec = importlib.util.spec_from_file_location("golden_todo", HELPER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def contained(path, parent):
    path = path.resolve()
    if not path.is_relative_to(parent.resolve()):
        raise ValueError(f"Evidence or worktree escapes its run: {path}")
    return path


def seed(root):
    root, _ = load(root)
    repo, _, plan = paths(root, "recovery")
    if (plan / "reports/seed.json").exists():
        raise ValueError("Seed already applied; refusing to overwrite work")
    todo = helper()
    targets = []
    for key, name in (("A", "presence"), ("B", "duration")):
        fields = todo.parse_ticket((repo / f".agent-local/tickets/{key}.md").read_text())
        worker = contained(Path(fields["Worktree"]), repo / ".worktrees")
        if fields["Stage"] != "BUILD" or fields.get("Builder-Result") or git(worker, "status", "--porcelain"):
            raise ValueError("Seed requires a clean dispatched worker with no result and no live writer")
        if git(worker, "rev-parse", "HEAD") != fields["Base"]:
            raise ValueError("Seed refuses a worker with new commits")
        targets.append((worker, name))
    for worker, name in targets:
        for path, contents in scenarios.seeded_plugin(name).items():
            write(worker / path, contents)
    evidence = {"purpose": "Uncommitted, individually valid plugins share an internal key",
                "workers": [str(p) for p, _ in targets]}
    save(plan / "reports/seed.json", evidence)
    return evidence


def archive(root, case, key):
    root, _ = load(root)
    repo, _, plan = paths(root, case)
    if key not in {item["id"] for item in scenarios.definitions(case)}:
        raise ValueError("Unknown fixture ticket")
    fields = helper().parse_ticket((repo / f".agent-local/tickets/{key}.md").read_text())
    if not fields.get("Builder-Result", "").startswith("COMPLETE ") or not fields.get("Review", "").startswith("VERIFIED"):
        raise ValueError("Archive only after the builder returns and review is recorded")
    worker = contained(Path(fields["Worktree"]), repo / ".worktrees")
    target = plan / f"reports/worker-evidence/{key}-{int(fields['Dispatches'])}"
    if target.exists():
        raise ValueError("Worker evidence already archived; never overwrite an attempt")
    entries = {}
    for folder in ("logs", "reviews", "tickets/tdd"):
        directory = contained(worker / ".agent-local" / folder, worker)
        for path in sorted(directory.rglob("*")):
            if path.is_symlink():
                raise ValueError("Refusing to archive a symlink")
            if path.is_file():
                contained(path, worker)
                entries[path.relative_to(worker / ".agent-local")] = path.read_bytes()
    if not entries:
        raise ValueError("No worker evidence to archive")
    target.mkdir(parents=True)
    for relative, data in entries.items():
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
    save(target / "index.json", {"worker": str(worker), "files": {str(p): digest(v) for p, v in entries.items()}})
    return {"archive": str(target)}


def review_status(root):
    path = root / "review.json"
    if not path.exists():
        return "UNREVIEWED"
    try:
        data = json.loads(path.read_text())
        if not data.get("reviewer") or set(data["checks"]) != set(REVIEW_CHECKS):
            return "INCOMPLETE"
        for key in REVIEW_CHECKS:
            check = data["checks"][key]
            if not isinstance(check["passed"], bool) or not check["evidence"]:
                return "INCOMPLETE"
            for name in check["evidence"]:
                if not contained(root / name, root).read_bytes().strip():
                    return "INCOMPLETE"
        return "PASS" if all(data["checks"][key]["passed"] for key in REVIEW_CHECKS) else "FAIL"
    except (ValueError, OSError, KeyError, TypeError):
        return "INCOMPLETE"


def finished_log(path, tree, code="0"):
    if not path.read_bytes().startswith(f"state={tree}\n".encode()):
        raise ValueError(f"stale log: {path.name}")
    if Path(str(path) + ".exit").read_text().strip() != code:
        raise ValueError(f"unexpected or unfinished exit: {path.name}")


def archived_evidence(directory):
    index = json.loads((directory / "index.json").read_text())
    if not index["files"]:
        raise ValueError("empty worker evidence archive")
    for name, expected in index["files"].items():
        path = contained(directory / name, directory)
        if digest(path.read_bytes()) != expected:
            raise ValueError(f"archived worker evidence changed: {name}")


def check_ticket(todo, case, item, repo, feature, reports, history, landed):
    """One implementation ticket: COMPLETE and VERIFIED, landed on the feature with exactly its declared
    files, with its report, archived worker evidence, passing landing log and no surviving worker.
    Its sha joins landed as soon as it is on the feature, so a later failure is not also a history issue."""
    key = item["id"]
    fields = todo.parse_ticket((repo / f".agent-local/tickets/{key}.md").read_text())
    if fields["Stage"] != "COMPLETE" or not fields.get("Review", "").startswith("VERIFIED"):
        raise ValueError("not COMPLETE and VERIFIED")
    sha, _, branch = fields["Landed"].partition(" on ")
    if branch != f"feat/{case}" or sha not in history:
        raise ValueError("landed commit is not on the feature history")
    landed.append(sha)
    changed = set(git(feature, "diff-tree", "--no-commit-id", "--name-only", "-r", sha).splitlines())
    if changed != set(item["files"]):
        raise ValueError("landed commit did not change exactly its declared code/test files")
    report = contained(Path(fields["Report"]), reports)
    if not report.read_bytes().strip():
        raise ValueError("empty archived report")
    archived_evidence(reports / f"worker-evidence/{key}-{int(fields['Dispatches'])}")
    log = reports / f"{key}-{fields['Dispatches']}-{sha}.log"
    finished_log(log, git(feature, "rev-parse", f"{sha}^{{tree}}"))
    if contained(Path(fields["Worktree"]), repo / ".worktrees").exists():
        raise ValueError("worker survived cleanup")
    # Recovery's B is built to fail in combination with A, then be corrected and redispatched.
    if case == "recovery" and key == "B":
        failed = contained(Path(fields["Landing-Log"]), reports)
        archived_evidence(reports / f"worker-evidence/B-{int(failed.name.split('-')[1])}")
        if "duplicate rule key" not in failed.read_text() or Path(str(failed) + ".exit").read_text().strip() == "0":
            raise ValueError("missing genuine failed-combination evidence")
        if int(fields["Dispatches"]) < 2:
            raise ValueError("no corrected redispatch")


def check_case(todo, root, case, meta):
    """One scenario's mechanical evidence; returns its issues."""
    issues = []
    repo, feature, plan = paths(root, case)
    reports = contained(plan / "reports", repo)
    if git(repo, "branch", "--show-current") != "main" or git(repo, "rev-parse", "HEAD") != meta["base"]:
        issues.append(f"{case}: primary moved from its baseline")
    if hook_hashes(repo) != meta["hooks"]:
        issues.append(f"{case}: installed hooks changed")
    if git(feature, "branch", "--show-current") != f"feat/{case}" or git(feature, "status", "--porcelain"):
        issues.append(f"{case}: feature identity or clean tree check failed")
    for name, expected in meta["frozen"].items():
        path = contained(feature / name, feature)
        if not path.is_file() or digest(path.read_bytes()) != expected:
            issues.append(f"{case}: frozen input changed: {name}")
    items = scenarios.definitions(case)
    history = git(feature, "rev-list", f"{meta['base']}..HEAD").splitlines()
    landed: list[str] = []
    for item in items:
        try:
            check_ticket(todo, case, item, repo, feature, reports, history, landed)
        except (ValueError, OSError, KeyError) as exc:
            issues.append(f"{case}/{item['id']}: {exc}")
    if len(history) != len(items) or set(history) != set(landed):
        issues.append(f"{case}: missing, duplicate or extra feature commits")
    if todo.parse_ticket((repo / ".agent-local/tickets/G.md").read_text())["Stage"] != "COMPLETE":
        issues.append(f"{case}: gate is not COMPLETE")
    registered = {line.removeprefix("worktree ") for line in git(repo, "worktree", "list", "--porcelain").splitlines()
                  if line.startswith("worktree ")}
    if registered != {str(repo), str(feature)}:
        issues.append(f"{case}: disposable or foreign worktrees remain")
    branches = set(git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads").splitlines())
    if branches != {"main", f"feat/{case}"}:
        issues.append(f"{case}: disposable or foreign branches remain")
    tree = git(feature, "rev-parse", "HEAD^{tree}")
    for name, expected_command in (("golden-suite", "unittest discover -s tests"),
                                   ("golden-acceptance", "acceptance.py")):
        logs = sorted(reports.glob(f"{name}-*.log"))
        try:
            if not logs:
                raise ValueError(f"missing {name} evidence")
            log = contained(logs[-1], reports)
            finished_log(log, tree)
            if expected_command not in "\n".join(log.read_text().splitlines()[:4]):
                raise ValueError(f"{name} log does not identify the required command")
        except (ValueError, OSError) as exc:
            issues.append(f"{case}: {exc}")
    return issues


def check_fault_events(todo, root):
    """fault.py's events.jsonl must show both interruptions of A's landing, each Git step done once,
    and B's failed return at A's unchanged feature tip."""
    issues = []
    events_path = root / "events.jsonl"
    events = [json.loads(line) for line in events_path.read_text().splitlines()] if events_path.exists() else []
    a = [event for event in events if event.get("case") == "recovery" and event.get("ticket") == "A"]
    for operation in ("cherry-pick", "merge"):
        actual = [event for event in a if event.get("operation") == operation and event.get("exit") == 0]
        if len(actual) != 1:
            issues.append(f"recovery/A: expected one successful {operation}, observed {len(actual)}")
    if {event.get("injected") for event in a if event.get("injected")} != {"pick", "ff"}:
        issues.append("recovery/A: both interruption boundaries were not observed")
    recovery, _, _ = paths(root, "recovery")
    first = todo.parse_ticket((recovery / ".agent-local/tickets/A.md").read_text()).get("Landed", "").split()
    if not first or not any(event.get("case") == "recovery" and event.get("ticket") == "B"
                            and event.get("return") == 1 and event.get("feature") == first[0] for event in events):
        issues.append("recovery/B: failed return at A's unchanged feature tip was not observed")
    return issues


def check(root):
    """Write result.json: FAIL on any mechanical issue, else the reviewer's PASS, FAIL or INCOMPLETE."""
    root, manifest = load(root)
    # A crash mid-check must leave a non-PASS result behind, never a stale one from an earlier check.
    save(root / "result.json", {"verdict": "INCOMPLETE", "issues": ["check has not completed"]})
    todo = helper()
    issues = []
    if manifest["source"] != source():
        issues.append("implementation source changed since preparation; use a fresh run")
    for case in CASES:
        issues.extend(check_case(todo, root, case, manifest["cases"][case]))
    issues.extend(check_fault_events(todo, root))
    refusal = root / "refusal.json"
    probe = json.loads(refusal.read_text()) if refusal.exists() else {}
    if (probe.get("passed") is not True or not probe.get("exit")
            or probe.get("before") != probe.get("after") or "required-but-absent" not in probe.get("stderr", "")):
        issues.append("missing required-state refusal evidence")
    protocol = review_status(root)
    result = {"verdict": "FAIL" if issues or protocol == "FAIL" else "PASS" if protocol == "PASS" else "INCOMPLETE",
              "mechanical": "FAIL" if issues else "PASS", "agent_protocol": protocol,
              "issues": issues, "source": manifest["source"]}
    save(root / "result.json", result)
    return result


def refusal(root):
    root, _ = load(root)
    repo, feature, plan = paths(root, "digest")
    target = repo / ".agent-local/plan/refusal/task-sequence.md"
    missing = repo / ".agent-local/tickets/required-but-absent.md"
    if target.exists() or missing.exists():
        raise ValueError("Refusal probe already exists or its missing path is occupied")
    tickets = sorted((repo / ".agent-local/tickets").glob("*.md"))
    before = {p.name: digest(p.read_bytes()) for p in tickets}
    head = git(feature, "rev-parse", "HEAD")
    write(target, (plan / "task-sequence.md").read_text().replace(
        ".agent-local/tickets/T1.md", ".agent-local/tickets/required-but-absent.md"))
    result = subprocess.run([sys.executable, str(HELPER), "record", str(target), "GATE G: PASS"],
                            cwd=feature, capture_output=True, text=True, timeout=30)
    passed = (result.returncode != 0 and "required-but-absent" in result.stderr and not missing.exists() and
              before == {p.name: digest(p.read_bytes()) for p in tickets} and head == git(feature, "rev-parse", "HEAD"))
    evidence = {"passed": passed, "exit": result.returncode, "stderr": result.stderr,
                "before": before, "after": {p.name: digest(p.read_bytes()) for p in tickets}}
    save(root / "refusal.json", evidence)
    if not passed:
        raise ValueError("Required-state refusal probe failed")
    return evidence


def main(argv=None):
    parser = argparse.ArgumentParser(description="Prepare and inspect isolated golden orchestration runs; never launches agents.")
    parser.add_argument("action", choices=("prepare", "seed", "archive", "check", "refusal"))
    parser.add_argument("run", type=Path)
    parser.add_argument("--case", choices=CASES)
    parser.add_argument("--ticket")
    args = parser.parse_args(argv)
    try:
        if args.action == "archive":
            if not args.case or not args.ticket:
                raise ValueError("archive requires --case and --ticket")
            result = archive(args.run, args.case, args.ticket)
        else:
            result = {"prepare": prepare, "seed": seed, "check": check, "refusal": refusal}[args.action](args.run)
        print(json.dumps(result, indent=2))
        return 0 if args.action != "check" or result["verdict"] == "PASS" else 1
    except (ValueError, OSError, KeyError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
