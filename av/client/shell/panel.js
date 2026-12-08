// The panel's own state: its width, whether it is folded, and the drafts waiting in it. All of it
// is kept in the tab's storage under the page id, so a page reopened under the same id finds its
// panel again and a second tab of the file keeps its own. The shell mounts it once and asks it to
// open for what must be acted on, or to badge a draft it cannot open for.

const FOLDS = ["folded", "open"];
const STEP = 16; // pixels an arrow key moves the edge

export function mountPanel(pageId) {
  const panel = document.querySelector("#av-panel");
  const size = document.querySelector("#av-size");
  const fold = document.querySelector("#av-fold");
  // Narrower than the panel's 320px and a page of 400px beside it.
  const narrow = matchMedia("(max-width: 719px)");

  // The edge: dragged, or moved by the arrow keys. The stylesheet holds the limits, so the width
  // asked for is set as it is, and what is kept and said is the width the panel then has.
  // Storage is the tab's, never shared: two tabs of one file must not move each other, so a new
  // tab or a browser restart starts with the defaults.
  const sizeKey = `av-panel-width:${pageId}`;
  // The width the panel and the page share: the window's, less a scrollbar that takes room.
  const across = () => document.documentElement.clientWidth;
  const setWidth = (px) => {
    if (px) document.documentElement.style.setProperty("--av-panel-width", `${px}px`);
    // A separator says where it is as a share of what it divides.
    size.setAttribute("aria-valuenow", String(Math.round(100 * panel.clientWidth / across())));
  };
  // Kept and set is the width the panel got: one asked for past a limit would return in a wider window.
  const keepWidth = () => {
    setWidth(panel.clientWidth);
    sessionStorage.setItem(sizeKey, String(panel.clientWidth));
  };
  size.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    // Captured: its moves come here while it is over the frame, a window of another origin.
    size.setPointerCapture(e.pointerId);
    size.classList.add("av-held");
    // No text is selected by the drag.
    e.preventDefault();
  });
  size.addEventListener("pointermove", (e) => {
    if (size.hasPointerCapture(e.pointerId)) setWidth(across() - e.clientX);
  });
  size.addEventListener("lostpointercapture", () => { size.classList.remove("av-held"); keepWidth(); });
  size.addEventListener("keydown", (e) => {
    // The panel is on the right: its edge moved left widens it.
    const wider = { ArrowLeft: 1, ArrowRight: -1 }[e.key];
    if (!wider) return;
    e.preventDefault();
    setWidth(panel.clientWidth + wider * STEP);
    keepWidth();
  });
  addEventListener("resize", () => setWidth());
  setWidth(Number(sessionStorage.getItem(sizeKey)));

  // The fold button: the panel, or a rail that holds the button alone. With no choice made a
  // window too narrow for panel and page side by side opens folded.
  const foldKey = `av-panel-fold:${pageId}`;
  let folding = FOLDS.find((name) => name === sessionStorage.getItem(foldKey)) ?? "";
  // With no kept choice a page that serves the panel folded — the board's, which gives the page the
  // room — is folded whatever the window's width; every other is folded only in a narrow one. Read
  // once, before showPanel rewrites the mark: a window that turns wide again folds the board's panel too.
  const servedFolded = document.documentElement.dataset.avPanel === "folded";
  const given = () => servedFolded || narrow.matches;
  let folded = folding ? folding === "folded" : given();
  // The agent answered while the panel was folded, and the panel has not been opened since.
  let unread = false;
  // Drafts the page holds: a narrow window badges them on the button instead of opening for them.
  let draftsCount = 0;
  // What the folded button says: the drafts waiting, the answer, or nothing more than Show.
  const leads = (waiting) => {
    const said = [waiting ? `${waiting} draft${waiting === 1 ? "" : "s"}` : "", unread ? "the agent answered" : ""]
      .filter(Boolean).join(" and ");
    return said ? `Show the panel: ${said}` : "Show the panel";
  };
  const showPanel = () => {
    const root = document.documentElement;
    if (folded) root.dataset.avPanel = "folded"; else delete root.dataset.avPanel;
    unread &&= folded;
    const waiting = folded ? draftsCount : 0;
    // One badge on the button: the drafts waiting, else a dot for an answer.
    const badge = waiting ? String(waiting) : unread ? "" : null;
    if (badge === null) delete fold.dataset.badge; else fold.dataset.badge = badge;
    fold.setAttribute("aria-expanded", String(!folded));
    fold.setAttribute("aria-label", folded ? leads(waiting) : "Hide the panel");
    // The edge is back with the panel, and says where it is now.
    setWidth();
  };
  fold.addEventListener("click", () => {
    folded = !folded;
    // A press that lands on what the window gives anyway forgets the choice, as the theme's does.
    folding = folded === given() ? "" : folded ? "folded" : "open";
    if (folding) sessionStorage.setItem(foldKey, folding); else sessionStorage.removeItem(foldKey);
    showPanel();
  });
  narrow.addEventListener("change", () => {
    if (folding) return;
    folded = given();
    showPanel();
  });
  // A folded panel opens for what only it shows and the user must act on: a draft to send, the line
  // that says what went wrong. The kept choice stays for the next page.
  const unfold = () => {
    if (!folded) return;
    folded = false;
    showPanel();
  };
  showPanel();
  return {
    unfold,
    // An answer does not open the panel, folded to read the page: the button says one waits.
    answered() {
      if (!folded) return;
      unread = true;
      showPanel();
    },
    // The drafts the page holds now: a wide panel opens for them, a narrow folded one badges them.
    drafts(count) {
      draftsCount = count;
      if (count && !(folded && narrow.matches)) unfold();
      showPanel();
    },
  };
}
