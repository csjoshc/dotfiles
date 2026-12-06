"""CSS/theme parsing helpers shared by `pages_test.py` and `palette_tokens_test.py`."""

import re

from avlib import pages


def themes(css: str) -> list[dict[str, str]]:
    """What the variables of a stylesheet of colour_variables come to, every var() followed: under its
    dark rule, then under each of its two light rules (the system's scheme, the panel's toggle), laid
    over the dark one as the cascade lays them on the one element all three name."""
    dark, *lights = (dict(re.findall(r"(--[\w-]+):\s*([^;}]+)", body)) for body in re.findall(r"\{([^{}]*)\}", css))

    def followed(variables: dict[str, str]) -> dict[str, str]:
        def value(name: str) -> str:
            named = re.fullmatch(r"var\((--[\w-]+)\)", variables[name])
            return value(named[1]) if named else variables[name]

        return {name: value(name) for name in variables}

    return [followed(dark), *(followed(dark | light) for light in lights)]


def shell_rules() -> list[tuple[str, dict[str, str]]]:
    """Each rule of the shell's stylesheet, as (selector, its declarations). A rule inside a media
    query reads as the rule it is; comments are dropped."""
    [css] = re.findall(r"<style>(.*?)</style>", pages.doc_page("t", "", "s.ig", pages.ShellOpts()), re.DOTALL)
    rules = re.findall(r"([^{}]+)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL))
    return [
        (" ".join(selector.split()), dict(re.findall(r"([\w-]+)\s*:\s*([^;]+?)\s*(?:;|$)", body)))
        for selector, body in rules
    ]
