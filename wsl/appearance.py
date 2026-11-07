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
            pos = re.compile(r"\s*").match(clean, pos).end()  # type: ignore[union-attr]  # \s* always matches
            if clean[pos] == "}":
                break
            key, pos = decoder.raw_decode(clean, pos)
            pos = re.compile(r"\s*").match(clean, pos).end() + 1  # type: ignore[union-attr]  # \s* always matches
            pos = re.compile(r"\s*").match(clean, pos).end()  # type: ignore[union-attr]  # \s* always matches
            start = pos
            value, pos = decoder.raw_decode(clean, pos)
            if key == "theme":
                spans.append((start, pos, value))
            pos = re.compile(r"\s*").match(clean, pos).end()  # type: ignore[union-attr]  # \s* always matches
            if clean[pos] == ",":
                pos += 1
        if len(spans) != 1 or spans[0][2] not in THEMES.values():
            raise ValueError("Terminal theme is not uniquely managed")
    except (IndexError, json.JSONDecodeError) as error:
        raise ValueError("Invalid Terminal settings") from error
    start, end, original_theme = spans[0]
    original_mode = next(name for name, theme in THEMES.items() if theme == original_theme)
    result = (text[:start] + json.dumps(THEMES[mode]) + text[end:]).encode("utf-8")
    if bom:
        result = b"\xef\xbb\xbf" + result
    if result == original:
        return original_mode
    fd, name = tempfile.mkstemp(prefix=".bootstrap-theme-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(result)
        if path.read_bytes() != original:
            raise ValueError("Terminal settings changed during appearance update")
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)
    return original_mode


def state_path():
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "dotfiles/appearance"


def read_mode(path):
    try:
        return "light" if path.read_text(encoding="utf-8").strip() == "light" else "dark"
    except FileNotFoundError:
        return "dark"


def toggle(path, settings):
    path.parent.mkdir(parents=True, exist_ok=True)
    with (path.parent / "appearance.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous = read_mode(path)
        mode = "dark" if previous == "light" else "light"
        fd, name = tempfile.mkstemp(prefix=".appearance-", dir=path.parent)
        changed = []
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as output:
                output.write(mode + "\n")
            for settings_path in settings:
                original_mode = set_terminal_theme(settings_path, mode)
                changed.append((settings_path, original_mode))
            os.replace(name, path)
        except BaseException:
            for settings_path, original_mode in reversed(changed):
                set_terminal_theme(settings_path, original_mode)
            raise
        finally:
            Path(name).unlink(missing_ok=True)
    return mode


def repaint_tmux(command):
    def query(*args):
        return subprocess.run(command + list(args), capture_output=True, text=True, timeout=5, check=False).stdout.strip()

    for row in set(query("list-panes", "-a", "-F", "#{pane_id} #{@bootstrap_agent}").splitlines()):
        fields = row.split()
        if len(fields) != 2 or fields[1] not in ("waiting", "done", "error"):
            continue
        pane, kind = fields
        if not query("show-options", "-pqv", "-t", pane, "window-active-style"):
            continue
        tint = query("show-options", "-gqv", "@th_tint_" + kind)
        if not tint:
            continue
        dim = query("show-options", "-gwv", "window-style")
        subprocess.run(command + ["set-option", "-p", "-t", pane, "window-style", dim + ",bg=" + tint],
                       capture_output=True, timeout=5, check=True)
        subprocess.run(command + ["set-option", "-p", "-t", pane, "window-active-style", "bg=" + tint],
                       capture_output=True, timeout=5, check=True)


def sync_wezterm(mode, server=None):
    if mode not in THEMES:
        raise ValueError("Invalid appearance")
    root = Path(__file__).resolve().parent
    wezterm_tmux = ["tmux", "-L", server or os.environ.get("WEZTERM_TMUX_SERVER") or "wezterm"]
    result = subprocess.run(wezterm_tmux + ["source-file", str(root.parent / "wezterm/tmux" / f"theme-{mode}.conf")],
                            capture_output=True, timeout=5, check=False)
    if result.returncode == 0:
        repaint_tmux(wezterm_tmux)


def apply_wsl_tmux(mode):
    root = Path(__file__).resolve().parent
    subprocess.run(["tmux", "source-file", str(root / f"theme-{mode}.conf")],
                   capture_output=True, timeout=5, check=False)


def toggle_system():
    settings = []
    result = subprocess.run(["cmd.exe", "/c", "echo", "%LOCALAPPDATA%"], capture_output=True, text=True, timeout=5, check=False)
    if result.returncode == 0 and result.stdout.strip():
        path = subprocess.run(["wslpath", "-u", result.stdout.strip()], capture_output=True, text=True,
                              timeout=5, check=True).stdout.strip()
        base = Path(path)
        settings = [p for p in (base / "Packages/Microsoft.WindowsTerminal_8wekyb3d8bbwe/LocalState/settings.json",
                                base / "Microsoft/Windows Terminal/settings.json") if p.is_file()]
    return toggle(state_path(), settings)

def main():
    if sys.argv[1:] != ["toggle"]:
        raise ValueError("Expected toggle")
    mode = toggle_system()
    apply_wsl_tmux(mode)
    sync_wezterm(mode)
    print(mode)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"appearance: {error}", file=sys.stderr)
        raise SystemExit(1) from None
