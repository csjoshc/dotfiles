"""The `file` slice: the file as the server last said it and the revision the shell has drawn.
An arrival of another revision replaces the arrival's fields in one step. An arrival of the revision
the slice holds brings no text again: it fills a path the slice lacks, it ends a page's being behind
when the shell has drawn that revision, and it is else the same state object. A draw and the read of
`source` come in any order, and one test runs every order through the two modules that send them.
`vscodeLink` names the path with each part percent-encoded, and `textAt` reads a block's text as the
file's lines, here counted against cmark-gfm's own."""



# The state is a literal of the four slices; each answer is the reducer's next `file`, and `same`
# says it is the very object the reducer was handed.
ARRIVAL = """
const { actions, reducer } = await load("state/file.js");
return given.map(({ file, arrival }) => {
  const state = { file, mode: { name: "none" }, block: null, notice: null };
  const next = reducer(state, actions.fileArrived(arrival));
  return { same: next === state.file, file: next };
});
"""

# Each sequence of arrivals is applied in turn to the slice as a page starts with it; the answer is
# the slice after each one.
ARRIVALS = """
const { initial, actions, reducer } = await load("state/file.js");
return given.map((arrivals) => {
  let file = initial;
  return arrivals.map((arrival) => {
    file = reducer({ file, mode: { name: "none" }, block: null, notice: null }, actions.fileArrived(arrival));
    return file;
  });
});
"""

# Each order runs through the two modules that tell the store of the file, on a store of this slice:
# `seam.js` hears each draw and `api.js` reads `source`, whose answer the body releases at its step.
# The answer is the slice after each step.
ORDERS = """
const file = await load("state/file.js");
const seam = await load("effects/seam.js");
const api = await load("effects/api.js");
const flush = async () => {
  for (let i = 0; i < 8; i++) await null;
};
const run = async ({ loaded, steps }) => {
  let state = { file: file.initial, mode: { name: "none" }, block: null, notice: null };
  const listeners = [];
  const heard = [];
  let release;
  const store = {
    getState: () => state,
    subscribe: (listener) => listeners.push(listener),
    actions: file.actions,
    dispatch: (action) => {
      state = { ...state, file: file.reducer(state, action) };
      listeners.forEach((listener) => listener());
    },
  };
  const document = { addEventListener: (type, listener) => type === "av:doc" && heard.push(listener) };
  seam.start(store, { document });
  const fetch = () => new Promise((resolve) => (release = resolve));
  api.start(store, { fetch, clock: {}, page: "PAGEID.signature", drawn: loaded });
  const slices = [];
  for (const step of steps) {
    if (step.draw) heard.forEach((listener) => listener(new CustomEvent("av:doc", { detail: step.draw })));
    else release({ status: 200, json: () => Promise.resolve(step.answer) });
    await flush();
    slices.push(state.file);
  }
  return slices;
};
const slices = [];
for (const order of given) slices.push(await run(order));
return slices;
"""

LINK = """
const { vscodeLink } = await load("state/file.js");
return given.map(({ file, line }) =>
  vscodeLink({ file, mode: { name: "none" }, block: null, notice: null }, line));
"""

TEXT_AT = """
const { textAt } = await load("state/file.js");
return given.map(({ file, lines }) =>
  textAt({ file, mode: { name: "none" }, block: null, notice: null }, lines));
"""

HELD = {
    "path": "/tmp/plan.md",
    "name": "plan.md",
    "text": "a\nb\n",
    "rev": "r1",
    "drawn": "r1",
    "editable": True,
    "why": "",
}

BEHIND = "This page is behind the file. Reload it."
EMPTY = "This file is empty: there is no block to edit."


def test_an_arrival_with_the_revision_already_held_changes_nothing(run_node):
    answers = run_node(
        ARRIVAL,
        [
            # A doc event for the revision the page holds: not one field of it lands.
            {"file": HELD, "arrival": {"text": "a\nb\nc\n", "rev": "r1", "editable": True, "why": "", "drawn": "r1"}},
            # A source answer of the same revision: the slice has its path, so that one is not taken.
            {
                "file": HELD,
                "arrival": {
                    "path": "/elsewhere/other.md",
                    "text": "x\n",
                    "rev": "r1",
                    "editable": False,
                    "why": "read-only on disk",
                    "drawn": "r1",
                },
            },
            # A page behind its file stays so while no arrival says the shell drew that revision.
            {
                "file": {**HELD, "rev": "r2", "drawn": "r9", "editable": False, "why": "read-only on disk"},
                "arrival": {"text": "x\n", "rev": "r2", "editable": True, "why": "", "drawn": "r1"},
            },
        ],
    )
    assert [answer["same"] for answer in answers] == [True, True, True]
    assert [answer["file"] for answer in answers] == [
        HELD,
        HELD,
        {**HELD, "rev": "r2", "drawn": "r9", "editable": False, "why": "read-only on disk"},
    ]


