"""Stdlib JS/JSX/MJS/CJS lexer and cyclomatic complexity analyzer for complexity_ratchet."""
from __future__ import annotations

from typing import NamedTuple

_Tok = tuple[str, str, int]

JS_EXTENSIONS = (".js", ".jsx", ".mjs", ".cjs")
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


class _JsLexer:
    """Minimal JS/JSX lexer that strips comments/strings/regex/JSX-text while preserving expressions."""

    def __init__(self, source: str, jsx: bool) -> None:
        self.src = source
        self.n = len(source)
        self.i = 0
        self.line = 1
        self.jsx = jsx
        self.tokens: list[_Tok] = []
        self.modes: list[str] = ["js"]

    def _is_expr_start(self) -> bool:
        # Limitation: `)` always ends an expression, so `/.../` directly after `if (x)` or `while (x)`
        # is tokenized as division rather than a regex literal (disambiguating needs matching the opener).
        if not self.tokens:
            return True
        kind, text, _ = self.tokens[-1]
        if kind in ("num", "str", "re", "jsx"):
            return False
        if kind == "id":
            return text in EXPR_START_KEYWORDS
        return text not in (")", "]", "++", "--")

    def _starts_jsx_tag(self) -> bool:
        # Limitation: `<` immediately followed by `>` or an identifier char is treated as a JSX tag,
        # so spaceless `<x` in JSX text opens a tag while spaced `< Tag` does not.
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
        if mode in ("code", "jsx_expr", "tpl_expr"):
            self.modes.pop()
        tok = "}$" if mode in ("jsx_expr", "tpl_expr") else "}"
        self.tokens.append(("op", tok, self.line))
        if mode == "tpl_expr":
            self._scan_template()

    def _scan_op(self) -> None:
        for width, table in ((3, JS_OPS_3), (2, JS_OPS_2)):
            tok = self.src[self.i:self.i + width]
            if tok in table:
                self.tokens.append(("op", tok, self.line))
                self.i += width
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

    def tokenize(self) -> list[_Tok]:
        while self.i < self.n:
            mode = self.modes[-1]
            if mode == "jsx_attr":
                self._step_jsx_attr()
            elif mode == "jsx_child":
                self._step_jsx_child()
            else:
                self._step_js()
        return self.tokens


def _match_delim(tokens: list[_Tok], start: int, end: int) -> int:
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


def _can_end_expr(tok: _Tok) -> bool:
    kind, text, _ = tok
    if kind in ("num", "str", "re", "jsx"):
        return True
    if kind == "id":
        return text not in EXPR_START_KEYWORDS
    return text in (")", "]", "}", "}$", "++", "--")


def _can_continue_expr(tok: _Tok) -> bool:
    kind, text, _ = tok
    return (kind == "op" and text in EXPR_CONT_OPS) or (kind == "id" and text in EXPR_CONT_KEYWORDS)


def _arrow_expr_end(tokens: list[_Tok], start: int, end: int) -> int:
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


def _assigned_name(tokens: list[_Tok], fn_start: int, scope_start: int) -> str | None:
    if fn_start >= scope_start + 2 and tokens[fn_start - 1][:2] == ("op", "=") and tokens[fn_start - 2][0] == "id":
        return tokens[fn_start - 2][1]
    if fn_start >= scope_start + 2 and tokens[fn_start - 1][:2] == ("id", "default") and tokens[fn_start - 2][:2] == ("id", "export"):
        return "default"
    if (fn_start >= scope_start + 3 and tokens[fn_start - 1][:2] == ("op", ":")
            and tokens[fn_start - 2][0] == "id" and tokens[fn_start - 3][:2] in (("op", "{"), ("op", ","))):
        return tokens[fn_start - 2][1]
    return None


def _is_property_token(tokens: list[_Tok], i: int, scope_start: int, end: int) -> bool:
    if i > scope_start and tokens[i - 1][:2] in (("op", "."), ("op", "?.")):
        return True
    return i + 1 < end and tokens[i + 1][:2] == ("op", ":")


def _is_method_prefix(tokens: list[_Tok], idx: int, scope_start: int, in_class: bool) -> bool:
    j = idx - 1
    while j >= scope_start and tokens[j][1] in METHOD_MODIFIERS:
        j -= 1
    if in_class or j < scope_start:
        return True
    return tokens[j][:2] in (("op", "{"), ("op", ";"), ("op", "}"), ("op", ","))


def _record_js_func(
    tokens: list[_Tok], name: str | None, fn_start: int, body_start: int, body_end: int, parent: str, out: list[_JsFunc],
) -> None:
    inner_parent = parent
    # An unnamed function is walked but not scored: its branches are counted in its nearest named
    # ancestor, which skips only the functions recorded here, so scoring it too would count twice.
    if name:
        inner_parent = _qualified(parent, name)
        out.append(_JsFunc(inner_parent, fn_start, body_start, body_end))
    inner_start = body_start + 1 if body_start < body_end and tokens[body_start][:2] == ("op", "{") else body_start
    inner_end = body_end - 1 if body_start < body_end and tokens[body_end - 1][:2] == ("op", "}") else body_end
    _scan_js_scope(tokens, inner_start, inner_end, inner_parent, out)


def _try_class(tokens: list[_Tok], i: int, scope_start: int, end: int, parent: str, out: list[_JsFunc]) -> int | None:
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
    tokens: list[_Tok], i: int, scope_start: int, end: int, parent: str, out: list[_JsFunc],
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


def _try_arrow(tokens: list[_Tok], i: int, scope_start: int, end: int, parent: str, out: list[_JsFunc]) -> int | None:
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
    tokens: list[_Tok], i: int, scope_start: int, end: int, parent: str, out: list[_JsFunc], in_class: bool,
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
    tokens: list[_Tok], start: int, end: int, parent: str, out: list[_JsFunc], in_class: bool = False,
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


def _js_branch_score(tokens: list[_Tok], func: _JsFunc, all_funcs: list[_JsFunc]) -> int:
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


def analyze(path: str, source: str, limit: int = 10) -> tuple[dict[tuple[str, int], int], dict[tuple[str, int], str]]:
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
        if score > limit:
            over[key] = score
    return over, prints
