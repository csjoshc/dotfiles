from __future__ import annotations

import ast
import io
import shlex
import tokenize
from pathlib import Path
from typing import NamedTuple

from .argv import QUOTED_SPAN, SCAN_OK, _bare_git_subcommand, _dotted_name, _literal_argv
from .header import Finding
from .process import ASYNCIO_ATTRS, OS_PROCESS_ATTRS, PROCESS_CALLS, SUBPROCESS_ATTRS, pytest_file


class ScanAliases(NamedTuple):
    """Local names for the scan calls: walk/glob functions, module aliases, process callables."""

    walk_names: set[str]
    glob_names: set[str]
    os_names: set[str]
    subprocess_names: set[str]
    asyncio_names: set[str]
    process_names: set[str]
    exec_names: set[str]
    listdir_names: set[str]
    scandir_names: set[str]


def _scan_aliases(tree: ast.Module) -> ScanAliases:
    """Local names bound to os.walk, glob functions, the os/subprocess/asyncio modules, and process callables.

    The last two sets are bare names from from-imports: every process callable, and the
    subset bound to asyncio.create_subprocess_exec, whose argv is its varargs. The two after
    those are the bare from-imported os.listdir and os.scandir names.
    """
    walk_names: set[str] = set()
    glob_names: set[str] = set()
    os_names: set[str] = set()
    subprocess_names: set[str] = set()
    asyncio_names: set[str] = set()
    process_names: set[str] = set()
    exec_names: set[str] = set()
    listdir_names: set[str] = set()
    scandir_names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "os":
            walk_names |= {alias.asname or alias.name for alias in node.names if alias.name == "walk"}
            listdir_names |= {alias.asname or alias.name for alias in node.names if alias.name == "listdir"}
            scandir_names |= {alias.asname or alias.name for alias in node.names if alias.name == "scandir"}
            process_names |= {alias.asname or alias.name for alias in node.names if alias.name in OS_PROCESS_ATTRS}
        elif isinstance(node, ast.ImportFrom) and node.module == "glob":
            glob_names |= {alias.asname or alias.name for alias in node.names
                           if alias.name in ("glob", "iglob")}
        elif isinstance(node, ast.ImportFrom) and node.module == "subprocess":
            process_names |= {alias.asname or alias.name for alias in node.names if alias.name in SUBPROCESS_ATTRS}
        elif isinstance(node, ast.ImportFrom) and node.module == "asyncio":
            process_names |= {alias.asname or alias.name for alias in node.names if alias.name in ASYNCIO_ATTRS}
            exec_names |= {alias.asname or alias.name for alias in node.names
                           if alias.name == "create_subprocess_exec"}
        elif isinstance(node, ast.Import):
            os_names |= {alias.asname or alias.name for alias in node.names if alias.name == "os"}
            subprocess_names |= {alias.asname or alias.name for alias in node.names if alias.name == "subprocess"}
            asyncio_names |= {alias.asname or alias.name for alias in node.names if alias.name == "asyncio"}
    return ScanAliases(walk_names, glob_names, os_names, subprocess_names, asyncio_names, process_names,
                       exec_names, listdir_names, scandir_names)


def _is_process_call(func: ast.expr, subprocess_names: set[str], os_names: set[str],
                     asyncio_names: set[str], process_names: set[str]) -> bool:
    """A process launch by literal dotted name, a module alias, or a from-imported callable."""
    if _dotted_name(func) in PROCESS_CALLS:
        return True
    if isinstance(func, ast.Name):
        return func.id in process_names
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        if func.value.id in subprocess_names:
            return func.attr in SUBPROCESS_ATTRS
        if func.value.id in os_names:
            return func.attr in OS_PROCESS_ATTRS
        if func.value.id in asyncio_names:
            return func.attr in ASYNCIO_ATTRS
    return False


def _is_exec_call(func: ast.expr, asyncio_names: set[str], exec_names: set[str]) -> bool:
    """create_subprocess_exec by any of its spellings; its argv arrives as varargs."""
    if _dotted_name(func) == "asyncio.create_subprocess_exec":
        return True
    if isinstance(func, ast.Name):
        return func.id in exec_names
    return isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) \
        and func.value.id in asyncio_names and func.attr == "create_subprocess_exec"


