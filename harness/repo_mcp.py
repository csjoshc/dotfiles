#!/usr/bin/env python3
"""Repo-scoped MCP: render `scope: repo` definitions into each registered repo's project MCP files.

A definition in the MCP store (`~/.secrets/mcp.json` plus `mcp.d/*.json` drop-ins, the pack
contract in utils/lib/packs.sh) with `"scope": "repo"` loads only inside repos registered with
`bootstrap.sh --add-repo <dir>` (links in ~/.config/bootstrap/repos.d), never from a user-scope
config. One definition renders to the project files each harness reads:

  .mcp.json                      Claude Code and OMP
  .devin/mcp_config.local.json   Devin CLI
  opencode.json                  OpenCode (`mcp` key)

Only the store's server names are touched in those files; a file the repo tracks in git is never
written. The paths are added to the repo's git exclude file, so a team repo stays clean; a registered
folder that is not a git repo (a parent directory agents start in) gets the files and no exclude.

Two things are reported and never repaired here: a repo-scoped server that a `--user-config` file
still declares (skills/sync/MCP.md removes it from that consumer), and a rendered command that
cannot start offline.

Usage: repo_mcp.py [--check | --dry-run] [--store DIR] [--repos-dir DIR] [--repo DIR]...
                   [--user-config FILE]... [--forget REPO]
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

from harnesslib import PROBLEMS, REPO, Result

HELPER = REPO / "skills/shared/credential_exec.py"
STORES = {"work": "~/.config/secrets/work.env", "personal": "~/.config/secrets/personal.env"}
REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
# Definition metadata the sync skill owns (skills/sync/MCP.md); never part of a rendered entry.
META = {"enabled", "allowedTools", "personal", "credentialSource", "names", "scope"}
FILES = (".mcp.json", ".devin/mcp_config.local.json", "opencode.json")
# These fetch the tool into a cache on first use and resolve it from there at every start. A uv
# upgrade moved its index cache and `uvx` then failed offline in every harness (2026-11-06); a
# cleared npx cache does the same. docs/decisions/skills-harness.md, DRY-002.
CACHED_LAUNCHERS = {"npx", "uvx"}


class Conflict(Exception):
    pass


def load_store(store: Path) -> dict[str, dict]:
    """Master then drop-ins in name order; a later file replaces a same-named server."""
    servers: dict[str, dict] = {}
    files = [store / "mcp.json"] if (store / "mcp.json").is_file() else []
    files += sorted((store / "mcp.d").glob("*.json")) if (store / "mcp.d").is_dir() else []
    for path in files:
        try:
            listed = json.loads(path.read_text(encoding="utf-8")).get("mcpServers", {})
        except (OSError, ValueError) as exc:
            raise Conflict(f"{path}: {exc}") from None
        if not isinstance(listed, dict):
            raise Conflict(f"{path}: mcpServers is not an object")
        servers.update(listed)
    return servers


def refs(value: object) -> set[str]:
    if isinstance(value, str):
        return set(REF.findall(value))
    if isinstance(value, dict):
        return set().union(*(refs(v) for v in value.values())) if value else set()
    if isinstance(value, list):
        return set().union(*(refs(v) for v in value)) if value else set()
    return set()


def bridge() -> tuple[str, str]:
    """The real mcp-remote binary and the bin dir its `env node` shebang needs on PATH.

    A mise shim fails under credential_exec's clean environment ("No version is set for shim"), so
    resolve it to the node install that has the package; the newest such install wins.
    """
    found = shutil.which("mcp-remote")
    if not found:
        raise Conflict("mcp-remote is not on PATH")
    if Path(os.path.realpath(found)).name != "mise":
        return found, str(Path(found).parent)
    listing = subprocess.run(["mise", "ls", "node", "--json"], capture_output=True, text=True, check=False)
    installs = json.loads(listing.stdout or "[]") if listing.returncode == 0 else []
    candidates = sorted((Path(i["install_path"]) / "bin" for i in installs
                         if (Path(i["install_path"]) / "bin/mcp-remote").is_file()),
                        key=lambda p: [int(x) if x.isdigit() else x for x in re.split(r"[.-]", p.parent.name)])
    if not candidates:
        raise Conflict("mcp-remote is a mise shim with no node install that has it (npm install -g mcp-remote)")
    return str(candidates[-1] / "mcp-remote"), str(candidates[-1])


def descriptor(name: str, server: dict, home: Path) -> dict:
    """The credential_exec descriptor for one definition: stdio runs as is, http/sse through mcp-remote."""
    kind = server.get("type") or ("stdio" if "command" in server else "http")
    env = dict(server.get("env") or {})
    headers = dict(server.get("headers") or {})
    prepend = ""
    if kind == "stdio":
        argv = [server["command"], *server.get("args", [])]
        if refs(argv):
            raise Conflict(f"{name}: a credential reference in command or args would show in the process list")
    elif kind in ("http", "sse"):
        try:
            proxy, prepend = bridge()
        except Conflict as exc:
            raise Conflict(f"{name}: {exc}, needed to bridge a {kind} server to stdio") from None
        argv = [proxy, server["url"]] + (["--transport", "sse-only"] if kind == "sse" else [])
    else:
        raise Conflict(f"{name}: unknown server type {kind!r}")
    names = sorted(refs(env) | refs(headers))
    source = str(server.get("credentialSource") or "")
    if names and source not in STORES:
        raise Conflict(f"{name}: credentialSource must be work or personal when the entry names a credential")
    file = str(home / STORES[source][2:]) if names else None
    data = {"version": 1, "file": file, "vars": names, "env": env, "argv": argv}
    if headers:
        data["headers"] = headers
    if prepend:
        data["path_prepend"] = prepend
    return data


def launch_problem(data: dict) -> str | None:
    """Why a descriptor's command cannot start offline, or None."""
    program = data["argv"][0]
    if Path(program).name in CACHED_LAUNCHERS:
        return f"{Path(program).name} resolves the tool from a cache; install the tool and call its binary"
    path = os.pathsep.join(p for p in (data.get("path_prepend"), data["env"].get("PATH", os.environ.get("PATH"))) if p)
    return None if shutil.which(program, path=path or os.defpath) else f"{program} is not installed"


