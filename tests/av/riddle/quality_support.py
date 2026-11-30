"""What the riddle page's quality tests share: a page with a thought of every kind on it, and the
questions they ask of the page as it stands in a real Chrome: which controls it has and what a
reader's software calls each, where the keys go, how its words read against what is behind them.

`LIB` is put on the page once it is open (`audit`); a question after that is one call of `rq`."""

import json

from riddle_browser_support import DRAWING

P50 = "p50 latency dropped from 180 ms to 120 ms"
BINARY = "Binary search works on any list"
INDEX = "the inverted index answers a two-word query"
CACHE = "cache results per query or per user"
CHART = {
    "kind": "chart", "type": "bar", "unit": "ms", "title": "p50 latency",
    "points": [{"label": "before", "value": 180}, {"label": "after", "value": 120}],
}
LINE = {"kind": "chart", "type": "line", "points": [{"label": "Mon", "value": 180}, {"label": "Tue", "value": 150}]}
PIE = {"kind": "chart", "type": "pie", "unit": "%", "points": [{"label": "hits", "value": 75}, {"label": "misses", "value": 25}]}
DOT = {"kind": "chart", "type": "dot", "unit": "$", "points": [{"label": "small", "value": 5}, {"label": "large", "value": 12000}]}
FLOW = {"kind": "flow", "title": "A query's path", "steps": ["Parse the query", "Look up each word", "Cross the lists"]}
COMPARE = {
    "kind": "compare", "title": "Where to cache",
    "columns": [{"label": "Per query", "items": ["Small", "Shared by all users"]}, {"label": "Per user", "items": ["Large"]}],
}
STACK = {
    "kind": "stack", "title": "Calls of a query",
    "frames": [{"call": "search(a b)", "returns": "3 notes"}, {"call": "lookup(a)", "returns": "5 notes"}],
}
SKETCHES = (CHART, LINE, PIE, DOT, FLOW, COMPARE, STACK, {"kind": "drawing", "svg": DRAWING})
# An id as a page makes one for a draft.
CALL = "0123456789abcdef01234567"
SETUP = "---\nriddle:\n  goal: Decide by Friday whether to ship the new search\n  persona: engineer\n---\n\n"


def passage(number):
    """Words of the paragraph of that number of a long note, and of no other paragraph."""
    return f"point {number} of the plan"


def long_note(paragraphs):
    """A riddle note of that many paragraphs under one title, each a few lines long in a narrow window."""
    rest = "the new search is faster in the beta, and nobody has measured yet whether that holds under the load of a Monday morning."
    return SETUP + "# Search rewrite\n\n" + "".join(f"This is {passage(n)}: {rest}\n\n" for n in range(1, paragraphs + 1))

