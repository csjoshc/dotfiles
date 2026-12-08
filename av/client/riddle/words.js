// The sentences av says on a riddle note's page that more than one view says, or that name a state
// of the page: what a card is in, what a turn came to, what went wrong. Each is made from what the
// page holds, so such a wording is changed here alone and a test reads it word for word. The names
// of a view's own controls, and what only that view says, are constants at the top of its file.
// These are av's words. A line of riddle's or of the owner's reaches the page as the text it is and
// is never put into one of these, but for a quote, which is shown inside quotation marks.
// It touches no page and imports nothing.

// The most characters of a quote a line shows.
const SHOWN = 80;

// A quote in quotation marks: all of it, or its first characters and an ellipsis. Counted in
// characters, not in the units a string holds them in, so half of an emoji is never shown.
const quoted = (quote) => {
  const characters = [...quote];
  return `“${characters.length > SHOWN ? `${characters.slice(0, SHOWN).join("")}…` : quote}”`;
};

// A number as a sentence writes it: 10,000.
const counted = (number) => new Intl.NumberFormat("en").format(number);

/** Who spoke a message, as the word a line starts with. */
export function speaker(message) {
  return message.by === "riddle" ? "riddle" : "You";
}

/** What a thought is about: its quote, or the whole note when it has none. */
export function about(thought) {
  return thought.quote === null ? "About the whole note" : `About ${quoted(thought.quote)}`;
}

/** What a card that waits says when no agent has the note open. */
export const UNHEARD = "Waiting — no agent connected";

/** How an agent comes to answer: the tooltip of UNHEARD, and what the help says of it. */
export function unheardHow() {
  return "An agent answers once its session opens this note: ask it to riddle the note, or run av doc on the note there. See Help (?).";
}

/**
 * The state words of a card, a list: none for an open thought that waits for nothing and whose
 * words are in the note. `unheard`: no agent has the note open, so a wait says that it is for one.
 */
export function states(thought, unheard = false) {
  return [
    thought.waiting && (unheard ? UNHEARD : "Waiting for riddle"),
    thought.state === "resolved" && "Resolved",
    thought.state === "dismissed" && "Dismissed",
    thought.here === false && "These words are no longer in the note",
  ].filter(Boolean);
}

/**
 * How long a waiting message has waited, from the time the store says it was written: under a
 * minute, then minutes, hours and minutes, days and hours. "" when that time is not one a date reads.
 * Nothing here keeps a clock: it is read when the card is drawn, and the page draws again on its events.
 */
export function waited(at, now = Date.now()) {
  const since = Date.parse(at);
  if (Number.isNaN(since)) return "";
  const seconds = Math.max(0, Math.round((now - since) / 1000));
  if (seconds < 60) return "under a minute";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ${minutes % 60}m`;
  return `${Math.floor(hours / 24)}d ${hours % 24}h`;
}

/**
 * The line under a waiting call: how long it has waited, who answers, and what unblocks it. The
 * elapsed time is the message's own `at`, and the harness is the one bound to the note; with no
 * agent connected, the action is how one comes to answer. All of it inline, not in a title.
 */
export function waiting(at, harness, connected, now = Date.now()) {
  const long = waited(at, now);
  const waitedFor = long ? ` ${long}` : "";
  if (connected === false) {
    return `Waiting${waitedFor}: no agent has this note open. Ask an agent to riddle this note, or run av doc on it in a session.`;
  }
  const who = harness ? `${harness} answers` : "the agent answers";
  return `Waiting${waitedFor}: ${who} at its next turn.`;
}

/** The session bound to the note, and the harness answering there, for the setup bar: "" with none. */
export function bound(session, harness) {
  if (!session) return "";
  return harness ? `Session ${session}, answered by ${harness}` : `Session ${session}`;
}

/** What the next message is about. A thought is named by its number and what it is about, read from `thoughts`. */
export function targetOf(target, thoughts) {
  if (target.kind === "passage") return `On: ${quoted(target.quote)}`;
  if (target.kind !== "thought") return "On: the whole note";
  const thought = thoughts.find((one) => one.id === target.id);
  // A thought the page does not hold has only its number to be named by.
  if (!thought) return `Reply to thought ${target.id}`;
  return `Reply to thought ${target.id}: ${thought.quote === null ? "the whole note" : quoted(thought.quote)}`;
}

/** The label of Send: how many drafts go with it. A draft whose thought is gone does not go, so it is not counted. */
export function sendLabel(drafts, sending) {
  if (sending) return "Sending…";
  const going = drafts.filter((draft) => !draft.gone).length;
  return going ? `Send ${going}` : "Send";
}

/** What a turn that was filed says: how many calls, and whether an agent is there to answer them. */
export function sent(count, agentConnected) {
  if (agentConnected === false) return count === 1 ? "Sent. It's answered when an agent opens this note." : `Sent ${counted(count)}. They're answered when an agent opens this note.`;
  return agentConnected ? `Sent ${count}. riddle answers at its next turn.` : `Sent ${count}.`;
}

/** What a full turn that was filed says: it went without the text typed, which is still in the field and has room now. */
export function sentWithout(count, agentConnected) {
  return `${sent(count, agentConnected)} The text in the field was left out: add it now.`;
}

/** Who answers, for the setup bar: "" while the page does not know. */
export function answers(agentConnected) {
  if (agentConnected === true) return "Answers: at the agent's next turn";
  return agentConnected === false ? "Answers: no agent has this note open" : "";
}

/** Which step of a drawing is shown. */
export function stepOf(step, count) {
  return `Step ${step} of ${count}`;
}

