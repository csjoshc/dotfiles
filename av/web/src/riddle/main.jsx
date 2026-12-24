// The entry of a riddle note's page. The server sends the page with empty regions around the note
// (avlib/pages.py) and this file's tags. It makes the page's one store, listens for what the shell
// hands on before it asks for anything, and draws one React tree whose views stand in those regions.
// The tree is mounted outside the note's region, which the shell rewrites; riddle never does.
import { createPortal } from "react-dom";
import { createRoot } from "react-dom/client";

import { api, areThoughts, inTurn } from "../../../client/riddle/api.js";
import { kept, migrate, noteKey, prune } from "../../../client/riddle/drafts.js";
import { initial, reduce, store } from "../../../client/riddle/state.js";
import * as words from "../../../client/riddle/words.js";
import { Bar } from "./Bar.jsx";
import { Cards } from "./Cards.jsx";
import { Marks } from "./Marks.jsx";
import { Menu } from "./Menu.jsx";
import { heldStorage, Page } from "./page.jsx";
import "./riddle.css";
import { Setup } from "./Setup.jsx";
import { Whole } from "./Whole.jsx";

// How long the page waits before it makes a first read that failed again, in milliseconds: each
// wait longer than the last. With all of them used up, it is made again when a live event comes.
const WAITS = [1000, 3000, 9000];

/**
 * Makes the page's first read: the note's thoughts, its layout and its setup, which nothing else
 * brings. A read that fails is made again after each of WAITS, and when the function this answers
 * is called: the page calls it at every live event, which shows that the server answers. Once a
 * read was answered and the store took its answer, no other is made, until that function is called
 * with true: thoughts came that the store could not be handed, so the ones it holds are not the
 * newest, and neither is the answer of a read that was under way.
 */
export function reading({ store, api }) {
  let answered = false;
  let under = false; // a read is under way
  let heard = false; // one was asked for meanwhile
  let owed = false; // and is made whatever this one answers
  let waited = 0; // how many of WAITS are used up
  let timer = 0;
  const read = async (anew = false) => {
    clearTimeout(timer);
    if (anew) {
      answered = false;
      waited = 0;
      owed = under;
    }
    if (answered) return;
    if (under) {
      heard = true;
      return;
    }
    under = true;
    heard = false;
    // Read before the request: thoughts that arrive while it is under way are newer than its answer.
    const { gen } = store.get();
    const answer = await api.thoughts();
    under = false;
    let taken = false;
    try {
      // The gen its request went out at, when the page's requests say it (`inTurn`).
      if (answer.ok) store.send({ type: "loaded", gen: answer.gen ?? gen, layout: answer.layout, thoughts: answer.thoughts, rev: answer.rev, setup: answer.setup, noteRev: answer.noteRev });
      taken = answer.ok;
    } catch {
      // The store could not take the answer: it was not read, and the read is made again as one that failed.
    }
    if (taken && !owed) {
      answered = true;
      return;
    }
    owed = false;
    // Said while the page has no thoughts: ones a live event or a turn brought were read, and stay
    // as they are shown.
    const said = answer.said ?? words.unread();
    if (!taken && store.get().gen === 0 && store.get().said !== said) store.send({ type: "unread", said, kind: answer.kind });
    if (heard) read();
    else if (waited < WAITS.length) timer = setTimeout(read, WAITS[waited++]);
  };
  read();
  return read;
}

/**
 * Hands the page's store what the shell hears on `shell`, and makes the page's first read
 * (`reading`), again at each live event for as long as it has failed. Thoughts the store cannot
 * take (`areThoughts`) are kept from it, and the page reads the note's thoughts itself.
 */
export function hearing(page, shell = document) {
  let read = () => {};
  // The store hears an event before the read is asked for, so a read begins at the `gen` its event
  // left. `took` answers whether the event's thoughts were handed on; a throw of the store is a no.
  const hear = (name, took) => shell.addEventListener(name, (event) => {
    let fit = false;
    try {
      fit = took(event.detail ?? {});
    } finally {
      read(!fit);
    }
  });
  hear("av:thoughts", ({ thoughts, rev }) => {
    const fit = areThoughts(thoughts);
    if (fit) page.store.send({ type: "thoughts", thoughts, rev });
    return fit;
  });
  hear("av:doc", ({ thoughts, thoughtsRev, said, kind, rev }) => {
    // A re-render may come with no thoughts, or with null and why they could not be read. The text
    // was drawn again whatever came with it, so the views are told though its thoughts are left out.
    const fit = thoughts === undefined || thoughts === null || areThoughts(thoughts);
    page.store.send({ type: "doc", thoughts: fit ? thoughts : undefined, thoughtsRev, said, kind, rev });
    return fit;
  });
  hear("av:thread", ({ agentConnected }) => {
    page.store.send({ type: "thread", agentConnected });
    return true;
  });
  // The listeners come first: an event that arrives while the first read is under way is newer than it.
  read = reading(page);
}

function start() {
  const regions = Object.fromEntries(["setup", "margin", "marks", "menu", "bar"].map((name) => [name, document.getElementById(`rd-${name}`)]));
  const base = /^\/p\/[^/]+/.exec(location.pathname)?.[0];
  if (!base || Object.values(regions).some((region) => !region)) return;
  // av's caps, which every page carries (pages.py): this file holds none of its own.
  const { limits } = JSON.parse(document.querySelector("script[data-av-kinds]").dataset.avKinds);
  // The note's identity, not the signed page id: a note reopened on a new page keeps its drafts.
  // A page of an older av carries none, and keeps them under its address as before.
  const key = noteKey(limits, `av-riddle:${base}`);
  const storage = heldStorage();
  if (storage) {
    migrate(storage, `av-riddle:${base}`, key);
    // The caps carry every note av keeps (open pages and bound sessions, plus this one): keys of
    // notes not among them are orphans. An older server sends no list, and nothing is pruned then.
    if (Array.isArray(limits.notes) && limits.notes.length) prune(storage, limits.notes);
  }
  const held = store(reduce, initial());
  // One request of the page's own at a time, each answer saying the `gen` it went out at.
  const asks = inTurn(api(base, (...sent) => fetch(...sent)), () => held.get().gen);
  const page = { store: held, api: asks, limits, storage, key, keptText: "" };

  // The page's store and requests, by name, for the browser tests and the console. It can do nothing
  // the page's own script cannot.
  window.riddlePage = page;

  // What the page kept comes before the read: a draft the note already holds is dropped as the
  // thoughts arrive, and the bar is back on what the kept text was typed on before it can be sent.
  const stored = kept(storage, key, limits);
  page.keptText = stored.text;
  page.store.send({ type: "drafts", drafts: stored.drafts, target: stored.target, limits });
  hearing(page);

  const view = (name, View) => createPortal(<Whole><View /></Whole>, regions[name]);
  const root = document.body.appendChild(document.createElement("div"));
  root.id = "rd-root";
  createRoot(root).render(
    <Page.Provider value={page}>
      {view("setup", Setup)}
      {view("margin", Cards)}
      {view("marks", Marks)}
      {view("menu", Menu)}
      {view("bar", Bar)}
    </Page.Provider>,
  );
}

start();
