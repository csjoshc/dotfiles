// The address says which view and which task are shown (#run=<view>&task=<bead>), so a reload by the dir
// watcher, a link from a ticket page and the back button all land on the same thing. The script also
// places the graph: the page says each node's column and row, and the width decides the rest.
const KEY = "av-board:" + location.pathname;
const views = [...document.querySelectorAll(".orch-view")];
const NODE_H = 76;

const read = () => {
  const asked = new URLSearchParams(location.hash.slice(1));
  let view = views.find((v) => v.dataset.run === asked.get("run")) ?? views[0];
  let task = asked.get("task");
  const holds = (v) => v.querySelector('[data-task="' + CSS.escape(task ?? "") + '"]');
  if (task && !holds(view)) view = views.find(holds) ?? view;
  if (!task || !holds(view)) task = view.dataset.initial;
  return { view, task };
};

const place = (view) => {
  const board = view.querySelector(".orch-board[data-edges]");
  if (!board || !board.clientWidth) return;
  const canvas = board.querySelector(".orch-canvas");
  const nodes = [...board.querySelectorAll(".orch-node")];
  const cols = Math.max(...nodes.map((n) => +n.dataset.col)) + 1;
  const inCol = (c) => nodes.filter((n) => +n.dataset.col === c).length;
  const rows = Math.max(...Array.from({ length: cols }, (_, c) => inCol(c)));
  const vertical = board.clientWidth < 520;
  const pad = 17, gap = vertical ? 24 : cols > 3 ? 28 : 48;
  const width = vertical ? board.clientWidth : Math.max(board.clientWidth, cols * 132 + (cols - 1) * gap + pad * 2);
  const room = width - pad * 2;
  const w = vertical ? Math.min(176, (room - 12 * (rows - 1)) / rows) : Math.min(190, (room - gap * (cols - 1)) / cols);
  const step = cols === 1 ? 0 : Math.min((room - w) / (cols - 1), w + 96);
  const first = (width - (step * (cols - 1) + w)) / 2;
  const height = vertical ? cols * (NODE_H + gap) + 12 : Math.max(180, rows * (NODE_H + 14) + 36);
  canvas.style.width = width + "px";
  canvas.style.height = height + "px";
  const at = new Map();
  for (const n of nodes) {
    const c = +n.dataset.col, off = +n.dataset.row - (inCol(c) - 1) / 2;
    const x = vertical ? (width - w) / 2 + off * (w + 12) : first + step * c;
    const y = vertical ? 18 + c * (NODE_H + gap) : (height - NODE_H) / 2 + off * (NODE_H + 14);
    at.set(n.dataset.task, { x, y });
    Object.assign(n.style, { left: x + "px", top: y + "px", width: w + "px", height: NODE_H + "px" });
  }
  const chosen = view.querySelector('.orch-node[aria-pressed="true"]')?.dataset.task;
  const head = (cls) => '<marker id="arrow' + cls + '" markerWidth="8" markerHeight="8" markerUnits="userSpaceOnUse" refX="7" refY="4" orient="auto"><path class="' + cls + '" d="M1 1L7 4L1 7"/></marker>';
  const paths = JSON.parse(board.dataset.edges).map(([a, b, kind]) => {
    const from = at.get(a), to = at.get(b), on = a === chosen || b === chosen;
    const x1 = from.x + (vertical ? w / 2 : w), y1 = from.y + (vertical ? NODE_H : NODE_H / 2);
    const x2 = to.x + (vertical ? w / 2 : -5), y2 = to.y + (vertical ? -5 : NODE_H / 2);
    const mx = (x1 + x2) / 2, my = (y1 + y2) / 2;
    const d = vertical ? `M${x1},${y1} C${x1},${my} ${x2},${my} ${x2},${y2}` : `M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`;
    return { on, html: `<path class="edge-${kind}${on ? " edge-on" : ""}" d="${d}" marker-end="url(#arrow${on ? "edge-on" : ""})"/>` };
  });
  const svg = board.querySelector("svg");
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.innerHTML = "<defs>" + head("") + head("edge-on") + "</defs>" + paths.sort((p, q) => p.on - q.on).map((p) => p.html).join("");
};

const show = () => {
  const { view, task } = read();
  for (const v of views) v.hidden = v !== view;
  for (const tab of document.querySelectorAll(".orch-run[data-run]"))
    tab.dataset.run === view.dataset.run ? tab.setAttribute("aria-current", "page") : tab.removeAttribute("aria-current");
  for (const pick of view.querySelectorAll(".orch-node, .orch-row-task")) {
    const on = pick.dataset.task === task;
    pick.setAttribute("aria-pressed", String(on));
    pick.closest("li")?.classList.toggle("orch-current", on);
  }
  for (const detail of document.querySelectorAll(".orch-detail")) detail.hidden = detail.dataset.task !== task;
  document.title = `${view.dataset.title} · ${document.body.dataset.project} board`;
  view.querySelector(".orch-current")?.scrollIntoView({ block: "nearest" });
  document.querySelector('.orch-run[aria-current="page"]')?.scrollIntoView({ block: "nearest", inline: "nearest" });
  // The list, or the graph in its place when the address says show=graph and the view has one.
  const asked = new URLSearchParams(location.hash.slice(1));
  const drawn = view.querySelector(".orch-graph"), graph = Boolean(drawn) && asked.get("show") === "graph";
  if (drawn) {
    drawn.hidden = !graph;
    view.querySelector(".orch-list").hidden = graph;
  }
  document.querySelector(".orch-display").hidden = !drawn;
  for (const button of document.querySelectorAll(".orch-display [data-show]"))
    button.setAttribute("aria-pressed", String((button.dataset.show === "graph") === graph));
  // On a narrow window a task the address names takes the list's place, with a link back to it.
  document.body.classList.toggle("orch-opened", asked.get("task") === task);
  const back = document.querySelector(".orch-back");
  back.href = "#run=" + encodeURIComponent(view.dataset.run) + (graph ? "&show=graph" : "");
  back.querySelector("span").textContent = view.dataset.title;
  if (graph) place(view);
  sessionStorage.setItem(KEY, JSON.stringify({ hash: location.hash, y: scrollY }));
};

