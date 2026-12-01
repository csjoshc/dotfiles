#!/usr/bin/env python3
"""Reject staged functions whose cyclomatic complexity exceeds their prior score.

Python files are scored by Ruff C901; JS/JSX/MJS/CJS files are scored by a stdlib tokenizer.
With --max-lines N and --lines-path GLOB, also reject a staged file matching a glob that has more than
N lines and more than at HEAD: a file already over N may shrink or keep its length, never grow.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
from fnmatch import fnmatchcase
from typing import NamedTuple

JS_EXTENSIONS = (".js", ".jsx", ".mjs", ".cjs")
COMPLEXITY_LIMIT = 10
JS_OPS_3 = frozenset({"===", "!==", ">>>", "**=", "<<=", ">>=", "&&=", "||=", "??=", "..."})
JS_OPS_2 = frozenset({
    "=>", "&&", "||", "??", "?.", "==", "!=", "<=", ">=", "++", "--",
    "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<", ">>", "**",
})
EXPR_START_KEYWORDS = frozenset({
    "return", "case", "throw", "in", "instanceof", "typeof", "void",
    "delete", "new", "yield", "await", "of", "else", "do",
})
BRANCH_KEYWORDS = frozenset({"if", "for", "while", "case", "catch"})
BRANCH_OPS = frozenset({"&&", "||", "??", "&&=", "||=", "??=", "?"})
NON_METHOD_KEYWORDS = frozenset({
    "if", "for", "while", "switch", "catch", "with", "return", "throw", "new", "typeof",
    "void", "delete", "await", "yield", "else", "do", "try", "case", "default", "function",
    "class", "import", "export", "super",
})
METHOD_MODIFIERS = frozenset({"static", "async", "get", "set", "*"})
EXPR_CONT_OPS = frozenset({
    ".", "?.", "?", ":", "&&", "||", "??", "+", "-", "*", "/", "%", "**",
    "===", "!==", "==", "!=", "<", ">", "<=", ">=", "(", "[", "&", "|", "^", "<<", ">>", ">>>", "=>",
})
EXPR_CONT_KEYWORDS = frozenset({"in", "instanceof"})
MATCH_CLOSE = {"(": ")", "[": "]", "{": "}", "${": "}$", "{$": "}$"}


class _JsFunc(NamedTuple):
    name: str
    start: int
    body_start: int
    body_end: int


def _is_js(path: str) -> bool:
    return path.endswith(JS_EXTENSIONS)


def _supported(path: str) -> bool:
    return path.endswith(".py") or _is_js(path)


class _JsLexer:
    """Minimal JS/JSX lexer that strips comments/strings/regex/JSX-text while preserving expressions."""

    def __init__(self, source: str, jsx: bool) -> None:
        self.src = source
        self.n = len(source)
        self.i = 0
        self.line = 1
        self.jsx = jsx
        self.tokens: list[tuple[str, str, int]] = []
        self.modes: list[str] = ["js"]

    def _is_expr_start(self) -> bool:
        if not self.tokens:
            return True
        kind, text, _ = self.tokens[-1]
        if kind in ("num", "str", "re", "jsx"):
            return False
        if kind == "id":
            return text in EXPR_START_KEYWORDS
        return text not in (")", "]", "++", "--")

    def _starts_jsx_tag(self) -> bool:
        nxt = self.src[self.i + 1] if self.i + 1 < self.n else ""
        return nxt == ">" or nxt.isalpha() or nxt in "_$"

    def _skip_line_comment(self) -> None:
        end = self.src.find("\n", self.i)
        self.i = self.n if end == -1 else end

    def _skip_block_comment(self) -> None:
        end = self.src.find("*/", self.i + 2)
        chunk = self.src[self.i:] if end == -1 else self.src[self.i:end + 2]
        self.line += chunk.count("\n")
        self.i = self.n if end == -1 else end + 2

    def _skip_quoted(self, quote: str) -> int:
        start_line = self.line
        self.i += 1
        while self.i < self.n:
            ch = self.src[self.i]
            self.i += 1
            if ch == "\\" and self.i < self.n:
                if self.src[self.i] == "\n":
                    self.line += 1
                self.i += 1
            elif ch == quote:
                break
            elif ch == "\n":
                self.line += 1
        return start_line

    def _scan_regex(self) -> None:
        start_line = self.line
        self.i += 1
        in_class = False
        while self.i < self.n:
            ch = self.src[self.i]
            if ch == "\n":
                break
            self.i += 1
            if ch == "\\" and self.i < self.n:
                self.i += 1
            elif ch == "[":
                in_class = True
            elif ch == "]":
                in_class = False
            elif ch == "/" and not in_class:
                while self.i < self.n and self.src[self.i].isalpha():
                    self.i += 1
                break
        self.tokens.append(("re", "/", start_line))

    def _scan_template(self) -> None:
        start_line = self.line
        while self.i < self.n:
            ch = self.src[self.i]
            if ch == "\\" and self.i + 1 < self.n:
                if self.src[self.i + 1] == "\n":
                    self.line += 1
                self.i += 2
            elif ch == "`":
                self.i += 1
                self.tokens.append(("str", "`", start_line))
                return
            elif ch == "$" and self.i + 1 < self.n and self.src[self.i + 1] == "{":
                self.i += 2
                self.tokens.append(("str", "`", start_line))
                self.modes.append("tpl_expr")
                self.tokens.append(("op", "${", self.line))
                return
            else:
                if ch == "\n":
                    self.line += 1
                self.i += 1
        self.tokens.append(("str", "`", start_line))

    def _scan_jsx_open_tag(self) -> None:
        self.i += 1
        while self.i < self.n and (self.src[self.i].isalnum() or self.src[self.i] in "_$.:-"):
            self.i += 1
        self.modes.append("jsx_attr")

    def _step_jsx_attr(self) -> None:
        ch = self.src[self.i]
        if ch.isspace():
            if ch == "\n":
                self.line += 1
            self.i += 1
        elif self.src.startswith("//", self.i):
            self._skip_line_comment()
        elif self.src.startswith("/*", self.i):
            self._skip_block_comment()
        elif self.src.startswith("/>", self.i):
            self.i += 2
            self.modes.pop()
            if self.modes[-1] != "jsx_child":
                self.tokens.append(("jsx", "<>", self.line))
        elif ch == ">":
            self.i += 1
            self.modes[-1] = "jsx_child"
        elif ch in ("'", '"'):
            self._skip_quoted(ch)
        elif ch == "{":
            self.i += 1
            self.modes.append("jsx_expr")
            self.tokens.append(("op", "{$", self.line))
        else:
            self.i += 1

    def _step_jsx_child(self) -> None:
        ch = self.src[self.i]
        if ch == "{":
            self.i += 1
            self.modes.append("jsx_expr")
            self.tokens.append(("op", "{$", self.line))
        elif self.src.startswith("</", self.i):
            end = self.src.find(">", self.i + 2)
            chunk = self.src[self.i:] if end == -1 else self.src[self.i:end + 1]
            self.line += chunk.count("\n")
            self.i = self.n if end == -1 else end + 1
            self.modes.pop()
            if self.modes[-1] != "jsx_child":
                self.tokens.append(("jsx", "<>", self.line))
        elif ch == "<" and self._starts_jsx_tag():
            self._scan_jsx_open_tag()
        else:
            if ch == "\n":
                self.line += 1
            self.i += 1

    def _close_brace(self) -> None:
        self.i += 1
        mode = self.modes[-1]
        if mode == "code":
            self.modes.pop()
            self.tokens.append(("op", "}", self.line))
        elif mode == "jsx_expr":
            self.modes.pop()
            self.tokens.append(("op", "}$", self.line))
        elif mode == "tpl_expr":
            self.modes.pop()
            self.tokens.append(("op", "}$", self.line))
            self._scan_template()
        else:
            self.tokens.append(("op", "}", self.line))

    def _scan_op(self) -> None:
        three = self.src[self.i:self.i + 3]
        if three in JS_OPS_3:
            self.tokens.append(("op", three, self.line))
            self.i += 3
            return
        two = self.src[self.i:self.i + 2]
        if two in JS_OPS_2:
            self.tokens.append(("op", two, self.line))
            self.i += 2
            return
        self.tokens.append(("op", self.src[self.i], self.line))
        self.i += 1

    def _try_comment_or_literal(self, ch: str) -> bool:
        if self.src.startswith("//", self.i):
            self._skip_line_comment()
        elif self.src.startswith("/*", self.i):
            self._skip_block_comment()
        elif ch in ("'", '"'):
            line = self._skip_quoted(ch)
            self.tokens.append(("str", ch, line))
        elif ch == "`":
            self.i += 1
            self._scan_template()
        elif ch == "/" and self._is_expr_start():
            self._scan_regex()
        elif ch == "<" and self.jsx and self._is_expr_start() and self._starts_jsx_tag():
            self._scan_jsx_open_tag()
        else:
            return False
        return True

    def _step_js(self) -> None:
        ch = self.src[self.i]
        if ch.isspace():
            if ch == "\n":
                self.line += 1
            self.i += 1
        elif self._try_comment_or_literal(ch):
            return
        elif ch == "{":
            self.i += 1
            self.modes.append("code")
            self.tokens.append(("op", "{", self.line))
        elif ch == "}":
            self._close_brace()
        elif ch.isalpha() or ch in "_$":
            start = self.i
            while self.i < self.n and (self.src[self.i].isalnum() or self.src[self.i] in "_$"):
                self.i += 1
            self.tokens.append(("id", self.src[start:self.i], self.line))
        elif ch.isdigit():
            start = self.i
            while self.i < self.n and (self.src[self.i].isalnum() or self.src[self.i] in "._"):
                self.i += 1
            self.tokens.append(("num", self.src[start:self.i], self.line))
        else:
            self._scan_op()

    def tokenize(self) -> list[tuple[str, str, int]]:
        while self.i < self.n:
            mode = self.modes[-1]
            if mode == "jsx_attr":
                self._step_jsx_attr()
            elif mode == "jsx_child":
                self._step_jsx_child()
            else:
                self._step_js()
        return self.tokens


def _match_delim(tokens: list[tuple[str, str, int]], start: int, end: int) -> int:
    stack = [MATCH_CLOSE[tokens[start][1]]]
    i = start + 1
    while i < end and stack:
        text = tokens[i][1]
        if tokens[i][0] == "op" and text in MATCH_CLOSE:
            stack.append(MATCH_CLOSE[text])
        elif tokens[i][0] == "op" and text == stack[-1]:
            stack.pop()
            if not stack:
                return i
        i += 1
    return end - 1


def _can_end_expr(tok: tuple[str, str, int]) -> bool:
    kind, text, _ = tok
    if kind in ("num", "str", "re", "jsx"):
        return True
    if kind == "id":
        return text not in EXPR_START_KEYWORDS
    return text in (")", "]", "}", "}$", "++", "--")


def _can_continue_expr(tok: tuple[str, str, int]) -> bool:
    kind, text, _ = tok
    return (kind == "op" and text in EXPR_CONT_OPS) or (kind == "id" and text in EXPR_CONT_KEYWORDS)


def _arrow_expr_end(tokens: list[tuple[str, str, int]], start: int, end: int) -> int:
    i = start
    while i < end:
        kind, text, line = tokens[i]
        if kind == "op" and text in MATCH_CLOSE:
            i = _match_delim(tokens, i, end) + 1
            continue
        if kind == "op" and text in (";", ",", ")", "]", "}", "}$"):
            break
        if i > start and line > tokens[i - 1][2] and _can_end_expr(tokens[i - 1]) and not _can_continue_expr(tokens[i]):
            break
        i += 1
    return i


def _qualified(parent: str, name: str) -> str:
    return f"{parent}.{name}" if parent else name


def _assigned_name(tokens: list[tuple[str, str, int]], fn_start: int, scope_start: int) -> str | None:
    if fn_start >= scope_start + 2 and tokens[fn_start - 1][:2] == ("op", "=") and tokens[fn_start - 2][0] == "id":
        return tokens[fn_start - 2][1]
    if fn_start >= scope_start + 2 and tokens[fn_start - 1][:2] == ("id", "default") and tokens[fn_start - 2][:2] == ("id", "export"):
        return "default"
    if (fn_start >= scope_start + 3 and tokens[fn_start - 1][:2] == ("op", ":")
            and tokens[fn_start - 2][0] == "id" and tokens[fn_start - 3][:2] in (("op", "{"), ("op", ","))):
        return tokens[fn_start - 2][1]
    return None


def _is_property_token(tokens: list[tuple[str, str, int]], i: int, scope_start: int, end: int) -> bool:
    if i > scope_start and tokens[i - 1][:2] in (("op", "."), ("op", "?.")):
        return True
    return i + 1 < end and tokens[i + 1][:2] == ("op", ":")


def _is_method_prefix(tokens: list[tuple[str, str, int]], idx: int, scope_start: int, in_class: bool) -> bool:
    j = idx - 1
    while j >= scope_start and tokens[j][1] in METHOD_MODIFIERS:
        j -= 1
    if in_class or j < scope_start:
        return True
    return tokens[j][:2] in (("op", "{"), ("op", ";"), ("op", "}"), ("op", ","))


def _record_js_func(
    tokens: list[tuple[str, str, int]], name: str | None, fn_start: int,
    body_start: int, body_end: int, parent: str, out: list[_JsFunc],
) -> None:
    inner_parent = parent
    if name:
        inner_parent = _qualified(parent, name)
        out.append(_JsFunc(inner_parent, fn_start, body_start, body_end))
    inner_start = body_start + 1 if body_start < body_end and tokens[body_start][:2] == ("op", "{") else body_start
    inner_end = body_end - 1 if body_start < body_end and tokens[body_end - 1][:2] == ("op", "}") else body_end
    _scan_js_scope(tokens, inner_start, inner_end, inner_parent, out)


def _try_class(
    tokens: list[tuple[str, str, int]], i: int, scope_start: int, end: int, parent: str, out: list[_JsFunc],
) -> int | None:
    if tokens[i][:2] != ("id", "class") or _is_property_token(tokens, i, scope_start, end):
        return None
    j = i + 1
    cls_name = ""
    if j < end and tokens[j][0] == "id" and tokens[j][1] != "extends":
        cls_name = tokens[j][1]
        j += 1
    while j < end and tokens[j][:2] != ("op", "{"):
        if tokens[j][0] == "op" and tokens[j][1] in MATCH_CLOSE:
            j = _match_delim(tokens, j, end) + 1
        elif tokens[j][:2] == ("op", ";"):
            return j + 1
        else:
            j += 1
    if j >= end:
        return end
    close = _match_delim(tokens, j, end)
    next_parent = _qualified(parent, cls_name) if cls_name else parent
    _scan_js_scope(tokens, j + 1, close, next_parent, out, in_class=True)
    return close + 1


def _try_function_kw(
    tokens: list[tuple[str, str, int]], i: int, scope_start: int, end: int, parent: str, out: list[_JsFunc],
) -> int | None:
    fn_start = i
    j = i + 1 if tokens[i][:2] == ("id", "async") else i
    if j >= end or tokens[j][:2] != ("id", "function") or _is_property_token(tokens, fn_start, scope_start, end):
        return None
    j += 1
    if j < end and tokens[j][:2] == ("op", "*"):
        j += 1
    name: str | None = None
    if j < end and tokens[j][0] == "id":
        name = tokens[j][1]
        j += 1
    if j >= end or tokens[j][:2] != ("op", "("):
        return None
    j = _match_delim(tokens, j, end) + 1
    if j >= end or tokens[j][:2] != ("op", "{"):
        return None
    close = _match_delim(tokens, j, end)
    _record_js_func(tokens, name or _assigned_name(tokens, fn_start, scope_start), fn_start, j, close + 1, parent, out)
    return close + 1


def _try_arrow(
    tokens: list[tuple[str, str, int]], i: int, scope_start: int, end: int, parent: str, out: list[_JsFunc],
) -> int | None:
    fn_start = i
    j = i + 1 if tokens[i][:2] == ("id", "async") else i
    if j >= end:
        return None
    if tokens[j][:2] == ("op", "("):
        arrow = _match_delim(tokens, j, end) + 1
    elif tokens[j][0] == "id":
        arrow = j + 1
    else:
        return None
    if arrow >= end or tokens[arrow][:2] != ("op", "=>"):
        return None
    body_start = arrow + 1
    if body_start < end and tokens[body_start][:2] == ("op", "{"):
        body_end = _match_delim(tokens, body_start, end) + 1
    else:
        body_end = _arrow_expr_end(tokens, body_start, end)
    name = _assigned_name(tokens, fn_start, scope_start)
    _record_js_func(tokens, name, fn_start, body_start, body_end, parent, out)
    return body_end


def _try_method(
    tokens: list[tuple[str, str, int]], i: int, scope_start: int, end: int,
    parent: str, out: list[_JsFunc], in_class: bool,
) -> int | None:
    if tokens[i][0] != "id" or tokens[i][1] in NON_METHOD_KEYWORDS:
        return None
    if i + 1 >= end or tokens[i + 1][:2] != ("op", "("):
        return None
    close_paren = _match_delim(tokens, i + 1, end)
    if close_paren + 1 >= end or tokens[close_paren + 1][:2] != ("op", "{"):
        return None
    if not _is_method_prefix(tokens, i, scope_start, in_class):
        return None
    body_start = close_paren + 1
    body_end = _match_delim(tokens, body_start, end) + 1
    _record_js_func(tokens, tokens[i][1], i, body_start, body_end, parent, out)
    return body_end


def _scan_js_scope(
    tokens: list[tuple[str, str, int]], start: int, end: int, parent: str, out: list[_JsFunc], in_class: bool = False,
) -> None:
    i = start
    while i < end:
        nxt = (
            _try_class(tokens, i, start, end, parent, out)
            or _try_function_kw(tokens, i, start, end, parent, out)
            or _try_arrow(tokens, i, start, end, parent, out)
            or _try_method(tokens, i, start, end, parent, out, in_class)
        )
        i = nxt if nxt is not None else i + 1


def _js_branch_score(tokens: list[tuple[str, str, int]], func: _JsFunc, all_funcs: list[_JsFunc]) -> int:
    nested = sorted((c.start, c.body_end) for c in all_funcs if c is not func
                    and func.body_start <= c.start and c.body_end <= func.body_end)
    score = 1
    idx = func.body_start
    ni = 0
    while idx < func.body_end:
        while ni < len(nested) and nested[ni][1] <= idx:
            ni += 1
        if ni < len(nested) and nested[ni][0] <= idx < nested[ni][1]:
            idx = nested[ni][1]
            continue
        kind, text, _ = tokens[idx]
        if kind == "op" and text in BRANCH_OPS:
            score += 1
        elif kind == "id" and text in BRANCH_KEYWORDS and not _is_property_token(tokens, idx, func.body_start, func.body_end):
            score += 1
        idx += 1
    return score


def _js_analyze(path: str, source: str) -> tuple[dict[tuple[str, int], int], dict[tuple[str, int], str]]:
    tokens = _JsLexer(source, jsx=path.endswith(".jsx")).tokenize()
    funcs: list[_JsFunc] = []
    _scan_js_scope(tokens, 0, len(tokens), "", funcs)
    counts: dict[str, int] = {}
    over: dict[tuple[str, int], int] = {}
    prints: dict[tuple[str, int], str] = {}
    for func in funcs:
        counts[func.name] = counts.get(func.name, 0) + 1
        key = (func.name, counts[func.name])
        prints[key] = "js:" + " ".join(f"{k}:{t}" for k, t, _ in tokens[func.start:func.body_end])
        score = _js_branch_score(tokens, func, funcs)
        if score > COMPLEXITY_LIMIT:
            over[key] = score
    return over, prints


def names(source: str) -> dict[int, tuple[str, int]]:
    result: dict[int, tuple[str, int]] = {}
    counts: dict[str, int] = {}

    def visit(node: ast.AST, parent: str) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            parent = f"{parent}.{node.name}" if parent else node.name
            if not isinstance(node, ast.ClassDef):
                counts[parent] = counts.get(parent, 0) + 1
                result[node.lineno] = (parent, counts[parent])
        for child in ast.iter_child_nodes(node):
            visit(child, parent)

    visit(ast.parse(source), "")
    return result


def scores(path: str, source: str) -> dict[tuple[str, int], int]:
    if _is_js(path):
        return _js_analyze(path, source)[0]
    functions = names(source)
    command = ["ruff", "check", "--isolated", "--select", "C901", "--output-format", "json",
               "--stdin-filename", path, "-"]
    run = subprocess.run(command, input=source, capture_output=True, text=True, check=False)
    if run.returncode not in (0, 1):
        raise RuntimeError(f"ruff failed for {path}: {run.stderr.strip()}")
    result = {}
    for item in json.loads(run.stdout):
        match = re.search(r"\((\d+) > \d+\)", item["message"])
        if not match or item["location"]["row"] not in functions:
            raise RuntimeError(f"cannot interpret Ruff complexity result for {path}")
        result[functions[item["location"]["row"]]] = int(match.group(1))
    return result


def source(revision: str) -> str | None:
    run = subprocess.run(["git", "show", revision], capture_output=True, text=True, check=False)
    return run.stdout if run.returncode == 0 else None


def asts(source: str) -> dict[tuple[str, int], str]:
    """Each function's AST without positions, under the key names() gives it."""
    keys = names(source)
    return {keys[node.lineno]: ast.dump(node) for node in ast.walk(ast.parse(source))
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}


