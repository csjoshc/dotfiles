// The entry of a riddle note's page. The server sends the page with empty regions around the note
// (avlib/pages.py) and this file's tags; it makes the page's one store and draws one React tree, which reads
// the store, into the region of the thoughts. The tree holds no view yet.
import { useSyncExternalStore } from "react";
import { createRoot } from "react-dom/client";

import { initial, reduce, store } from "../../../client/riddle/state.js";

const page = store(reduce, initial());

function Riddle() {
  useSyncExternalStore(page.listen, page.get);
  return null;
}

const margin = document.querySelector("#rd-margin");
if (margin) createRoot(margin).render(<Riddle />);
