"""Apply or check the keys this repo owns in each agent harness's native config.

Usage: apply.py [--check | --dry-run] [--profile mac|wsl|linux] [--stamp S] [PART ...] (apply.py, the installed entry point, re-exports this runner)
A PART is a harness (claude, codex, devin, opencode, omp) or one of its parts (claude.notify,
claude.gate, claude.safety, claude.deny, claude.background, claude.lint, claude.reply, claude.av, claude.inbound, codex.gate,
codex.lint, codex.reply, codex.safety, codex.notify, codex.provider, devin.attribution, devin.imports, devin.gate, devin.safety, devin.lint, devin.unattended, devin.deny, devin.av, opencode.permissions, opencode.provider, opencode.gate,
opencode.safety, opencode.lint, omp.gate, omp.safety, omp.lint, omp.reply, omp.notify, omp.herdr, omp.av, omp.provider, omp.defaults).
No PART means every part. The enumeration above is pinned to each adapter's PARTS by a test in
harness/tests/test_harness.py; adapters declare PARTS (required) and may declare PACK_PARTS or
HOOK_PARTS, read with an empty default. The default profile is the host runtime (mac, wsl or linux);
native Windows has no profile of its own and defaults to wsl.
A safety part points the agent at the global cc-safety-net install and skips when it is absent.
A lint part runs lib/tools/edit_check.py from this checkout after the agent's file-edit tools.
An installed agent gets its config directory (and any pack profile's) created first, so its keys,
the merge gate above all, are in place before its first launch; an agent that is not installed and
has no config root is skipped with one line. Devin is skipped on its CLI alone: skillshare creates
its root (CLI_ONLY). omp.defaults also skips when omp is not installed.
Output is one line per part: ok, MISSING, DRIFT (check), changed, would (dry run), skip, note, conflict.
--dry-run also prints a unified diff of each JSON file to stderr; values it leaves unchanged show as ***.
Exit 1 on a conflict, or with --check on anything MISSING or DRIFT. Exit 2 when a gate part is
selected and the merge gate file is missing, before anything is written.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from types import ModuleType

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import host_platform  # link-ok: lib/ owns the profile default's runtime classifier
from harnesslib import GATE, PROBLEMS, Conflict, Context, Result, ensure_roots, installed, pack_profiles  # noqa: E402

# A config root is not an install: skillshare links Devin's skills into ~/.config/devin, which makes
# that root on a machine with no Devin (config/skillshare.yaml).
CLI_ONLY = frozenset({"devin"})

def adapters(names: list[str]) -> dict[str, ModuleType]:
    """Keep the default order and explicit imports without loading unrelated adapters."""
    requested = {name.partition(".")[0] for name in names}
    modules: dict[str, ModuleType] = {}
    if not requested or "claude" in requested:
        import claude
        modules["claude"] = claude
    if not requested or "codex" in requested:
        import codex
        modules["codex"] = codex
    if not requested or "devin" in requested:
        import devin
        modules["devin"] = devin
    if not requested or "opencode" in requested:
        import opencode
        modules["opencode"] = opencode
    if not requested or "omp" in requested:
        import omp
        modules["omp"] = omp
    return modules


def selected(names: list[str], modules: dict[str, ModuleType]) -> dict[str, set[str]]:
    chosen: dict[str, set[str]] = {}
    for name in names or modules:
        harness, _, part = name.partition(".")
        module = modules.get(harness)
        if module is None or (part and part not in module.PARTS):
            raise SystemExit(f"unknown part: {name}")
        chosen.setdefault(harness, set()).update({part} if part else module.PARTS)
    return chosen


def default_profile() -> str:
    """The host's own profile: bare callers (llm/local_llm.py) must not write another platform's keys."""
    runtime = host_platform.current_host()["runtime"]
    # Native Windows has no profile of its own; WSL is the managed one, as before the classifier.
    return runtime if runtime in ("mac", "wsl", "linux") else "wsl"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="report drift; write nothing")
    mode.add_argument("--dry-run", action="store_true", help="report changes without writing")
    parser.add_argument("--profile", choices=("mac", "wsl", "linux"),
                        default=default_profile(),
                        help="machine profile (default: the host's runtime: mac, wsl or linux)")
    parser.add_argument("--stamp", help="backup suffix (default: now)")
    parser.add_argument("parts", nargs="*", help="harnesses or parts to apply (default: every part)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    modules = adapters(args.parts)
    chosen = selected(args.parts, modules)
    if any("gate" in parts for parts in chosen.values()) and not GATE.is_file():
        print(f"error: {GATE} is missing", file=sys.stderr)
        return 2
    ctx = Context.current(args.profile, args.dry_run, args.check, args.stamp)
    results = []
    for name, parts in chosen.items():
        # An agent that is not installed and has no config root (its own or a pack's) is optional:
        # one line, not one per part. A broken pack drop-in still reports through its owner.
        if not installed(ctx, name):
            extra, problems = pack_profiles(ctx, name)
            roots = [] if name in CLI_ONLY else [ctx.root(name), *extra]
            if not problems and not any(root.is_dir() for root in roots):
                results.append(Result(name, "skip", f"{name} is not installed"))
                continue
        module = modules[name]
        packs = bool(parts & set(getattr(module, "PACK_PARTS", ())))
        try:
            results += ensure_roots(ctx, name, packs) + module.run(ctx, parts)
        except Conflict as exc:
            results.append(Result(f"{name}.root", "conflict", str(exc)))
    for result in results:
        print(result.line())
    # The codex adapter owns which parts write hooks; the orchestrator only prints the approval hint.
    hooks = {f"codex.{part}" for part in getattr(modules.get("codex"), "HOOK_PARTS", ())}
    if any(r.part in hooks and r.action == "changed" for r in results):
        print("next     run /hooks once in a Codex session; an untrusted hook is skipped silently")
    return int(any(r.action in PROBLEMS for r in results))


if __name__ == "__main__":
    sys.exit(main())
