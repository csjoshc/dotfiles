"""The thoughts av keeps beside a note: what a riddle note is, and the shape of its thoughts file.

A note is the owner's markdown file; its `riddle:` front-matter block is the setup (`goal`, `tell`,
`persona`, `voice`, `eagerness`). Its words are what `avlib.render.render_markdown` draws, and a
block is one rendered piece that names its source lines. A quote is the words a thought is about,
kept as the page shows them, and its lines are those source lines ("12" or "12-14"). A call is what
the owner asks for (challenge, ask, draw, reply or chat), a turn the calls sent at once. A thought
is one conversation about one quote, or about the whole note: an id, a state (open, resolved,
dismissed) and messages, each by `riddle` or by `you`. A message of riddle's may carry a sketch (a
chart, flow, compare or stack) or a drawing, an SVG in steps that names only the five inks (`ink`,
`graphite`, `faint`, `rule`, `wash`). A refusal is an act that changed nothing, in one sentence.

The thoughts file is `<note>.riddle.json`, written by the av server alone. Version 1:

    {"version": 1, "thoughts": [{"id": 1, "quote": "...", "lines": "9", "state": "open",
     "messages": [{"by": "you", "text": "...", "request": "...", "call": "challenge"}]}]}

`quote` is null and `lines` "" for a thought on the whole note; `request` names the av request a
message came from or answers; `waiting` and `none` mark answers still due or declined.

Every module may import `checks`; only `acts` imports them all. This file is the overview: it
holds no code and re-exports nothing, so a caller imports the module it needs
(`from avlib.riddle import checks`).
"""
