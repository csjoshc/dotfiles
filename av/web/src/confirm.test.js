// Pure unit tests for all 9 functions of confirm.js (Start, Cancel, and Merge protocol contracts).
import {
  cancelBody,
  cancelPlanOf,
  cancelSays,
  confirmBody,
  mergeOf,
  passkeyOf,
  passkeyWindow,
  startBody,
  startPlanOf,
} from "./confirm.js";

const TICKET_A = "A".repeat(43);
const TICKET_B = "B".repeat(43);

describe("startPlanOf and startBody", () => {
  const validStart = {
    harnesses: [
      { name: "claude", available: "" },
      { name: "codex", available: "not installed" },
    ],
    chosen: "claude",
    trust: { claude: "/Users/me/repo" },
    verbs: {
      start: { label: "Start", tip: "Starts the agent" },
      trust_start: { label: "Trust and start", tip: "Trusts folder and starts" },
    },
    passkey: { registered: true },
  };

  it("parses a valid start plan and clones nested objects", () => {
    const plan = startPlanOf("dot-1", validStart);
    expect(plan).toEqual({ bead: "dot-1", ...validStart });
    expect(plan.trust).not.toBe(validStart.trust);
    expect(plan.verbs.start).not.toBe(validStart.verbs.start);
  });

  it("returns null for malformed start plans", () => {
    expect(startPlanOf("dot-1", null)).toBeNull();
    expect(startPlanOf("dot-1", { ...validStart, harnesses: [] })).toBeNull();
    expect(startPlanOf("dot-1", { ...validStart, harnesses: [{ name: "claude", available: 1 }] })).toBeNull();
    expect(startPlanOf("dot-1", { ...validStart, chosen: 42 })).toBeNull();
    expect(startPlanOf("dot-1", { ...validStart, trust: { claude: 123 } })).toBeNull();
    expect(startPlanOf("dot-1", { ...validStart, verbs: { start: { label: "Start", tip: "ok" } } })).toBeNull();
  });

  it("reads whether a passkey is registered, and only an explicit false blocks Start", () => {
    expect(startPlanOf("dot-1", { ...validStart, passkey: { registered: false } }).passkey).toEqual({ registered: false });
    expect(startPlanOf("dot-1", { ...validStart, passkey: undefined }).passkey).toEqual({ registered: true });
  });

  it("builds start vs trust_start body depending on trust folder ownership", () => {
    const plan = startPlanOf("dot-1", validStart);
    expect(startBody(plan, "claude")).toEqual({
      verb: "trust_start",
      bead: "dot-1",
      harness: "claude",
      folder: "/Users/me/repo",
    });
    expect(startBody(plan, "codex")).toEqual({
      verb: "start",
      bead: "dot-1",
      harness: "codex",
    });
    // Inherited Object.prototype properties must never trigger trust_start.
    expect(startBody(plan, "toString")).toEqual({
      verb: "start",
      bead: "dot-1",
      harness: "toString",
    });
  });
});