/** What the margin says after a thought is dismissed, beside the Undo of it. The bar's status says nothing of it. */
export function dismissed() {
  return "Dismissed.";
}

/** Why a draft was not added: the turn holds as many as av takes in one. */
export function full(limit) {
  return `This turn is full: it holds ${counted(limit)} drafts. Send them or remove one, then add this one.`;
}

/** What Send says when no answer came. Each draft goes under its own id, so one filed before is not filed again. */
export function unanswered() {
  return "No answer came. Your drafts are kept: send again, and nothing is filed twice.";
}

/** What a press on a thought says when no answer came. The press may have reached the note all the same, and the thought then shows it. */
export function pressUnanswered() {
  return "No answer came. If the thought is as it was, press again.";
}

/** What a copy of the note says when the export got no answer: nothing is on the clipboard, and no draft is spoken of. */
export function copyUnanswered() {
  return "No answer came, so nothing was copied. Try again.";
}

/** What the margin says when the page's read of the thoughts got no answer. The page makes that read again by itself. */
export function unread() {
  return "No answer came. This note's thoughts could not be read: the page tries again, or reload it.";
}

/**
 * What the bar says of a thoughts file the page cannot read, by the refusal's kind: one av did not
 * write is the owner's to keep and start over, one a newer av wrote needs that av. "" for any other
 * kind, which has no recovery but a read made again.
 */
export function unreadable(kind) {
  return {
    foreign: "The thoughts file beside this note was not written by av. You can download it, or start fresh: it is kept as a backup.",
    newer: "The thoughts file beside this note was written by a newer av. You can download it, or start fresh: it is kept as a backup.",
  }[kind] ?? "";
}

/** The words of the download of a refused thoughts file. */
export const DOWNLOAD = "Download the thoughts file";

/** The words of the press that sets a refused thoughts file aside and writes a fresh one. */
export const START_FRESH = "Start fresh";

/** What the bar says when a start-fresh worked: the file it kept. */
export function startedFresh(backup) {
  return backup ? `Started fresh. The old file is kept as ${backup}.` : "Started fresh.";
}

/** What the bar says when the thought it pointed at is gone or dismissed. */
export function targetGone() {
  return "The thought you were replying to is gone. Your next message is on the whole note.";
}

/** What the bar says of the thoughts riddle answered outside the window: how many the owner has not seen yet. */
export function fresh(count) {
  return count === 1 ? "1 new thought" : `${counted(count)} new thoughts`;
}

/** Why av would refuse a draft's text. */
export function textOver(limit) {
  return `This message is over ${counted(limit)} characters. Shorten it.`;
}

/** Why av would refuse a draft's passage. */
export function quoteOver(limit) {
  return `This passage is over ${counted(limit)} characters. Select less.`;
}

/** How to use the page, in one sentence: the description of the help button. */
export function help() {
  return "Select words in the note to call riddle on them, or type in the bottom bar; one press of Send sends every draft.";
}

// A section of the help: its sentences, one a line here, joined as they are read.
const section = (title, ...sentences) => ({ title, text: sentences.join(" ") });

/** The page explained in full, a list of {title, text}: what the help dialog shows. */
export function helpSections() {
  return [
    section(
      "Calls",
      "Select words in the note and a menu opens by them.",
      "Riddle this asks riddle for its one thought on the passage: a correction or a question.",
      "Ask puts the passage in the bar, so that what you type is a question about it.",
      "Draw asks for a sketch of the passage.",
      "With no passage chosen, what you type is a message about the whole note.",
      "Add makes a draft of what you typed, and Send sends every draft as one turn.",
    ),
    section(
      "Thoughts",
      "A card beside the note is one conversation about a passage, or about the whole note.",
      "Each line starts with who said it: riddle or You.",
      "Show passage scrolls to the words a card is about.",
      "Reply puts the card in the bar, so that your next message joins it.",
      "Resolve folds a card you are done with, and Reopen unfolds it.",
      "Dismiss takes a card away, and Undo or Restore brings it back.",
      "A card says when it is waiting for riddle, and when its words are no longer in the note.",
      `When riddle answers out of view, the bar says “${fresh(1)}”, and its Show goes to it.`,
    ),
    section(
      "Answers",
      "riddle answers through an agent session that has this note open, and the bar at the top says whether one has.",
      `With none, what you send is kept, and its card says “${UNHEARD}”.`,
      "To connect one, ask your agent to riddle this note, or run av doc on the note in its session: it is sent what waits.",
    ),
    section(
      "Setup",
      "The bar at the top shows what the note's riddle block sets.",
      "Goal is what the note is for.",
      "Tell is how riddle should act in this note.",
      "Persona is the reviewer riddle answers as.",
      "Voice is how it words an answer.",
      "Speaks up is how readily it says something.",
      "They are read from the note: to change one, edit the note's front matter.",
    ),
    section(
      "Drawings",
      "An answer of riddle's may come with a sketch: a chart, a flow, a comparison, a call stack, or a drawing in steps.",
      "av draws the first four from the numbers and words riddle sent, and shows a drawing as pictures.",
      "Back and Next move through the steps of a stack or a drawing, and each step says in words what it shows.",
    ),
    section(
      "Export",
      "Export copies the note as Markdown or downloads it as a file, with its thoughts under it or without them.",
      "Dismissed thoughts are left out.",
      "A sketch is written as its title and its data, and a drawing as the captions of its steps.",
    ),
    section(
      "Keys",
      "With the keyboard, Tab to the note, move between passages with the arrow keys, and press Enter for the calls.",
      "Press / to go to the field in the bar, and Esc to go back to where you were.",
      "Cmd or Ctrl with Enter sends.",
      "Esc closes the menu.",
    ),
  ];
}
