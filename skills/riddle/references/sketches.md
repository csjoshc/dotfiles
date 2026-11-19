# Sketches a thought can carry

A sketch is the `sketch` key of an answer, or an SVG file passed with `--svg`.
`riddle.py` refuses one the page cannot draw and names the broken rule.
`title` is optional on a chart, a flow, a compare and a stack.

## Chart

```json
{"kind": "chart", "type": "bar", "unit": "ms", "title": "p50 in the beta",
 "points": [{"label": "before", "value": 180}, {"label": "after", "value": 120}]}
```

- `points`: 2 to 12, each a `label` and a finite `value`.
- `bar`: amounts measured from zero, none negative.
- `line`: the points in their order; each number is printed when there are seven or fewer.
- `pie`: 2 to 6 slices of one whole, none negative.
- `dot`: one dot a point, on a scale from the least value to the greatest.
- `unit`: `%`, a currency sign, or a word such as `ms`.

## Flow

```json
{"kind": "flow", "title": "A two-word query", "steps": ["Look up each word's list", "Keep what is in both lists"]}
```

2 to 7 steps, one action a step.

## Compare

```json
{"kind": "compare", "columns": [
  {"label": "Per query", "items": ["One entry serves every user", "Stale for everyone at once"]},
  {"label": "Per user", "items": ["Ranking stays personal", "Memory grows with users"]}]}
```

2 to 3 columns of 1 to 6 items.
Item n of each column answers the same question.

## Stack

```json
{"kind": "stack", "frames": [{"call": "fib(3)", "returns": "2"}, {"call": "fib(2)", "returns": "1"}]}
```

2 to 7 frames, the outermost call first; `returns` is optional.
The page pushes one call a stage, then returns them from the top.

## Drawing

Write an SVG file and pass it with `--svg`:

- The root is `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 H">`.
- The first `<text>` states the point as a sentence.
- Shapes and text only: `g path line polyline polygon rect circle ellipse text tspan title desc defs marker use`.
- Colour comes through `style`, from `var(--ink)`, `var(--graphite)`, `var(--faint)`, `var(--rule)` and `var(--wash)`; the page sets them for light and dark.
- When the idea unfolds in steps, wrap each in `<g data-step="N" data-caption="One sentence on what changed.">`, numbered from 1, two to seven steps.
  `data-dim="1,2"` fades earlier steps and `data-hide="1"` removes them.
- Label in the drawing every part a caption names.
- Keep each line of text inside the 320 units: about 36 characters at the page's 15px.
- A filled shape hides what was drawn before it: draw a step's fill before the text it sits under, or repeat that text inside the step.

The script checks the root, the shapes, that nothing loads from outside the drawing, and the step numbers, captions and fades.
A new drawing plays its steps once on the page, then rests on the last.
