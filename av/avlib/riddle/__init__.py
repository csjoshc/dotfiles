"""The thoughts av keeps beside a note: what a riddle note is, and the shape of its thoughts file.

A note is the owner's markdown file; its `riddle:` front-matter block is the setup (`goal`, `tell`,
`persona`, `voice`, `eagerness`). Its words are what `avlib.render.render_bytes` draws, and a
block is one rendered piece that names its source lines. A quote is the words a thought is about,
kept as the page shows them, and its lines are those source lines ("12" or "12-14"). A call is what
the owner asks for (challenge, ask, draw, reply or chat), a turn the calls sent at once. A thought
is one conversation about one quote, or about the whole note: an id, a state (open, resolved,
dismissed) and messages, each by `riddle` or by `you`. A message of riddle's may carry a sketch (a
chart, flow, compare or stack) or a drawing, an SVG in steps that names only the five inks (`ink`,
`graphite`, `faint`, `rule`, `wash`). A refusal is an act that changed nothing, in one sentence.

The thoughts file is `<note>.riddle.json`, written by the av server alone. Version 1:

    {"version": 1, "thoughts": [{"id": 1, "quote": "...", "lines": "9", "state": "open",
     "messages": [{"by": "you", "text": "...", "at": "2026-11-20T05:00:00Z", "request": "...",
                   "call": "challenge"},
                  {"by": "riddle", "text": "...", "at": "2026-11-20T05:00:09Z", "agent": "claude",
                   "request": "..."}]}]}

`quote` is null and `lines` "" for a thought on the whole note; `request` names the av request a
message came from or answers; `waiting` and `none` mark answers still due or declined. `at` is when
a message was written, in UTC to the second, and `agent` the harness that wrote a message of
riddle's; a message may lack either.
Caps: text 10,000 characters, quote 3,000, request and agent 64; a turn 50 calls; an id 2**53 - 1.

Version 1 is frozen once av writes a file. Every act reads what is stored by the rules of new data
(`thoughts.kept`), so a rule added later would refuse the files already written. A change that
refuses data version 1 accepted, or that adds a key, therefore takes a new version number, and a
file of a later version is refused as one a newer av wrote.

`checks` imports no other module of the package, and any of them may import it. `thoughts` also
imports `anchor`, `drawing` and `sketches`: it is where a sketch is sent to its checker. `acts` puts
an act together from `anchor`, `checks`, `export`, `setup`, `store` and `thoughts`, and imports
neither checker of a sketch. This file is the overview: it holds no code and re-exports nothing, so
a caller imports the module it needs (`from avlib.riddle import checks`).
"""
