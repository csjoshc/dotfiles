// The entry of a riddle note's page. The server sends the page with empty regions around the note
// (avlib/pages.py) and this file's tags. It makes the page's one store, listens for what the shell
// hands on before it asks for anything, and draws one React tree whose views stand in those regions.
// The tree is mounted outside the note's region, which the shell rewrites; riddle never does.
import { Component } from "react";
import { createPortal } from "react-dom";
import { createRoot } from "react-dom/client";

import { api } from "../../../client/riddle/api.js";
import { kept } from "../../../client/riddle/drafts.js";
import { initial, reduce, store } from "../../../client/riddle/state.js";
import * as words from "../../../client/riddle/words.js";
import { Bar } from "./Bar.jsx";
import { Cards } from "./Cards.jsx";
import { Marks } from "./Marks.jsx";
import { Menu } from "./Menu.jsx";
import { Page } from "./page.jsx";
import "./riddle.css";
import { Setup } from "./Setup.jsx";

// One view that cannot be drawn says so in its place, and the others still show.
class Whole extends Component {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    return this.state.failed ? <p role="alert" className="av-status">This part of the page could not be drawn. Reload the page.</p> : this.props.children;
  }
}

function start() {
  const regions = Object.fromEntries(["setup", "margin", "marks", "menu", "bar"].map((name) => [name, document.getElementById(`rd-${name}`)]));
  const base = /^\/p\/[^/]+/.exec(location.pathname)?.[0];
  if (!base || Object.values(regions).some((region) => !region)) return;
  const carried = document.querySelector("script[data-av-kinds]");
  const limits = carried ? JSON.parse(carried.dataset.avKinds).limits : { text: 10000, requests: 50, args: { riddle: { selection: 3000, prefix: 60, suffix: 60 } } };
  const key = `av-riddle:${base}`;
  const page = { store: store(reduce, initial()), api: api(base, (...sent) => fetch(...sent)), limits, key, keptText: "" };

  // The page's store and requests, by name, for the browser tests and the console. It can do nothing
  // the page's own script cannot.
  window.riddlePage = page;

  // The listeners come first: an event that arrives while the first read is under way is newer than it.
  document.addEventListener("av:thoughts", (event) => page.store.send({ type: "thoughts", thoughts: event.detail.thoughts, rev: event.detail.rev }));
  document.addEventListener("av:doc", (event) => page.store.send({ type: "doc", thoughts: event.detail.thoughts, thoughtsRev: event.detail.thoughtsRev, said: event.detail.said }));
  document.addEventListener("av:thread", (event) => page.store.send({ type: "thread", agentConnected: event.detail.agentConnected }));

  // What the page kept comes before the read too: a draft the note already holds is dropped as the
  // thoughts arrive, and the bar is back on what the kept text was typed on before it can be sent.
  const held = kept(localStorage, key);
  page.keptText = held.text;
  page.store.send({ type: "drafts", drafts: held.drafts, target: held.target });

  const gen = page.store.get().gen;
  page.api.thoughts().then((answer) => {
    if (answer.ok) page.store.send({ type: "loaded", gen, layout: answer.layout, thoughts: answer.thoughts, rev: answer.rev, setup: answer.setup });
    else page.store.send({ type: "doc", thoughts: null, said: answer.said ?? words.unanswered() });
  });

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
