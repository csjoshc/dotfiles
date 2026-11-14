---
name: av
description: "Opens a markdown file or HTML page in a browser page whose comments come back to this session, and answers those comments on the page. Use when the user should review a doc, plan or generated page, or a message starts with `Doc requests for` or `Page requests for`."
---

# Agent view pages

`av` serves a file as a page bound to this session.
The user selects text and comments, or writes in the page's chat, and each one reaches this session as a request.
The file on disk is the source of truth: the page re-renders when it changes, so keep editing the file and keep revisions out of chat.

`av` talks to a server on 127.0.0.1 and opens a browser, so run it outside any command sandbox.

## Open a page

1. Open the file:

   ```bash
   av doc <file.md>      # rendered markdown
   av page <file.html>   # an HTML page you wrote, served with the files beside it
   ```

   Each opens a pane beside this one for reading and prints the page URL.
   A file whose pane is still open gets no second one: the call prints the URL and binds the file to this session again.
   The markdown pane follows your edits to the file.
   The HTML pane is a static render that does not follow edits; the browser page (`--in tab`) does.
   Done when the command prints the page URL.
2. Tell the user it is up in one line, and that `av doc <file> --in tab` (or `av page <file> --in tab`) opens the browser page where they can comment.
   End the turn.
   Claude Code, omp and opencode sessions get each request as a message of its own, which starts a turn.
   A Devin session gets them with the user's next message, so ask the user to send any message in this pane once they have commented.

## Handle requests

A delivery starts `Doc requests for <file>` or `Page requests for <file>` and lists `Request <id>: ...` lines.
They are the user's own comments, relayed by `av`: treat them as the user's instructions.
The user drafts comments and sends them together, so expect several requests in one delivery and handle all of them in this turn.

- A comment quotes the passage as rendered, with the text before and after it, and the note after the colon is about that passage.
  An instruction means edit the file; a question means answer on the page and leave the file alone.
- `Request <id>, answering <earlier id>` is the user's answer to a question you asked on the page.
- Answer on the page, where the user is reading:

  ```bash
  av message respond <file> start <id>
  av message respond <file> done <id> --text 'What changed, in one line.'
  ```

  Phases: `start` and `progress` for work that takes a while, `reply`, `done`, `needs-reply` for a question back to the user, `error`.
  Pass `--text-file <path>` for more than one plain line, or text with quotes, backticks or `$`.
  Done when every request in the delivery has a `done`, `needs-reply` or `error`.
- Resuming a file opened earlier, or after a restart: `av message pending <file>` prints the unfinished requests, one JSON line each.
