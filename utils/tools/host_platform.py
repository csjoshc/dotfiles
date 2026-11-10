"""Read-only identity of the host and execution environment."""

import os
import sys


def classify_host(runtime: str, kernel_release: str = "") -> dict[str, str]:
    """Group Windows and its WSL runtime as one host without merging their commands."""
    if runtime == "darwin":
        return {"host": "mac", "runtime": "mac"}
    if runtime == "win32":
        return {"host": "windows-wsl", "runtime": "windows"}
    if runtime == "linux":
        release = kernel_release.casefold()
        if "microsoft" in release or "wsl" in release:
            return {"host": "windows-wsl", "runtime": "wsl"}
        return {"host": "linux", "runtime": "linux"}
    return {"host": "unsupported", "runtime": runtime}


def current_host() -> dict[str, str]:
    release = os.uname().release if sys.platform == "linux" else ""
    return classify_host(sys.platform, release)
