#!/usr/bin/env python3
"""dt: show what changed in this checkout since it was last applied on this machine.

`dt` and `dt --json` are read-only. `dt up` applies what changed and is the only writer of the ledger.

Adapters live here (git-aware hasher, ledger reader, check runner, render); the rules live in dt_core.
Never run this file with python3 -I: that drops the script directory from sys.path and dt_core
fails to import. A symlink to this file works, python puts the real directory on sys.path.

Test seams, read only by the adapters:
  DT_REPO           checkout to inspect (default: the real parent of tools/, so a symlink works)
  DT_STATE          ledger path (default: ~/.local/state/dotfiles/applied.json)
  DT_MANIFEST       manifest path (default: <repo>/components.json)
  DT_CHECK_TIMEOUT  seconds a check may run (default 30)
  DT_NOW            clock for ledger stamps, ISO UTC like 2026-11-03T10:20:30Z (default: the real time)

The header line `dirty: N` counts uncommitted paths in the repo (the old --status DIRTY line).
The git hooks (post-merge, post-rewrite) run: python3 -B <repo>/tools/dt.py --hook "$@" || echo "dt: hook failed, run dt"
`dt lint` fails when a tracked file is owned by no component and not in the manifest `unowned` globs,
when a glob matches nothing, or when a check or apply script lies outside its component's owns,
or when a file such a script sources (by a text scan) is owned by no component and not in unowned.
--hook is hash-only (no checks), prints at most one line and always exits 0.
It stays silent in a linked worktree and after `git commit --amend` (post-rewrite amend: git passes it as
an argument, pre-commit as PRE_COMMIT_REWRITE_COMMAND).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import dt_core

CHECK_TIMEOUT = 30.0
HOOK_NAMES = ("post-merge", "post-rewrite")
PLATFORMS = {"darwin": "mac", "linux": "linux", "win32": "windows"}


def repo_root() -> str:
    env = os.environ.get("DT_REPO")
    if env:
        return os.path.realpath(env)
    return os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def _kill_group(proc: subprocess.Popen[bytes]) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except OSError:  # gone (ESRCH), or only an unreaped zombie left (EPERM on macOS)
        pass


def run(argv: list[str], cwd: str, timeout: float | None) -> dict[str, Any]:
    """Run argv in its own process group; a timeout or an interrupt kills the whole group.

    Output goes to a temp file, not a pipe: a daemon the command leaves behind keeps a pipe open and
    would hold dt until it exits. start_new_session also detaches the group from the terminal, so
    Ctrl-C reaches dt only; the BaseException handler is what stops the child then.
    """
    with tempfile.TemporaryFile() as sink:
        try:
            proc = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=sink,
                                    stderr=subprocess.STDOUT, start_new_session=True)
        except OSError as exc:
            return {"ok": False, "timed_out": False, "output": f"could not run {argv[0]}: {exc}"}
        try:
            proc.wait(timeout=timeout)
            timed_out = False
        except subprocess.TimeoutExpired:
            _kill_group(proc)
            proc.wait()
            timed_out = True
        except BaseException:
            _kill_group(proc)
            proc.wait()
            raise
        sink.seek(0)
        return {"ok": proc.returncode == 0 and not timed_out, "timed_out": timed_out,
                "output": sink.read().decode(errors="replace")}


def is_primary_checkout(path: str) -> bool:
    """False only for a linked worktree. A path git cannot read counts as primary: callers fail later."""
    out = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir"],
                         cwd=path, capture_output=True, text=True)
    dirs = out.stdout.splitlines()
    if out.returncode != 0 or len(dirs) != 2:
        return True
    return os.path.realpath(dirs[0]) == os.path.realpath(dirs[1])


def hook_is_silent(hook_args: list[str], repo: str) -> bool:
    # A shared hook script runs the primary's dt.py from a worktree, so the cwd git sends decides too.
    if hook_args[:1] == ["amend"] or os.environ.get("PRE_COMMIT_REWRITE_COMMAND") == "amend":
        return True
    return not (is_primary_checkout(repo) and is_primary_checkout(os.getcwd()))


def repo_files(repo: str) -> list[str]:
    out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=repo, check=True,
                         capture_output=True).stdout
    return [p.decode() for p in out.split(b"\0") if p]


SOURCE_LINE = re.compile(r'^\s*(?:\.|source)\s+"?\$\{?REPO\}?/([^"\s;]+)"?', re.MULTILINE)


def sourced_files(repo: str, files: list[str]) -> dict[str, list[str]]:
    """Repo files each shell script sources, by a plain text scan of `. "$REPO/x"` lines; nothing is run."""
    found = {}
    for rel in files:
        if not rel.endswith(".sh"):
            continue
        try:
            with open(os.path.join(repo, rel), encoding="utf-8", errors="replace") as fh:
                deps = SOURCE_LINE.findall(fh.read())
        except OSError:
            continue
        if deps:
            found[rel] = deps
    return found


def hash_files(repo: str, rels: list[str]) -> str:
    """Hash path, mode and content only, so mtimes and the checkout location never matter."""
    digest = hashlib.sha256()
    for rel in rels:
        path = os.path.join(repo, rel)
        try:
            st = os.lstat(path)
        except FileNotFoundError:  # tracked but deleted: uncommitted deletion counts as absence
            continue
        if stat.S_ISLNK(st.st_mode):
            mode, data = "120000", os.readlink(path).encode()
        elif stat.S_ISREG(st.st_mode):
            mode = "100755" if st.st_mode & 0o111 else "100644"
            with open(path, "rb") as fh:
                data = fh.read()
        else:
            continue
        digest.update(b"\0".join([rel.encode(), mode.encode(), str(len(data)).encode(), data]))
    return digest.hexdigest()


def ledger_path() -> str:
    return os.environ.get("DT_STATE") or os.path.expanduser("~/.local/state/dotfiles/applied.json")


def read_ledger() -> dict[str, Any]:
    path = ledger_path()
    try:
        with open(path, "rb") as fh:
            return dt_core.parse_ledger(fh.read())
    except FileNotFoundError:
        return dt_core.parse_ledger(None)
    except OSError as exc:
        return {"status": "corrupt", "detail": f"ledger unreadable: {exc}", "repo": None, "components": {}}


def load_manifest_data(repo: str) -> Any:
    path = os.environ.get("DT_MANIFEST") or os.path.join(repo, "components.json")
    try:
        with open(path, "rb") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        raise dt_core.ManifestError(f"cannot read manifest {path}: {exc}") from exc
    return data


def load_manifest(repo: str) -> list[dict[str, Any]]:
    return dt_core.validate_manifest(load_manifest_data(repo))


def observe_entry(entry: dict[str, Any], repo: str, fast: bool, list_files: Any,
                  shared: dict[tuple[str, ...], dict[str, Any]] | None = None) -> dict[str, Any]:
    """shared, when given, holds each distinct check argv's result so components that share one run it once."""
    timeout = float(os.environ.get("DT_CHECK_TIMEOUT") or CHECK_TIMEOUT)
    here = PLATFORMS.get(sys.platform, sys.platform)
    obs: dict[str, Any] = {}
    if here not in entry["platforms"]:
        obs["skip"] = f"platform {here} is not in {entry['platforms']}"
        return obs
    if entry["installed"] and not run(entry["installed"], repo, timeout)["ok"]:
        obs["skip"] = "not installed on this machine"
        return obs
    if entry["owns"]:
        try:
            obs["hash"] = hash_files(repo, dt_core.owned_files(list_files(), entry["owns"]))
        except (OSError, subprocess.CalledProcessError) as exc:
            obs["error"] = f"cannot hash owned files: {exc}"
    if entry["check"] and not fast:
        key = tuple(entry["check"])
        if shared is not None and key in shared:
            obs["check"] = shared[key]
        else:
            obs["check"] = run(entry["check"], repo, timeout)
            if shared is not None:
                shared[key] = obs["check"]
    return obs