def user_scope_servers(path: Path) -> set[str]:
    """The server names one user-scope config declares, in any consumer's root key (skills/sync/MCP.md).

    A per-project map nested inside the file (`~/.claude.json` projects) is project scope, not read.
    """
    text = path.read_text(encoding="utf-8")
    doc = tomllib.loads(text) if path.suffix == ".toml" else json.loads(text)
    if not isinstance(doc, dict):
        raise ValueError("top level is not an object")
    mcp = doc.get("mcp")
    if not isinstance(mcp, dict):
        mcp = {}
    # mcpServers is the standard key; VS Code uses servers, Codex mcp_servers, OpenCode mcp.servers or mcp.<name>.
    maps = (doc.get("mcpServers"), doc.get("servers"), doc.get("mcp_servers"), mcp.get("servers"), mcp)
    return set().union(*(m for m in maps if isinstance(m, dict)))


def leaks(servers: dict[str, dict], configs: list[Path]) -> list[Result]:
    """A DRIFT per repo-scoped server a user-scope config still declares, under any name it maps to."""
    scoped = set()
    for name, server in servers.items():
        if server.get("scope") == "repo":
            scoped |= {name, *(server.get("names") or {}).values()}
    results = []
    for path in configs:
        if not path.is_file():
            continue
        try:
            found = user_scope_servers(path)
        except (OSError, ValueError):
            results.append(Result("repo-mcp", "skip", f"{path}: not readable as JSON or TOML, not checked"))
            continue
        results += [Result("repo-mcp", "DRIFT", f"{path}: repo-scoped {name} is in a user-scope config; "
                                                "remove that entry (skills/sync/MCP.md)")
                    for name in sorted(found & scoped)]
    return results


def entries(data: dict, home: Path) -> dict[str, dict]:
    """One rendered server per target file, from its descriptor."""
    encoded = base64.b64encode(json.dumps(data).encode()).decode()
    command, args = sys.executable, ["-I", str(HELPER), "--descriptor", encoded]
    stdio = {"type": "stdio", "command": command, "args": args}
    return {
        ".mcp.json": stdio,
        # Devin starts servers with a minimal environment; the helper and mcp-remote need HOME.
        ".devin/mcp_config.local.json": {**stdio, "env": {"HOME": str(home)}},
        "opencode.json": {"type": "local", "command": [command, *args]},
    }


def tracked(repo: Path, rel: str) -> bool:
    probe = subprocess.run(["git", "-C", str(repo), "ls-files", "--error-unmatch", rel],
                           capture_output=True, text=True, check=False)
    return probe.returncode == 0


def exclude_file(repo: Path) -> Path | None:
    probe = subprocess.run(["git", "-C", str(repo), "rev-parse", "--git-path", "info/exclude"],
                           capture_output=True, text=True, check=False)
    if probe.returncode:
        return None
    path = Path(probe.stdout.strip())
    return path if path.is_absolute() else repo / path


