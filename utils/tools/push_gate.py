#!/usr/bin/env python3
"""Pre-push gate: a pushed branch needs proof that the tests its change can reach passed on its content.

The pushed commit must contain origin/main, fetched first, so the tests below judge the change on the main it
will merge into; a branch cut from an older main is refused with the rebase to run. When the fetch fails the
local origin/main stands in, with a warning.

A commit with a test-impact.toml passes when no unit is stale for it: every unit has a passing run whose
inputs are the files of that commit (skills/shared/scripts/impact.py). Otherwise it needs a finished
`tests/run.sh` log for its exact tree, by the rules below.

That log is of `tests/run.sh --fast`, every suite without the slow tier, or of `--strict`, the full run a user
asks for before a merge. A --fast log in which a suite skipped for a missing prerequisite does not count:
--strict fails such a run itself, and --fast exits 0 on it.

pre-commit runs this at the pre-push stage. It reads git's ref list itself and hands the hook only the
first pushed ref, as PRE_COMMIT_* variables; run as a plain git pre-push hook, it reads every ref on stdin.
Logs are longrun.sh logs in this checkout's .agent-local/logs. A failing log still counts when every
failure it shows is listed in the pushed tree's tests/known-failures.toml by an entry whose review_by is not
past, and it shows as many as pytest counted. It never runs the suite.

A commit that changes a file under av/web/src since origin/main also needs a log of the board UI smoke tests,
`BOARD_UI` below, judged by the same rules, whether or not a test-impact unit or a run.sh log vouches for it.
"""

import fnmatch
import os
import re
import shlex
import subprocess
import sys
import tomllib
from collections.abc import Callable, Iterator
from datetime import date, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills/shared/scripts"))
import impact

ZERO = "0" * 40
# The merge gate and branch protection own these.
OPEN = ("refs/heads/main", "refs/heads/master")
RUN_FAST = "~/dotfiles/skills/shared/scripts/longrun.sh start fast -- tests/run.sh --fast"
RUN_IMPACT = "~/dotfiles/skills/shared/scripts/longrun.sh start impact -- python3 -B skills/shared/scripts/impact.py run"
# The board UI is the one surface only these browser tests drive; a change to its source needs their log.
BOARD_SOURCE = "av/web/src/"
BOARD_UI = ["uv", "run", "pytest", "-q", "-n", "4", "tests/av/board_ui", "-m", "board_smoke"]
RUN_BOARD_UI = "~/dotfiles/skills/shared/scripts/longrun.sh start board-ui -- " + shlex.join(BOARD_UI)
REBASE = "git rebase origin/main"
# An offline fetch can stall on DNS; past this the local origin/main stands in.
FETCH_TIMEOUT = 30
STRICT, FAST = ["--strict"], ["--fast"]
ALLOWLIST = "tests/known-failures.toml"
KINDS = ("test",)
KEYS = {"kind", "match", "why", "follow_up", "review_by"}
TEXT = ("match", "why", "follow_up")
# The furthest review date an entry may carry, so each one is looked at again within a month.
HORIZON = timedelta(days=30)
# A match names a test file (a directory with no wildcard, then a file name that starts with a letter of its
# own, up to `.py::`) or a module (up to its first dot), so no entry excuses a directory: not `wsl/*`.
NAMED = re.compile(r"(?:[^*?\[]*/)?[^*?\[/][^/]*\.py::|[^*?\[/.]+\.")
RUNNING, DIED = "running", "died"

SUITE = re.compile(r"^(pass|fail|skip) ([a-z0-9_]+)\b")
STRICT_SKIP = re.compile(r"^strict: ([a-z0-9_]+) skipped")
MISSING = re.compile(r"^skip ([a-z0-9_]+): (missing: .+?)(?: \d+s)?$")
LONGRUN = re.compile(r"^longrun: \S+ in (.+?): (.*)$")
PYTEST = re.compile(r"^(?:FAILED|ERROR|SUBFAILED\([^)]*\)) (\S+::\S+)")
UNITTEST = re.compile(r"^(?:FAIL|ERROR): \S+ \(([^)]+)\)")
# pytest's last line (`2 failed, 9 passed, 1 error in 4.2s`); a suite naming fewer ids than it counts
# cut its output short, and the ids it dropped could be anything.
STATS = re.compile(r"^=*\s*((?:\d+ \w+(?: \w+)*(?:, )?)+) in \d+\.\d+s")
# A run whose summary shows no passed test (all skipped, e.g. its prerequisite was missing) ran nothing.
PASSED = re.compile(r"\b\d+ passed\b")
SKIPPED = re.compile(r"\b[1-9]\d* skipped\b")
COUNTED = re.compile(r"(\d+) (?:failed|errors?)\b")
# unittest's last line (`FAILED (failures=2, errors=1)`), counted the same way.
UNITTEST_STATS = re.compile(r"^FAILED \((.+)\)$")
UNITTEST_COUNTED = re.compile(r"(?:failures|errors)=(\d+)")


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()