def _vararg_tokens(node: ast.Call) -> list[str | None]:
    """The statically known tokens of an exec call's varargs; None for an unknown argument."""
    tokens: list[str | None] = []
    for arg in node.args:
        literal = _literal_argv(arg)
        if literal is None:
            tokens.append(None)
        else:
            tokens += literal
    return tokens


def _process_scan_message(node: ast.Call, is_exec: bool) -> str | None:
    """The bare-git message for a process call, or None when its argv is no bare scan."""
    tokens: list[str | None] | None
    if is_exec:
        # create_subprocess_exec takes the argv as varargs, not one list.
        tokens = _vararg_tokens(node)
    else:
        argv_node = node.args[0] if node.args else next(
            (kw.value for kw in node.keywords if kw.arg in ("args", "command")), None)
        tokens = _literal_argv(argv_node) if argv_node is not None else None
    subcommand = _bare_git_subcommand(tokens) if tokens is not None else None
    if subcommand is None:
        return None
    return (f"bare `git {subcommand}` with no pathspec scans the whole tree; add a pathspec, "
            "or add a scan-ok: <reason> comment for a deliberate whole-tree scan")


def _enumerating_test_file(rel: Path) -> bool:
    """A Python test file for the repo-rooted enumeration scan: any file under tests/,
    harness/tests/, lib/tests/, bin/tests/, llm/tests/, git/tests/, zsh/tests/ or
    wezterm/tests/, and a pytest-named file (test_*.py or *_test.py) under skills/."""
    if rel.suffix != ".py":
        return False
    parts = rel.parts
    if parts[:1] == ("tests",) or parts[:2] in (("harness", "tests"), ("lib", "tests"), ("bin", "tests"),
                                                ("llm", "tests"), ("git", "tests"), ("zsh", "tests"), ("wezterm", "tests")):
        return True
    return bool(parts[:1] == ("skills",)) and pytest_file(rel)


def _is_file_path_call(node: ast.Call) -> bool:
    """`Path(__file__)` by any spelling: a bare Path or an attribute ending in Path."""
    func = node.func
    named = isinstance(func, ast.Name) and func.id == "Path" \
        or isinstance(func, ast.Attribute) and func.attr == "Path"
    return named and any(isinstance(arg, ast.Name) and arg.id == "__file__" for arg in node.args)


def _repo_rooted(expr: ast.expr, names: set[str]) -> bool:
    """Whether an expression is built on the checkout, by the same convention coupling uses:
    an ALL-CAPS name (REPO, ROOT, SKILLS_ROOT) names the checkout, a lowercase name is a home,
    a tmp_path or a fixture repo. A `Path(__file__)` chain is the checkout too, as is a name
    this file assigns from any of those (collected whole-file, like the import aliases)."""
    if isinstance(expr, ast.Name):
        # __file__ is this checkout's own path, whatever a helper does with it.
        return expr.id == "__file__" or expr.id in names or expr.id.isupper()
    if isinstance(expr, ast.Attribute):
        return expr.attr.isupper() or _repo_rooted(expr.value, names)
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, (ast.Div, ast.Add)):
        return _repo_rooted(expr.left, names) or _repo_rooted(expr.right, names)
    if isinstance(expr, ast.Subscript):
        return _repo_rooted(expr.value, names)
    if isinstance(expr, ast.Call):
        if _is_file_path_call(expr):
            return True
        if isinstance(expr.func, ast.Attribute) and _repo_rooted(expr.func.value, names):
            return True
        return any(_repo_rooted(arg, names) for arg in expr.args)
    return False


