// The bar of a riddle note's page, drawn alone in its region: what it keeps of what it is on, and
// the words it takes back once they no longer hold. Its field, Add and the drafts are in
// Bar.test.jsx; Send and the rest of what is kept for a reload are in Bar2.test.jsx.
import { act } from "@testing-library/react";

import { Bar } from "./Bar.jsx";
import { renderView } from "./testing.jsx";

const PASSAGE = { kind: "passage", quote: "p50 latency dropped", prefix: "The ", suffix: " by 40%", lines: "9" };

// The bar in the region the server sends for it, and its parts by the names a reader hears.
function bar(given = {}) {
  const drawn = renderView(Bar, { region: "rd-bar", ...given });
  return {
    ...drawn,
    field: drawn.getByRole("textbox", { name: "Message" }),
    add: drawn.getByRole("button", { name: "Add" }),
    // Looked for at each use: its name is how many drafts go, or that they are going.
    send: () => drawn.getByRole("button", { name: /^Send/ }),
  };
}

describe("what the bar keeps of what it is on", () => {
  const KEY = "av-riddle:/p/kept";
  const kept = () => JSON.parse(localStorage.getItem(KEY));

  it("keeps it with the text typed on it, the moment the bar is pointed elsewhere, and not for the whole note", () => {
    const { store } = bar({ key: KEY, state: { target: PASSAGE }, keptText: "Half a question" });
    expect(kept()).toEqual({ drafts: [], text: "Half a question", target: PASSAGE });
    act(() => store.send({ type: "target", target: { kind: "thought", id: 4 } }));
    expect(kept()).toEqual({ drafts: [], text: "Half a question", target: { kind: "thought", id: 4 } });
    act(() => store.send({ type: "untarget" }));
    expect(kept()).toEqual({ drafts: [], text: "Half a question" });
  });

  it("keeps it no longer once the text typed on it is a draft", async () => {
    const { user, add } = bar({ key: KEY, state: { target: PASSAGE }, keptText: "Why?" });
    await user.click(add);

    expect(kept()).toEqual({ drafts: [expect.objectContaining({ call: "ask", text: "Why?", quote: PASSAGE.quote })], text: "" });
  });
});
