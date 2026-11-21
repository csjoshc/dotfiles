#!/usr/bin/env python3
"""Parse-only check of every config the repo ships, per language, so a Mac push catches
Windows/WSL breakage. Missing optional tools are reported as SKIP; they never fail the run."""
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# Vendored skills carry their own checks; obsidian plugin data is third-party output.
IGNORED = ("skills/", "obsidian/plugins/")
# The path arrives in the environment: -Command takes everything after it as script text, not as $args.
PWSH_PARSE = (
    "$e=$null;[void][System.Management.Automation.Language.Parser]::ParseFile($env:SYNTAX_CHECK_PATH,[ref]$null,[ref]$e);"
    "if($e){$e|ForEach-Object{$_.ToString()};exit 1}"
)
skipped: set[str] = set()


def run(tool: str, args: list[str], path: str, why: str, stdin: str | None = None,
        env: dict[str, str] | None = None) -> str | None:
    if not shutil.which(tool):
        skipped.add(f"{tool} not installed: {why} not checked")
        return None
    done = subprocess.run([tool, *args], capture_output=True, text=True, cwd=ROOT, input=stdin,
                          env={**os.environ, **(env or {})})
    return "" if done.returncode == 0 else (done.stderr + done.stdout).strip() or "failed"


# VS Code settings are JSONC: drop comments and trailing commas, leaving string contents alone.
JSONC = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/|,(?=\s*[}\]])', re.S)


def strip_jsonc(text: str) -> str:
    return JSONC.sub(lambda m: m.group(0) if m.group(0).startswith('"') else "", text)


def check(path: str) -> str | None:
    """Return an error message, "" for ok, or None when the checker was skipped."""
    file = ROOT / path
    ext = file.suffix
    if ext == ".lua":
        return run("luac", ["-p", path], path, "Lua")
    if ext == ".ps1":
        return run("pwsh", ["-NoProfile", "-Command", PWSH_PARSE], path, "PowerShell",
                   env={"SYNTAX_CHECK_PATH": str(file)})
    if ext == ".zsh" or path.endswith("zshrc"):
        return run("zsh", ["-n", path], path, "zsh")
    if ext == ".sh" or file.read_bytes()[:64].startswith((b"#!/bin/sh", b"#!/usr/bin/env bash", b"#!/bin/bash")):
        return run("bash", ["-n", path], path, "bash")
    if ext in (".js", ".mjs"):
        # Every script here is an ES module. Given a `.js` path, node decides that from a package.json or by
        # guessing, and older versions do not guess; on stdin the type is stated.
        return run("node", ["--input-type=module", "--check"], path, "JavaScript", file.read_text(encoding="utf-8"))
    try:
        if ext == ".json":
            json.loads(strip_jsonc(file.read_text(encoding="utf-8")))
        elif ext == ".toml":
            tomllib.loads(file.read_text(encoding="utf-8"))
        elif ext == ".plist":
            plistlib.loads(file.read_bytes())
        elif ext in (".yml", ".yaml"):
            try:
                import yaml  # type: ignore[import-untyped]
            except ImportError:
                skipped.add("PyYAML not installed: YAML not checked")
                return None
            yaml.safe_load(file.read_text(encoding="utf-8"))
        else:
            return None
    except Exception as exc:  # noqa: BLE001 - any parser error is the finding
        return f"{type(exc).__name__}: {exc}"
    return ""


def tracked() -> list[str]:
    out = subprocess.run(["git", "ls-files"], capture_output=True, text=True, check=True, cwd=ROOT).stdout
    return out.splitlines()


def main() -> int:
    paths = sys.argv[1:] or tracked()
    failed = checked = 0
    for path in paths:
        if path.startswith(IGNORED) or not (ROOT / path).is_file():
            continue
        err = check(path)
        if err is None:
            continue
        checked += 1
        if err:
            failed += 1
            print(f"FAIL {path}\n  {err}")
    for note in sorted(skipped):
        print(f"SKIP {note}")
    print(f"syntax: {checked} checked, {failed} failed, {len(skipped)} tool(s) skipped")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
