// The header's theme toggle: light or dark, whatever the system says. The choice is one for every
// page: the server holds it and serves each shell with it on the root, where the palette's variables
// read it, and a press posts it there. Each page has an origin of its own, so no store of the browser
// would reach them all. A choice made on another page is published to every open one, which adopts it
// without a reload. A press that lands on the system's own setting forgets the choice, so the pages
// follow the system again. A frame is told the choice: a page av wrote follows it, and the frame's own
// `color-scheme` passes it to a page that asks the browser which scheme is preferred.
import { themeMessage } from "../capture.js";

const THEMES = ["light", "dark"];

/**
 * Mount the toggle over the shell: `base` is the page's own URL, `frame` and `frameOrigin` its framed
 * page, `say` the shell's failure line, and `es` the page's event stream, which carries a choice made
 * on another page. Answers the choice it holds now, which a frame is told when it loads.
 */
export function mountTheme({ base, frame, frameOrigin, say, es }) {
  const systemDark = matchMedia("(prefers-color-scheme: dark)");
  const button = document.querySelector("#av-theme");
  let theme = THEMES.find((name) => name === document.documentElement.dataset.avTheme) ?? "";
  const showTheme = () => {
    const root = document.documentElement;
    if (theme) root.dataset.avTheme = theme; else delete root.dataset.avTheme;
    root.dataset.avShown = theme || (systemDark.matches ? "dark" : "light");
    button.setAttribute("aria-label", `Switch to ${root.dataset.avShown === "dark" ? "light" : "dark"} theme`);
    if (!frame) return;
    frame.style.colorScheme = theme;
    if (frame.contentWindow) frame.contentWindow.postMessage(themeMessage(frameOrigin, theme).message, frameOrigin);
  };
  button.addEventListener("click", () => {
    const next = document.documentElement.dataset.avShown === "dark" ? "light" : "dark";
    theme = next === (systemDark.matches ? "dark" : "light") ? "" : next;
    showTheme();
    // A choice the server did not take holds on this page until its next load, and the line says so.
    fetch(`${base}/theme`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ theme }),
    })
      .then((answer) => {
        if (!answer.ok) say(`The theme was not saved: the server answered ${answer.status}.`);
      })
      .catch(() => say("The theme was not saved: the server did not answer."));
  });
  es.addEventListener("theme", (ev) => {
    let chosen;
    try { chosen = JSON.parse(ev.data)?.theme; } catch { return; }  // a frame that is not JSON changes nothing
    if (chosen === "" || THEMES.includes(chosen)) {
      theme = chosen;
      showTheme();
    }
  });
  systemDark.addEventListener("change", showTheme);
  showTheme();
  return () => theme;
}
