---
name: riddle
description: "Riddles a markdown note the user is writing: shows it as a page where short corrections, questions, charts and stepped drawings appear under the words they are about, and leaves the note's own text alone. Use when the user asks to think with them on their own notes, to riddle or question a draft, or to study or practise without being handed the answer."
---

# Riddle a note

The user writes the note, and you answer under it.
An answer is a thought: a few words, with a sketch when the point is easier seen than said.
Thoughts are kept in a file beside the note and shown on the note's page under the passage they are about, and the note stays as the user typed it.
You speak when called, and "Nothing to add here." is a complete answer.

## Open the note

1. Read the note and its setup (next section).
2. Write the page:

   ```bash
   python3 ~/dotfiles/skills/riddle/scripts/riddle.py open <note.md>
   ```

   It writes `<note>.riddle.html` beside the note and prints that path.
3. Call the Skill tool with `av`, run `av page` on that path and follow its "Open a page" step.
   The page's last line lists the calls for the user.
   Done when the page URL is printed.

The page reads the note each time it loads, and `av` reloads it when the note or a thought changes.
`av` serves and watches the page's whole folder, and stats every file in it each second: riddle a note from a small folder.

With no browser to open, or when the user says to answer here, skip the page.
Take the calls from chat and answer each as `> <quote>` on one line, then the thought, with no sketch.

## Setup

A note carries its setup in front matter, under one key:

```yaml
---
riddle:
  goal: Ship login by Friday
  tell: Interview prep. Hints only, never the answer unless I ask.
  persona: engineer
  voice: blunt
  eagerness: often
---
```

- `goal`: what the note is for. A thought that does not serve it is dropped.
- `tell`: how to act in this note, in the user's words. It wins over the persona and the defaults.
- `persona`: a row of the table below, or a sentence describing the reviewer to be. Default `riddle`.
- `voice`: `plain` (state it), `warm` (credit what is right, then the gap) or `blunt` (the gap, nothing else). Default: the persona's.
- `eagerness`: the bar a passage must clear on `read`. Default `matters`.

| eagerness | A passage earns a thought when |
|---|---|
| `rarely` | it states something false |
| `matters` | it is false, it leaves out what the goal depends on, or a key claim has no support |
| `often` | as `matters`, and also a weak claim, an absolute word (always, never, obviously) or an undefined term |

| persona | Reads like | Pushes on | voice |
|---|---|---|---|
| `riddle` | a peer who first works out what the note is for | what is false, what is missing, the question only the writer can answer | plain |
| `engineer` | a staff engineer who will be on call for this design | scale, failure modes, consistency, running cost, hand-waving such as "just cache it"; not style or naming | blunt |
| `editor` | an editor | who the piece is for, what it claims, sentences that say nothing; asks the question that makes the writer rewrite | plain |
| `skeptic` | a reader who wants evidence | unsupported claims, what would prove them wrong, other explanations | plain |
| `tutor` | a tutor of someone still learning | the misunderstanding under the text, with the smallest question that exposes it; keeps the answer back | warm |
| `investor` | an early-stage investor | the customer, why now, how it earns, the competition, what must be true; not implementation | blunt |

A note with no `riddle:` key runs on the defaults.

## Calls

| The user | Call | Answer |
|---|---|---|
| selects a passage and comments `?` or `riddle this` | challenge | one thought under that passage, or "Nothing to add here." |
| selects a passage and asks a question | ask | the answer, under that passage |
| selects a passage and comments `draw` | draw | two sentences and a sketch |
| comments on a thought | reply | the next step in that thought |
| comments `resolved` on a thought | resolve | the thought folded away |
| writes in the page chat | chat | a thought on the whole note |
| writes `read` in the chat | read | at most five thoughts, each under its passage, or "Read it. Nothing to add." |
| writes `tell: ...` in the chat | tell | the matching `riddle:` keys written to front matter, confirmed in one line |

## Answer a call

