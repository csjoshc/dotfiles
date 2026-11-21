# Answering through av thought

The exact shapes `av thought` takes, for the "Answer on the page" section of `SKILL.md`.
The `av` server checks every answer against the rules here, and one that breaks a rule is refused whole, in a sentence that names the rule.

## Contents

- The five verbs
- An answer
- Sketches
- A drawing

## The five verbs

| Verb | Example | Prints |
|---|---|---|
| `say` | `av thought say plan.md answer.json --request 7a56` | `stored in thought 3` |
| `reply` | `av thought reply plan.md 3 reply.json --request 9b02` | `stored` |
| `none` | `av thought none plan.md --request 7a56` | `noted` |
| `resolve` | `av thought resolve plan.md 3` | `resolved` |
| `show` | `av thought show plan.md` | every thought, as one line of JSON |

- `say` with `--request` puts the answer in the thought that holds that request.
  With no `--request` it opens a thought: under the answer's `quote`, or on the whole note when the answer has none.
- `reply` adds the answer to thought 3, which is open again. Its `--request` must be one that waits in that thought.
  Its answer takes `text` and `sketch` only, and is refused with a `quote`: `reply.json` is `{"text": "With no holdout group, this evidence cannot name the cause."}`.
- `none` says you have nothing to add to a request, so it needs `--request`.
  The thought is dismissed when you never spoke in it and no other request waits there.
- `resolve` marks thought 3 resolved, and takes no `--request`.
- `show` prints `{"ok": true, "thoughts": [...], "rev": "..."}`.
  A thought has `id`, `quote` (null on the whole note), `lines`, `state` (`open`, `resolved` or `dismissed`), `messages`, `here` (its words are in the note now) and `waiting` (a message in it still waits).
  One the user started on a passage may have `prefix` too: the text that stood just before its quote, which tells the place where those words stand twice.
  A message is by `riddle` or by `you`; one of the user's that waits has `"waiting": true` and the `request` that answers it.
- The answer file may be `-`: the answer is then read from standard input.
- A `--request` also closes that request. A second call for a request that has its answer prints `already stored` and changes nothing.
- A refusal prints `av: <sentence>` on standard error and exits 1.

## An answer

```json
{
  "text": "Timing makes the redesign a suspect, not the cause. Did any group stay on the old design?",
  "quote": "so the redesign caused the drop",
  "sketch": {"kind": "flow", "steps": ["Redesign ships", "Conversion drops 20%", "Cause not yet shown"]}
}
```

| Key | Holds | Rules |
|---|---|---|
| `text` | the thought, as plain text | needed; at most 10,000 characters |
| `quote` | the words the thought is about, copied from the note | `say` only; at most 3,000 characters |
| `sketch` | one picture | optional; one to an answer |

Any other key is refused.
A quote is matched by its letters and digits, so case, spacing and markdown marks do not decide.
A quote with no letter or digit is matched by its characters as they are, white space aside, and only when one of them is an emoji or a symbol: a quote of punctuation alone is refused.
The first place the words stand in the note is the one taken: quote enough words to name one place.
With `--request` the quote is not used, since the answer joins the thought of that request.
A note keeps five thoughts you started under quotes open: a sixth you start resolves the oldest one the user never answered.
A call of the user's is never refused for that count, so more than five can be open.

## Sketches

A `sketch` is an object with a `kind`.
Pick the kind by what the passage holds: numbers are a `chart`, steps in order a `flow`, things side by side a `compare`, calls that nest a `stack`, and any other picture a `drawing`.

| `kind` | Keys | Limits |
|---|---|---|
| `chart` | `type`, `points`, optional `unit` | `type` is `bar`, `line`, `pie` or `dot`; 2 to 12 points, each `{"label", "value"}` with a finite number as its value; no value below zero in a `bar` or a `pie`; a `pie` has 2 to 6 slices that add up to more than zero |
| `flow` | `steps` | 2 to 7 steps, each a string |
| `compare` | `columns` | 2 to 3 columns, each `{"label", "items"}` with 1 to 6 items |
| `stack` | `frames` | 2 to 7 frames, each `{"call"}` with an optional `returns` |
| `drawing` | `svg` | the next section |

In the first four, each takes an optional `title`, every string holds at most 200 characters and is not blank, and a key not named here is refused.

```json
{"kind": "chart", "type": "bar", "unit": "%", "title": "Signup conversion", "points": [{"label": "before", "value": 5}, {"label": "after", "value": 4}]}
{"kind": "flow", "title": "A lookup", "steps": ["Hash the key", "Pick the bucket", "Walk its chain"]}
{"kind": "compare", "columns": [{"label": "Chaining", "items": ["A list in each bucket"]}, {"label": "Open addressing", "items": ["The next free slot"]}]}
{"kind": "stack", "frames": [{"call": "fact(2)"}, {"call": "fact(1)", "returns": "1"}]}
```

## A drawing

A drawing is an SVG you write.
It reaches the page as one image a step, so nothing in it runs and it cannot read the page's colours.

- **Root.** `<svg xmlns="http://www.w3.org/2000/svg" viewBox="...">`: the namespace and the `viewBox` are both needed.
- **Shapes and text only.** `svg`, `g`, `path`, `line`, `polyline`, `polygon`, `rect`, `circle`, `ellipse`, `text`, `tspan`, `title`, `desc`, `defs` and `use`.
  Any other element is refused, `marker`, `style` and `image` among them.
- **Five inks.** Write a colour as `var(--ink)`, `var(--graphite)`, `var(--faint)`, `var(--rule)` or `var(--wash)`: `av` writes each ink's colour into the images.
  Any other `var(...)` is refused.
- **Steps.** A part with `data-step="2"` shows from step 2 on, and a part with none shows in every step.
  Steps run 1, 2, 3 with no gap, at most 12, and each needs a `data-caption` on one of its parts: the sentence shown with that step.
  On a step's part, `data-dim="1"` fades step 1 from then on and `data-hide="1"` takes it away; each names earlier steps, with commas between them.
- **Nothing from outside.** No `on...` attribute, DOCTYPE or entity, and an `href` points at `#id` inside the drawing.
  No attribute value but a `data-...` one holds `//`, a backslash, `javascript:` or a `url(...)` that is not `url(#id)`.
  A `data-...` value is read as text and is not held to that rule: a `data-caption` is a sentence, and may hold an address or a path.
- **No `use` of a `use`.** A `use` repeats a part, but not a part that is a `use` or holds one.
- **Size.** At most 64 KB (65,536 bytes) and 32 levels deep.

```xml
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 120">
  <rect width="320" height="120" fill="var(--wash)"/>
  <g data-step="1" data-caption="A key hashes to one bucket.">
    <rect x="20" y="40" width="90" height="40" fill="none" stroke="var(--ink)"/>
    <text x="65" y="65" text-anchor="middle" font-size="13" fill="var(--ink)">bucket 3</text>
  </g>
  <g data-step="2" data-caption="A second key that lands there joins its chain." data-dim="1">
    <path d="M110 60 H150" stroke="var(--rule)"/>
    <rect x="150" y="40" width="90" height="40" fill="none" stroke="var(--graphite)"/>
  </g>
</svg>
```

Send a drawing as a file of its own, with `--svg`:

```bash
av thought say plan.md answer.json --svg drawing.svg --request 7a56
```

`--svg` makes the file the answer's sketch, so `answer.json` then holds no `sketch` of its own.
