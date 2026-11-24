"""What a browser test checks of a control built on the shell's shared classes (.av-button, .av-field and
.av-status, in pages.py): that it takes its look from the root's tokens, shows where the keyboard is, and
can be read. controls_test.py checks the shell's own Send with these, and is the example to copy.

Each check takes the test's `driver` (a Driver over browser_test.py's Playwright `page`, which is not
callable itself) and a selector, so a page with a Send or a popup of its own checks it in one line, once
that page is open:

    follows(driver, "#its-send", PRIMARY)

`each_view` puts the open page in both themes at both widths in turn.
"""

import json
from collections.abc import Callable, Iterator
from typing import Any

Page = Callable[..., Any]


class Driver:
    """The `page(verb, ...)` contract these checks are written in, over a Playwright page: the same calls
    the agent-browser driver took, on browser_test.py's `page` fixture."""

    def __init__(self, pw_page: Any):
        self.pw = pw_page

    def __call__(self, verb: str, *args: Any) -> Any:
        handler = getattr(self, f"_{verb}", None)
        if handler is None:
            raise AssertionError(f"no such driver verb: {verb} {args}")
        return handler(*args)

    def _open(self, url: str) -> Any:
        return self.pw.goto(url)

    def _eval(self, script: str) -> dict[str, Any]:
        return {"result": self.pw.evaluate(script)}

    def _is(self, what: str, selector: str) -> dict[str, bool]:
        assert what == "visible"
        return {"visible": self.pw.locator(selector).is_visible()}

    def _get(self, what: str, selector: str, *rest: str) -> dict[str, Any]:
        element = self.pw.locator(selector)
        match what:
            case "text":
                return {"text": element.inner_text()}
            case "attr":
                return {"value": element.get_attribute(rest[0])}
            case "value":
                return {"value": element.input_value()}
        raise AssertionError(f"no such get: {what}")

    def _click(self, selector: str) -> None:
        self.pw.locator(selector).click()

    def _fill(self, selector: str, text: str) -> None:
        self.pw.locator(selector).fill(text)

    def _press(self, key: str) -> None:
        self.pw.keyboard.press(key)

    def _set(self, what: str, *args: str) -> None:
        match what:
            case "media":
                self.pw.emulate_media(color_scheme=args[0])
            case "viewport":
                self.pw.set_viewport_size({"width": int(args[0]), "height": int(args[1])})
            case _:
                raise AssertionError(f"no such set: {what}")

# The views a control is checked in: each theme the shell ships, at a phone's width and a laptop's.
VIEWS = [(theme, width) for theme in ("light", "dark") for width in (375, 1280)]

# What a control of each shared class reads from the root, as {token: (a value to give it there, the
# property the browser must then compute as that value)}. The values are ones no page uses.
PRIMARY = {
    "--btn": ("rgb(1, 2, 3)", "background-color"),
    "--on-btn": ("rgb(4, 5, 6)", "color"),
    "--radius-2": ("3px", "border-top-left-radius"),
    "--type-small": ("11px", "font-size"),
    "--space-3": ("5px", "padding-left"),
}
FIELD = {
    "--bg": ("rgb(1, 2, 3)", "background-color"),
    "--fg": ("rgb(4, 5, 6)", "color"),
    "--s0": ("rgb(7, 8, 9)", "border-top-color"),
    "--radius-2": ("3px", "border-top-left-radius"),
    "--type-body": ("15px", "font-size"),
    "--space-2": ("5px", "padding-left"),
}
_LINE = {
    "--radius-2": ("3px", "border-top-left-radius"),
    "--type-small": ("11px", "font-size"),
    "--space-2": ("5px", "padding-left"),
}
# A line of status, whose quiet ink is a mix of two roles and so no one token's value; and a refusal's
# line, whose border is the palette's red and whose words are in the body's ink.
STATUS = _LINE | {"--s0": ("rgb(7, 8, 9)", "border-top-color")}
REFUSAL = _LINE | {"--err": ("rgb(7, 8, 9)", "border-top-color"), "--fg": ("rgb(4, 5, 6)", "color")}
# The ring of keyboard focus, read while the control has it.
FOCUS = {"--accent": ("rgb(7, 8, 9)", "outline-color")}

