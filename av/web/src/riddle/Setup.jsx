// The setup bar of a riddle note's page, in the header above the note: what the note's riddle block
// sets, who answers, and three controls (Export, Theme, the help). The values are read from the note
// and shown as text. Nothing here edits them: the owner changes one in the note's front matter.
import "./Setup.css";

import { Menu } from "@base-ui/react/menu";
import { useLayoutEffect, useSyncExternalStore } from "react";

import * as words from "../../../client/riddle/words.js";
import { Help } from "./Help.jsx";
import { usePage, useRiddle } from "./page.jsx";

// The setup's keys in the order they are shown, each with the word the page calls it by.
const LABELS = [["goal", "Goal"], ["tell", "Tell"], ["persona", "Persona"], ["voice", "Voice"], ["eagerness", "Speaks up"]];
const NO_SETUP = "No setup. Add keys under riddle: in the note's front matter.";
const EXPORT = "Export";
const COPY = "Copy as Markdown";
const COPY_ALL = "Copy as Markdown, with thoughts";
const DOWNLOAD = "Download .md";
const DOWNLOAD_ALL = "Download .md, with thoughts";
const COPIED = "Copied.";
const NOT_COPIED = "Could not copy: the browser refused the clipboard.";
// The kind of text a copy puts on the clipboard.
const PLAIN = "text/plain";
const THEME = "Theme";
const TO_LIGHT = "Switch to the light theme";
const TO_DARK = "Switch to the dark theme";
const SWITCH = "Switch theme";

// What the riddle block sets, a label and its text each. A setup av cannot read says why in their
// place, and one that sets nothing says where its keys go. Nothing is shown before the setup is read.
function Values({ setup }) {
  if (!setup) return null;
  if (typeof setup.why === "string" && setup.why) return <p className="av-status rd-setup-said">{setup.why}</p>;
  const set = LABELS.filter(([key]) => typeof setup.values?.[key] === "string" && setup.values[key]);
  if (!set.length) return <p className="av-status rd-setup-said">{NO_SETUP}</p>;
  return (
    <dl className="rd-setup-values">
      {set.map(([key, label]) => (
        <div key={key} className="rd-setup-value">
          <dt>{label}</dt>
          {/* A long value is cut at the box's edge, so the whole of it is in the title. */}
          <dd title={setup.values[key]}>{setup.values[key]}</dd>
        </div>
      ))}
    </dl>
  );
}

// The text of an export as the clipboard takes it, once the server has answered. An export the
// server refused has none: the promise fails, and the browser writes nothing.
async function textOf(asked) {
  const answer = await asked;
  if (!answer.ok) throw new Error("no export to copy");
  return new Blob([answer.text], { type: PLAIN });
}

// Writes to the clipboard the export a request is still to answer, and answers whether it took it.
// Safari takes a write only in the moment of the press that asked for it, and the server answers
// after that moment. So where the browser has ClipboardItem the write is made at once, of a text
// that is still a promise. Elsewhere the text is written when it has come.
async function write(asked) {
  try {
    if (typeof ClipboardItem === "function") {
      const text = textOf(asked);
      // A clipboard that refuses at once never reads the text: nobody is left to hear that it failed.
      text.catch(() => {});
      await navigator.clipboard.write([new ClipboardItem({ [PLAIN]: text })]);
    } else {
      const answer = await asked;
      if (answer.ok) await navigator.clipboard.writeText(answer.text);
    }
    return true;
  } catch {
    // The browser refused, or has no clipboard to write to on this page.
    return false;
  }
}