def fingerprints(path: str, text: str) -> dict[tuple[str, int], str]:
    """Each function's position-free fingerprint, under the key scores() gives it."""
    if _is_js(path):
        return _js_analyze(path, text)[1]
    return asts(text)


def touched_scores() -> dict[tuple[tuple[str, int], str], list[int]]:
    """Lendable HEAD scores of functions that left a supported file the commit touches.

    Pre-commit names only the staged paths that still exist, so the deleted ones are listed here.
    Without rename detection a rename is its source deleted, which is the path HEAD has.
    A HEAD function lends its score only when it left its file: the staged version of that path
    holds neither a complex function under that key nor the same fingerprint, and a deleted file has no
    staged version, so each of its functions has left.
    The dict answered holds a list of scores for each function key and fingerprint, so two files that
    lose identical functions lend two scores, and each run of main() takes scores out of its own
    copy of those lists.
    """
    command = ["git", "diff", "--cached", "--name-only", "--no-renames", "--diff-filter=DM", "-z"]
    run = subprocess.run(command, capture_output=True, text=True, check=False)
    if run.returncode != 0:
        raise RuntimeError(f"cannot list staged changes: {run.stderr.strip()}")
    result: dict[tuple[tuple[str, int], str], list[int]] = {}
    for path in run.stdout.split("\0"):
        if not _supported(path):
            continue
        previous = source(f"HEAD:{path}")
        if previous is None:
            raise RuntimeError(f"cannot read HEAD file: {path}")
        print_of = fingerprints(path, previous)
        staged = source(f":{path}")
        held = fingerprints(path, staged) if staged is not None else {}
        kept = scores(path, staged) if staged is not None else {}
        for key, score in scores(path, previous).items():
            if key not in kept and held.get(key) != print_of[key]:
                result.setdefault((key, print_of[key]), []).append(score)
    return result