def pushed(env: dict[str, str], stdin: str, cwd: Path = Path()) -> list[tuple[str, str]]:
    """(remote ref, local sha) of each pushed ref that needs a log."""
    if "PRE_COMMIT_REMOTE_BRANCH" in env:
        # A push that starts at a root commit gets no TO_REF from pre-commit.
        sha = env.get("PRE_COMMIT_TO_REF") or git(cwd, "rev-parse", env["PRE_COMMIT_LOCAL_BRANCH"])
        refs = [(env["PRE_COMMIT_REMOTE_BRANCH"], sha)]
    else:
        refs = [(parts[2], parts[1]) for line in stdin.splitlines() if len(parts := line.split()) == 4]
    return [(ref, sha) for ref, sha in refs
            if sha != ZERO and ref not in OPEN and not ref.startswith("refs/tags/")]


def entries(text: str, today: date) -> list[dict[str, Any]]:
    """The allowlist: [[failure]] tables with exactly a kind, a match naming a file or module, a reason,
    a follow-up and a review_by date at most HORIZON after today, each match listed once. Anything else is
    refused, since a lax entry could excuse a failure nobody reviewed, and a second copy would outlive the
    fix that removes the first. A past review_by still loads: check() stops it excusing failures."""
    listed = tomllib.loads(text).get("failure", [])
    if not isinstance(listed, list) or not all(isinstance(entry, dict) for entry in listed):
        raise ValueError(f"{ALLOWLIST}: failures are [[failure]] tables, one per entry")
    for entry in listed:
        # tomllib gives a datetime, a date subclass, for a timestamp; review_by is a bare date.
        if (set(entry) != KEYS or entry["kind"] not in KINDS or type(entry["review_by"]) is not date
                or not all(isinstance(entry[key], str) and entry[key].strip() for key in TEXT)):
            absent = f" (missing {', '.join(sorted(KEYS - set(entry)))})" if KEYS - set(entry) else ""
            raise ValueError(f"{ALLOWLIST}: each entry has exactly kind ({' or '.join(KINDS)}), match, why, "
                             f"follow_up, none blank, and review_by, an unquoted YYYY-MM-DD date{absent}: {entry}")
        if entry["review_by"] > today + HORIZON:
            raise ValueError(f"{ALLOWLIST}: review_by is at most {HORIZON.days} days after today ({today}): "
                             f"{entry['match']!r} has {entry['review_by']}")
        if not NAMED.match(entry["match"]):
            raise ValueError(f"{ALLOWLIST}: match names a test file or module before any wildcard: {entry['match']!r}")
    matches = [entry["match"] for entry in listed]
    if twice := sorted({match for match in matches if matches.count(match) > 1}):
        raise ValueError(f"{ALLOWLIST}: match listed twice: {', '.join(map(repr, twice))}")
    return listed