// The note as Markdown, copied or saved, with its thoughts under it or without them. A copy asks
// the server for the text and says in the bar how it went. A download is a link the browser
// follows, so the file is saved under the name the server gives it.
function Export() {
  const { api, store } = usePage();

  const copy = async (withThoughts) => {
    const asked = api.exported(withThoughts);
    // Not awaited before the write is begun: that has to happen inside the press.
    const written = write(asked);
    const answer = await asked;
    if (!answer.ok) {
      // A refusal that came with no sentence still has to say something: what is true of a copy.
      store.send({ type: "press-refused", said: answer.said || words.copyUnanswered() });
      return;
    }
    const copied = await written;
    // A copy that worked takes back what a copy before it was refused with: a press alert with no
    // sentence only takes the one there back.
    if (copied) store.send({ type: "press-refused", said: "" });
    store.send({ type: "say", status: copied ? COPIED : NOT_COPIED });
  };

  // Not modal: the page under the menu still scrolls, and a press outside closes it.
  return (
    <Menu.Root modal={false}>
      <Menu.Trigger className="av-button rd-setup-control">{EXPORT}</Menu.Trigger>
      <Menu.Portal>
        {/* Fixed, as the header it hangs from stays in view while the page scrolls. */}
        <Menu.Positioner className="rd-export-place" positionMethod="fixed" side="bottom" align="end" sideOffset={4}>
          {/* The open menu has the keyboard: a key pressed in it is no shortcut of the page's. */}
          <Menu.Popup className="rd-export-menu" onKeyDown={(event) => event.stopPropagation()}>
            <Menu.Item className="av-button rd-export-item" onClick={() => copy(false)}>{COPY}</Menu.Item>
            <Menu.Item className="av-button rd-export-item" onClick={() => copy(true)}>{COPY_ALL}</Menu.Item>
            <Menu.LinkItem className="av-button rd-export-item" href={api.exportUrl(false)} download closeOnClick>{DOWNLOAD}</Menu.LinkItem>
            <Menu.LinkItem className="av-button rd-export-item" href={api.exportUrl(true)} download closeOnClick>{DOWNLOAD_ALL}</Menu.LinkItem>
          </Menu.Popup>
        </Menu.Positioner>
      </Menu.Portal>
    </Menu.Root>
  );
}

// The theme the owner chose is on the root, set by the shell; the button's name follows it.
function watchTheme(changed) {
  const watch = new MutationObserver(changed);
  watch.observe(document.documentElement, { attributes: true, attributeFilter: ["data-av-theme"] });
  return () => watch.disconnect();
}

function themeNow() {
  return document.documentElement.dataset.avTheme ?? "";
}

// The theme is the shell's to keep, one choice for every page, so a press here presses the shell's
// own button: its panel is not shown on this page, and the button in it still works.
function Theme() {
  const theme = useSyncExternalStore(watchTheme, themeNow);
  // With no choice on the root the page follows the system, and a press may go either way.
  const says = theme === "dark" ? TO_LIGHT : theme === "light" ? TO_DARK : SWITCH;
  const press = () => document.querySelector("#av-theme")?.click();
  return (
    <button type="button" className="av-button rd-setup-control" aria-label={says} onClick={press}>
      {THEME}
    </button>
  );
}

// Enter or Space on one of the controls presses that control and nothing else: the page's and the
// shell's own handlers on the document never hear it.
function pressedHere(pressed) {
  const { key: name } = pressed;
  if (name === "Enter" || name === " ") pressed.stopPropagation();
}

// The region the server sends for the setup bar.
const REGION = "rd-setup";

// The setup bar stays at the window's top, so the page is told how tall it is: a control that
// takes the keys, or a passage that is shown, is scrolled clear of it.
function useHeightTold() {
  useLayoutEffect(() => {
    const region = document.getElementById(REGION);
    if (!region) return undefined;
    const root = document.documentElement;
    const measure = () => {
      const height = `${region.getBoundingClientRect().height}px`;
      root.style.setProperty("--rd-setup", height);
      root.style.scrollPaddingTop = height;
    };
    measure();
    const watched = new ResizeObserver(measure);
    watched.observe(region);
    return () => {
      watched.disconnect();
      root.style.removeProperty("--rd-setup");
      root.style.scrollPaddingTop = "";
    };
  }, []);
}

export function Setup() {
  const state = useRiddle();
  useHeightTold();
  return (
    <div className="rd-setup">
      <div className="rd-setup-what">
        <Values setup={state.setup} />
      </div>
      <div className="rd-setup-controls" onKeyDown={pressedHere}>
        {/* It is there while empty: a reader's software is told when the words arrive. */}
        <p className="av-status rd-setup-answers" role="status">{words.answers(state.agentConnected)}</p>
        <Export />
        <Theme />
        <Help />
      </div>
    </div>
  );
}