def _repo_rooted_names(tree: ast.Module) -> set[str]:
    """Names assigned in this file from a repo-rooted expression, to a fixpoint so a chain
    (`TESTS = ROOT / "tests"; HERE = TESTS / "repo"`) resolves; scope-blind, like the aliases."""
    bound: list[tuple[str, ast.expr]] = []
    for node in ast.walk(tree):
        targets: list[ast.expr] = []
        value: ast.expr | None = None
        if isinstance(node, ast.Assign):
            targets, value = list(node.targets), node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        if value is not None:
            bound += [(target.id, value) for target in targets if isinstance(target, ast.Name)]
    names: set[str] = set()
    grew = True
    while grew:
        grew = False
        for name, value in bound:
            if name not in names and _repo_rooted(value, names):
                names.add(name)
                grew = True
    return names


def _rooted_idiom(node: ast.Call, func: ast.expr, attr: str, rooted_names: set[str],
                  aliases: ScanAliases) -> str | None:
    """The repo-rooted enumeration idiom in a call, or None: `iterdir` on a rooted receiver,
    os.listdir/os.scandir (or their from-imports) on a rooted argument, and a single-level
    glob on a rooted receiver, pattern or `root_dir=`, module-qualified `glob.glob(pattern)`
    included. Keyword arguments (`pathname=`, `path=`, `root_dir=`) are judged like positional
    ones. A receiver name is rooted by either of two paths: it is ALL-CAPS (`isupper()`, the
    REPO/ROOT convention), or the whole-file assignment fixpoint binds it to a rooted value
    somewhere in the file. Fixture receivers (tmp_path and kin) are lowercase, so neither path
    roots them - unless a fixture receiver is itself ALL-CAPS or shares a name with a rooted
    assignment elsewhere in the file, in which case it fires too; the escape is a scan-ok:
    <reason> comment on the line. Accepted gaps, by construction: a callable obtained by
    getattr (no Attribute/Name call form), a bare `Path('.')` receiver or a lowercase name
    assigned only `Path('.')` (assigning it to an ALL-CAPS name does fire, by `isupper()`), an
    f-string pattern (JoinedStr is not rooted), and `os.listdir()` with no argument (no
    receiver expression to judge). A `**` glob is the caller's recursive branch, checked
    before this is consulted for its message."""
    if isinstance(func, ast.Attribute) and attr == "iterdir" and _repo_rooted(func.value, rooted_names):
        return "iterdir"
    pattern = node.args[0] if node.args else next(
        (kw.value for kw in node.keywords if kw.arg in ("pathname", "path")), None)
    root_dir = next((kw.value for kw in node.keywords if kw.arg == "root_dir"), None)
    rooted_pattern = pattern is not None and _repo_rooted(pattern, rooted_names)
    rooted_root_dir = root_dir is not None and _repo_rooted(root_dir, rooted_names)
    if isinstance(func, ast.Name) and func.id in aliases.glob_names:
        if rooted_pattern or rooted_root_dir:
            return "glob"
    if isinstance(func, ast.Attribute) and attr in ("glob", "iglob") and (
            _repo_rooted(func.value, rooted_names) or rooted_pattern or rooted_root_dir):
        return "glob"
    if rooted_pattern:
        dotted = _dotted_name(func)
        for idiom, bare in (("listdir", aliases.listdir_names), ("scandir", aliases.scandir_names)):
            if (isinstance(func, ast.Name) and func.id in bare) \
                    or dotted in {f"{name}.{idiom}" for name in aliases.os_names}:
                return idiom
    return None