def observe(manifest: list[dict[str, Any]], repo: str, fast: bool) -> dict[str, dict[str, Any]]:
    cache: list[list[str]] = []

    def list_files() -> list[str]:
        if not cache:
            cache.append(repo_files(repo))
        return cache[0]

    shared: dict[tuple[str, ...], dict[str, Any]] = {}
    return {entry["id"]: observe_entry(entry, repo, fast, list_files, shared) for entry in manifest}


def build_plan(fast: bool, ledger: dict[str, Any] | None = None) -> dict[str, Any]:
    repo = repo_root()
    manifest = load_manifest(repo)
    return dt_core.plan(manifest, ledger or read_ledger(), observe(manifest, repo, fast), repo)


def now() -> str:
    return os.environ.get("DT_NOW") or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_ledger(doc: dict[str, Any], prior_status: str) -> None:
    """Temp file in the ledger directory, then rename: a crash leaves the old file whole.

    A corrupt or unknown-schema ledger is copied to applied.json.bad.<stamp> first, never discarded.
    """
    path = ledger_path()
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    if prior_status in ("corrupt", "schema"):
        shutil.copy2(path, f"{path}.bad.{dt_core.bad_stamp(now())}")
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".applied.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(json.dumps(doc, indent=2) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def head_commit(repo: str) -> str:
    out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True)
    return out.stdout.strip() if out.returncode == 0 else "unknown"