// A step button that waits for the server's answer, and the timer that puts it back without one.
const waits = new WeakMap();
const settle = (button, text) => {
  clearTimeout(waits.get(button));
  button.disabled = false;
  button.textContent = text;
};
// What the server answered a step with, said by av's bridge on the button of that step: done, or what
// bd said when it refused. bd's words are set as text. Either stays until the next press, or until the
// board's watcher writes the page again and the frame reloads.
document.addEventListener("av-answered", (event) => {
  const button = event.target.closest?.("[data-av-ask]");
  if (!button) return;
  const { done, said } = event.detail ?? {};
  settle(button, done ? "Done" : String(said || "Not done"));
  button.classList.toggle("orch-refused", !done);
});

const go = (run, task, show = new URLSearchParams(location.hash.slice(1)).get("show")) => {
  location.hash = "run=" + encodeURIComponent(run) + (task ? "&task=" + encodeURIComponent(task) : "")
    + (show === "graph" ? "&show=graph" : "");
};
document.addEventListener("click", (event) => {
  const copy = event.target.closest("[data-copy]");
  if (copy) {
    // A sandboxed frame has no clipboard permission: the old command works from a click.
    const held = Object.assign(document.createElement("textarea"), { value: copy.dataset.copy });
    document.body.append(held);
    held.select();
    const done = document.execCommand("copy");
    held.remove();
    // The button's own words come back: one of them is the command it copies.
    copy.dataset.was ??= copy.innerHTML;
    copy.textContent = done ? "Copied" : "Select it";
    setTimeout(() => { copy.innerHTML = copy.dataset.was; }, 1500);
    return;
  }
  const ask = event.target.closest("[data-av-ask]");
  if (ask) {
    // av's bridge reports the press to the shell: the page says only that it was made. A merge is
    // shown and confirmed in the shell's panel, outside this page, and nothing comes back to the button.
    if (ask.dataset.avAsk === "merge") return;
    // A step is run by the av server, and its answer comes back as `av-answered` below. Until then the
    // button takes no second press. With no answer, as in a page opened outside av, it is put back.
    ask.dataset.was ??= ask.textContent;
    ask.textContent = "Running…";
    ask.classList.remove("orch-refused");
    ask.disabled = true;
    waits.set(ask, setTimeout(() => settle(ask, ask.dataset.was), 20000));
    return;
  }
  const shown = event.target.closest(".orch-display [data-show]");
  if (shown) {
    const { view, task } = read();
    return go(view.dataset.run, document.body.classList.contains("orch-opened") ? task : "", shown.dataset.show);
  }
  const pick = event.target.closest("[data-task]:is(button)");
  if (pick) go(read().view.dataset.run, pick.dataset.task);
});
// Arrows (or j and k) walk the tasks of the view in the table's order; [ and ] walk the views.
document.addEventListener("keydown", (event) => {
  if (event.metaKey || event.ctrlKey || event.altKey || event.target.closest("input, textarea, select")) return;
  const { view, task } = read();
  const step = { ArrowDown: 1, j: 1, ArrowUp: -1, k: -1 }[event.key];
  const turn = { "]": 1, "[": -1 }[event.key];
  if (step) {
    const rows = [...view.querySelectorAll(".orch-row-task")].map((row) => row.dataset.task);
    const next = rows[rows.indexOf(task) + step];
    if (next) go(view.dataset.run, next);
    event.preventDefault();
  } else if (turn && views.length > 1) {
    go(views[(views.indexOf(view) + turn + views.length) % views.length].dataset.run);
  }
});
// A menu closes on a press outside it, on Escape, and once one of its buttons was pressed.
const menus = () => document.querySelectorAll("details.orch-menu[open]");
document.addEventListener("click", (event) => {
  for (const menu of menus()) if (!menu.contains(event.target) || event.target.closest(".orch-menu-list button")) menu.open = false;
});
document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") return;
  for (const menu of menus()) {
    menu.open = false;
    menu.querySelector("summary").focus();
  }
});
addEventListener("hashchange", show);
addEventListener("resize", () => place(read().view));
addEventListener("scroll", () => sessionStorage.setItem(KEY, JSON.stringify({ hash: location.hash, y: scrollY })), { passive: true });

addEventListener("DOMContentLoaded", () => {
  let y = 0;
  try {
    const kept = JSON.parse(sessionStorage.getItem(KEY) || "{}");
    if (!location.hash && kept.hash) history.replaceState(null, "", kept.hash);
    y = kept.y || 0;
  } catch {}
  show();
  scrollTo(0, y);
  ago();
  setInterval(ago, 60000);
});