LIB = r"""(() => {
  // The page's own regions, and what it opens over itself: the help and Export's menu. The setup bar is
  // the page zone of the shell's header, which is counted whole as the setup.
  const REGIONS = "#av-bar, #rd-margin, #rd-bar, #rd-menu, dialog[open], [role=menu]";
  const CONTROLS = "a[href], button, input, select, textarea, summary, [tabindex], [role=button], [role=menuitem], [contenteditable=true]";
  const FIELDS = "input, textarea, select";
  // A control that has no look of the page's own yet: it is drawn as the browser draws one.
  const SHARED = ".av-button, .av-field";
  const words = (el) => el.textContent.replace(/\s+/g, " ").trim();
  // Drawn, and not one of the lines kept out of sight for a screen reader, which are a box of one pixel.
  const shown = (el) => {
    if (!el.checkVisibility({ visibilityProperty: true })) return false;
    for (let at = el; at && at !== document.body; at = at.parentElement) {
      const box = at.getBoundingClientRect();
      if ((box.width <= 1.5 || box.height <= 1.5) && getComputedStyle(at).overflow !== "visible") return false;
    }
    return true;
  };
  const region = (el) => el.closest(REGIONS);
  const where = (el) => {
    const part = region(el);
    if (!part) return el.closest(".av-doc") ? "note" : "shell";
    // The passage's menu is a toolbar in the region `rd-menu`; Export's is the one with the role.
    if (part.id === "rd-menu") return "calls";
    if (part.id === "av-bar") return "setup";
    if (part.matches("dialog")) return "dialog";
    return part.id.startsWith("rd-") ? part.id.slice(3) : part.getAttribute("role") ?? "tip";
  };
  const card = (el) => el.closest(".rd-card")?.dataset.thought ?? null;
  const what = (el) => [
    el.tagName.toLowerCase(), el.id ? `#${el.id}` : "", [...el.classList].map((name) => `.${name}`).join(""),
    ` in ${where(el)}`, card(el) ? ` card ${card(el)}` : "", `: ${JSON.stringify(words(el).slice(0, 40))}`,
  ].join("");
  const named = (ids) => (ids ?? "").split(/\s+/).map((id) => document.getElementById(id)).filter(Boolean).map(words).join(" ").trim();
  // What a reader's software calls an element, from what names one in the order a name is taken.
  // What a field holds is its value and never its name.
  const nameOf = (el) => named(el.getAttribute("aria-labelledby")) || el.getAttribute("aria-label")?.trim()
    || [...(el.labels ?? [])].map(words).join(" ").trim() || (el.matches("img") ? el.alt.trim() : "")
    || (el.matches(FIELDS) ? "" : words(el) || [...el.querySelectorAll("img[alt]")].map((img) => img.alt).join(" ").trim())
    || (el.title ?? "").trim();
  // One number an element, the same at every asking, so a walk knows a control it has met.
  const met = new Map();
  const idOf = (el) => met.get(el) ?? (met.set(el, met.size), met.size - 1);
  const look = (el) => {
    const style = getComputedStyle(el);
    return [style.outlineStyle, style.outlineWidth, style.outlineColor, style.boxShadow, style.borderColor, style.backgroundColor].join(" ");
  };
  // What of the page's two fixed parts lies over an element, or null. The parts themselves and what
  // opens over the page are under neither, and the note's region is taller than any window.
  const under = (el, box) => {
    if (el.closest("#av-bar, #rd-bar, dialog[open], [role=menu]") || el.matches("main")) return null;
    const head = document.querySelector("#av-bar").getBoundingClientRect();
    const foot = document.querySelector("#rd-bar").getBoundingClientRect();
    return box.top < head.bottom - 1 ? "the setup header" : box.bottom > foot.top + 1 ? "the message bar" : null;
  };
  const about = (el) => {
    const box = el.getBoundingClientRect();
    return {
      id: idOf(el), what: what(el), where: where(el), name: nameOf(el), card: card(el), disabled: el.disabled === true,
      stop: el.tabIndex >= 0, look: look(el), under: under(el, box), pageTop: box.top + scrollY,
      cardTop: card(el) ? el.closest(".rd-card").getBoundingClientRect().top + scrollY : null,
      left: box.left, top: box.top, right: box.right, bottom: box.bottom, width: box.width, height: box.height,
    };
  };
  const controls = () => [...document.querySelectorAll(CONTROLS)].filter(shown);

  // A colour is read by painting it: however the page writes one, this answers [red, green, blue, alpha].
  const paint = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
  paint.canvas.width = paint.canvas.height = 1;
  const rgba = (colour) => {
    paint.clearRect(0, 0, 1, 1);
    paint.fillStyle = colour;
    paint.fillRect(0, 0, 1, 1);
    const [red, green, blue, alpha] = paint.getImageData(0, 0, 1, 1).data;
    return [red, green, blue, alpha / 255];
  };
  const over = (top, below) => [0, 1, 2].map((part) => top[part] * top[3] + below[part] * (1 - top[3])).concat(1);
  // What is behind an element's words: each colour from the element out to the first that lets
  // nothing through, laid one over the other. Null behind a picture, which is not measured.
  const behind = (el) => {
    const layers = [];
    for (let at = el; at; at = at.parentElement) {
      const style = getComputedStyle(at);
      if (style.backgroundImage !== "none") return null;
      const colour = rgba(style.backgroundColor);
      if (colour[3] > 0) layers.push(colour);
      if (colour[3] === 1) break;
    }
    const sheet = matchMedia("(prefers-color-scheme: dark)").matches ? [18, 18, 18, 1] : [255, 255, 255, 1];
    return layers.reduceRight((below, layer) => over(layer, below), sheet);
  };
  const light = (colour) => {
    const [red, green, blue] = colour.slice(0, 3).map((part) => {
      const share = part / 255;
      return share <= 0.03928 ? share / 12.92 : ((share + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue;
  };
  const ratio = (one, other) => {
    const [more, less] = [light(one), light(other)].sort((a, b) => b - a);
    return (more + 0.05) / (less + 0.05);
  };
  // Each element of the riddle regions that holds words of its own, with how they read against
  // what is behind them (WCAG's ratio) and the ratio words of their size need.
  const contrasts = (within = REGIONS) => [...document.querySelectorAll(within)].flatMap((part) => [part, ...part.querySelectorAll("*")])
    .filter((el) => shown(el) && [...el.childNodes].some((node) => node.nodeType === 3 && node.data.trim()))
    .map((el) => {
      const style = getComputedStyle(el);
      const back = behind(el);
      if (!back) return null;
      let seen = 1;
      for (let at = el; at; at = at.parentElement) seen *= parseFloat(getComputedStyle(at).opacity);
      const ink = rgba(el instanceof SVGElement ? style.fill : style.color);
      const size = parseFloat(style.fontSize);
      const large = size >= 24 || (size >= 18.66 && parseInt(style.fontWeight, 10) >= 700);
      return {
        what: what(el), ratio: Math.round(ratio(over([ink[0], ink[1], ink[2], ink[3] * seen], back), back) * 100) / 100,
        needs: large ? 3 : 4.5, shared: Boolean(el.closest(SHARED)), disabled: Boolean(el.closest(":disabled")),
      };
    }).filter(Boolean);

  // The parts of the riddle regions that reach past the window's sides.
  const outside = () => [...document.querySelectorAll(REGIONS)].flatMap((part) => [part, ...part.querySelectorAll("*")])
    .filter((el) => shown(el) && !el.closest("svg"))
    .filter((el) => { const box = el.getBoundingClientRect(); return box.left < -0.5 || box.right > document.documentElement.clientWidth + 0.5; })
    .map(what);
  // The parts whose own words are cut off by their box, and whether the whole of them is the part's title.
  const cut = () => [...document.querySelectorAll(REGIONS)].flatMap((part) => [...part.querySelectorAll("*")])
    .filter((el) => shown(el) && !el.matches(FIELDS) && getComputedStyle(el).overflowX !== "visible" && el.scrollWidth > el.clientWidth + 1)
    .map((el) => ({ what: what(el), title: el.title === el.textContent }));

  window.rq = {
    shown, what, nameOf, about, contrasts, outside, cut,
    all: () => controls().map(about),
    focused: () => (document.activeElement && document.activeElement !== document.body ? about(document.activeElement) : null),
    looks: () => Object.fromEntries([...met].map(([el, id]) => [id, look(el)])),
    // Gives the keys to the control of that number where it stands: the window is not scrolled to it.
    hand: (id) => {
      const el = [...met].find(([, number]) => number === id)[0];
      el.focus({ preventScroll: true });
      return document.activeElement === el;
    },
  };
  return true;
})()"""


