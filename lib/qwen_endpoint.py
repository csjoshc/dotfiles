"""Per-user Qwen endpoint selection shared by the launcher and harness writers."""
from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path
from urllib.parse import urlsplit


def endpoint_path(home: Path) -> Path:
    config = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
    return config / "local-llm/endpoint"


def validate_endpoint(value: str) -> str:
    parsed = urlsplit(value.strip())
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("endpoint has an invalid port") from exc
    if (parsed.scheme != "https" or not parsed.hostname or not parsed.hostname.endswith(".ts.net")
            or parsed.username or parsed.password or parsed.path not in ("", "/")
            or parsed.query or parsed.fragment):
        raise ValueError("endpoint must be an HTTPS Tailscale name, such as https://qwen-host.example.ts.net")
    if port == 0:
        raise ValueError("endpoint port must be between 1 and 65535")
    if not re.fullmatch(r"[a-z0-9.-]+", parsed.hostname):
        raise ValueError("endpoint must be an HTTPS Tailscale name, such as https://qwen-host.example.ts.net")
    netloc = parsed.hostname + (f":{port}" if port is not None else "")
    return f"https://{netloc}"


def read_endpoint(home: Path, local: str) -> str:
    path = endpoint_path(home)
    if not path.exists():
        return local
    try:
        return validate_endpoint(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"{path}: {exc}") from exc


def write_endpoint(home: Path, value: str) -> Path:
    endpoint = validate_endpoint(value)
    path = endpoint_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".endpoint.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(endpoint + "\n")
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise
    return path
