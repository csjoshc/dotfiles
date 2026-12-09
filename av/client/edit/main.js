// The mount of a doc page's editor: it makes the one store, starts the effects and mounts the
// views. The effects, the slices and the lib name no browser global: what they need of the page
// is named here, once, and handed over as `io`:
//   io.fetch(url, options)  the browser's fetch
//   io.clock                setTimeout(run, ms), which answers an id, and clearTimeout(id)
//   io.ask                  the browser's confirm, for a restore
//   io.page                 the page's signed id
//   io.drawn                the revision the doc's root carried as the client started, "" for none
//   io.document             the page's document
//   io.storage              the tab's session storage
// `mount(store, io)` is all a view shares with the rest of the client: the store, with its action
// creators as `store.actions`, and this `io`.

import { mountRiddleThis } from "./views/riddle_this.js";
import { createStore } from "./state/store.js";
import { start as startSeam } from "./effects/seam.js";
import { start as startApi } from "./effects/api.js";
import { start as startPersist } from "./effects/persist.js";
import { mount as mountToggle } from "./views/toggle.js";
import { mount as mountRead } from "./views/read.js";
import { mount as mountBox } from "./views/box.js";

// The server serves this file from /p/<signed id>/client/edit/, so its own address names the page.
const base = new URL("../..", import.meta.url).href.replace(/\/$/, "");

// A page with no doc has nothing to edit, and the mount does nothing there: nothing is asked of the
// server, no event is heard and no view is mounted. Every page the server gives this script holds one.
const doc = document.querySelector(".av-doc");

const io = {
  // Functions that call the window's own: fetch and the timers throw when they are called as a
  // method of another object, which is how a module calls what it was handed.
  fetch: (url, options) => fetch(url, options),
  clock: {
    setTimeout: (run, ms) => setTimeout(run, ms),
    clearTimeout: (id) => clearTimeout(id),
  },
  ask: (question) => confirm(question),
  page: base.slice(base.lastIndexOf("/") + 1),
  drawn: doc?.dataset.rev ?? "",
  id: () => crypto.randomUUID(),
  document,
  storage: sessionStorage,
};
const store = createStore();

if (doc !== null) {
  // The revision above is read and the seam started before the source is asked for, with nothing
  // awaited between: the store must hear every draw the shell makes from the moment the read
  // begins, or a late answer of an older file would be taken for the file the page shows.
  startSeam(store, io);
  startApi(store, io);
  startPersist(store, io);

  mountToggle(store, io);
  mountRead(store, io);
  mountBox(store, io);

  // The header action that turns this plain doc into a riddle note. A riddle note's page has the
  // layout's own setup instead, and loads no edit client: its doc is not drawn by this shell.
  mountRiddleThis({ base, doc, tools: document.querySelector("#av-tools") });
}
