#!/usr/bin/env python3
"""dt: show what changed in this checkout since it was last applied on this machine.

`dt` and `dt --json` are read-only. `dt up` applies what changed and is the only writer of the ledger.
`dt up` and `dt setup` also recreate `~/.local/bin/dt` when it is missing or points at this checkout's
other copies, so dt ensures its own installed name instead of the link rows owning it.
`dt setup` reruns this platform's bootstrap script, which ends by recording through `dt up --record`.
`dt guard`, `dt pack`, `dt repo`, `dt vault` and `dt hooks` run one utils/lib/admin.sh action (dt_admin.py).
`dt merge-queue` plans and validates a batch of open pull requests (lib/tools/merge_queue.py) and prints
the merge commands for the owner; it never merges one.

Adapters live here (git-aware hasher, ledger reader, check runner, render); the rules live in dt_core.
Never run this file with python3 -I: that drops the script directory from sys.path and dt_core
fails to import. A symlink to this file works, python puts the real directory on sys.path.

Test seams, read only by the adapters:
  DT_REPO           checkout to inspect (default: the real parent of utils/tools/, so a symlink works)
  DT_STATE          ledger path (default: ~/.local/state/dotfiles/applied.json)
  DT_MANIFEST       single-file manifest override (default: every <folder>/component.json
                    merged with <repo>/components.json)
  DT_CHECK_TIMEOUT  overrides the component check timeout (default 30 seconds)
  DT_NOW            clock for ledger stamps, ISO UTC like 2026-11-03T10:20:30Z (default: the real time)

The header line `dirty: N` counts uncommitted paths in the repo (the old --status DIRTY line).
The pre-commit post-merge and post-rewrite hook runs this script with --hook, printing a notice if it cannot start.
`dt lint` fails when a tracked file is owned by no component and not in the manifest `unowned` globs,
when a glob matches nothing, or when a check or apply script lies outside its component's owns,
or when a file such a script sources (by a text scan) is owned by no component and not in unowned.
--hook is hash-only (no checks), prints at most one line and always exits 0.
It stays silent in a linked worktree and after `git commit --amend` (post-rewrite amend: git passes it as
an argument, pre-commit as PRE_COMMIT_REWRITE_COMMAND).
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import dt_admin
import dt_core
import dt_process
import dt_setup
from dt_process import run

# lib/ is on sys.path for host_platform below.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))), "lib"))
import host_platform  # link-ok: lib/ owns the host runtime classifier

# The merge-queue planner lives in lib/tools; it joins sys.path only when that command is used.
_LIB_TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))), "lib", "tools")

CHECK_TIMEOUT = 30.0
# The check dispatcher belongs to no single component; the adapter supplies its path to the pure core.
SHARED_SCRIPTS = ("utils/lib/check.sh",)
LINK_CHECK = [SHARED_SCRIPTS[0], "base-links"]
# Checks are what dt waits on: 19 processes, over 4 s one after another on an idle M4 Max, under 2 s
# overlapped. Spawn throughput here stops scaling past 8 workers (docs/decisions.md, 2026-11-04).
CHECK_WORKERS = 8
HOOK_NAMES = ("post-merge", "post-rewrite")


def repo_root() -> str:
    env = os.environ.get("DT_REPO")
    if env:
        return os.path.realpath(env)
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))


def _checkout_roots(repo: str) -> list[str]:
    """repo plus the worktrees git lists for it: the shell link helper's adopt set (repo_roots)."""
    roots = [repo]
    try:
        out = subprocess.run(["git", "-C", repo, "worktree", "list", "--porcelain"],
                             capture_output=True, text=True)
    except OSError:
        return roots
    if out.returncode == 0:
        roots += [os.path.realpath(line[len("worktree "):]) for line in out.stdout.splitlines()
                  if line.startswith("worktree ")]
    return roots