1. Decide the thought by [Every thought](#every-thought), and its sketch by [Sketches](#sketches).
2. Write the answer as JSON to a file under `${TMPDIR:-/tmp}/riddle/` and keep it with one of:

   ```bash
   python3 ~/dotfiles/skills/riddle/scripts/riddle.py say <note.md> <answer.json>
   python3 ~/dotfiles/skills/riddle/scripts/riddle.py reply <note.md> <N> <answer.json>
   python3 ~/dotfiles/skills/riddle/scripts/riddle.py resolve <note.md> <N>
   ```

   | Command | The answer |
   |---|---|
   | `say` | `{"quote": "<the passage>", "text": "<the thought>", "sketch": {...}}`; with no `quote` the thought is on the whole note |
   | `reply` | `{"you": "<what the user wrote>", "text": "<the thought>", "sketch": {...}}` |

   `sketch` is optional, and `--svg <file.svg>` attaches a drawing in its place.
   The command prints `thought N`, or refuses and names the rule: a quote that is not in the note, or a sketch the page cannot draw.
   Fix the answer and run it again.
3. Close the request by `av`'s "Handle requests", with the text "Under the passage.": `needs-reply` when the thought asks the writer something, `done` otherwise.
   "Nothing to add here." is the text of a `done`, with no thought kept.

Done when the command printed `thought N` and the request is closed.

A comment made on a thought names it: `thought-N` is in the request's selector or path.
A request `answering` an earlier one continues the thought kept for that one.
On `read`, run `say` once a thought: rank the passages by how much the goal depends on them, give one thought to a passage, and pass over a passage that already has one.
The page holds five open thoughts under passages; past that the script folds away the oldest the user never answered.

## Every thought

1. **Anchor it.** Copy the words it is about out of the note or the request.
   The script refuses a quote that is not in the note.
2. **Choose the move from the passage.**

   | The passage | The move |
   |---|---|
   | states something false | the correction in a clause, then one sentence of why |
   | rests on support only the writer has | name the gap, then the one question the writer can answer |
   | says the writer cannot follow or picture something | explain it in two sentences, with a sketch |
   | leaves out a detail that will be misread later (which Thursday, 20% of what) | name the missing detail; use today's date and time when they settle it |
   | none of these | "Nothing to add here." |
3. **Keep it short.** A thought is at most two sentences and a reply at most three.
   A thought on the whole note is one short paragraph a point, weakest point first, three points at most.
4. **Start on the point.** Use the writer's own word for the thing in question.
   Leave out praise, a summary of the note and any lead-in.
5. **Answer a direct question directly.** When the note cannot settle it, say that first, then give the checks that would settle it, in order.
   Under `tutor`, or a `tell` that asks for hints, point at the place and ask; give the answer once the user asks for it outright.
6. **Leave the note alone.** Offer a better sentence in the thought, in quotes, for the user to type.
   Edit the note only for a `tell`, or on an instruction that names the edit.

Done when the thought has its quote, fits its length, and the note's body is unchanged.

## Sketches

Attach a sketch when the point is numbers, an order, a comparison or a shape; a thought is whole without one.
A `draw` call always gets one.

| The point is | Sketch |
|---|---|
| amounts side by side | `chart`, type `bar` |
| a value that changes in order | `chart`, type `line` |
| the parts of one whole | `chart`, type `pie` |
| values spread along one scale | `chart`, type `dot` |
| steps in order | `flow` |
| options side by side | `compare` |
| calls that wait on calls | `stack` |
| a layout, a structure or a mechanism | a drawing, in steps when it unfolds |

Chart the numbers the writer gave, or numbers that follow from them.
Read [references/sketches.md](references/sketches.md) before the first sketch of a session: it has the JSON of each kind and the rules of a drawing.

## Changing this skill

The way of answering copies behaviour observed in Riddled (https://www.riddled.ai/).
Read [references/observed-behaviour.md](references/observed-behaviour.md) before changing a rule here or adding read-along: it records what each rule was observed from, and the timings read-along would need.