def ask(question: str) -> bool:
    """Prompt on a tty; anything but y or yes, or no tty at all, is a no."""
    if not sys.stdin.isatty():
        return False
    print(question, end="", flush=True)
    return sys.stdin.readline().strip().lower() in ("y", "yes")


@dataclass
class Up:
    """One `dt up` run: the flags, the in-memory ledger view and the failure flag. Every stamp is saved at once."""
    repo: str
    dry_run: bool
    yes: set[str]
    activate: set[str]
    ledger: dict[str, Any]
    failed: bool = False

    def say(self, cid: str, message: str) -> None:
        print(f"up {cid}: {message}", flush=True)

    def fail(self, cid: str, message: str) -> None:
        self.failed = True
        self.say(cid, message)

    def save(self, components: dict[str, Any]) -> None:
        write_ledger(dt_core.ledger_document(self.repo, components), self.ledger["status"])
        self.ledger = {**self.ledger, "status": "ok", "repo": self.repo, "components": components}


def run_apply(up: Up, entry: dict[str, Any]) -> str | None:
    """Run apply, then re-observe; returns the post-apply hash, or None after reporting why it failed."""
    cid = entry["id"]
    if entry["apply"]:
        result = run(entry["apply"], up.repo, entry["apply_timeout"])
        if result["timed_out"]:
            up.fail(cid, f"apply timed out after {entry['apply_timeout']}s, process group killed; "
                         "the machine may be half-applied, ledger unchanged. Fix it, then run dt up again")
            return None
        if not result["ok"]:
            up.fail(cid, f"apply failed, ledger unchanged\n{result['output'].rstrip()}")
            return None
    obs = observe_entry(entry, up.repo, False, lambda: repo_files(up.repo))
    if obs.get("error") or obs.get("hash") is None:
        up.fail(cid, obs.get("error") or "owned files could not be hashed")
        return None
    check = obs.get("check")
    if check is not None and not check["ok"]:
        why = "timed out" if check["timed_out"] else "failed"
        up.fail(cid, f"check {why} after apply, ledger unchanged\n{check['output'].rstrip()}")
        return None
    return str(obs["hash"])


def run_activation(up: Up, entry: dict[str, Any], digest: str) -> None:
    cid, act = entry["id"], entry["activate"]
    mode = dt_core.activation_mode(act, cid in up.activate)
    if mode == "none":
        return
    if mode == "defer":
        up.say(cid, f"applied, {act['kind']} still pending: {act.get('hint') or 'no hint'} "
                    f"(then dt up --activate {cid})")
        return
    if up.dry_run:
        up.say(cid, f"would {'run' if mode == 'run' else 'record'} {act['kind']} activation")
        return
    if mode == "run" and act.get("command"):
        result = run(act["command"], up.repo, None)
        if not result["ok"]:
            up.fail(cid, f"{act['kind']} activation failed, still pending\n{result['output'].rstrip()}")
            return
    up.save(dt_core.with_activated(up.ledger["components"], cid, digest, now()))
    up.say(cid, f"{act['kind']} activated")