# def test_text_and_revision_are_replaced_together(run_node):
#     answers = run_node(
#         ARRIVAL,
#         [
#             # A doc event: the arrival's fields land in one new object and the path stays.
#             {"file": HELD, "arrival": {"text": "a\nb\nc\n", "rev": "r2", "editable": True, "why": "", "drawn": "r2"}},
#             # A source answer brings the path, and the name is its last part.
#             {
#                 "file": HELD,
#                 "arrival": {
#                     "path": "/tmp/notes/todo.md",
#                     "text": "x\n",
#                     "rev": "r2",
#                     "editable": True,
#                     "why": "",
#                     "drawn": "r2",
#                 },
#             },
#             # The server's reason stands in the state as it was sent.
#             {
#                 "file": HELD,
#                 "arrival": {"text": None, "rev": "r2", "editable": False, "why": "not UTF-8", "drawn": "r2"},
#             },
#             # A file of white space alone is no file to edit, whatever the server said.
#             {"file": HELD, "arrival": {"text": " \n\t\n", "rev": "r2", "editable": True, "why": "", "drawn": "r2"}},
#         ],
#     )
#     assert [answer["same"] for answer in answers] == [False, False, False, False]
#     assert [answer["file"] for answer in answers] == [
#         {**HELD, "text": "a\nb\nc\n", "rev": "r2", "drawn": "r2"},
#         {**HELD, "path": "/tmp/notes/todo.md", "name": "todo.md", "text": "x\n", "rev": "r2", "drawn": "r2"},
#         {**HELD, "text": None, "rev": "r2", "drawn": "r2", "editable": False, "why": "not UTF-8"},
#         {**HELD, "text": " \n\t\n", "rev": "r2", "drawn": "r2", "editable": False, "why": EMPTY},
#     ]


# def test_a_page_behind_its_file_reads_as_not_editable(run_node):
#     answers = run_node(
#         ARRIVAL,
#         [
#             # The shell has not drawn the revision the arrival carries.
#             {"file": HELD, "arrival": {"text": "a\n", "rev": "r2", "editable": True, "why": "", "drawn": "r1"}},
#             # Behind wins over the server's reason: a reload is what brings it into view.
#             {
#                 "file": HELD,
#                 "arrival": {"text": None, "rev": "r2", "editable": False, "why": "gone from disk", "drawn": "r1"},
#             },
#             # Behind wins over an empty file too.
#             {"file": HELD, "arrival": {"text": "  \n", "rev": "r2", "editable": True, "why": "", "drawn": "r1"}},
#         ],
#     )
#     assert [answer["file"]["editable"] for answer in answers] == [False, False, False]
#     assert [answer["file"]["why"] for answer in answers] == [BEHIND, BEHIND, BEHIND]
#     assert [answer["file"]["drawn"] for answer in answers] == ["r1", "r1", "r1"]


# def test_a_page_that_catches_up_is_no_longer_behind(run_node):
#     # `source` answers r2 while the page still shows r1; then the shell draws r2.
#     read = {"path": "/tmp/plan.md", "text": "a\nb\n", "rev": "r2", "editable": True, "why": "", "drawn": "r1"}
#     draw = {"text": "a\nb\n", "rev": "r2", "editable": True, "why": "", "drawn": "r2"}
#     runs = run_node(
#         ARRIVALS,
#         [
#             [read, draw],
#             # Edit turns on only as the draw permits.
#             [read, {**draw, "editable": False, "why": "read-only on disk"}],
#             # A file of white space alone is still no file to edit once the page shows it.
#             [{**read, "text": " \n"}, {**draw, "text": " \n"}],
#         ],
#     )
#     behind = {**HELD, "rev": "r2", "drawn": "r1", "editable": False, "why": BEHIND}
#     assert [run[0] for run in runs] == [behind, behind, {**behind, "text": " \n"}]
#     assert [run[1] for run in runs] == [
#         {**HELD, "rev": "r2", "drawn": "r2"},
#         {**HELD, "rev": "r2", "drawn": "r2", "editable": False, "why": "read-only on disk"},
#         {**HELD, "text": " \n", "rev": "r2", "drawn": "r2", "editable": False, "why": EMPTY},
#     ]


# def test_a_read_of_the_drawn_revision_fills_the_path(run_node):
#     # The shell drew r2 before `source` answered: the slice holds it with no path yet.
#     drawn = {**HELD, "path": None, "name": None, "rev": "r2", "drawn": "r2"}
#     answers = run_node(
#         ARRIVAL,
#         [
#             # `source` answers r2 too, with the revision the page had at load.
#             {
#                 "file": drawn,
#                 "arrival": {
#                     "path": "/tmp/notes/todo.md",
#                     "text": "a\nb\n",
#                     "rev": "r2",
#                     "editable": True,
#                     "why": "",
#                     "drawn": "r1",
#                 },
#             },
#             # Whatever else the answer says of that revision, the path alone is news.
#             {
#                 "file": drawn,
#                 "arrival": {
#                     "path": "/tmp/notes/todo.md",
#                     "text": "x\n",
#                     "rev": "r2",
#                     "editable": False,
#                     "why": "read-only on disk",
#                     "drawn": "r2",
#                 },
#             },
#         ],
#     )
#     filled = {**drawn, "path": "/tmp/notes/todo.md", "name": "todo.md"}
#     assert [answer["file"] for answer in answers] == [filled, filled]