def too_long(path: str, staged: str, previous: str | None, limit: int | None, globs: list[str]) -> bool:
    """Whether a file matching a glob has more than `limit` lines and more than at HEAD; prints the failure.

    A path new in this commit has no length at HEAD, so `limit` alone holds it.
    """
    if limit is None or not any(fnmatchcase(path, glob) for glob in globs):
        return False
    lines = len(staged.splitlines())
    if lines <= max(limit, len((previous or "").splitlines())):
        return False
    print(f"{path}: {lines} lines, over the limit of {limit}")
    return True


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-lines", type=int, metavar="N", help="the line limit of a --lines-path file")
    parser.add_argument("--lines-path", action="append", default=[], metavar="GLOB",
                        help="a path --max-lines holds; `*` crosses `/`; repeatable")
    parser.add_argument("paths", nargs="*", help="the staged files, as pre-commit names them")
    args = parser.parse_args(argv)
    failed = False
    pool: dict[tuple[tuple[str, int], str], list[int]] | None = None
    for path in dict.fromkeys(args.paths):
        staged = source(f":{path}")
        if staged is None:
            raise RuntimeError(f"cannot read staged file: {path}")
        previous = source(f"HEAD:{path}")
        failed |= too_long(path, staged, previous, args.max_lines, args.lines_path)
        if not _supported(path):
            continue
        before = scores(path, previous) if previous is not None else {}
        staged_prints: dict[tuple[str, int], str] | None = None
        for (name, ordinal), score in scores(path, staged).items():
            old = before.get((name, ordinal))
            if old is None:
                # No score here at HEAD: take what a function that left its file lends, once.
                # The pop spends it, so a second staged copy in this run is held to 10.
                if pool is None:
                    pool = touched_scores()
                if staged_prints is None:
                    staged_prints = fingerprints(path, staged)
                lent = pool.get(((name, ordinal), staged_prints[name, ordinal]))
                old = lent.pop() if lent else COMPLEXITY_LIMIT
            if score > old:
                print(f"{path}: {name} complexity increased from {old} to {score} (limit 10)")
                failed = True
    return int(failed)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, SyntaxError, ValueError, RuntimeError) as exc:
        print(f"complexity ratchet: {exc}", file=sys.stderr)
        sys.exit(2)
