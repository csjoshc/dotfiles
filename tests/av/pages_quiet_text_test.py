"""In the light theme, secondary text is told from body text by size and weight, not by a lighter
colour: Day's quiet roles all sit at AA contrast, nearly the body's own, so a lighter tone would go
under it. The stylesheets set three type variables beside the colours (--text-weight, --quiet-weight,
--quiet-scale) and every rule that colours text with a quiet role reads the two quiet ones. In the
dark theme the quiet colour still says it: the scale is 1 and the quiet weight the body's, so it
draws as it did."""

import re

import pytest
from avlib import diff, doc_css, pages

pytestmark = pytest.mark.pure

# The roles that mark secondary text: the quiet palette roles and the panel's second ink.
QUIET = ("--dim", "--fg-soft", "--muted", "--faint", "--ink2")


def themes(css: str) -> list[dict[str, str]]:
    """The variables of each rule of colour_variables, every var() followed: the dark rule, then
    each of the two light rules over it, as the cascade lays them on the element all three name."""
    dark, *lights = (dict(re.findall(r"(--[\w-]+):\s*([^;}]+)", body)) for body in re.findall(r"\{([^{}]*)\}", css))

    def followed(variables: dict[str, str]) -> dict[str, str]:
        def value(name: str) -> str:
            named = re.fullmatch(r"var\((--[\w-]+)\)", variables[name])
            return value(named[1]) if named else variables[name]

        return {name: value(name) for name in variables}

    return [followed(dark), *(followed(dark | light) for light in lights)]


def stylesheets() -> list[str]:
    """Every stylesheet pages.py and diff.py write, as text: the shell's rules, the marks overlay's,
    the passkey window's, and the diff page's."""
    pages_written = (pages.doc_page("t", "", "s.ig", pages.ShellOpts()), pages.passkey_page("merge", None, {}), diff.page([], "t", "s"))
    return [css for html in pages_written for css in re.findall(r"<style>(.*?)</style>", html, re.DOTALL)] + [
        doc_css.marks_style()
    ]


def quiet_rules(css: str) -> list[tuple[str, str]]:
    """(selector, body) of each rule that colours text with a quiet role."""
    found = []
    for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        declarations = dict(p.split(":", 1) for p in (part.strip() for part in body.split(";")) if ":" in p)
        colour = declarations.get("color", "").strip()
        named = re.fullmatch(r"var\((--[\w-]+)\)", colour)
        if named and named[1] in QUIET:
            found.append((selector.strip(), body))
    return found


def unmarked(css: str) -> list[str]:
    """The selectors of quiet rules that do not take the quiet weight and the scaled size."""
    return [
        selector
        for selector, body in quiet_rules(css)
        if not (
            re.search(r"font-weight:\s*var\(--quiet-weight\)", body)
            # The scaled size may stand under a floor (`max(12px, calc(...))`): no text goes under 12px.
            and re.search(r"font-size:\s*(?:max\(12px,\s*)?calc\([^;]*\*\s*var\(--quiet-scale\)\s*\)", body)
        )
    ]


def test_day_tells_quiet_text_by_size_and_weight():
    _, system_light, chosen_light = themes(doc_css.colour_variables())
    for theme in (system_light, chosen_light):
        assert 0 < float(theme["--quiet-scale"]) < 1
        assert int(theme["--quiet-weight"]) < int(theme["--text-weight"])


@pytest.mark.slow
def test_night_tells_quiet_text_as_before():
    dark, _, _ = themes(doc_css.colour_variables())
    assert float(dark["--quiet-scale"]) == 1
    assert dark["--quiet-weight"] == dark["--text-weight"]


@pytest.mark.slow
def test_every_quiet_rule_takes_the_size_and_weight():
    found, missing = [], []
    for sheet in stylesheets():
        found += quiet_rules(sheet)
        missing += unmarked(sheet)
    assert missing == []
    # The scan must find the quiet rules that are really there, not pass on an empty sweep.
    assert len(found) >= 10, f"only {len(found)} quiet rules found"


@pytest.mark.slow
def test_a_quiet_rule_without_them_is_named():
    # red-first: exempt checks the scanner on a sample rule, so it holds on any tree.
    sample = ".label { color: var(--dim); font-size: 12px; }"
    assert unmarked(sample) == [".label"]
    marked = ".label { color: var(--dim); font-weight: var(--quiet-weight); font-size: calc(12px * var(--quiet-scale)); }"
    assert unmarked(marked) == []


@pytest.mark.slow
def test_a_shadow_host_gets_the_type_variables():
    names = ("--text-weight", "--quiet-weight", "--quiet-scale")
    host, root = (themes(doc_css.colour_variables(scope)) for scope in (":host", ":root"))
    for theme in host:
        assert set(names) <= set(theme)
    assert [{name: theme[name] for name in names} for theme in host] == [
        {name: theme[name] for name in names} for theme in root
    ]
