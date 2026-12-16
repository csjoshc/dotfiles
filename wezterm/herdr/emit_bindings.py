#!/usr/bin/env python3
"""Emit this folder's WezTerm binding records as one JSON envelope on stdout; writes nothing.

Records mode runs the real wezterm binary once against the headless export config.
--fingerprint hashes the lua sources and the Herdr input under local names instead, so a
fingerprint check needs no binary and no live terminal.
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
WEZTERM_ROOT = HERE.parent
ROOT = WEZTERM_ROOT.parent
PRODUCER = "wezterm-herdr"
# Producer-local names only: the committed record must not spell a repo path.
SOURCES = {
    "shortcuts.lua": WEZTERM_ROOT / "lib" / "shortcuts.lua",
    "platform.lua": WEZTERM_ROOT / "lib" / "platform.lua",
    "herdr_frontend.lua": WEZTERM_ROOT / "lib" / "herdr_frontend.lua",
    "export_bindings.lua": WEZTERM_ROOT / "export_bindings.lua",
    "bindings.json": ROOT / "herdr" / "bindings.json",
    # The rest of the export path's require closure (shortcuts.lua requires broadcast for
    # pane.broadcast); a test pins this set to the closure so a new require cannot slip past.
    "broadcast.lua": WEZTERM_ROOT / "lib" / "broadcast.lua",
    "links.lua": WEZTERM_ROOT / "lib" / "links.lua",
    "look.lua": WEZTERM_ROOT / "lib" / "look.lua",
    "mouse.lua": WEZTERM_ROOT / "lib" / "mouse.lua",
    "status_files.lua": WEZTERM_ROOT / "lib" / "status_files.lua",
    "tmux_frontend.lua": WEZTERM_ROOT / "lib" / "tmux_frontend.lua",
    "util.lua": WEZTERM_ROOT / "lib" / "util.lua",
    "wsl.lua": WEZTERM_ROOT / "lib" / "wsl.lua",
}


def source_fingerprint() -> dict[str, str]:
    # Normalize CRLF so independent checkouts agree on the hashes.
    return {name: hashlib.sha256(path.read_text(encoding="utf-8").encode("utf-8")).hexdigest()
            for name, path in SOURCES.items()}


def binding_records(executable: str | None = None) -> dict:
    executable = executable or os.environ.get("WEZTERM_TEST_BIN") or shutil.which("wezterm")
    wsl = sys.platform == "linux" and bool(os.environ.get("WSL_DISTRO_NAME"))
    if not executable and wsl:
        executable = shutil.which("wezterm.exe")
    mac = Path("/Applications/WezTerm.app/Contents/MacOS/wezterm")
    if not executable and mac.is_file():
        executable = str(mac)
    if not executable:
        raise ValueError("WezTerm is required for native inspection; install it or use --wezterm PATH")
    config = str(WEZTERM_ROOT / "export_bindings.lua")
    if wsl and str(executable).lower().endswith(".exe"):
        config = subprocess.check_output(["wslpath", "-w", config], text=True, encoding="utf-8").strip()
    # A one-shot run starts no config watcher: that blocks for seconds when fseventsd is busy.
    argv = [executable, "--config-file", config, "--config", "automatically_reload_config=false", "show-keys"]
    run = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", timeout=45, check=True)
    payloads = [line.split("BINDINGS_JSON:", 1)[1] for line in (run.stdout + run.stderr).splitlines()
                if "BINDINGS_JSON:" in line]
    if len(payloads) != 1:
        raise ValueError("WezTerm did not export bindings: " + run.stderr[-2000:])
    return json.loads(payloads[0])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fingerprint", action="store_true", help="omit targets; hash sources only")
    parser.add_argument("--wezterm", help="wezterm executable that reports the key bindings")
    args = parser.parse_args()
    envelope: dict = {"producer": PRODUCER, "schema": 1, "source_fingerprint": source_fingerprint()}
    if not args.fingerprint:
        envelope["targets"] = binding_records(args.wezterm)
    print(json.dumps(envelope, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"emit_bindings: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