def _link_is_ours(target: str, roots: list[str]) -> bool:
    """True when a link's destination lies in one of roots: the nearest .git around it decides, as
    link_to's adopt does, so a nested clone inside a checkout stays foreign."""
    dir_ = target
    while dir_ and not os.path.lexists(os.path.join(dir_, ".git")):
        parent = os.path.dirname(dir_)
        if parent == dir_:
            dir_ = ""
            break
        dir_ = parent
    if dir_:
        return os.path.realpath(dir_) in roots
    return any(target == root or target.startswith(root + os.sep) for root in roots)


def ensure_dt_link() -> bool:
    """Recreate ~/.local/bin/dt pointing at this file: missing is made, a link into this checkout or
    its worktrees is relinked, anything else is reported and left alone (link_to's adopt protections).
    True afterwards when the installed name resolves here, and on Windows, where it does not exist."""
    if sys.platform == "win32":
        return True
    src = os.path.realpath(__file__)
    dst = os.path.expanduser("~/.local/bin/dt")
    try:
        if os.path.islink(dst) and os.path.realpath(dst) == src:
            return True
        if os.path.islink(dst):
            repo = os.path.dirname(os.path.dirname(os.path.dirname(src)))
            if not _link_is_ours(os.path.realpath(dst), _checkout_roots(repo)):
                print(f"dt: {dst} links elsewhere; leaving it alone (dt up cannot repair it)", file=sys.stderr)
                return False
            tmp = f"{dst}.tmp-link.{os.getpid()}"
            os.symlink(src, tmp)
            try:
                os.replace(tmp, dst)
            except BaseException:
                if os.path.lexists(tmp):
                    os.unlink(tmp)
                raise
            return True
        if os.path.lexists(dst):
            print(f"dt: {dst} is a real file; leaving it alone (remove it, then dt up recreates the link)",
                  file=sys.stderr)
            return False
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        os.symlink(src, dst)
        return True
    except OSError as exc:
        print(f"dt: cannot ensure {dst}: {exc}", file=sys.stderr)
        return False


def ensure_dt_link_from_primary(repo: str, *, dry_run: bool = False) -> None:
    """Recreate the installed name only from the primary checkout: a worktree must never claim it."""
    if not dry_run and is_primary_checkout(repo):
        ensure_dt_link()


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


def _read_manifest(path: str) -> Any:
    try:
        with open(path, "rb") as fh:
            return json.load(fh)
    except (OSError, ValueError) as exc:
        raise dt_core.ManifestError(f"cannot read manifest {path}: {exc}") from exc


def load_manifest_data(repo: str) -> Any:
    """The manifest is the DT_MANIFEST file when set, else every <folder>/component.json fragment
    merged with the root components.json, which keeps the checkout-level unowned globs.

    A fragment sits in the folder its components or unowned globs are about, so ownership lives
    beside the files, but a component naming paths in folders its host does not already read is
    checkout wiring and stays in the root manifest: a fragment's paths are real reads. The runtime
    glob spells no folder, so the loader adds no read of its own.
    """
    path = os.environ.get("DT_MANIFEST")
    if path:
        return _read_manifest(path)
    paths = sorted(glob.glob(os.path.join(repo, "*", "component.json")))
    root = os.path.join(repo, "components.json")
    if os.path.isfile(root):
        paths.append(root)
    if not paths:
        raise dt_core.ManifestError(f"no manifest in {repo}: no component.json fragment or components.json")
    merged: dict[str, Any] = {"components": [], "unowned": []}
    seen: dict[str, str] = {}
    for path in paths:
        data = _read_manifest(path)
        if not isinstance(data, dict):
            raise dt_core.ManifestError(f"{path}: the manifest file must be an object")
        for key in ("components", "unowned"):
            if not isinstance(data.get(key, []), list):
                raise dt_core.ManifestError(f"{path}: {key} must be a list")
        rel = os.path.relpath(path, repo)
        for entry in data["components"] if "components" in data else []:
            cid = entry.get("id") if isinstance(entry, dict) else None
            if cid is not None and cid in seen:
                raise dt_core.ManifestError(f"component '{cid}' is in both {seen[cid]} and {rel}")
            if cid is not None:
                seen[cid] = rel
            merged["components"].append(entry)
        merged["unowned"] += [g for g in data.get("unowned", []) if g not in merged["unowned"]]
    return merged


