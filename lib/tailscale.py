"""Ask this machine's Tailscale about itself and its tailnet, through the CLI its platform has.

On a Mac the app's own binary is the CLI once TAILSCALE_BE_CLI is set, so no launcher on PATH is needed.
Under WSL, Tailscale runs on the Windows host, so WSL asks tailscale.exe through interop, as Windows does.
A failure comes back as one line saying why, never as an exception: a caller shows it, or carries on
without Tailscale.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from typing import Any

MAC_APP_CLI = "/Applications/Tailscale.app/Contents/MacOS/Tailscale"
TIMEOUT = 5


def run(argv: list[str], env: dict[str, str] | None) -> bytes:
    """The one place this module starts a process; tests replace it."""
    return subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=TIMEOUT, env=env,
                          check=True).stdout


def cli() -> tuple[str, dict[str, str] | None]:
    """The CLI on this platform, and the environment it needs."""
    if sys.platform == "darwin":
        return shutil.which("tailscale") or MAC_APP_CLI, {**os.environ, "TAILSCALE_BE_CLI": "1"}
    # A WSL kernel names Microsoft or WSL in its release, the rule dt's host identity uses too.
    # Native Windows has no os.uname.
    release = os.uname().release.casefold() if sys.platform == "linux" else ""
    if sys.platform == "win32" or "microsoft" in release or "wsl" in release:
        return "tailscale.exe", None
    return "tailscale", None


def ask(*args: str) -> dict[str, Any] | str:
    """`tailscale <args>` for a command that prints a JSON object: that object, or why there is none."""
    command, env = cli()
    asked = " ".join(["tailscale", *args])
    try:
        found = json.loads(run([command, *args], env))
    except FileNotFoundError:
        return f"Tailscale is not installed: no {command} here"
    except subprocess.TimeoutExpired:
        return f"Tailscale did not answer `{asked}` within {TIMEOUT} s"
    except subprocess.CalledProcessError as exc:
        said = (exc.stderr or b"").decode(errors="replace").strip().splitlines()
        return f"`{asked}` failed (is Tailscale running?): {said[0] if said else f'exit status {exc.returncode}'}"
    except OSError as exc:
        return f"Tailscale could not be started: {exc}"
    except ValueError:
        found = None
    return found if isinstance(found, dict) else f"`{asked}` did not print a JSON object"


def status() -> dict[str, Any] | str:
    """`tailscale status --json`: this node under Self, the tailnet's other nodes under Peer."""
    return ask("status", "--json")


def self_name() -> str:
    """This node's MagicDNS name without its trailing dot, or "" when Tailscale gives none."""
    found = status()
    own = found.get("Self") if isinstance(found, dict) else None
    name = own.get("DNSName") if isinstance(own, dict) else None
    return name.rstrip(".") if isinstance(name, str) else ""