def job_alive(log: Path) -> bool:
    """longrun.sh's own test, so a job it would report dead is dead here too: <log>.pid holds the pid and
    the start time ps gave it; a killed job never writes .exit, and its pid may be reused since."""
    pid_file = log.with_name(log.name + ".pid")
    fields = pid_file.read_text(errors="replace").split(maxsplit=3) if pid_file.is_file() else []
    if len(fields) < 3 or not fields[0].isdigit():
        return False
    try:
        os.kill(int(fields[0]), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    if len(fields) < 4:
        return True
    started = subprocess.run(["ps", "-o", "lstart=", "-p", fields[0]], capture_output=True, text=True).stdout
    return started.split() == fields[3].split()


Accepts = Callable[[list[str], Path], bool]


def run_sh(*tails: list[str]) -> Accepts:
    """A log of `tests/run.sh <tail>`: a run.sh of another checkout vouches for that checkout, not this tree."""
    def accepts(argv: list[str], root: Path) -> bool:
        return argv[1:] in tails and (os.path.realpath(root / os.path.expanduser(argv[0]))
                                      == os.path.realpath(root / "tests/run.sh"))
    return accepts


def run_logs(root: Path, tree: str, accepts: Accepts) -> Iterator[tuple[Path, int | str]]:
    """Newest first: each log of a command `accepts` takes, run from this checkout on this tree, with its
    exit code once finished, else RUNNING or DIED."""
    logs = root / ".agent-local/logs"
    if not logs.is_dir():
        return
    for log in sorted(logs.glob("*.log"), key=lambda path: path.stat().st_mtime, reverse=True):
        with log.open(errors="replace") as stream:
            state, command = stream.readline().strip(), stream.readline().rstrip("\n")
        match = LONGRUN.match(command)
        if state != f"state={tree}" or not match:
            continue
        try:
            argv = shlex.split(match[2])
        except ValueError:  # an unrelated command line that does not parse is not a strict run
            continue
        here = Path(match[1])
        if os.path.realpath(here) != os.path.realpath(root) or not accepts(argv, root):
            continue
        sidecar = log.with_name(log.name + ".exit")
        code = sidecar.read_text().strip() if sidecar.is_file() else ""
        if re.fullmatch(r"-?\d+", code):
            yield log, int(code)
        else:
            yield log, RUNNING if job_alive(log) else DIED


def failures(text: str, code: int) -> list[tuple[str, str]]:
    """(kind, id) of each failure inside a failing suite's output; a failing suite with none it can
    name, one naming fewer than pytest counted, a suite --strict failed for being skipped, or a nonzero
    exit with no failing suite is a failure of its own that no entry matches. So is a suite the run
    skipped for a missing prerequisite and --strict did not already fail."""
    found: list[tuple[str, str]] = []
    block: list[tuple[str, str]] = []
    counted = 0
    failed_suite = False
    missing: dict[str, str] = {}
    strict_skipped: set[str] = set()
    for line in text.splitlines():
        if match := SUITE.match(line):
            if match[1] == "fail":
                failed_suite = True
                if not block:
                    found.append(("suite", f"suite {match[2]} failed with no test id it names"))
                elif len(block) < counted:
                    found.append(("suite", f"suite {match[2]} names {len(block)} of {counted} failed tests: "
                                  "its log cut the output short"))
                found += block
            elif skipped := MISSING.match(line):
                missing[skipped[1]] = skipped[2]
            block, counted = [], 0
        elif match := STRICT_SKIP.match(line):
            failed_suite = True
            strict_skipped.add(match[1])
            found.append(("suite", f"suite {match[1]} skipped under --strict"))
        elif match := PYTEST.match(line) or UNITTEST.match(line):
            block.append(("test", match[1]))
        elif match := STATS.match(line):
            counted += sum(int(n) for n in COUNTED.findall(match[1]))
        elif match := UNITTEST_STATS.match(line):
            counted += sum(int(n) for n in UNITTEST_COUNTED.findall(match[1]))
    found += [("suite", f"suite {name} skipped ({reason})") for name, reason in missing.items()
              if name not in strict_skipped]
    if code and not failed_suite:
        found.append(("run", f"exit {code} with no failing suite"))
    return found


def listed(failure: tuple[str, str], allowed: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The first entry that matches this failure, if any."""
    kind, name = failure
    return next((entry for entry in allowed if entry["kind"] == kind and fnmatch.fnmatchcase(name, entry["match"])),
                None)


def expired_note(entry: dict[str, Any]) -> str:
    return f"{entry['match']!r} expired on {entry['review_by']} (follow-up: {entry['follow_up']})"


def behind_main(refs: list[tuple[str, str]], fetch: Callable[[], bool], contains: Callable[[str], bool]) -> str:
    """Empty when every pushed sha contains origin/main, else which refs need a rebase. `fetch` updates
    origin/main and says whether it could; `contains` tells whether a sha has origin/main in its history."""
    if not refs:
        return ""
    if not fetch():
        print("push-gate: warning: could not fetch origin main; judging against the local origin/main",
              file=sys.stderr)
    behind = [ref for ref, sha in dict.fromkeys(refs) if not contains(sha)]
    if not behind:
        return ""
    return (f"push-gate: {', '.join(behind)}: does not contain origin/main, so its tests ran on an older main.\n"
            f"Run:\n  {REBASE}\nthen the tests this gate asks for on the rebased commit, and push again.")


def pytest_suite_result(text: str, code: int, suite: str) -> str:
    """Wrap a standalone pytest log with the suite lines the gate reads."""
    summaries = [match[1] for line in text.splitlines() if (match := STATS.match(line))]
    ran = any(PASSED.search(summary) for summary in summaries)
    if not code and not ran:
        return f"\nskip {suite}: missing: a prerequisite; no test passed\n"
    skipped = next((match[0] for summary in summaries if (match := SKIPPED.search(summary))), "")
    missing = f"\nskip {suite}: missing: {skipped}\n" if skipped else ""
    result = "fail" if code else "pass"
    return f"{missing}\n{result} {suite}\n"


def judge(root: Path, tree: str, accepts: Accepts, allowed: list[dict[str, Any]], expired: list[dict[str, Any]],
          suite: str = "") -> tuple[bool, tuple[Path, list[str], list[str]] | None, dict[str, Path]]:
    """Whether a finished log of this tree passes or fails only on allowed entries; else the newest failing
    log with what no entry excuses and the expired entries that alone matched, and the unfinished logs.
    A log of one pytest run, which prints no suite lines, is read as one `suite` that ends with the run;
    a code-0 run whose summary shows no passed test reads as the suite skipped for a missing prerequisite."""
    unfinished: dict[str, Path] = {}
    unexplained: tuple[Path, list[str], list[str]] | None = None
    for log, code in run_logs(root, tree, accepts):
        if isinstance(code, str):
            unfinished.setdefault(code, log)
            continue
        missing, lapsed_matches = [], []
        text = log.read_text(errors="replace")
        if suite:
            text += pytest_suite_result(text, code, suite)
        for failure in failures(text, code):
            if listed(failure, allowed):
                continue
            lapsed = listed(failure, expired)
            missing.append(f"{failure[1]}: entry {expired_note(lapsed)}" if lapsed else failure[1])
            lapsed_matches += [lapsed["match"]] if lapsed else []
        if not missing:
            return True, None, unfinished
        unexplained = unexplained or (log, missing, lapsed_matches)
    return False, unexplained, unfinished


def refusal(ref: str, root: Path, tree: str, label: str, run: str,
            unexplained: tuple[Path, list[str], list[str]] | None, unfinished: dict[str, Path]) -> str:
    """Why no log of `label` vouches for this tree, and the command that makes one."""
    if unexplained:
        log, missing, _ = unexplained
        return (f"push-gate: {ref}: the `{label}` log for this tree fails on entries "
                f"{ALLOWLIST} does not excuse:\n  " + "\n  ".join(missing) + f"\n  ({log})\n"
                "Fix them, or list each with a reason, follow-up and a review_by date "
                "(renewing an expired one), then run:\n  " + run)
    waiting = (f"One is still running: {unfinished[RUNNING]}; wait for it.\n" if RUNNING in unfinished
               else f"One died without finishing: {unfinished[DIED]}; start a new run.\n" if DIED in unfinished
               else "")
    return (f"push-gate: {ref}: no finished `{label}` log for tree {tree} "
            f"in {root / '.agent-local/logs'}.\n{waiting}Run:\n  {run}\nA passing log for this tree unblocks the push.")


def stale_web_problems(ref: str, stale: dict[str, list[str]]) -> list[str]:
    """The fast fallback leaves out Vitest, so web pushes need these impact records."""
    units = sorted(name for name in stale if name.startswith(BOARD_SOURCE)
                   and name.endswith((".test.js", ".test.jsx")))
    if not units:
        return []
    return [f"push-gate: {ref}: stale Vitest units need a passing run.\n"
            f"Run:\n  {RUN_IMPACT} {shlex.join(units)}"]


def check(refs: list[tuple[str, str]], root: Path, tree_of: Callable[[str], str],
          allowlist_of: Callable[[str], str],
          stale_of: Callable[[str], dict[str, list[str]] | None] | None = None,
          today: Callable[[], date] = date.today,
          touches_board: Callable[[str], bool] | None = None) -> str:
    """Empty when every ref may be pushed, else why not and what to run.
    `stale_of` gives the test-impact units with no passing run on a sha's content, None without a config.
    `touches_board` says whether a sha changes BOARD_SOURCE since origin/main; such a sha needs a BOARD_UI log.
    An allowlist entry whose review_by is before `today` excuses nothing: a failure it alone matches is
    refused naming it, and one that matched no failure is a warning on stderr."""
    problems = []
    for ref, sha in dict.fromkeys(refs):
        stale = stale_of(sha) if stale_of else None
        board = bool(touches_board and touches_board(sha))
        if stale == {} and not board:
            continue
        now = today()
        tree, allowlist = tree_of(sha), entries(allowlist_of(sha), now)
        allowed = [entry for entry in allowlist if entry["review_by"] >= now]
        expired = [entry for entry in allowlist if entry["review_by"] < now]
        cited: list[str] = []  # expired entries the refusal names, so they are not warned about twice
        if stale != {}:
            units = "" if not stale else (
                f"push-gate: {ref}: {len(stale)} test-impact unit(s) have no passing run on this commit's content:\n  "
                + "\n  ".join(f"{name}: {', '.join(why[:2]) or 'no passing run recorded'}" for name, why in sorted(stale.items())[:20])
                + f"\nRun:\n  {RUN_IMPACT}\nOr, by the log rule:\n")
            passed, unexplained, unfinished = judge(root, tree, run_sh(STRICT, FAST), allowed, expired)
            if not passed:
                problems.append(units + refusal(ref, root, tree, "tests/run.sh --fast", RUN_FAST, unexplained, unfinished))
                cited += unexplained[2] if unexplained else []
        if board:
            problems.extend(stale_web_problems(ref, stale or {}))
            passed, unexplained, unfinished = judge(root, tree, lambda argv, _: argv == BOARD_UI, allowed, expired,
                                                    suite="board_ui")
            if not passed:
                problems.append(f"push-gate: {ref}: it changes {BOARD_SOURCE}, so it needs the board UI smoke tests.\n"
                                + refusal(ref, root, tree, shlex.join(BOARD_UI), RUN_BOARD_UI, unexplained, unfinished))
                cited += unexplained[2] if unexplained else []
        for entry in expired:
            if entry["match"] not in cited:
                print(f"push-gate: warning: {ALLOWLIST}: entry {expired_note(entry)}; it excuses no failure now, "
                      "renew or remove it", file=sys.stderr)
    return "\n".join(problems)


def fetch_main(root: Path) -> bool:
    """Update origin/main from the remote; False when the remote cannot be reached in time."""
    try:
        return subprocess.run(["git", "-C", str(root), "fetch", "-q", "--no-tags", "origin",
                               "+refs/heads/main:refs/remotes/origin/main"], capture_output=True,
                              timeout=FETCH_TIMEOUT).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def main(env: dict[str, str], stdin: str, cwd: Path, fetch: Callable[[Path], bool] = fetch_main) -> int:
    root = Path(git(cwd, "rev-parse", "--show-toplevel"))

    def contains(sha: str) -> bool:
        # Exit 1 is "not an ancestor"; anything else (no origin/main at all) cannot vouch for the push.
        code = subprocess.run(["git", "-C", str(root), "merge-base", "--is-ancestor", "origin/main", sha],
                              capture_output=True).returncode
        if code > 1:
            raise ValueError("no origin/main to check the branch against; fetch it, then push again")
        return code == 0

    def touches_board(sha: str) -> bool:
        # The diff since the merge base with origin/main, the commit behind_main made sure it contains.
        code = subprocess.run(["git", "-C", str(root), "diff", "--quiet", f"origin/main...{sha}", "--",
                               BOARD_SOURCE], capture_output=True).returncode
        if code > 1:
            raise ValueError(f"cannot diff {sha} against origin/main")
        return code == 1

    def allowlist_of(sha: str) -> str:
        # The pushed tree's own list, so an uncommitted edit cannot excuse a failure.
        shown = subprocess.run(["git", "-C", str(root), "show", f"{sha}:{ALLOWLIST}"], capture_output=True, text=True)
        return shown.stdout if shown.returncode == 0 else ""

    try:
        refs = pushed(env, stdin, root)
        message = behind_main(refs, lambda: fetch(root), contains) or check(
            refs, root, lambda sha: git(root, "rev-parse", f"{sha}^{{tree}}"), allowlist_of,
            lambda sha: impact.stale_units(root, sha), touches_board=touches_board)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        message = f"push-gate: cannot check this push: {error}"
    if message:
        print(message, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    # A terminal stdin means `pre-commit run` by hand, which has no refs to hand over.
    sys.exit(main(dict(os.environ), "" if sys.stdin.isatty() else sys.stdin.read(), Path.cwd()))
