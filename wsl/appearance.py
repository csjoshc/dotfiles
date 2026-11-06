"""Shared appearance operations for WSL terminals."""

import fcntl
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

THEMES = {"dark": "Bootstrap Catppuccin Mocha", "light": "Bootstrap Catppuccin Latte Ink"}


def _jsonc_without_comments(text):
    string = r'"(?:[^"\\]|\\.)*"'
    comments = string + r"|//[^\n]*|/\*.*?\*/"
    def mask(match):
        value = match.group()
        return value if value.startswith('"') else re.sub(r"[^\r\n]", " ", value)
    result = re.sub(comments, mask, text, flags=re.S)
    return re.sub(string + r"|,(?=\s*[}\]])",
                  lambda match: match.group() if match.group().startswith('"') else " ", result)


def set_terminal_theme(path, mode):
    """Change only our root theme value; leave comments and user settings byte-for-byte intact."""
    if mode not in THEMES or path.is_symlink():
        raise ValueError("Invalid appearance or linked Terminal settings")
    original = path.read_bytes()
    bom = original.startswith(b"\xef\xbb\xbf")
    text = original.decode("utf-8-sig")
    clean = _jsonc_without_comments(text)
    try:
        if not isinstance(json.loads(clean), dict):
            raise ValueError("Terminal settings must be an object")
        decoder = json.JSONDecoder()
        pos = clean.index("{") + 1
        spans = []
        while True:
            pos = re.compile(r"\s*").match(clean, pos).end()
            if clean[pos] == "}":
                break
            key, pos = decoder.raw_decode(clean, pos)
            pos = re.compile(r"\s*").match(clean, pos).end() + 1
            pos = re.compile(r"\s*").match(clean, pos).end()
            start = pos
            value, pos = decoder.raw_decode(clean, pos)
            if key == "theme":
                spans.append((start, pos, value))
            pos = re.compile(r"\s*").match(clean, pos).end()
            if clean[pos] == ",":
                pos += 1
        if len(spans) != 1 or spans[0][2] not in THEMES.values():
            raise ValueError("Terminal theme is not uniquely managed")
    except (IndexError, json.JSONDecodeError) as error:
        raise ValueError("Invalid Terminal settings") from error
    start, end, _ = spans[0]
    result = (text[:start] + json.dumps(THEMES[mode]) + text[end:]).encode("utf-8")
    if bom:
        result = b"\xef\xbb\xbf" + result
    if result == original:
        return
    fd, name = tempfile.mkstemp(prefix=".bootstrap-theme-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(result)
        if path.read_bytes() != original:
            raise ValueError("Terminal settings changed during appearance update")
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def state_path():
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "dotfiles/appearance"


def read_mode(path):
    try:
        return "light" if path.read_text(encoding="utf-8").strip() == "light" else "dark"
    except FileNotFoundError:
        return "dark"


def toggle(path, settings):
    if len(settings) > 1:
        raise ValueError("Multiple Windows Terminal settings files require manual selection")
    path.parent.mkdir(parents=True, exist_ok=True)
    with (path.parent / "appearance.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous = read_mode(path)
        mode = "dark" if previous == "light" else "light"
        fd, name = tempfile.mkstemp(prefix=".appearance-", dir=path.parent)
        changed = False
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as output:
                output.write(mode + "\n")
            for settings_path in settings:
                set_terminal_theme(settings_path, mode)
                changed = True
            os.replace(name, path)
        except BaseException:
            if changed:
                set_terminal_theme(settings[0], previous)
            raise
        finally:
            Path(name).unlink(missing_ok=True)
    return mode


def main():
    if sys.argv[1:] == ["mode"]:
        print(read_mode(state_path()))
        return
    if sys.argv[1:] != ["toggle"]:
        raise ValueError("Expected mode or toggle")
    settings = []
    result = subprocess.run(["cmd.exe", "/c", "echo", "%LOCALAPPDATA%"], capture_output=True, text=True, timeout=5, check=False)
    if result.returncode == 0 and result.stdout.strip():
        path = subprocess.run(["wslpath", "-u", result.stdout.strip()], capture_output=True, text=True,
                              timeout=5, check=True).stdout.strip()
        base = Path(path)
        settings = [p for p in (base / "Packages/Microsoft.WindowsTerminal_8wekyb3d8bbwe/LocalState/settings.json",
                                base / "Microsoft/Windows Terminal/settings.json") if p.is_file()]
    mode = toggle(state_path(), settings)
    root = Path(__file__).resolve().parent
    tmux = ["tmux"]
    subprocess.run(tmux + ["source-file", str(root / f"theme-{mode}.conf")],
                   capture_output=True, timeout=5, check=False)
    subprocess.run(["tmux", "-L", "wezterm", "source-file",
                    str(root.parent / "wezterm/tmux" / f"theme-{mode}.conf")],
                   capture_output=True, timeout=5, check=False)
    print(mode)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"appearance: {error}", file=sys.stderr)
        raise SystemExit(1) from None