def audit(riddle):
    """Puts the questions on the page as it is loaded now: again after every load."""
    assert riddle.js(LIB) is True


def every_kind(riddle, width=1280, height=900, media="light"):
    """The note's page, open, with a thought of every kind on it: one riddle answered with each kind of
    sketch, a resolved one, a dismissed one, one of the owner's that waits on a passage and one that
    waits on the whole note. Four cards show, and the dismissed one is in the list under them."""
    sketched = riddle.say({"text": "The middle moved.", "quote": P50, "sketch": SKETCHES[0]})["thought"]
    for sketch in SKETCHES[1:]:
        riddle.reply(sketched, {"text": "And so.", "sketch": sketch})
    resolved = riddle.say({"text": "Only on a sorted list.", "quote": BINARY})["thought"]
    riddle.resolve(resolved)
    dismissed = riddle.say({"text": "Per query is smaller.", "quote": CACHE})["thought"]
    riddle.page("set", "media", media)
    riddle.open(width, height)
    # The owner's side, sent as the page sends it: the press that dismisses, and two calls that wait.
    assert riddle.js(f'riddlePage.api.press({dismissed}, "dismiss").then((answer) => answer.ok)') is True
    calls = [
        {"id": CALL, "call": "ask", "text": "How does it answer two words at once?", "quote": INDEX, "lines": "14", "prefix": "", "suffix": ""},
        {"id": CALL[::-1], "call": "chat", "text": "Anything else I should check?"},
    ]
    assert riddle.js(f"riddlePage.api.turn({json.dumps(calls)}).then((answer) => answer.ok)") is True
    riddle.wait(
        'document.querySelectorAll("#rd-margin .rd-card").length === 4 && !!document.querySelector("#rd-margin details")'
        ' && !!document.querySelector("#rd-setup button")',
        "the four cards, the dismissed list and the setup bar",
    )
    audit(riddle)


def tree(riddle):
    """What the browser's accessibility tree holds of the page: (role, name) of each thing in it that
    has a name or can be acted on. They come numbered a level of the tree at a time, each level in
    the page's order, and are answered in that order."""
    refs = riddle.page("snapshot")["refs"]
    return [(refs[ref]["role"], refs[ref]["name"]) for ref in sorted(refs, key=lambda ref: int(ref[1:]))]


def walk(riddle, press="Tab", most=120):
    """Each control `press` stops on, in order, from where the keys are now until they are back on
    the first of them. A press that lands on no control of the page is the one past its last, where
    a window has the browser's own. Fails on a control the keys cannot leave."""
    stops: list[dict] = []
    for _ in range(most):
        riddle.page("press", press)
        at = riddle.js("rq.focused()")
        if at is None:
            continue
        if stops and at["id"] == stops[0]["id"]:
            return stops
        assert not stops or at["id"] != stops[-1]["id"], f"{press} does not leave {at['what']}"
        stops.append(at)
    raise AssertionError(f"{press} never came back to {stops[0]['what'] if stops else 'a control'} in {most} presses")
