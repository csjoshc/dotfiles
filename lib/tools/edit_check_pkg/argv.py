from __future__ import annotations

import ast
import re
import shlex
from pathlib import Path

SCAN_OK = re.compile(r"scan-ok:\s*\S")
QUOTED_SPAN = re.compile(r"'[^']*'|\"[^\"]*\"")
SHELL_OPERATORS = {"&&", "||", ";", "|", ">", ">>", "<", "2>", "2>>", "&", "#", "(", ")"}
GIT_SCAN_SUBCOMMANDS = {"ls-files", "status"}
GIT_VALUE_OPTIONS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace"}


def _dotted_name(func: ast.expr) -> str:
    parts: list[str] = []
    node: ast.expr = func
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return ""


def _split_tokens(text: str) -> list[str | None] | None:
    try:
        return list(shlex.split(text))
    except ValueError:
        return None


def _literal_argv(node: ast.expr) -> list[str | None] | None:
    """The statically known argv tokens of node, None elements for unknown ones; None when unknowable."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return _split_tokens(node.value)  # a shell-form call (os.system and kin) carries one string
    if isinstance(node, (ast.List, ast.Tuple)):
        tokens: list[str | None] = []
        for elt in node.elts:
            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                tokens.append(elt.value)
                continue
            nested = _literal_argv(elt) if isinstance(elt, ast.Call) else None
            tokens += nested if nested is not None else [None]
        return tokens
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "split" \
            and isinstance(node.func.value, ast.Constant) and isinstance(node.func.value.value, str):
        text = node.func.value.value
        split: list[str | None] = []
        if not node.args:
            split += text.split()
        elif len(node.args) == 1 and isinstance(node.args[0], ast.Constant) \
                and isinstance(node.args[0].value, str):
            split += text.split(node.args[0].value)
        else:
            return None
        return split
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _literal_argv(node.left), _literal_argv(node.right)
        return left + right if left is not None and right is not None else None
    return None


ENV_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")


def _substitution_rest(candidate: str) -> str | None:
    """What follows a '$(' or '`' opener in candidate, None when it is not a bare opener.

    A token holding a space or a closing paren is a whole argv element (echo's
    argument), not the opener a shell string was split at.
    """
    if candidate.startswith("$("):
        rest = candidate[2:]
    elif candidate.startswith("`"):
        rest = candidate[1:]
    else:
        return None
    return None if ")" in rest or any(ch.isspace() for ch in rest) else rest


def _is_env_prefix(tok: str, after_env: bool) -> bool:
    """An env option or assignment between `env` and the command it runs."""
    return after_env and (tok.startswith("-") or ENV_ASSIGNMENT.match(tok) is not None)


def _prefix_after_env(tok: str, name: str, after_env: bool) -> bool | None:
    """The after-env state when tok is consumed as a command prefix, else None (it is the command)."""
    if _is_env_prefix(tok, after_env):
        return True
    if name in ("env", "command"):
        return True
    if ENV_ASSIGNMENT.match(tok):
        return after_env
    return None


def _command_git_index(tokens: list[str | None]) -> int | None:
    """Index of the first git token in command position, or None.

    Command position is the start of the argv, after a shell operator or a command
    substitution, or after an env assignment / env / command prefix at the start of
    a command. A git token anywhere else is an argument (echo git status), not the
    command. An unknown token spends the command position, so an unknowable argv
    is never refused for a later token.
    """
    at_command = True
    after_env = False
    for index, tok in enumerate(tokens):
        if tok is None:
            at_command = False
            after_env = False
            continue
        candidate = tok.strip("'\"")
        if (rest := _substitution_rest(candidate)) is not None:
            at_command = True
            after_env = False
            if Path(rest.strip("'\"")).name == "git":
                return index
            continue
        if tok in SHELL_OPERATORS:
            at_command = True
            after_env = False
            continue
        if not at_command:
            if tok.endswith(";"):
                at_command = True
            continue
        name = Path(candidate).name
        if name == "git":
            return index
        prefix = _prefix_after_env(tok, name, after_env)
        if prefix is not None:
            after_env = prefix
            continue
        at_command = tok.endswith(";")
    return None


def _bare_git_subcommand(tokens: list[str | None]) -> str | None:
    """The ls-files/status subcommand in tokens when no pathspec follows it, else None.

    Only a git token in command position counts (see _command_git_index).
    A pathspec is a non-option argument after the subcommand, or any argument after a `--` separator.
    An unknown token counts as a possible pathspec, so an unknowable argv is never refused.
    """
    index = _command_git_index(tokens)
    if index is None:
        return None
    subcommand, rest = _git_scan_rest(tokens, index + 1)
    if subcommand is None or _has_pathspec(_scoped_tokens(rest)):
        return None
    return subcommand


def _git_scan_rest(tokens: list[str | None], start: int) -> tuple[str | None, list[str | None]]:
    """The scan subcommand at or after start and what follows it; (None, []) for any other subcommand."""
    i = start
    while i < len(tokens):
        tok = tokens[i]
        if tok is None:
            return None, []
        cleaned = tok.rstrip(");")
        if cleaned in GIT_SCAN_SUBCOMMANDS:
            return cleaned, tokens[i + 1:]
        if cleaned in GIT_VALUE_OPTIONS:
            i += 2
            continue
        if tok.startswith("-"):
            i += 1
            continue
        return None, []  # some other subcommand; this check only names the two scan forms
    return None, []


def _scoped_tokens(rest: list[str | None]) -> list[str | None]:
    """Tokens after the subcommand, cut at the first shell operator (a string argv may carry one)."""
    scoped: list[str | None] = []
    for tok in rest:
        if tok in SHELL_OPERATORS:
            break
        scoped.append(tok)
    return scoped


def _has_pathspec(scoped: list[str | None]) -> bool:
    if "--" in scoped:
        return any(tok is not None for tok in scoped[scoped.index("--") + 1:])
    return any(tok is None or not tok.startswith("-") for tok in scoped)
