// The box's mount on a page (happy-dom): what it puts on the document, the store and the doc is
// taken off by the unmount mount answers; and the restore point it shows, asks about, and swaps in.

import { mount } from "../../client/edit/views/box.js";
import { start as startApi } from "../../client/edit/effects/api.js";
import { createStore } from "../../client/edit/state/store.js";

const REV = "a".repeat(64);
const NEXT = "b".repeat(64);
const TEXT = "one\ntwo\nthree\n";
const AT = "2026-12-05T12:00:00.000Z";
const POINT = { name: "abc-plan.md", at: AT };

const store = () => ({
  getState: () => ({ block: null, file: null }),
  dispatch() {},
  subscribe: () => () => {},
  actions: {},
});

// A page with one block on lines 1-2, and a store opened on it: `history` is the file's restore
// points, `text` its text.
const opened = ({ history = [], text = TEXT } = {}) => {
  document.body.innerHTML = '<div class="av-doc"><pre data-sourcepos="1:1-2:6">one\ntwo</pre></div>';
  const made = createStore();
  made.dispatch(made.actions.fileArrived({
    path: "/work/plan.md", text, rev: REV, editable: true, why: "", drawn: REV, history,
  }));
  made.dispatch(made.actions.modeChosen(true));
  made.dispatch(made.actions.blockOpened("1-2"));
  return made;
};

const mounted = (made, ask = () => true) => mount(made, { document, ask });

const flush = async () => {
  for (let i = 0; i < 8; i++) await null;
};

afterEach(() => {
  vi.useRealTimers();
});

it("leaves one mouseup listener on the page when it is mounted after an unmount", () => {
  document.body.innerHTML = '<div class="av-doc"></div>';
  let heard = 0;
  document.getSelection = () => {
    heard += 1;
    return null;
  };
  mount(store(), { document })();
  mount(store(), { document });
  document.dispatchEvent(new MouseEvent("mouseup"));
  expect(heard).toBe(1);
});

it("shows the restore point's name and age with a Restore action", () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-12-07T12:00:00.000Z"));
  const unmount = mounted(opened({ history: [POINT] }));
  expect(document.querySelector(".be-restore").hidden).toBe(false);
  expect(document.querySelector(".be-restore-line").textContent).toBe("abc-plan.md · 2 days ago");
  expect(document.querySelector("#av-edit-restore").textContent).toBe("Restore");
  unmount();
});

it("shows no restore line when the file has no history", () => {
  const unmount = mounted(opened());
  expect(document.querySelector(".be-restore").hidden).toBe(true);
  unmount();
});

it("asks before restoring, and sends nothing when the answer is no", () => {
  const made = opened({ history: [POINT] });
  const ask = vi.fn(() => false);
  const unmount = mounted(made, ask);
  document.querySelector("#av-edit-restore").click();
  expect(ask).toHaveBeenCalledWith(expect.stringContaining("abc-plan.md"));
  expect(made.getState().block.phase).toBe("open");
  unmount();
});

it("puts the restore point back once the answer is yes", () => {
  const made = opened({ history: [POINT] });
  const unmount = mounted(made, () => true);
  document.querySelector("#av-edit-restore").click();
  expect(made.getState().block.phase).toBe("restoring");
  expect(document.querySelector("#av-edit-restore").disabled).toBe(true);
  unmount();
});

it("shows the restored content after a restore", () => {
  const made = opened({ history: [POINT] });
  const unmount = mounted(made, () => true);
  document.querySelector("#av-edit-restore").click();
  made.dispatch(made.actions.restoreSaved());
  made.dispatch(made.actions.fileArrived({
    text: "ONE\ntwo\nthree\n", rev: NEXT, editable: true, why: "", drawn: NEXT,
  }));
  expect(document.querySelector("#av-edit-field").value).toBe("ONE\ntwo");
  unmount();
});

it("shows a conflict's sentence and refreshes to the newest revision", () => {
  const made = opened({ history: [POINT] });
  const unmount = mounted(made, () => true);
  document.querySelector("#av-edit-restore").click();
  made.dispatch(made.actions.restoreRefused("the file changed on disk"));
  expect(made.getState().notice.text).toBe("the file changed on disk");
  made.dispatch(made.actions.fileArrived({
    text: "zero\none\nnewest\n", rev: NEXT, editable: true, why: "", drawn: NEXT,
  }));
  expect(made.getState().file.rev).toBe(NEXT);
  expect(document.querySelector("#av-edit-disk").textContent).toBe("zero\none\nnewest");
  unmount();
});

it("shows a fresh restore point after the next save", () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-12-07T12:00:00.000Z"));
  const made = opened({ history: [POINT] });
  const unmount = mounted(made);
  made.dispatch(made.actions.fileArrived({
    text: TEXT, rev: NEXT, editable: true, why: "", drawn: NEXT,
    history: [{ name: POINT.name, at: "2026-12-07T11:00:00.000Z" }],
  }));
  expect(document.querySelector(".be-restore-line").textContent).toBe("abc-plan.md · 1 hour ago");
  unmount();
});

it("posts the restore point and the revision the page drew", async () => {
  const made = opened({ history: [POINT] });
  const posts = [];
  const answer = (options) => {
    if (options?.method === "POST") return { ok: true, lines: "", rev: NEXT };
    return { path: "/work/plan.md", text: TEXT, rev: REV, editable: true, why: "", history: [POINT] };
  };
  startApi(made, {
    fetch: (url, options) => {
      if (options?.method === "POST") posts.push(JSON.parse(options.body));
      return Promise.resolve({ status: 200, json: () => Promise.resolve(answer(options)) });
    },
    clock: { setTimeout: () => 0, clearTimeout: () => {} },
    page: "PAGE.signature",
    drawn: REV,
    id: () => "id-1",
  });
  await flush();
  made.dispatch(made.actions.restoreAsked(POINT.name));
  await flush();
  expect(posts).toEqual([{ restore: POINT.name, rev: REV }]);
});