def render_file(repo: Path, rel: str, wanted: dict[str, dict], managed: set[str],
                mode: str) -> Result:
    """Merge the wanted servers into one project file; other keys and foreign servers stay."""
    part, path = "repo-mcp", repo / rel
    # OpenCode V2 keeps servers under mcp.servers (BOM.md); the others use the MCP-standard root key.
    keys = ("mcp", "servers") if rel == "opencode.json" else ("mcpServers",)
    if tracked(repo, rel):
        return Result(part, "skip", f"{path}: tracked by git, not written")
    current: dict = {}
    node: dict = {}
    if path.exists():
        try:
            current = json.loads(path.read_text(encoding="utf-8"))
            node = current
            for key in keys:
                node = node.get(key, {}) if isinstance(node, dict) else None
            if not isinstance(current, dict) or not isinstance(node, dict):
                raise ValueError(f"{'.'.join(keys)} is not an object")
        except (OSError, ValueError) as exc:
            return Result(part, "conflict", f"{path}: {exc}; not written")
    servers = {n: s for n, s in node.items() if n not in managed}
    servers.update(wanted)
    desired = json.loads(json.dumps(current))
    parent = desired
    for key in keys[:-1]:
        parent = parent.setdefault(key, {})
    if servers:
        parent[keys[-1]] = servers
        if rel == "opencode.json" and not current:
            desired["$schema"] = "https://opencode.ai/config.json"
    else:
        parent.pop(keys[-1], None)
        if not parent and len(keys) > 1:
            desired.pop(keys[0], None)
    if desired == current:
        return Result(part, "ok", f"{path}")
    if not desired or desired == {"$schema": "https://opencode.ai/config.json"}:
        if mode == "check":
            return Result(part, "DRIFT", f"{path}: stale, would be removed")
        if mode == "dry":
            return Result(part, "would", f"remove {path}")
        path.unlink(missing_ok=True)
        return Result(part, "changed", f"removed {path}")
    if mode == "check":
        return Result(part, "DRIFT", f"{path}: {', '.join(sorted(wanted)) or 'no servers'}")
    if mode == "dry":
        return Result(part, "would", f"write {path}: {', '.join(sorted(wanted)) or 'no servers'}")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(desired, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return Result(part, "changed", f"wrote {path}: {', '.join(sorted(wanted)) or 'no servers'}")


def render_exclude(repo: Path, mode: str) -> Result | None:
    path = exclude_file(repo)
    if path is None:
        return None  # a plain folder (a parent directory of repos) has no git status to keep clean
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    missing = [f"/{rel}" for rel in FILES if f"/{rel}" not in lines]
    if not missing:
        return None
    if mode == "check":
        return Result("repo-mcp", "DRIFT", f"{path}: {' '.join(missing)} not excluded")
    if mode == "dry":
        return Result("repo-mcp", "would", f"exclude {' '.join(missing)} in {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        if lines and lines[-1] != "":
            stream.write("\n")
        stream.write("\n".join(missing) + "\n")
    return Result("repo-mcp", "changed", f"excluded {' '.join(missing)} in {path}")


def registered(repos_dir: Path) -> list[Path]:
    return sorted({Path(os.path.realpath(p)) for p in repos_dir.iterdir() if p.is_symlink()}) \
        if repos_dir.is_dir() else []


def run(home: Path, store: Path, repos_dir: Path, mode: str, forget: Path | None,
        extra: list[Path] | None = None, user_configs: list[Path] | None = None) -> list[Result]:
    try:
        servers = load_store(store)
    except Conflict as exc:
        return [Result("repo-mcp", "conflict", f"store: {exc}")]
    managed = set(servers)
    wanted: dict[str, dict[str, dict]] = {rel: {} for rel in FILES}
    results: list[Result] = []
    for name, server in servers.items():
        if server.get("scope") != "repo" or server.get("enabled") is False:
            continue
        try:
            data = descriptor(name, server, home)
            for rel, entry in entries(data, home).items():
                wanted[rel][name] = entry
        except (Conflict, KeyError) as exc:
            results.append(Result("repo-mcp", "conflict", f"{exc}; {name} skipped"))
            continue
        problem = launch_problem(data)
        if problem:
            # A render still writes the entry: only a check fails on it, so bootstrap is not blocked.
            results.append(Result("repo-mcp", "DRIFT" if mode == "check" else "note", f"{name}: {problem}"))
    if forget:
        return results + [render_file(forget, rel, {}, managed, mode) for rel in FILES]
    results += leaks(servers, user_configs or [])
    repos = sorted(set(registered(repos_dir)) | {Path(os.path.realpath(p)) for p in extra or []})
    if not repos:
        return results + [Result("repo-mcp", "note", "no repos registered (bootstrap.sh --add-repo <dir>)")]
    for repo in repos:
        if not repo.is_dir():
            results.append(Result("repo-mcp", "conflict", f"{repo}: registered repo is missing"))
            continue
        exclude = render_exclude(repo, mode)
        if exclude:
            results.append(exclude)
        results += [render_file(repo, rel, wanted[rel], managed, mode) for rel in FILES]
    return results


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="report drift without writing")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--store", help="definition store directory (default ~/.secrets)")
    ap.add_argument("--repos-dir", help="registry of repo links (default ~/.config/bootstrap/repos.d)")
    ap.add_argument("--forget", help="remove the store's servers from this repo's files instead")
    ap.add_argument("--repo", action="append", default=[], help="also render this repo (a dry run's pending --add-repo)")
    ap.add_argument("--user-config", action="append", default=[],
                    help="a user-scope MCP config to report repo-scoped servers in; never written")
    args = ap.parse_args(argv)
    home = Path(os.environ.get("HOME") or Path.home())
    store = Path(args.store) if args.store else home / ".secrets"
    repos_dir = Path(args.repos_dir) if args.repos_dir else home / ".config/bootstrap/repos.d"
    mode = "check" if args.check else "dry" if args.dry_run else "apply"
    results = run(home, store, repos_dir, mode, Path(args.forget).resolve() if args.forget else None,
                  [Path(r) for r in args.repo], [Path(c) for c in args.user_config])
    for result in results:
        print(result.line())
    return 1 if any(r.action in PROBLEMS for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