def up_component(up: Up, entry: dict[str, Any], comp: dict[str, Any]) -> None:
    cid, state = entry["id"], comp["state"]
    digest = comp["current_hash"]
    if state in ("ok", "skip"):
        return
    if state != "pending-activation":
        if not entry["owns"]:
            up.fail(cid, f"check failed and nothing here applies it{' (' + comp['hint'] + ')' if comp['hint'] else ''}")
            return
        if digest is None:
            up.fail(cid, comp["reason"])
            return
        if up.dry_run:
            up.say(cid, f"would apply {' '.join(entry['apply']) if entry['apply'] else '(live through a link)'}"
                        f"{' after asking' if entry['risk'] == 'ask' and cid not in up.yes else ''}")
            return
        if entry["risk"] == "ask" and cid not in up.yes:
            if not sys.stdin.isatty():
                up.say(cid, f"skipped, risk ask and no tty: pass --yes {cid}")
                return
            if not ask(f"up {cid}: apply {entry['title']}? [y/N] "):
                up.say(cid, "skipped, declined")
                return
        digest = run_apply(up, entry)
        if digest is None:
            return
        up.save(dt_core.with_applied(up.ledger["components"], cid, digest, head_commit(up.repo), now()))
        up.say(cid, "applied")
    run_activation(up, entry, str(digest))


def check_repo_guard(up: Up, adopt: bool) -> bool:
    """False (after saying why) when this checkout may not write the ledger."""
    known = up.ledger["repo"]
    if known == up.repo:
        return True
    primary = is_primary_checkout(up.repo)
    if known is None and primary:
        return True  # no ledger yet: the first up from the primary checkout claims it
    if not primary:
        print(f"dt up: {up.repo} is a linked worktree; apply from the primary checkout", file=sys.stderr)
        return False
    if not adopt:
        print(f"dt up: ledger is for repo {known}, running from {up.repo}; "
              "--adopt-repo if the checkout moved", file=sys.stderr)
        return False
    if up.dry_run:
        print(f"dt up: would adopt repo {up.repo} (was {known})")
    elif not ask(f"dt up: ledger repo is {known}; adopt {up.repo}? [y/N] "):
        print("dt up: repo not adopted, nothing written", file=sys.stderr)
        return False
    else:
        up.save(up.ledger["components"])
    up.ledger = {**up.ledger, "repo": up.repo}
    return True


def up_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="dt up", description="Apply what changed and record it in the ledger.")
    parser.add_argument("ids", nargs="*", help="components to apply (default: all)")
    parser.add_argument("--dry-run", action="store_true", help="show what would run; run and write nothing")
    parser.add_argument("--yes", action="append", default=[], metavar="ID", help="apply this risk: ask component unprompted")
    parser.add_argument("--activate", action="append", default=[], metavar="ID", help="run this unsafe activation")
    parser.add_argument("--adopt-repo", action="store_true", help="rewrite the ledger repo after a prompt")
    args = parser.parse_args(argv)
    try:
        repo = repo_root()
        manifest = load_manifest(repo)
    except dt_core.ManifestError as exc:
        print(f"dt: manifest: {exc}", file=sys.stderr)
        return 2
    known = {e["id"] for e in manifest}
    for cid in [*args.ids, *args.yes, *args.activate]:
        if cid not in known:
            print(f"dt up: no component '{cid}' in the manifest", file=sys.stderr)
            return 2
    up = Up(repo, args.dry_run, set(args.yes), set(args.activate), read_ledger())
    try:
        if not check_repo_guard(up, args.adopt_repo):
            return 1
        result = dt_core.plan(manifest, up.ledger, observe(manifest, repo, False), repo)
        by_id = {c["id"]: c for c in result["components"]}
        for entry in manifest:
            if not args.ids or entry["id"] in args.ids:
                up_component(up, entry, by_id[entry["id"]])
    except OSError as exc:
        print(f"dt up: {exc}", file=sys.stderr)
        return 1
    return 1 if up.failed else 0


