# The av UX contract

The seam map for the two surfaces a user meets: the frame bridge between a page and its shell, and the
routes the shell's own page posts to. A test that crosses both surfaces in a browser pays for both; this
file says where each end is, what it enters, and which test pins it.

## Contents

- The two surfaces
- The rule for tests
- Frame bridge messages
- Page, board, API and content routes
- Live board events
- Browser tests that stay
- Keeping this map true

## The two surfaces

**The frame bridge** is av's script in a framed page (`av/client/bridge.js`) talking to the page's shell
(`av/client/shell.js`). It carries observations only: the page says what the user pointed at and where it
is, the shell says how the page is shown (mode, theme, marks). Neither side can ask the other to run
anything, and every message in both directions is checked by `bridgeMessage` in `av/client/capture.js`,
against the caps the shell sends in `init`.

**The shell routes** are the page's own origin: a JSON post to `/p/<signed id>/<route>` on port 7531.
`shell.Page.do_POST` refuses a post that is not the shell's own (`from_its_shell`), then dispatches to
`board_api.POSTS`, then to `shell._POSTS`, then to `/request`. A route's answer is page data; a route that
runs something enters `avlib/`.

## The rule for tests

- **Test one end at its handoff.** A browser test that asserts "the press posts this verb" and "the view
  draws this button" is a component test plus a route test with Chrome in the middle. Move the view to a
  component test (`av/web/test-components.sh`, happy-dom, no server) and the post to a route test (the
  in-process `servers` fixture), then delete the browser test.
- **The backend half of a board journey** is the route it posts and the `avlib` call that route enters.
  The route test asserts the handoff, not the behavior behind it: that behavior has its own test
  (`tests/av/act/`, `board_reviews_test.py`, and so on).
- **A browser test that stays** asserts what only a drawn page can answer: paint and contrast, focus
  order, a real key press, a real navigation, a live event arriving while a dialog is open.
- **A test of a view's fields is not a UI test.** A label, a line, a column or a button order comes from
  `views.snapshot`, so a Python test of the view is enough.

## Frame bridge messages

Both directions are validated by `bridgeMessage` (`av/client/capture.js`); a message of the wrong shape,
an unknown type, or a value over its cap is dropped. `tests/av/client_test.py` pins that table, including
the rule that a page cannot hand the shell a field its shape does not name.

| Message | Direction | The receiving side enters | Pinned by |
|---|---|---|---|
| `ready` | page to shell | the shell matches it to the frame's load, answers `init` and `theme` | `tests/av/browser_test.py` (real frame) |
| `selected` | page to shell | `requestFor` -> `point` opens the comment box about the passage | `tests/av/client_test.py`, `tests/av/browser_test.py` |
| `picked` | page to shell | `requestFor` -> `point` opens the comment box about the element | `tests/av/client_test.py`, `tests/av/browser_test.py` |
| `open` | page to shell | `servedHere` -> `location.href` for a link to another of av's pages | `tests/av/browser_test.py` |
| `escape` | page to shell | `setPicking(false)`; no comment is discarded | `tests/av/browser_test.py` |
| `pick-toggle` | page to shell | `setPicking` | `tests/av/controls_test.py` |
| `init` | shell to page | the bridge takes the shell's origin, the caps and the mode | `tests/av/browser_test.py` |
| `mode` | shell to page | `picking` | `tests/av/browser_test.py` |
| `theme` | shell to page | `data-av-theme` on the page's root and the marks' host | `tests/av/browser_test.py` |
| `highlight` | shell to page | `drafted`, then `drawMarks` marks the targets the shell named | `tests/av/browser_test.py` |

A new message type is a row here, a case in `bridgeMessage`, and a row in `client_test.py`.

## Page, board, API and content routes

The complete list, with each method and the body fields it reads, is `tests/av/routes_matrix_specs.py`.
`tests/av/routes_matrix_test.py` reads the server's own tables and dispatchers and fails a route that has
no row there, so a route cannot be added without one. This table maps each family to the function it
enters; it is not a second list to keep in step.