# Sets each token on the root's own style, reads the property, and takes the token off again.
_FOLLOWS = """((selector, tokens) => {
  const root = document.documentElement
  const control = document.querySelector(selector)
  const computed = (property) => getComputedStyle(control).getPropertyValue(property)
  return Object.fromEntries(Object.entries(tokens).map(([token, [value, property]]) => {
    const before = computed(property)
    root.style.setProperty(token, value)
    const after = computed(property)
    root.style.removeProperty(token)
    return [token, [before, after]]
  }))
})"""
# A colour as the browser paints it, whatever way the stylesheet wrote it: `property` of the element
# over the ground it lies on, and that ground alone, each as #rrggbb. The ground is every background
# from the page's down to the element's parent, and the element's own when `own`.
_PAINTED = """((selector, property, own) => {
  const canvas = Object.assign(document.createElement("canvas"), { width: 1, height: 1 })
  const context = canvas.getContext("2d")
  const paint = (colour) => { context.fillStyle = colour; context.fillRect(0, 0, 1, 1) }
  const hex = () => "#" + [...context.getImageData(0, 0, 1, 1).data].slice(0, 3)
    .map((channel) => channel.toString(16).padStart(2, "0")).join("")
  const element = document.querySelector(selector)
  const under = []
  for (let e = own ? element : element.parentElement; e; e = e.parentElement) under.unshift(e)
  paint("white")
  under.forEach((e) => paint(getComputedStyle(e).backgroundColor))
  const ground = hex()
  paint(getComputedStyle(element).getPropertyValue(property))
  return [hex(), ground]
})"""
_DRAWN = "new Promise((drawn) => requestAnimationFrame(() => requestAnimationFrame(() => drawn(true))))"
_FOCUSED = """((selector) => {
  const control = document.querySelector(selector)
  const style = getComputedStyle(control)
  return {
    has: document.activeElement === control && control.matches(":focus-visible"),
    line: style.outlineStyle,
    width: parseFloat(style.outlineWidth),
  }
})"""


def _call(page: Page, function: str, *args: object) -> Any:
    return page("eval", f"{function}({', '.join(json.dumps(arg) for arg in args)})")["result"]


def each_view(page: Page) -> Iterator[str]:
    """Puts the open shell page in each theme at each width in turn, with its panel open (a narrow
    window opens with it folded), and yields the view's name for a failure to say."""
    for theme, width in VIEWS:
        page("set", "media", theme)
        page("set", "viewport", str(width), "800")
        # The page hears of a new theme or width as it draws its next frame, and follows it then.
        page("eval", _DRAWN)
        if page("get", "attr", "#av-fold", "aria-expanded")["value"] == "false":
            page("click", "#av-fold")
        shown = page("eval", "document.documentElement.dataset.avShown")["result"]
        assert shown == theme, f"the page shows {shown} with the system in {theme}"
        yield f"in {theme} at {width}px"


def follows(page: Page, selector: str, tokens: dict[str, tuple[str, str]], where: str = "") -> None:
    """The control at `selector` takes each of `tokens` from the root: with the token given another value
    there, the browser computes that value for the control's property."""
    seen = _call(page, _FOLLOWS, selector, tokens)
    for token, (value, prop) in tokens.items():
        before, after = seen[token]
        assert after == value != before, (
            f"{selector} {where}: with {token} set to {value} on the root its {prop} is {after} (it was {before})"
        )


def channels(colour: str) -> tuple[float, float, float]:
    return int(colour[1:3], 16) / 255, int(colour[3:5], 16) / 255, int(colour[5:7], 16) / 255


def luminance(colour: str) -> float:
    """WCAG's relative luminance of an sRGB colour, #rrggbb."""
    red, green, blue = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels(colour))
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(one: str, other: str) -> float:
    lighter, darker = sorted((luminance(one), luminance(other)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def readable(page: Page, selector: str, where: str = "") -> None:
    """The text of the element at `selector` is at WCAG AA's 4.5:1 on the ground it lies on, as painted."""
    ink, ground = _call(page, _PAINTED, selector, "color", True)
    ratio = contrast(ink, ground)
    assert ratio >= 4.5, f"{selector} {where}: its text {ink} on {ground} is {ratio:.2f}:1"


def shows_keyboard_focus(page: Page, selector: str, where: str = "") -> None:
    """The control at `selector` has the keyboard's focus and shows it: a solid ring at least 2px wide,
    at 3:1 (WCAG's floor for what is no text) on the ground around the control."""
    ring = _call(page, _FOCUSED, selector)
    assert ring["has"], f"{selector} {where}: it does not have the keyboard's focus"
    assert ring["line"] == "solid" and ring["width"] >= 2, f"{selector} {where}: its focus ring is {ring}"
    colour, ground = _call(page, _PAINTED, selector, "outline-color", False)
    ratio = contrast(colour, ground)
    assert ratio >= 3, f"{selector} {where}: its focus ring {colour} on {ground} is {ratio:.2f}:1"
