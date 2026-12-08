// The "Riddle this note" action in the header's page zone of a plain doc's page. It asks the
// server to add a riddle: block to the note's front matter, which saves the front matter as one
// block through the doc-save guards: the revision the page drew is sent with the ask, so a note
// changed since is refused and nothing is written. A save that works draws the note again as a
// riddle note, and the shell loads the page in its other layout.

// The drawn revision is on the doc's root, put there by the shell's render and kept current by
// every draw. No revision, no action: a save with none could overwrite a change the page never saw.
const DRAWN = "data-rev";

const sentence = (text, fallback) => {
  // A refusal is {done: false, said, kind}; a page that is not JSON is read as its text.
  try {
    const body = JSON.parse(text);
    if (body && typeof body.said === "string" && body.said) return body.said;
  } catch {
    // Not a refusal body.
  }
  return text.trim() || fallback;
};

// The page's one failure line, in its panel. A discovery is the page's action, not a box's save,
// so it has no notice of its own to be said in.
const say = (line) => {
  const failed = document.querySelector("#av-failed");
  if (!failed) return;
  failed.textContent = line;
  failed.hidden = false;
};

export function mountRiddleThis({ base, doc, tools }) {
  if (!tools || !doc || !doc.getAttribute(DRAWN)) return null;
  const button = document.createElement("button");
  button.id = "av-riddle-this";
  button.type = "button";
  button.className = "av-button";
  button.textContent = "Riddle this note";
  tools.append(button);

  button.addEventListener("click", async () => {
    button.disabled = true;
    try {
      const answer = await fetch(`${base}/setup`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ rev: doc.getAttribute(DRAWN) }),
      });
      const text = await answer.text();
      if (answer.ok) {
        // The draw that follows brings the riddle layout, and the shell loads the page again.
        button.textContent = "Riddling…";
        return;
      }
      say(`Not riddled: ${sentence(text, `the page server answered ${answer.status}`)}`);
    } catch {
      say("Not riddled: the page server did not answer. Try again.");
    }
    button.disabled = false;
  });
  return button;
}
