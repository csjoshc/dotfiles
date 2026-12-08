// The request tags in the panel and the banner over the thread. A pull harness takes what waits at
// its next turn, so a waiting entry is never called sent: the server sends each request's word
// (deliver.thread_snapshot), and this draws it with the colour of its status.

export function mountTags({ heldEl }) {
  // Request id -> {status, word}: the status colours the tag, the word is what it says.
  const byId = {};
  return {
    // Keep what a snapshot says of every request, and show the banner while a pull harness has
    // something the agent has not started on. `harnessPulls` is the harness-level flag: a dead
    // process still pulls at its next turn, so the banner does not follow reachability.
    update(requests, harnessPulls) {
      for (const [id, req] of Object.entries(requests)) {
        byId[id] = { status: req.status, word: req.state || req.status };
      }
      heldEl.hidden = !harnessPulls
        || !Object.values(requests).some((req) => req.status === "held" || req.status === "waiting");
    },
    // A replay sends the whole thread again: what it does not name is gone.
    clear() {
      for (const id of Object.keys(byId)) delete byId[id];
    },
    status: (id) => byId[id]?.status,
    draw() {
      document.querySelectorAll("[data-req]").forEach((t) => {
        const req = byId[t.dataset.req];
        t.textContent = req?.word || "";
        t.className = "av-tag" + (req?.status ? " av-" + req.status : "");
      });
    },
  };
}