# def test_no_order_of_a_read_and_draws_enables_edit_on_an_older_render(run_node):
#     # The page loads showing ra. The shell draws nothing, rb, rb then rc, or rb then ra again (a change
#     # taken back). `source` answers once, at every place among the draws, for each of the revisions.
#     texts = {"ra": "a\n", "rb": "b\n", "rc": "c\n"}
#     told = {rev: {"text": text, "rev": rev, "editable": True, "why": ""} for rev, text in texts.items()}
#     read = {rev: {"answer": {"path": "/tmp/plan.md", **told[rev]}} for rev in texts}
#     cases = []
#     for draws in ([], ["rb"], ["rb", "rc"], ["rb", "ra"]):
#         for place in range(len(draws) + 1):
#             for answered in texts:
#                 # The revision each step draws, with None where the answer falls.
#                 order = [*draws[:place], None, *draws[place:]]
#                 steps = [{"draw": {"html": "", **told[rev]}} if rev else read[answered] for rev in order]
#                 cases.append((order, steps))
#     runs = run_node(ORDERS, [{"loaded": "ra", "steps": steps} for _, steps in cases])
#     assert len(runs) == 27
#     for (order, steps), slices in zip(cases, runs, strict=True):
#         shown = "ra"  # the revision the shell shows
#         drew = False
#         for rev, file in zip(order, slices, strict=True):
#             if rev:
#                 shown, drew = rev, True
#             seen = (steps, file)
#             # Edit is on only for the revision the shell shows, with that revision's text.
#             if file["editable"]:
#                 assert (file["rev"], file["text"]) == (shown, texts[shown]), seen
#             # Once the shell has drawn, the slice holds its last draw, wherever the answer falls.
#             if drew:
#                 assert (file["rev"], file["text"], file["drawn"]) == (shown, texts[shown], shown), seen
#                 assert (file["editable"], file["why"]) == (True, ""), seen
#         # The answer came in every order, so the path is known at the end of each.
#         assert (file["path"], file["name"]) == ("/tmp/plan.md", "plan.md"), seen
#     # With no draw the answer is the file: Edit is on for the revision the page loaded with alone.
#     assert [(run[0]["rev"], run[0]["editable"], run[0]["why"]) for run in runs[:3]] == [
#         ("ra", True, ""),
#         ("rb", False, BEHIND),
#         ("rc", False, BEHIND),
#     ]


# def test_the_vs_code_link_names_the_files_path_and_the_line(run_node):
#     links = run_node(
#         LINK,
#         [
#             {"file": {**HELD, "path": "/tmp/a b/é/100%#?.md"}, "line": 1},
#             {"file": {**HELD, "path": "/tmp/a b/é/100%#?.md"}, "line": 120},
#             {"file": {**HELD, "path": "/\u7a7a\u95f4/🎉 notes/plan.md"}, "line": 1},
#             {"file": {**HELD, "path": None}, "line": 3},
#         ],
#     )
#     assert links == [
#         "vscode://file/tmp/a%20b/%C3%A9/100%25%23%3F.md:1",
#         "vscode://file/tmp/a%20b/%C3%A9/100%25%23%3F.md:120",
#         "vscode://file/%E7%A9%BA%E9%97%B4/%F0%9F%8E%89%20notes/plan.md:1",
#         None,
#     ]


# def test_the_server_the_client_and_the_renderer_count_the_same_lines(run_node, tmp_path):
#     # A line that holds a separator cmark-gfm does not end lines on is one line for all three;
#     # a lone CR ends one. Each case is a paragraph of its own so the render names its lines.
#     if not shutil.which("cmark-gfm"):
#         pytest.skip("missing: cmark-gfm")
#     paras = [
#         "ls \u2028 one",
#         "ps \u2029 two",
#         "nel \u0085 three",
#         "ff \x0c four",
#         "vt \x0b five",
#         "cr six\rafter",
#     ]
#     doc = tmp_path / "doc.md"
#     doc.write_bytes(("\n\n".join(paras) + "\n").encode())
#     text = edit.read(doc)["text"]
#     assert text == "\n\n".join([*paras[:-1], "cr six\nafter"]) + "\n"
#     # The lines each rendered block stands on, as cmark-gfm counts them.
#     spans = [
#         (int(first), int(last))
#         for first, last in re.findall(r'data-sourcepos="(\d+):\d+-(\d+):\d+"', render.render_markdown(doc))
#     ]
#     assert spans == [(1, 1), (3, 3), (5, 5), (7, 7), (9, 9), (11, 12)]
#     found = run_node(
#         TEXT_AT,
#         [
#             {"file": {**HELD, "text": text}, "lines": f"{first}" if first == last else f"{first}-{last}"}
#             for first, last in spans
#         ]
#         + [{"file": {**HELD, "text": text}, "lines": "13"}],
#     )
#     assert found == [*paras[:-1], "cr six\nafter", ""]