def dirty_count(repo: str) -> int | None:
    """Uncommitted paths, counted the way the old `--status` DIRTY line did; None when git cannot say."""
    out = subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True)
    return len(out.stdout.splitlines()) if out.returncode == 0 else None


def hooks_installed(repo: str) -> bool:
    """True when the post-merge and post-rewrite hook files exist; git resolves a worktree and core.hooksPath."""
    out = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-path", "hooks"], cwd=repo,
                         capture_output=True, text=True)
    if out.returncode != 0:
        return True  # unreadable repo: dirty already says unknown, do not add a second alarm
    return all(os.path.isfile(os.path.join(out.stdout.strip(), name)) for name in HOOK_NAMES)


def lint_main(argv: list[str]) -> int:
    argparse.ArgumentParser(prog="dt lint", description="Check that every tracked file has an owner.").parse_args(argv)
    try:
        repo = repo_root()
        data = load_manifest_data(repo)
        files = repo_files(repo)
        problems = dt_core.lint(dt_core.validate_manifest(data), dt_core.validate_unowned(data), files,
                                sourced_files(repo, files))
    except dt_core.ManifestError as exc:
        print(f"dt: manifest: {exc}", file=sys.stderr)
        return 2
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"dt lint: cannot list files: {exc}", file=sys.stderr)
        return 2
    for problem in problems:
        print(f"dt lint: {problem}")
    return 1 if problems else 0


PROBLEM_LINES_SHOWN = 15  # per component in text mode, as bootstrap --status printed


def render_text(result: dict[str, Any]) -> str:
    header = f"dirty: {'unknown' if result['dirty'] is None else result['dirty']}"
    header += "  hook: not installed\n" if not result["hook_installed"] else "\n"
    body = ""
    for c in result["components"]:
        body += f"{c['state']:<19} {c['id']:<18} {' '.join(c['reason'].split())}\n"
        if c["state"] in ("ok", "skip"):
            continue
        shown, more = dt_core.problem_lines(c["check_output"], PROBLEM_LINES_SHOWN)
        body += "".join(f"         {ln}\n" for ln in shown)
        if more:
            body += f"         ... {more} more (dt --json for all)\n"
    return header + body


def main(argv: list[str]) -> int:
    if argv[:1] == ["up"]:
        return up_main(argv[1:])
    if argv[:1] == ["lint"]:
        return lint_main(argv[1:])
    parser = argparse.ArgumentParser(prog="dt", description="Show what changed since the last apply.")
    parser.add_argument("--json", action="store_true", help="print the plan as JSON")
    parser.add_argument("--hook", action="store_true", help="one-line summary for a git hook")
    parser.add_argument("hook_args", nargs="*", help="arguments git passes to the hook (ignored except amend)")
    args = parser.parse_args(argv)
    if args.hook:
        try:
            silent = hook_is_silent(args.hook_args, repo_root())
            line = "" if silent else dt_core.hook_line(build_plan(fast=True))
        except Exception:  # noqa: BLE001 - silence must mean clean, so any failure says so
            line = "dt: hook failed, run dt"
        if line:
            print(line)
        return 0
    try:
        result = build_plan(fast=False)
    except dt_core.ManifestError as exc:
        print(f"dt: manifest: {exc}", file=sys.stderr)
        return 2
    result["dirty"] = dirty_count(result["repo"])
    result["hook_installed"] = hooks_installed(result["repo"])
    if result["ledger"]["problem"]:
        print(f"dt: {result['ledger']['problem']}", file=sys.stderr)
    sys.stdout.write(json.dumps(result, indent=2) + "\n" if args.json else render_text(result))
    return dt_core.exit_code(result)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
