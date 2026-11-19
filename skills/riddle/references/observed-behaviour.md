# What Riddled was observed to do

The evidence behind the rules in `SKILL.md`, taken on 2026-11-19 from three places:
the public pages and client code of https://www.riddled.ai/, the maker's demo (https://www.youtube.com/watch?v=UyPbjmLUtEo), and seven calls made in one scratch note on a free account.
The prompts and the choice of model run on the server and were not observed.
Everything below is what the client sends, enforces or shows.

## Calls

The client makes one kind of request, tagged with a task, and sends the whole note text with each.

| Task | Started by | Carries | Comes back |
|---|---|---|---|
| `read` | a pause in typing, in read-along mode | the lines not yet read | nothing, or a thought |
| `answer` | a typed line that names Riddled or the persona | the same | a thought |
| `ask` | a selection, with or without a question | the selection, up to 3,000 characters | a thought |
| `visualize` | a selection | the selection | a thought of kind sketch |
| `draw` | a thought or message flagged as needing a drawing | its id | the drawing |
| `reply` | the user answering in a thread | the message | a message, and whether the thread is resolved |
| `chat` | the note's chat box | the message and the text near the cursor | a message |

A thought has a kind (question, sketch or reply), the quote it hangs on, and a list of messages.
A drawing is a second request after the text: the text took 2 to 5 seconds and the drawing 24.

## Rules the client enforces

- A thought whose quote is not in the note is thrown away.
- A sentence that already carries a thought gets no second one.
- A note holds five open thoughts; past that, the oldest one the user never answered is resolved.
- On a selection, an empty answer shows "Riddled had nothing to add there."
- Export puts the threads under the note as `> quote`, then `**Riddled:**` and `**You:**` lines, and can leave them out.

## Read-along timing

Not built here: skill scripts do not schedule agent work.
A later build would need these.

| What | Value |
|---|---|
| Pause before reading, line ends in `?` | 1.2 s |
| Pause, sentence finished | 1.6 s |
| Pause, mid-sentence | 3.5 s |
| "Slow" setting | doubles the pause, unless the line names Riddled |
| Between two reads | at least 10 s |
| After a thought was shown | at least 8 s |
| Text read | the last 8 blocks (60 after a paste), only lines not read before |
| Skipped | a passage with no word of two letters, no `?`, no greeting and no name |

## Setup

- A note stores a goal, a free-text instruction, the read-along switch and a persona.
- A persona has a name, a tagline, an approach in free text (up to 4,000 characters), a voice and an eagerness.
- Voices: plain, warm, blunt, riddle.
- Eagerness: rarely ("only when something is clearly off"), when it matters, often ("pushes on more of what you write").
- Built-in personas: the default, staff engineer, editor, skeptic, Socratic tutor, investor.
- The default's approach: work out what the writing is for, speak for what is false or missing, for knowledge that changes the picture and for the question only the writer can answer, and otherwise let them write.

## Drawings

- Kinds: a free drawing (SVG), a flow of steps, a comparison in columns, a call stack, a Mermaid diagram, and bar, pie, line and dot charts.
- A free drawing is an SVG 320 units wide with round line caps, text of 11 to 18 px, and colour only from page variables.
- Its first text line states the point as a sentence.
- Steps are groups marked `data-step`, each with a `data-caption`; `data-dim` and `data-hide` name earlier steps to fade or remove.
- The client keeps a short list of allowed tags and attributes and drops the rest.

## Captured answers

| Call | The writer's text | What came back |
|---|---|---|
| `read` | a 20% drop the week after a redesign, "so the redesign caused the drop" | two sentences: timing makes it a suspect and not a cause, then whether a group on the old design avoided the drop |
| `read` | "Standup moved to Thursday at 10." | nothing |
| `read` | "I can't picture how a hash table resolves collisions with chaining." | a two-sentence explanation, then a drawing |
| `reply` | "We had no holdout group. Just tell me what the real cause was." | three sentences: the cause is not known from this evidence, what to check first and next, what test would settle it |
| `ask` | the standup line, selected | one sentence: which Thursday, given today's date, and AM or PM |
| `chat` | "Check my understanding of this note. What is weakest?" | three short paragraphs, weakest first, a tighter sentence offered in quotes, and the third line named as not a flawed claim |
| seeded | "Photosynthesis happens in the mitochondria." | "In the chloroplasts, actually.", one sentence of why, and a drawing |

## Where this skill differs

- Calls only: no read-along.
- Thoughts show under their passage on a page of riddle's own, which `av` reloads; `av` carries the comments.
- Sketch kinds: the stepped drawing, bar, line, pie and dot charts, a flow, a comparison and a call stack. No Mermaid kind.
- Not built: the `riddle` voice, web lookup, speech, images.