| Route family | The route enters | Pinned by |
|---|---|---|
| `GET /p/<signed>/` (doc, HTML page) | `pages.doc_page` / the HTML page's shell, `render.render_markdown` | `tests/av/pages_test.py`, `routes_shell_test.py::test_page_capability_isolation` |
| `GET /events` | `deliver.subscribe`, `board_stream.open_stream`, `deliver.thread_snapshot` | `tests/av/board_events_test.py`, `board_stream_test.py` |
| `GET /source` | `doc_edit.source` | `tests/av/doc_edit_page_test.py` |
| `POST /save` | `doc_edit.save` | `tests/av/doc_edit_routes_test.py` |
| `POST /theme` | `common.choose_theme` | `tests/av/routes_shell_test.py` |
| `POST /request` (`requests` for a batch) | `_filed` -> `deliver.submit_request` / `submit_requests` | `tests/av/routes_shell_test.py`, `tests/av/threads_test.py` |
| `POST /thought`, `/turn` | `riddle.press`, `riddle.turn` | `tests/av/riddle/` |
| `GET /board.json` | `views.snapshot(joined.gather())`, `views.rules` | `tests/av/board_api_test.py` |
| `GET /task.json` | `view_detail.detail` | `tests/av/board_api_test.py` |
| `POST /act` | `board_posts._step` -> `act.step` -> `act._RUN[verb]` | `tests/av/routes_matrix_test.py`, `routes_board_posts_test.py`, `tests/av/act/` |
| `POST /start-plan`, `/cancel-plan` | `act.start_plan`, `act.cancel_plan` | `tests/av/board_plans_test.py`, `routes_matrix_test.py` |
| `POST /create`, `/create-plan` | `act.create`, `act.create_plan` | `tests/av/board_tracker_test.py`, `routes_matrix_test.py` |
| `POST /diff` | `act.view_changes` | `tests/av/routes_matrix_test.py` |
| `POST /reply` | `act.reply` | `tests/av/routes_matrix_test.py`, `tests/av/act/` |
| `POST /pull`, `/merge` | `act.merge_plan`, `act.merge` | `tests/av/routes_matrix_test.py`, `tests/av/board_ui/journey_board_together_test.py` |
| `POST /register`, `/ticket` | `act.register_passkey`, `deliver.show_bound` | `tests/av/routes_matrix_test.py` |
| `API /api/*` (7530, bearer token) | `Api.do_GET` / `do_POST` -> `deliver`, `harness`, `acp`, `riddle` | `tests/av/routes_matrix_test.py`, `tests/av/cli_test.py` |
| `content /__av/` and the page (7532) | `content.named_page`, `content.BRIDGE_TAG`, `transport` | `tests/av/content_test.py`, `transport_test.py`, `proxy_test.py` |
| `window /passkey/<challenge>` | `passkey.options_of`, `passkey.deliver` | `tests/av/routes_matrix_test.py` |

## Live board events

The board page's stream is the other half of its contract: `views.EVENTS` is `snapshot`, `task`, `agent`,
`permission`, `removed`, `repo` and `activity`. `av/web/src/live.js` dispatches each event's payload as the
store action of the same name, and the client draws nothing from a poll. The server side is pinned by
`tests/av/board_events_test.py` and `board_stream_test.py`; the rendered result is the board UI journey's,
and only a browser can say a card moved without a reload.

## Browser tests that stay

A test under `tests/av/board_ui/` or `tests/av/browser_test.py` that survives the triage names the one
assertion it makes that a component test or a route test cannot: `# browser reason: <assertion>` on the
test function. The convention and the grep are in `skills/tdd/FAST.md`.

The board's live behaviour is the honest remaining case: a `task` event arriving while the drawer is open,
a press that starts an agent and the card turning Working from the stream, a dialog that holds the focus
after a refusal. A field of a view, a button order, a posted verb, a label or a column is not.

## Keeping this map true

- The route list is read from the server, not written here: a route added without a matrix row fails
  `routes_matrix_test.py`.
- The bridge list is the validator's table in `capture.js`; `client_test.py` fails a message whose shape
  it does not cover.
- The browser census is the `browser reason:` lines: `grep -rn 'browser reason:' tests/` lists every test
  still in Chrome and what it is there for.