def load_manifest(repo: str) -> list[dict[str, Any]]:
    return dt_core.validate_manifest(load_manifest_data(repo), shared_scripts=SHARED_SCRIPTS)


def check_timeout(entry: dict[str, Any]) -> float:
    return float(os.environ.get("DT_CHECK_TIMEOUT") or entry.get("check_timeout") or CHECK_TIMEOUT)


def check_command(check: list[str]) -> list[str]:
    return [*check, "--by-source"] if check == LINK_CHECK else check


def check_result(entry: dict[str, Any], result: dict[str, Any], repairs: list[dict[str, Any]]) -> dict[str, Any]:
    return dt_core.link_check(entry, result, repairs) if entry["check"] == LINK_CHECK else result


def observe_entry(entry: dict[str, Any], repo: str, fast: bool, list_files: Any) -> dict[str, Any]:
    """Platform, installed probe, owned-file hash and, unless fast, this entry's check run on its own."""
    here = host_platform.current_host()["runtime"]
    obs: dict[str, Any] = {}
    if here not in entry["platforms"]:
        obs["skip"] = f"platform {here} is not in {entry['platforms']}"
        return obs
    if entry["installed"]:
        probe = run(entry["installed"], repo, check_timeout(entry))
        if not probe["ok"]:
            # A clean silent refusal is "not installed"; a timeout or any output means the probe itself
            # failed (hanging source, usage error, could not run), which must not read as absent.
            if not probe["timed_out"] and not probe["output"]:
                obs["skip"] = "not installed on this machine"
            else:
                detail = probe["output"].strip()
                head = (f"installed probe timed out after {check_timeout(entry):g}s" if probe["timed_out"]
                        else "installed probe failed")
                obs["error"] = f"{head}: {detail}" if detail else head
            return obs
    if entry["owns"]:
        try:
            obs["hash"] = hash_files(repo, dt_core.owned_files(list_files(), entry["owns"]))
        except (OSError, subprocess.CalledProcessError) as exc:
            obs["error"] = f"cannot hash owned files: {exc}"
    if entry["check"] and not fast:
        result = run(check_command(entry["check"]), repo, check_timeout(entry))
        obs["check"] = check_result(entry, result, [])
    return obs


def observe(manifest: list[dict[str, Any]], repo: str, fast: bool) -> dict[str, dict[str, Any]]:
    """Two passes over a pool of CHECK_WORKERS: every entry hash-only, then each distinct check argv and
    timeout once. A component sharing a check never holds a worker waiting for another one's run."""
    lock = threading.Lock()
    cache: list[list[str]] = []

    def list_files() -> list[str]:
        with lock:
            if not cache:
                cache.append(repo_files(repo))
            return cache[0]

    pool = ThreadPoolExecutor(max_workers=CHECK_WORKERS)
    pending: list[Future[Any]] = []
    try:
        pending = [pool.submit(observe_entry, entry, repo, True, list_files) for entry in manifest]
        observed = {entry["id"]: future.result() for entry, future in zip(manifest, pending, strict=True)}
        wanted = {entry["id"]: (tuple(entry["check"]), check_timeout(entry)) for entry in manifest
                  if entry["check"] and not fast and "skip" not in observed[entry["id"]]}
        runs = {key: pool.submit(run, check_command(list(key[0])), repo, key[1]) for key in set(wanted.values())}
        pending = list(runs.values())
        repairs = [e for e in manifest if e["id"] in wanted and e["check"] == LINK_CHECK and e["apply"]]
        for entry in manifest:
            if (key := wanted.get(entry["id"])) is not None:
                observed[entry["id"]]["check"] = check_result(entry, runs[key].result(), repairs)
        return observed
    except BaseException:
        # Ctrl-C lands here, in the main thread; the workers' children would otherwise run to their timeout.
        for future in pending:
            future.cancel()
        dt_process.terminate_all()
        raise
    finally:
        pool.shutdown(wait=False)