def _python_scan_findings(rel: Path, source: str, tree: ast.Module) -> list[Finding]:
    try:
        explained = {
            token.start[0] for token in tokenize.generate_tokens(io.StringIO(source).readline)
            if token.type == tokenize.COMMENT and SCAN_OK.search(token.string)
        }
    except (tokenize.TokenError, IndentationError, SyntaxError):
        explained = set()
    aliases = _scan_aliases(tree)
    (walk_names, glob_names, os_names, subprocess_names, asyncio_names, process_names, exec_names,
     listdir_names, scandir_names) = aliases
    enumerating = _enumerating_test_file(rel)
    rooted_names = _repo_rooted_names(tree) if enumerating else set()
    found: list[Finding] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) \
                or not explained.isdisjoint(range(node.lineno, (node.end_lineno or node.lineno) + 1)):
            continue
        func = node.func
        attr = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""
        is_walk = (isinstance(func, ast.Name) and func.id in walk_names) \
            or _dotted_name(func) in {f"{name}.walk" for name in os_names}
        # Any receiver: a variable holding a Path is the common spelling, and a '**'
        # pattern on some other object's glob method still scans recursively.
        is_glob = (isinstance(func, ast.Name) and func.id in glob_names) \
            or (isinstance(func, ast.Attribute) and attr in ("glob", "iglob"))
        is_process = _is_process_call(func, subprocess_names, os_names, asyncio_names, process_names)
        is_exec = _is_exec_call(func, asyncio_names, exec_names)
        rooted_idiom = _rooted_idiom(node, func, attr, rooted_names, aliases) if enumerating else None
        message: str | None = None
        if is_walk:
            message = ("whole-tree `os.walk` scan; narrow the walk to the subtree you need, "
                       "or add a scan-ok: <reason> comment for a deliberate whole-tree scan")
        elif attr == "rglob":
            message = ("whole-tree `rglob` scan; narrow the walk to the subtree you need, "
                       "or add a scan-ok: <reason> comment for a deliberate whole-tree scan")
        elif is_glob and any(isinstance(arg, ast.Constant) and isinstance(arg.value, str) and "**" in arg.value
                             for arg in [*node.args, *(kw.value for kw in node.keywords)]):
            message = ("recursive `**` glob scan; narrow the glob to the subtree you need, "
                       "or add a scan-ok: <reason> comment for a deliberate whole-tree scan")
        elif rooted_idiom:
            message = (f"repo-rooted `{rooted_idiom}` enumeration in a test; name the files to read instead, "
                       "or add a scan-ok: <reason> comment for a deliberate whole-tree scan")
        elif is_process:
            message = _process_scan_message(node, is_exec)
        if message is not None:
            found.append(Finding(rel.as_posix(), node.lineno, "SCAN", message))
    return sorted(found, key=lambda finding: finding.line)


def _shell_scan_findings(rel: Path, source: str) -> list[Finding]:
    found: list[Finding] = []
    for lineno, line in enumerate(source.splitlines(), 1):
        stripped = line.strip()
        # Quoted spans are arguments, not comments: only an unquoted scan-ok explains the line.
        if not stripped or stripped.startswith("#") or SCAN_OK.search(QUOTED_SPAN.sub("", line)):
            continue
        prepared = line.replace("$(", " $( ").replace("`", " ` ")
        try:
            raw = shlex.split(prepared, comments=True)
        except ValueError:
            raw = prepared.split()
        # Keep a trailing ';' (or a lone one) as its own token: stripping it everywhere
        # would hide the command that follows it, which is in command position.
        tokens: list[str | None] = []
        for tok in raw:
            core = tok.rstrip(");")
            if core.endswith(("&&", "||")):
                tokens += [piece for piece in (core[:-2], core[-2:]) if piece]
                continue
            if core:
                tokens.append(core)
            if ";" in tok[len(core):]:
                tokens.append(";")
        subcommand = _bare_git_subcommand(tokens)
        if subcommand is not None:
            found.append(Finding(rel.as_posix(), lineno, "SCAN",
                                 f"bare `git {subcommand}` with no pathspec scans the whole tree; "
                                 "add a pathspec, or add a scan-ok: <reason> comment "
                                 "for a deliberate whole-tree scan"))
    return found


def scan_findings(rel: Path, source: str) -> list[Finding]:
    """Flag bare whole-tree scans: Python by AST call, shell by line. Mirrors process_findings."""
    if rel.suffix == ".py":
        try:
            tree = ast.parse(source)
        except SyntaxError:
            return []  # The Python syntax check owns parse errors.
        return _python_scan_findings(rel, source, tree)
    if rel.suffix in (".sh", ".bash", ""):
        return _shell_scan_findings(rel, source)
    return []


def edited_scan_findings(root: Path, rel: Path) -> list[Finding]:
    return scan_findings(rel, (root / rel).read_text(encoding="utf-8"))
