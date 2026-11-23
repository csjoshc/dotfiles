// The setup bar of a riddle note's page, in the header above the note: what the note's riddle block
// sets, who answers, and three controls (Export, Theme, the help). The values are read from the note
// and shown as text. Nothing here edits them: the owner changes one in the note's front matter.
import "./Setup.css";

import { Menu } from "@base-ui/react/menu";
import { useSyncExternalStore } from "react";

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

// The note as Markdown, copied or saved, with its thoughts under it or without them. A copy asks
// the server for the text and says in the bar how it went. A download is a link the browser
// follows, so the file is saved under the name the server gives it.
function Export() {
  const { api, store } = usePage();

  const copy = async (withThoughts) => {
    const answer = await api.exported(withThoughts);
    if (!answer.ok) {
      // A refusal that came with no sentence still has to say something.
      store.send({ type: "press-refused", said: answer.said || words.unanswered() });
      return;
    }
    try {
      await navigator.clipboard.writeText(answer.text);
      store.send({ type: "say", status: COPIED });
    } catch {
      // The browser refused, or has no clipboard to write to on this page.
      store.send({ type: "say", status: NOT_COPIED });
    }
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
            <Menu.Item className="rd-export-item" onClick={() => copy(false)}>{COPY}</Menu.Item>
            <Menu.Item className="rd-export-item" onClick={() => copy(true)}>{COPY_ALL}</Menu.Item>
            <Menu.LinkItem className="rd-export-item" href={api.exportUrl(false)} download closeOnClick>{DOWNLOAD}</Menu.LinkItem>
            <Menu.LinkItem className="rd-export-item" href={api.exportUrl(true)} download closeOnClick>{DOWNLOAD_ALL}</Menu.LinkItem>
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

export function Setup() {
  const state = useRiddle();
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