def build_plan(fast: bool, ledger: dict[str, Any] | None = None) -> dict[str, Any]:
    repo = repo_root()
    manifest = load_manifest(repo)
    result = dt_core.plan(manifest, ledger or read_ledger(), observe(manifest, repo, fast), repo)
    result["host"] = host_platform.current_host()
    return result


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
            up.fail(cid, f"apply timed out after {entry['apply_timeout']}s; the machine may be half-applied, "
                         f"ledger unchanged. Fix it, then run dt up again\n{result['output'].rstrip()}")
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


def record_component(up: Up, entry: dict[str, Any], comp: dict[str, Any], check: dict[str, Any] | None) -> None:
    """Stamp applied without running apply, for what bootstrap just set up, going by the check the plan ran. A
    failing check is reported, not failed, so the caller's own error owns it. A component with no check is
    trusted, as dt up trusts it."""
    cid = entry["id"]
    if not entry["owns"] or comp["state"] not in ("unknown", "changed"):
        return
    if comp["current_hash"] is None:
        up.say(cid, f"not recorded, {comp['reason']}")
        return
    if check is not None and not check["ok"]:
        out = check["output"].rstrip()
        up.say(cid, f"not recorded, check {'timed out' if check['timed_out'] else 'failed'}" + (f"\n{out}" if out else ""))
        return
    if up.dry_run:
        up.say(cid, "would record")
        return
    up.save(dt_core.with_applied(up.ledger["components"], cid, comp["current_hash"], head_commit(up.repo), now()))
    up.say(cid, "recorded")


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
    if not is_primary_checkout(up.repo):
        print(f"dt up: {up.repo} is a linked worktree; apply from the primary checkout", file=sys.stderr)
        return False
    if known is None or known == up.repo:
        return True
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


def up_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="dt up", description="Apply what changed and record it in the ledger.")
    parser.add_argument("ids", nargs="*", help="components to apply (default: all)")
    parser.add_argument("--dry-run", action="store_true", help="show what would run; run and write nothing")
    parser.add_argument("--yes", action="append", default=[], metavar="ID", help="apply this risk: ask component unprompted")
    parser.add_argument("--activate", action="append", default=[], metavar="ID", help="run this unsafe activation")
    parser.add_argument("--adopt-repo", action="store_true", help="rewrite the ledger repo after a prompt")
    parser.add_argument("--record", action="store_true",
                        help="stamp unknown or changed components whose check passes, running no apply and no "
                             "activation; a component with no check is stamped (bootstrap runs this last)")
    return parser


def up_main(argv: list[str]) -> int:
    args = up_parser().parse_args(argv)
    try:
        repo = repo_root()
        manifest = load_manifest(repo)
    except dt_core.ManifestError as exc:
        print(f"dt: manifest: {exc}", file=sys.stderr)
        return 2
    if args.record and (args.yes or args.activate):
        print("dt up: --record runs no apply or activation, so --yes and --activate do not apply", file=sys.stderr)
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
        # A linked worktree must not claim the installed name: dt up there is a normal edit-loop step.
        ensure_dt_link_from_primary(repo, dry_run=args.dry_run)
        seen = observe(manifest, repo, False)
        by_id = {c["id"]: c for c in dt_core.plan(manifest, up.ledger, seen, repo)["components"]}
        # A live link can be verified only after its platform's repair has run.
        for entry in sorted(manifest, key=lambda e: e["check"] == LINK_CHECK and not e["apply"]):
            cid = entry["id"]
            if args.ids and cid not in args.ids:
                continue
            if args.record:
                record_component(up, entry, by_id[cid], seen.get(cid, {}).get("check"))
            else:
                up_component(up, entry, by_id[cid])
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


def lint_parser() -> argparse.ArgumentParser:
    return argparse.ArgumentParser(prog="dt lint", description="Check that every tracked file has an owner.")