describe("cancelPlanOf, cancelSays, and cancelBody", () => {
  const validCancel = {
    agent: true,
    pull: { number: 42, url: "https://github.com/o/r/pull/42" },
    worktree: "/tmp/wt",
    kept: ["dirty.txt"],
    branch: "task/dot-1",
    children: [{ id: "dot-1.1", title: "Subtask" }],
  };

  it("parses valid cancel plans with optional pull and children", () => {
    const full = cancelPlanOf("dot-1", validCancel);
    expect(full).toEqual({ bead: "dot-1", ...validCancel });

    const minimal = cancelPlanOf("dot-2", { agent: false, pull: null, worktree: "", kept: [], branch: "" });
    expect(minimal).toEqual({ bead: "dot-2", agent: false, pull: null, worktree: "", kept: [], branch: "" });
    expect("children" in minimal).toBe(false);
  });

  it("rejects malformed cancel plans", () => {
    expect(cancelPlanOf("dot-1", null)).toBeNull();
    expect(cancelPlanOf("dot-1", { ...validCancel, agent: "yes" })).toBeNull();
    expect(cancelPlanOf("dot-1", { ...validCancel, pull: { number: 0, url: "https://x" } })).toBeNull();
    expect(cancelPlanOf("dot-1", { ...validCancel, kept: [1] })).toBeNull();
    expect(cancelPlanOf("dot-1", { ...validCancel, children: [{ id: "a" }] })).toBeNull();
  });

  it("formats cancel effects sentences for full and empty plans", () => {
    expect(cancelSays(cancelPlanOf("dot-1", validCancel))).toEqual([
      "Its agent is stopped.",
      "Pull request #42 is closed.",
      "Its worktree at /tmp/wt is kept: it holds files that are not committed: dirty.txt.",
      "Its branch task/dot-1 stays here.",
      "Its live plan tickets are cancelled: dot-1.1 (Subtask).",
    ]);
    expect(cancelSays(cancelPlanOf("dot-2", { agent: false, pull: null, worktree: "/tmp/clean", kept: [], branch: "" }))).toEqual([
      "No agent runs it.",
      "It has no open pull request.",
      "Its worktree at /tmp/clean is removed.",
    ]);
    expect(cancelSays(cancelPlanOf("dot-3", { agent: false, pull: null, worktree: "", kept: [], branch: "" }))).toEqual([
      "No agent runs it.",
      "It has no open pull request.",
      "It has no worktree.",
    ]);
    // The branch sentence is true in both outcomes: on GitHub only where origin holds the branch.
    expect(cancelSays(cancelPlanOf("dot-1", { ...validCancel, origin: true }))[3]).toBe(
      "Its branch task/dot-1 stays, here and on GitHub.",
    );
    expect(cancelSays(cancelPlanOf("dot-1", { ...validCancel, origin: false }))[3]).toBe(
      "Its branch task/dot-1 stays here.",
    );
    expect(cancelPlanOf("dot-1", { ...validCancel, origin: "yes" })).toBeNull();
  });

  it("builds cancelBody", () => {
    expect(cancelBody({ bead: "dot-9" })).toEqual({ verb: "cancel", bead: "dot-9" });
  });
});

describe("passkeyOf, passkeyWindow, mergeOf, and confirmBody", () => {
  const registeredStep = { ready: "", registered: true, ticket: TICKET_A, register: "" };
  const unregisteredStep = { ready: "", registered: false, ticket: TICKET_A, register: TICKET_B };

  it("validates passkey steps for registered and unregistered states", () => {
    expect(passkeyOf(registeredStep)).toEqual(registeredStep);
    expect(passkeyOf(unregisteredStep)).toEqual(unregisteredStep);
    expect(passkeyOf(null)).toBeNull();
    expect(passkeyOf({ ...registeredStep, ticket: "too-short" })).toBeNull();
    expect(passkeyOf({ ...registeredStep, register: TICKET_B })).toBeNull();
    expect(passkeyOf({ ...unregisteredStep, register: "" })).toBeNull();
  });

  it("formats passkeyWindow URL on localhost with shell port", () => {
    expect(passkeyWindow("4123", TICKET_A)).toBe(`http://localhost:4123/passkey/${TICKET_A}`);
  });

  it("parses mergeOf with or without valid passkey and rejects bad shapes", () => {
    const raw = { repo: "o/r", base: "main", number: 7, title: "Fix", state: "open", passkey: registeredStep };
    expect(mergeOf("dot-7", raw)).toEqual({
      bead: "dot-7",
      pull: { repo: "o/r", base: "main", number: 7, title: "Fix", state: "open" },
      passkey: registeredStep,
    });
    const noKey = mergeOf("dot-7", { ...raw, passkey: { bad: true } });
    expect(noKey).toEqual({
      bead: "dot-7",
      pull: { repo: "o/r", base: "main", number: 7, title: "Fix", state: "open" },
    });
    expect("passkey" in noKey).toBe(false);
    expect(mergeOf("dot-7", null)).toBeNull();
    expect(mergeOf("dot-7", { ...raw, number: 0 })).toBeNull();
    expect(mergeOf("dot-7", { ...raw, title: 123 })).toBeNull();
  });

  it("builds confirmBody with ticket when passkey is present", () => {
    const withKey = mergeOf("dot-7", { repo: "o/r", base: "main", number: 7, title: "Fix", state: "open", passkey: registeredStep });
    expect(confirmBody(withKey)).toEqual({ bead: "dot-7", number: 7, ticket: TICKET_A });

    const withoutKey = mergeOf("dot-7", { repo: "o/r", base: "main", number: 7, title: "Fix", state: "open" });
    expect(confirmBody(withoutKey)).toEqual({ bead: "dot-7", number: 7 });
  });
});
