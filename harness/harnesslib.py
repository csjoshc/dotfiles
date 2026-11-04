raise SystemExit(97)
"""Shared file handling for the harness owners: one backup, write and link policy."""
from __future__ import annotations

import difflib
import json
import os
import re
import shlex
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

HARNESS = Path(__file__).resolve().parent
REPO = HARNESS.parent
MANAGED = json.loads((HARNESS / "managed.json").read_text(encoding="utf-8"))
GATE = REPO / "skills/hooks/merge-gate.py"
ADAPTERS = REPO / "skills/hooks/adapters"
GATE_MARK = "merge-gate"
# Hooks this repo used to register; apply removes them so a deleted script never runs (or fails).
RETIRED = tuple(MANAGED["retired_hooks"])
# Drift words consumed by dt; the rest describe what apply did.
PROBLEMS = {"MISSING", "DRIFT", "conflict"}


def omp_profile(value: str) -> str | None:
    selected = value.strip()
    if not selected or selected == "default":
        return None
    # OMP's own profile-name rule, on every platform: apply must not guard a profile OMP refuses.
    if (not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", selected) or selected.endswith(".")
            or re.fullmatch(r"(?i:CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(?:\..*)?", selected)):
        raise Conflict("invalid OMP profile name; no profile was changed")
    return selected


@dataclass
class Result:
    part: str
    action: str  # ok | MISSING | DRIFT | changed | would | skip | note | conflict
    detail: str

    def line(self) -> str:
        return f"{self.action:8} {self.part}: {self.detail}"


@dataclass
class Context:
    home: Path
    profile: str  # mac | wsl
    dry: bool
    check: bool
    stamp: str

    @classmethod
    def current(cls, profile: str, dry: bool, check: bool, stamp: str | None) -> "Context":
        home = Path(os.environ.get("HOME") or Path.home())
        return cls(home, profile, dry, check, stamp or time.strftime("%Y%m%d-%H%M%S"))

    def root(self, name: str) -> Path:
        xdg = Path(os.environ.get("XDG_CONFIG_HOME") or self.home / ".config")
        if name == "omp":
            base = Path(os.path.normpath(self.home / (os.environ.get("PI_CONFIG_DIR") or ".omp").lstrip("/")))
            selected = omp_profile(os.environ.get("OMP_PROFILE", os.environ.get("PI_PROFILE", "")))
            if selected:
                # OMP's named profile takes precedence over PI_CODING_AGENT_DIR.
                return base / "profiles" / selected / "agent"
            override = os.environ.get("PI_CODING_AGENT_DIR")
            try:
                previous = omp_profile(os.environ.get("PI_PROFILE", ""))
            except Conflict:
                previous = None
            # Switching back to default discards the directory OMP exported for its old profile.
            if override and previous and Path(override) == base / "profiles" / previous / "agent":
                override = None
            return Path(override) if override else base / "agent"
        return {
            "claude": Path(os.environ.get("CLAUDE_CONFIG_DIR") or self.home / ".claude"),
            "codex": Path(os.environ.get("CODEX_HOME") or self.home / ".codex"),
            "opencode": xdg / "opencode",
            "devin": xdg / "devin",
        }[name]

    def expand(self, path: str) -> str:
        return str(self.home / path[2:]) if path.startswith("~/") else path


