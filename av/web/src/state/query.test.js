// The filter text: what parseQuery reads from it, and which tasks its terms match.
import { parseQuery } from "./query.js";

// Each row is a task and the names a term reads beside it: its repo's name and its epic's title.
// `extra` holds what the card shows past the title: the summary, the line and the pull request.
const row = (id, title, column, state, repo, epic, agent = null, extra = {}) => [
  { id, title, column, state, agent, ...extra },
  { repo, epic },
];
const CODEX = { harness: "codex", session: "0be3a771", label: "codex · 0be3" };
const BOARD = [
  row("dotfiles-1uf.4", "Fix the login form", "needs_you", "failed", "dotfiles", "Board redesign", null, {
    summary: "The form drops its token on submit",
    line: "TypeError: token is undefined",
    pr: { number: 412, url: "https://example.test/pull/412", state: "open" },
  }),
  row("dotfiles-1uf.5", "Fix the login test", "working", "working", "dotfiles", "Board redesign", CODEX),
  row("dotfiles-1uf.6", "Rename the config file", "needs_you", "needs_you", "dotfiles", ""),
  row("scratch-app-9xd", "Login page copy", "needs_you", "stopped", "scratch-app", ""),
  row("scratch-app-k2p.1", "Read foo:bar as text", "todo", "ready", "scratch-app", "Onboarding tour"),
];
const read = (text) => parseQuery(text).map(({ field, value }) => [field, value]);
const found = (text) => {
  const terms = parseQuery(text);
  return BOARD.filter(([task, names]) => terms.every((term) => term.matches(task, names))).map(([task]) => task.id);
};

describe("parseQuery", () => {
  it("parses field and bare terms", () => {
    expect(read("repo:dot state:needs login")).toEqual([["repo", "dot"], ["state", "needs"], ["", "login"]]);
    expect(found("repo:dot state:needs login")).toEqual(["dotfiles-1uf.4"]);
    expect(found("Repo:DOT State:Needs LOGIN")).toEqual(["dotfiles-1uf.4"]);
  });

  it("treats malformed terms safely", () => {
    // `state:` is a term still being typed, and `foo` and `constructor` are no fields: their colon is text.
    expect(read("state: foo:bar")).toEqual([["", "foo:bar"]]);
    expect(read("constructor:x :y")).toEqual([["", "constructor:x"], ["", ":y"]]);
    expect(read("  ")).toEqual([]);
    expect(found("state: login")).toEqual(["dotfiles-1uf.4", "dotfiles-1uf.5", "scratch-app-9xd"]);
    expect(found("foo:bar")).toEqual(["scratch-app-k2p.1"]);
  });

  it("searches description and cause and PR number", () => {
    // The bare term reads the card's own text too: the description's first lines, its line (a
    // failure's cause) and its pull request's number.
    expect(found("drops its token")).toEqual(["dotfiles-1uf.4"]);
    expect(found("TypeError")).toEqual(["dotfiles-1uf.4"]);
    expect(found("412")).toEqual(["dotfiles-1uf.4"]);
  });

  it("reads each field from its own text", () => {
    expect(found("id:k2p")).toEqual(["scratch-app-k2p.1"]);
    expect(found("epic:tour")).toEqual(["scratch-app-k2p.1"]);
    // A bare term reads the id, the title and the epic's title, and no other field.
    expect(found("1uf.5")).toEqual(["dotfiles-1uf.5"]);
    expect(found("redesign")).toEqual(["dotfiles-1uf.4", "dotfiles-1uf.5"]);
    expect(found("stopped")).toEqual([]);
    // The exact state is read beside the column.
    expect(found("state:stopped")).toEqual(["scratch-app-9xd"]);
    expect(found("agent:codex")).toEqual(["dotfiles-1uf.5"]);
    expect(found("agent:0be3")).toEqual(["dotfiles-1uf.5"]);
    expect(found("codex")).toEqual([]);
  });
});
