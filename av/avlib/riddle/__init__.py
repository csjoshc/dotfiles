"""The thoughts av keeps beside a note: what a riddle note is, and the shape of its thoughts file.

A note is the owner's markdown file; its `riddle:` front-matter block is the setup (`goal`, `tell`,
`persona`, `voice`, `eagerness`). Its words are what `avlib.render.render_bytes` draws, and a
block is one rendered piece that names its source lines. A quote is the words a thought is about,
kept as the page shows them, and its lines are those source lines ("12" or "12-14"). Its prefix is
the text that stood just before the quote when the owner selected it: where the quote's words stand
more than once in those lines, it tells which place is meant. A call is what the owner asks for
(challenge, ask, draw, reply or chat), a turn the calls sent at once. A thought is one conversation
about one quote, or about the whole note: an id, a state (open, resolved, dismissed) and messages,
each by `riddle` or by `you`. A message of riddle's may carry a sketch (a chart, flow, compare or
stack) or a drawing, an SVG in steps that names only the five inks (`ink`, `graphite`, `faint`,
`rule`, `wash`). A drawing holds no `marker`, and a `use` in it points at no part that holds a
`use`: a chain of either multiplies what a browser draws.

`acts` writes thoughts only beside a riddle note: one whose front matter has a `riddle:` key.
Any other note is shown and exported all the same, with the thoughts it has.
An export is the note as it is, with the thoughts that are not dismissed under it when asked for.
It writes every text of those thoughts so that a Markdown reader shows it as plain text.

A refusal is an act that changed nothing, in one sentence.
Its kind is what a caller branches on, so nobody reads a sentence to tell two refusals apart:

    invalid   what was sent breaks a rule, or the note is not one the act takes
    stale     the thoughts file is not at the revision the caller read
    answered  the request named was answered or declined before
    newer     a newer av wrote the thoughts file
    foreign   the thoughts file is not one av wrote
    missing   the note is not there

A stored file that breaks a rule is `invalid` when `thoughts` checks it.
`acts` refuses it as `foreign`, the kind of a file that is no JSON, and names the file.

The thoughts file is `<note>.riddle.json`, written by the av server alone. Version 1:

    {"version": 1, "thoughts": [{"id": 1, "quote": "...", "prefix": "...", "lines": "9",
     "state": "open",
     "messages": [{"by": "you", "text": "...", "at": "2026-11-20T05:00:00Z", "request": "...",
                   "call": "challenge"},
                  {"by": "riddle", "text": "...", "at": "2026-11-20T05:00:09Z", "agent": "claude",
                   "request": "..."}]}]}

`quote` is null and `lines` "" for a thought on the whole note; `request` names the av request a
message came from or answers; `waiting` and `none` mark answers still due or declined. `prefix` is
kept for a thought the owner's call on a passage opened, when the page sent text with the call. A
thought may lack it, and one riddle started always does: of its quote the first place is taken.
`at` is when a message was written, in UTC to the second, and `agent` the harness that wrote a
message of riddle's; a message may lack either.
`acts` writes `at` on every message it stores: the time now, unless its caller hands one.
It writes `agent` on a message of riddle's when its caller hands a name.
Caps: text 10,000 characters, quote 3,000, prefix 60, request and agent 64; a turn 50 calls; an id
2**53 - 1; a line number nine digits; a string of a sketch 200 characters; a drawing 65,536 bytes,
12 steps and 32 levels deep.

A write is whole or not at all, and holds the note's lock from its read to its write.
The lock is one a note under any spelling of the note's name, and two av processes share it.
There are two while a server whose code changed hands over to the next (`avlib.restart`).

Version 1 is frozen once av writes a file. Every act reads what is stored by the rules of new data
(`thoughts.kept`), so a rule added later would refuse the files already written. A change that
refuses data version 1 accepted, or that adds a key every file must hold, therefore takes a new
version number, and a file of a later version is refused as one a newer av wrote. `prefix` came
later as a key a thought may lack, so every file written before it reads as it did. An av from
before it refuses a file that holds one as a file it did not write, not as a newer av's.

`checks` imports no other module of the package, and any of them may import it. `thoughts` takes
its caps and its calls from `avlib.kinds`, av's one place for them, and also imports `anchor`,
`drawing` and `sketches`: it is where a sketch is sent to its checker, and a
stored drawing is checked again when its frames are made (`drawing.frames`). `acts` puts an act
together from `anchor`, `checks`, `drawing`, `export`, `setup`, `store` and `thoughts`: it reads a
drawing's frames through `drawing`, and does not import `sketches`. This file is the overview: it
holds no code and re-exports nothing, so a caller imports the module it needs
(`from avlib.riddle import checks`).
"""
