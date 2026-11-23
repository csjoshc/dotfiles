// Run before every component test file (vitest.components.config.js). happy-dom has most of what a
// view asks of a browser. matchMedia answers for the window as it is, 1024 by 768 and light: a test
// changes that before it draws, with `happyDOM.setViewport({ width: 600, height: 800 })` (the window
// hears `resize`) or `happyDOM.settings.device.prefersColorScheme = "dark"`; a media query that was
// asked before is never told of the change. A ResizeObserver is never told either, since nothing
// is laid out, and the clipboard keeps what is written to it.
// What happy-dom lacks is stood in for here, never in a view, and after each test the page is left
// as it was found.
import "@testing-library/jest-dom/vitest";

import { cleanup } from "@testing-library/react";

const WIDTH = 1024;
const HEIGHT = 768;
const ADDRESS = location.href;

// happy-dom computes "" for a property that no style sets. The page tells shown text from hidden
// by `visibility`, whose value where nothing sets it is "visible".
const page = document.defaultView;
const computed = page.getComputedStyle.bind(page);
function getComputedStyle(element, pseudo) {
  return new Proxy(computed(element, pseudo), {
    get(style, name) {
      const value = Reflect.get(style, name, style);
      if (name === "visibility" && value === "") return "visible";
      return typeof value === "function" ? value.bind(style) : value;
    },
  });
}
// The window a view names and the one a package reaches through an element are two objects here.
page.getComputedStyle = getComputedStyle;
globalThis.getComputedStyle = getComputedStyle;

// No font is loaded here, and none is ever ready unless a test says so (it defines `document.fonts`
// anew): a view that draws again when they are would do so behind every test's back.
Object.defineProperty(document, "fonts", { value: { ready: new Promise(() => {}) }, configurable: true });

// Testing Library moves a clock a test faked by asking jest, which is not here: under
// `vi.useFakeTimers()` a press or a `findBy...` would wait for ever. vitest's clock is asked instead.
globalThis.jest = { advanceTimersByTime: (wait) => vi.advanceTimersByTime(wait) };

afterEach(() => {
  cleanup();
  // A clock a test faked and never gave back, because it failed first.
  vi.useRealTimers();
  // What a test may have set on the page itself: the theme on the root, the note or a region on the
  // body, kept drafts, a selection, the window's size, the system's theme, and the address a
  // pressed link left in place of the page's.
  document.documentElement.removeAttribute("data-av-theme");
  document.body.replaceChildren();
  localStorage.clear();
  getSelection()?.removeAllRanges();
  page.happyDOM.setViewport({ width: WIDTH, height: HEIGHT });
  page.happyDOM.settings.device.prefersColorScheme = "light";
  page.happyDOM.setURL(ADDRESS);
});