def lint_main(argv: list[str]) -> int:
    lint_parser().parse_args(argv)
    try:
        repo = repo_root()
        data = load_manifest_data(repo)
        files = repo_files(repo)
        problems = dt_core.lint(dt_core.validate_manifest(data, shared_scripts=SHARED_SCRIPTS),
                                dt_core.validate_unowned(data), files,
                                sourced_files(repo, files), shared_scripts=SHARED_SCRIPTS)
    except dt_core.ManifestError as exc:
        print(f"dt: manifest: {exc}", file=sys.stderr)
        return 2
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"dt lint: cannot list files: {exc}", file=sys.stderr)
        return 2
    for problem in problems:
        print(f"dt lint: {problem}")
    return 1 if problems else 0


PROBLEM_LINES_SHOWN = 15  # per component in text mode
ADVICE = ("secrets:", "outdated:", "headroom:")  # check lines shown even when the component is ok


def render_text(result: dict[str, Any]) -> str:
    header = f"dirty: {'unknown' if result['dirty'] is None else result['dirty']}"
    header += "  hook: not installed\n" if not result["hook_installed"] else "\n"
    body = ""
    for c in result["components"]:
        body += f"{c['state']:<19} {c['id']:<18} {' '.join(c['reason'].split())}\n"
        body += "".join(f"         {line.strip()}\n" for line in c["check_output"].splitlines()
                        if line.lstrip().startswith(ADVICE))
        if c["state"] in ("ok", "skip"):
            continue
        if c["apply"] is None and c["hint"]:
            body += f"         {c['hint']}\n"
        shown, more = dt_core.problem_lines(c["check_output"], PROBLEM_LINES_SHOWN)
        body += "".join(f"         {ln}\n" for ln in shown)
        if more:
            body += f"         ... {more} more (dt --json for all)\n"
    return header + body


def merge_queue_parser() -> argparse.ArgumentParser:
    """`dt merge-queue`: the planner's own parser, so the CLI reference renders from one source."""
    sys.path.insert(0, _LIB_TOOLS)
    import merge_queue

    return merge_queue.parser("dt merge-queue")


def main_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="dt", description="Show what changed since the last apply.")
    parser.add_argument("--json", action="store_true", help="print the plan as JSON")
    parser.add_argument("--hook", action="store_true", help="one-line summary for a git hook")
    parser.add_argument("hook_args", nargs="*", help="arguments git passes to the hook (ignored except amend)")
    return parser


def early(argv: list[str]) -> int | None:
    """The subcommands that run before the plan renderer; None when argv is not one of them."""
    if argv[:1] == ["up"]:
        return up_main(argv[1:])
    if argv[:1] == ["lint"]:
        return lint_main(argv[1:])
    if argv[:1] == ["merge-queue"]:
        sys.path.insert(0, _LIB_TOOLS)
        import merge_queue

        repo = repo_root()
        return merge_queue.main(argv[1:], os.path.join(repo, "tests", "run.sh"),
                                os.path.join(repo, "suite-budget.toml"))
    return None


def main(argv: list[str]) -> int:
    if (ran := early(argv)) is not None:
        return ran
    here = host_platform.current_host()["runtime"]
    if argv[:1] == ["setup"]:
        ensure_dt_link_from_primary(repo_root(), dry_run="--dry-run" in argv)
        return dt_setup.main(argv[1:], here, repo_root, is_primary_checkout)
    if argv[:1] in (["guard"], ["pack"], ["repo"], ["vault"], ["hooks"], ["remote"]):
        return dt_admin.main(argv, here, repo_root, is_primary_checkout)
    parser = main_parser()
    args = parser.parse_args(argv)
    if args.hook_args and not args.hook:  # only the git hook passes words, so this one is a mistyped command
        parser.error(f"unexpected '{args.hook_args[0]}': the first word is up, lint, merge-queue, setup, guard, "
                     "pack, repo, vault, hooks or remote")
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