def pack_profiles(ctx: Context, harness: str) -> tuple[list[Path], list[Result]]:
    """Extra profile roots packs declare for one harness, and a conflict per unreadable drop-in.

    A pack ships harness/profiles.json, e.g. {"claude": ["~/.g-claude"]}; lib/packs.sh links it
    into ~/.config/bootstrap/harness.d. The pack owns those profiles; this repo only adds its keys.
    """
    roots: list[Path] = []
    problems: list[Result] = []
    for path in sorted((ctx.home / ".config/bootstrap/harness.d").glob("*.json")):
        try:
            listed = json.loads(path.read_text(encoding="utf-8")).get(harness, [])
            if not isinstance(listed, list) or not all(isinstance(d, str) and d for d in listed):
                raise ValueError(f"{harness} is not a list of paths")
            expanded = [Path(ctx.expand(d)) for d in listed]
            # A relative entry would resolve against the caller's cwd, often this repo.
            if not all(p.is_absolute() for p in expanded):
                raise ValueError(f"{harness} lists a path that is neither absolute nor ~/")
        except (OSError, ValueError, AttributeError) as exc:
            problems.append(Result(f"{harness}.profiles", "conflict", f"{path}: {exc}; its profiles skipped"))
            continue
        roots += expanded
    return roots, problems


def installed(ctx: Context, harness: str) -> bool:
    """The agent's CLI is on PATH or in a per-user install dir its own installer uses."""
    extra = [ctx.home / ".local/bin", ctx.home / ".opencode/bin"]
    return shutil.which(harness, path=os.pathsep.join([os.environ.get("PATH", ""), *map(str, extra)])) is not None


def ensure_roots(ctx: Context, harness: str, packs: bool) -> list[Result]:
    """Create the missing config roots of an installed agent; pack profiles too when `packs`.

    Every owner skips a root that does not exist, and the agent only makes it on first launch, so
    without this the merge gate would arrive one bootstrap run after the agent had already been used.
    """
    if not installed(ctx, harness):
        return []
    results = []
    # Drop-in conflicts are reported by the owner that reads the profiles, not here.
    extra = pack_profiles(ctx, harness)[0] if packs else []
    for root in dict.fromkeys([ctx.root(harness), *extra]):
        if root.is_dir():
            continue
        if ctx.check:
            results.append(Result(f"{harness}.root", "MISSING", f"{root} (agent installed; its keys are not set)"))
        elif ctx.dry:
            results.append(Result(f"{harness}.root", "would", f"create {root}"))
        else:
            root.mkdir(parents=True)
            results.append(Result(f"{harness}.root", "changed", f"created {root} (agent installed)"))
    return results


def command(*words: str) -> str:
    return " ".join(shlex.quote(w) for w in words)


class Conflict(Exception):
    pass


def load(path: Path) -> tuple[dict[str, Any], bytes | None]:
    """The parsed object and its exact bytes (None when absent); never follows a symlink."""
    if path.is_symlink():
        raise Conflict(f"{path} is a symlink; left unchanged")
    if not path.exists():
        return {}, None
    raw = path.read_bytes()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise Conflict(f"{path}: invalid JSON ({exc.msg}); left unchanged") from exc
    if not isinstance(data, dict):
        raise Conflict(f"{path}: top-level JSON is not an object; left unchanged")
    return data, raw


def chmod(stream, mode: int) -> None:
    # Native Windows Python before 3.13 has no fchmod; NTFS ignores the bits anyway.
    if hasattr(os, "fchmod"):
        os.fchmod(stream.fileno(), mode)


