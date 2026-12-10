from __future__ import annotations

import configparser
import json
import subprocess
import tomllib
from fnmatch import fnmatchcase
from pathlib import Path

from .header import BUG_CLASS, LUAC_LINE, MYPY_LINE, TOOL_TIMEOUT, Finding, ToolFailed
from .paths import _index_text


def run_tool(cmd: list[str], root: Path, ok: tuple[int, ...],
             stdin: str | None = None) -> subprocess.CompletedProcess[str] | None:
    """The tool's result, None when it is not installed, ToolFailed on a crash or timeout."""
    name = cmd[0]
    try:
        proc = subprocess.run(cmd, cwd=root, input=stdin, capture_output=True, text=True, timeout=TOOL_TIMEOUT,
                              check=False)
    except FileNotFoundError:
        return None
    except subprocess.TimeoutExpired:
        raise ToolFailed(f"edit-check: {name} timed out after {TOOL_TIMEOUT:g} s") from None
    except OSError as exc:
        raise ToolFailed(f"edit-check: {name} failed ({exc.strerror})") from None
    if proc.returncode not in ok:
        raise _failed(name, proc)
    return proc


def _failed(name: str, proc: subprocess.CompletedProcess[str]) -> ToolFailed:
    return ToolFailed(f"edit-check: {name} failed (exit {proc.returncode})")


def has_config(root: Path, rel: Path, tool: str, files: tuple[str, ...], setup_cfg: bool = False) -> bool:
    """One of files, pyproject [tool.<tool>] or (setup_cfg) setup.cfg [<tool>], between file and root."""
    for folder in (root / rel.parent, *(root / p for p in rel.parent.parents)):
        if any((folder / name).is_file() for name in files):
            return True
        try:
            section = tomllib.loads((folder / "pyproject.toml").read_text()).get("tool")
        except (OSError, ValueError):  # missing, unreadable or not TOML: the tool would skip it too
            section = None
        if isinstance(section, dict) and tool in section:
            return True
        if setup_cfg and (folder / "setup.cfg").is_file():
            parser = configparser.ConfigParser(interpolation=None)
            try:
                parser.read(folder / "setup.cfg")
            except (UnicodeDecodeError, configparser.Error):  # read() itself skips unreadable files
                continue
            if parser.has_section(tool):
                return True
    return False


def _ruff(args: list[str], root: Path, rel: Path, source: str | None = None,
          require_ruff: bool = False) -> list[Finding]:
    """ruff check's findings for rel; source, when given, is linted in place of the file on disk.

    require_ruff turns a missing ruff into a failure instead of no findings (the staged ratchet).
    """
    cmd = ["ruff", "check", "--output-format", "json", "--no-fix", "--force-exclude", *args]
    cmd += [rel.as_posix()] if source is None else ["--stdin-filename", rel.as_posix(), "-"]
    proc = run_tool(cmd, root, ok=(0, 1), stdin=source)
    if proc is None:
        if require_ruff:
            raise ToolFailed("edit-check: ruff is missing; the staged ratchet cannot run without it")
        return []
    try:
        return [Finding(rel.as_posix(), int(item["location"]["row"]), str(item.get("code") or ""),
                        str(item["message"])) for item in json.loads(proc.stdout)]
    except (ValueError, KeyError, TypeError):
        raise _failed("ruff", proc) from None


def ruff_findings(root: Path, rel: Path) -> list[Finding]:
    # --ignore adds to the config's ignores; --extend-ignore is hidden in ruff 0.17 and may go away.
    args = ["--ignore", "F401"]
    if not has_config(root, rel, "ruff", ("ruff.toml", ".ruff.toml")):
        # --no-cache: an isolated run would leave .ruff_cache/ in a repo that never chose ruff.
        args += ["--isolated", "--no-cache", "--select", BUG_CLASS]
    return _ruff(args, root, rel)


def _staged_config_drift(root: Path, rel: Path) -> None:
    """Refuse when a ruff config the staged run would discover differs from the index.

    Ruff reads its config from disk, so an unstaged edit there (dropping a rule from
    ruff-select, say) must not change what the staged lint enforces. The root configs
    are always compared; a nested one only when the working tree has such a file.
    """
    folders = [root]
    folder = root
    for part in rel.parent.parts:
        folder /= part
        folders.append(folder)
    for folder in folders:
        for name in ("pyproject.toml", "ruff.toml", ".ruff.toml"):
            config = folder / name
            if folder != root and not config.is_file():
                continue
            relname = config.relative_to(root).as_posix()
            try:
                worktree_text: str | None = config.read_text()
            except (OSError, UnicodeDecodeError):
                worktree_text = None
            if _index_text(root, relname) != worktree_text:
                raise ToolFailed(f"edit-check: {relname} differs between the index and the working tree; "
                                 "stage it or restore it so the staged ratchet reads the committed config")