def save(path: Path, data: dict[str, Any], before: bytes | None, stamp: str) -> None:
    """Back up the exact old bytes once per run, then replace atomically, keeping the file mode."""
    mode = path.stat().st_mode & 0o777 if before is not None else 0o600
    if before is not None:
        backup = path.with_name(f"{path.name}.pre-bootstrap.{stamp}")
        if not backup.exists():
            with backup.open("xb") as stream:
                chmod(stream, 0o600)
                stream.write(before)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            chmod(stream, mode)
            json.dump(data, stream, indent=2)
            stream.write("\n")
        # Another writer (the harness itself) may have saved while we merged.
        now = path.read_bytes() if path.exists() and not path.is_symlink() else None
        if path.is_symlink() or now != before:
            raise Conflict(f"{path} changed during the merge; left unchanged, run again")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def strings(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set().union(*map(strings, value.values()))
    if isinstance(value, list):
        return set().union(*map(strings, value))
    return {value} if isinstance(value, str) else set()


def masked(value: Any, hide: set[str]) -> Any:
    if isinstance(value, dict):
        return {k: masked(v, hide) for k, v in value.items()}
    if isinstance(value, list):
        return [masked(v, hide) for v in value]
    return "***" if isinstance(value, str) and value in hide else value


def show_diff(path: Path, data: dict[str, Any], before: bytes | None) -> None:
    """Print what a dry run would write; stderr keeps stdout at one line per part.

    A string on both sides is masked, so only values a part adds or removes print: context lines
    sit next to user tokens. Both sides are re-rendered, or a hand-formatted file diffs whole.
    """
    old = json.loads(before) if before is not None else None
    hide = strings(old) & strings(data)

    def render(value: Any) -> list[str]:
        return [] if value is None else (json.dumps(masked(value, hide), indent=2) + "\n").splitlines(keepends=True)

    sys.stderr.writelines(difflib.unified_diff(render(old), render(data), f"{path} (current)", f"{path} (after apply)"))


def merge_json(ctx: Context, path: Path, parts: list[tuple[str, Any]]) -> list[Result]:
    """Apply or check owned parts of one JSON file with one read and at most one write.

    Each part is (name, mutate); mutate(data) edits data in place and returns MISSING, DRIFT or None.
    """
    if not path.parent.is_dir():
        return [Result(name, "skip", f"{path.parent} does not exist") for name, _ in parts]
    try:
        data, before = load(path)
        labels = [(name, mutate(data)) for name, mutate in parts]
        if not ctx.check and not ctx.dry and any(label for _, label in labels):
            save(path, data, before, ctx.stamp)
        elif ctx.dry and any(label for _, label in labels):
            show_diff(path, data, before)
    except Conflict as exc:
        return [Result(name, "conflict", str(exc)) for name, _ in parts]
    return [Result(name, *outcome(ctx, label, path, before is not None)) for name, label in labels]


def outcome(ctx: Context, label: str | None, path: Path, backed_up: bool) -> tuple[str, str]:
    """The action word and detail for one part, given its drift label and the run mode."""
    if label is None:
        return "ok", str(path)
    if ctx.check:
        return label, f"{path} ({'not set' if label == 'MISSING' else 'differs'})"
    if ctx.dry:
        return "would", f"update {path}"
    return "changed", f"updated {path}" + (f" (backup: {path.name}.pre-bootstrap.{ctx.stamp})" if backed_up else "")


def link(ctx: Context, part: str, target: Path, dest: Path, root: Path) -> Result:
    """Own a link under an installed harness root; a real file in the way is never replaced."""
    if not root.is_dir():
        return Result(part, "skip", f"{root} does not exist")
    if dest.is_symlink() and dest.exists() and dest.resolve() == target.resolve():
        return Result(part, "ok", f"{dest} -> {target}")
    if dest.exists() and not dest.is_symlink():
        return Result(part, "conflict", f"{dest} is a real file; left unchanged")
    if ctx.check:
        return Result(part, "DRIFT" if dest.is_symlink() else "MISSING", f"{dest} should link to {target}")
    if ctx.dry:
        return Result(part, "would", f"link {dest} -> {target}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_symlink():
        dest.unlink()
    dest.symlink_to(target)
    return Result(part, "changed", f"{dest} -> {target}")


def replace_group(groups: list[Any], desired: dict[str, Any], ours) -> str | None:
    """Swap the first group ours() claims for desired, or append it. Foreign groups stay."""
    for i, group in enumerate(groups):
        if isinstance(group, dict) and ours(group):
            if group == desired:
                return None
            groups[i] = desired
            return "DRIFT"
    groups.append(desired)
    return "MISSING"


def hook_groups(data: dict[str, Any], event: str) -> list[Any]:
    hooks = data.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise Conflict("hooks is not an object; left unchanged")
    groups = hooks.setdefault(event, [])
    if not isinstance(groups, list):
        raise Conflict(f"hooks.{event} is not a list; left unchanged")
    for group in groups:
        entries = group.get("hooks", []) if isinstance(group, dict) else None
        if not isinstance(entries, list) or not all(isinstance(h, dict) for h in entries):
            raise Conflict(f"hooks.{event} has an entry that is not a hook group; left unchanged")
    return groups


def runs_gate(group: dict[str, Any]) -> bool:
    return any(isinstance(h, dict) and GATE_MARK in str(h.get("command", "")) for h in group.get("hooks") or [])


class Guard:
    """The one cc-safety-net install (lib/common.sh guard_install) every agent's safety part points at."""

    def __init__(self, binary: Path, package: Path):
        self.binary = binary  # the PATH entry, so a node upgrade that moves it shows as drift
        self.package = package

    @classmethod
    def find(cls, ctx: Context) -> "Guard | None":
        """The installed guard, None when absent; Conflict when the binary is not npm's link."""
        extra = str(ctx.home / ".local/bin")
        found = shutil.which("cc-safety-net", path=os.pathsep.join([os.environ.get("PATH", ""), extra]))
        if found is None:
            return None
        # npm links <prefix>/bin/cc-safety-net to <package>/dist/bin/cc-safety-net.js.
        package = Path(found).resolve().parents[2]
        try:
            name = json.loads((package / "package.json").read_text(encoding="utf-8")).get("name")
        except (OSError, ValueError, AttributeError):
            name = None
        if name != "cc-safety-net":
            raise Conflict(f"{found} is not npm's link into the cc-safety-net package; reinstall it")
        return cls(Path(found), package)


def find_guard(ctx: Context, part: str) -> tuple[Guard | None, list[Result]]:
    """The guard, or the one result that stands in for the part when it cannot be applied."""
    try:
        guard = Guard.find(ctx)
    except Conflict as exc:
        return None, [Result(part, "conflict", str(exc))]
    if guard is None:
        return None, [Result(part, "skip", "cc-safety-net is not installed (rerun bootstrap)")]
    return guard, []


def runs_safety(group: dict[str, Any]) -> bool:
    return any(isinstance(h, dict) and re.search(r"cc-safety-net\S* hook ", str(h.get("command", "")))
               for h in group.get("hooks") or [])


def merge_safety(data: dict[str, Any], guard: Guard, spec: dict[str, Any]) -> str | None:
    """The guard's PreToolUse hook. No matcher, because it also checks file tools for secret paths."""
    desired = {"hooks": [{"type": "command", "command": command(str(guard.binary), "hook", spec["flag"]),
                          "timeout": spec["timeout"]}]}
    return replace_group(hook_groups(data, "PreToolUse"), desired, runs_safety)


def worst(labels: list[str | None]) -> str | None:
    """The label a part reports when several keys inside it changed."""
    present = [label for label in labels if label]
    if not present:
        return None
    return "DRIFT" if "DRIFT" in present else "MISSING"


def drop_retired(data: dict[str, Any]) -> str | None:
    """Remove hook entries that run a retired script; a group they leave empty goes too."""
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return None
    removed = False
    for event, groups in list(hooks.items()):
        if not isinstance(groups, list):
            continue
        kept_groups = []
        for group in groups:
            entries = group.get("hooks") if isinstance(group, dict) else None
            if isinstance(entries, list):
                kept = [h for h in entries
                        if not (isinstance(h, dict) and any(
                            r in str(h.get("command", "")).replace("\\", "/") for r in RETIRED
                        ))]
                if len(kept) != len(entries):
                    removed = True
                    if not kept:
                        continue
                    group["hooks"] = kept
            kept_groups.append(group)
        if kept_groups:
            hooks[event] = kept_groups
        elif groups:
            del hooks[event]
    return "DRIFT" if removed else None