def ratchet_rules(root: Path, rel: Path, staged: bool = False) -> list[str]:
    """[tool.edit_check] ruff-select from the root pyproject; [] without the table or when exclude matches rel.

    Staged mode reads the pyproject from the index, not the working tree, so an
    unstaged config edit cannot weaken the rules a staged lint runs under.
    """
    try:
        text = _index_text(root, "pyproject.toml") if staged else (root / "pyproject.toml").read_text()
    except OSError:
        return []
    except UnicodeDecodeError as exc:
        raise ToolFailed(f"edit-check: pyproject.toml does not parse ({exc})") from None
    if text is None:
        return []
    try:
        table = tomllib.loads(text).get("tool", {}).get("edit_check")
    except ValueError as exc:  # read as no table, a pyproject that does not parse would turn the ratchet off
        raise ToolFailed(f"edit-check: pyproject.toml does not parse ({exc})") from None
    if table is None:
        return []
    if not isinstance(table, dict):
        raise ToolFailed("edit-check: [tool.edit_check] must be a table")
    select, exclude = table.get("ruff-select", []), table.get("exclude", [])
    if not all(isinstance(v, list) and all(isinstance(s, str) for s in v) for v in (select, exclude)):
        raise ToolFailed("edit-check: [tool.edit_check] ruff-select and exclude must be lists of strings")
    path = rel.as_posix()
    # fnmatch has no `**`; letting `**/` match zero folders keeps a root conftest.py under `**/conftest.py`.
    if any(fnmatchcase(path, glob) or (glob.startswith("**/") and fnmatchcase(path, glob[3:]))
           for glob in exclude):
        return []
    return select


def ratchet_findings(root: Path, rel: Path, source: str | None = None,
                     require_ruff: bool = False, staged: bool = False) -> list[Finding]:
    """Findings for the repo's ratchet rules only; source as in _ruff."""
    rules = ratchet_rules(root, rel, staged=staged)
    if not rules:
        return []
    if staged:
        _staged_config_drift(root, rel)
    # --extend-select, not --select: under --select, RUF100 flags every noqa for a base rule as non-enabled.
    found = _ruff(["--extend-select", ",".join(rules)], root, rel, source, require_ruff=require_ruff)
    return [f for f in found if f.code.startswith(tuple(rules))]


def mypy_findings(root: Path, rel: Path) -> list[Finding]:
    if not has_config(root, rel, "mypy", ("mypy.ini", ".mypy.ini"), setup_cfg=True):
        return []
    # --no-pretty: a repo's `pretty = true` wraps messages across lines the parser reads one at a time.
    cmd = ["mypy", "--follow-imports=silent", "--no-error-summary", "--show-column-numbers", "--no-pretty",
           rel.as_posix()]
    proc = run_tool(cmd, root, ok=(0, 1))  # 2 is a crash or a bad config
    if proc is None:
        return []
    found = []
    for line in proc.stdout.splitlines():
        match = MYPY_LINE.fullmatch(line)
        if match and Path(match[1]) == rel:  # notes and other modules' errors are not this edit's
            found.append(Finding(rel.as_posix(), int(match[2]), match[4] or "mypy", match[3]))
    return found


def shellcheck_findings(root: Path, rel: Path) -> list[Finding]:
    # shellcheck finds the repo's .shellcheckrc itself, walking up from the file.
    # -x, as the commit hook has: a variable set for a sourced library is used there, not "unused".
    # With it shellcheck also reports the sourced files' own findings, which are not this file's lines.
    proc = run_tool(["shellcheck", "-S", "warning", "-x", "-f", "json1", rel.as_posix()], root, ok=(0, 1))
    if proc is None:
        return []
    try:
        return [Finding(rel.as_posix(), int(item["line"]), f"SC{item['code']}", str(item["message"]))
                for item in json.loads(proc.stdout)["comments"] if item["file"] == rel.as_posix()]
    except (ValueError, KeyError, TypeError):
        raise _failed("shellcheck", proc) from None


def luac_findings(root: Path, rel: Path) -> list[Finding]:
    proc = run_tool(["luac", "-p", rel.as_posix()], root, ok=(0, 1))
    if proc is None or proc.returncode == 0:
        return []
    match = LUAC_LINE.fullmatch(proc.stderr.strip())  # luac stops at the first syntax error
    if not match:
        raise _failed("luac", proc)
    return [Finding(rel.as_posix(), int(match[1]), "luac", match[2])]


def selene_findings(root: Path, rel: Path) -> list[Finding]:
    if not (root / "selene.toml").is_file():
        return []
    proc = run_tool(["selene", "--display-style", "json2", rel.as_posix()], root, ok=(0, 1))
    if proc is None:
        return []
    try:
        items = [json.loads(line) for line in proc.stdout.splitlines()]
        # A bad selene.toml exits 1 with only prose on stderr, so no Summary means it failed.
        if not any(item["type"] == "Summary" for item in items):
            raise ValueError
        return [Finding(rel.as_posix(), int(item["primary_label"]["span"]["start_line"]) + 1,  # 0-based
                        str(item["code"]), str(item["message"])) for item in items if item["type"] == "Diagnostic"]
    except (ValueError, KeyError, TypeError):
        raise _failed("selene", proc) from None
