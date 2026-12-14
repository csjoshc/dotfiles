// The setup bar of a riddle note's page, the page zone of the shell's one header (pages.py): what the
// note's riddle block sets, who answers, and Export. The theme, the help and the text size are the
// header's own, the same on every page; the help's dialog is drawn here too. The values are
// shown as text, and `e` opens fields for the five keys, each saved through the page's setup route.
// A key the note leaves out shows the default in effect as its field's placeholder.
import "./Setup.css";

import { Menu } from "@base-ui/react/menu";
import { useCallback, useEffect, useLayoutEffect, useState } from "react";

import * as words from "../../../client/riddle/words.js";
import { HelpModal, KeyTable, usePageHelp } from "../components/HelpOverlay.jsx";
import { usePage, useRiddle } from "./page.jsx";

// The setup's keys in the order they are shown, each with the word the page calls it by.
const LABELS = [["goal", "Goal"], ["tell", "Tell"], ["persona", "Persona"], ["voice", "Voice"], ["eagerness", "Speaks up"]];
const NO_SETUP = "No setup. Add keys under riddle: in the note's front matter.";
const EDIT_HINT = "Press e to edit the setup";
const SAVED = "Saved.";
const NOT_SAVED = "No answer came. The setup was not saved. Try again.";
const EXPORT = "Export";
const COPY = "Copy as Markdown";
const COPY_ALL = "Copy as Markdown, with thoughts";
const DOWNLOAD = "Download .md";
const DOWNLOAD_ALL = "Download .md, with thoughts";
const COPIED = "Copied.";
const NOT_COPIED = "Could not copy: the browser refused the clipboard.";
// The kind of text a copy puts on the clipboard.
const PLAIN = "text/plain";

// What the riddle block sets, a label and its text each. A setup av cannot read says why in their
// place, and one that sets nothing says where its keys go. Nothing is shown before the setup is read.
function Values({ setup }) {
  if (!setup) return null;
  if (typeof setup.why === "string" && setup.why) return <p className="av-status rd-setup-said">{setup.why}</p>;
  const set = LABELS.filter(([key]) => typeof setup.values?.[key] === "string" && setup.values[key]);
  const hint = setup.editable ? EDIT_HINT : undefined;
  if (!set.length) return <p className="av-status rd-setup-said" title={hint}>{NO_SETUP}</p>;
  return (
    <dl className="rd-setup-values" title={hint}>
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

// One key's field: its label, its value, and Save. A key the note leaves out has the default in
// effect as its placeholder. The text is the field's until a save answers, when it is the setup's.
function Field({ name, label, value, fallback, onSave }) {
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  const id = `rd-setup-${name}`;
  return (
    <div className="rd-setup-field">
      <label htmlFor={id}>{label}</label>
      <input id={id} value={text} placeholder={fallback} onChange={(event) => setText(event.target.value)} />
      <button type="button" className="av-button" onClick={() => onSave(name, text)}>Save {label}</button>
    </div>
  );
}

// The note's five keys as fields. A save is the page's setup route: it carries the revision the page
// drew, so a note changed since is refused, and what it answers is the setup as it reads after it.
function Editor({ setup }) {
  const { api, store } = usePage();
  const noteRev = useRiddle().noteRev;
  const values = setup.values ?? {};
  const defaults = setup.defaults ?? {};
  const save = async (key, value) => {
    const answer = await api.setup(key, value, noteRev);
    if (!answer.ok) {
      store.send({ type: "press-refused", said: answer.said || NOT_SAVED });
      return;
    }
    // The answer is the setup as it reads now. It comes as a read with no thoughts, and names
    // no gen, so it never replaces the thoughts the page holds.
    store.send({ type: "loaded", setup: answer.setup, noteRev: answer.rev });
    store.send({ type: "say", status: SAVED });
  };
  return (
    <div className="rd-setup-form">
      {LABELS.map(([key, label]) => (
        <Field
          key={key}
          name={key}
          label={label}
          value={typeof values[key] === "string" ? values[key] : ""}
          fallback={typeof defaults[key] === "string" ? defaults[key] : ""}
          onSave={save}
        />
      ))}
    </div>
  );
}

// Enter or Space on one of the controls presses that control and nothing else: the page's and the
// shell's own handlers on the document never hear it.
function pressedHere(pressed) {
  const { key: name } = pressed;
  if (name === "Enter" || name === " ") pressed.stopPropagation();
}

// The region the server sends for the setup bar, inside the header that holds it.
const REGION = "rd-setup";
const HEADER = "av-bar";

// The header stays at the window's top, so the page is told how tall it is: a control that takes
// the keys, or a passage that is shown, is scrolled clear of it.
function useHeightTold() {
  useLayoutEffect(() => {
    const region = document.getElementById(HEADER) ?? document.getElementById(REGION);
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
  const [editing, setEditing] = useState(false);
  useHeightTold();
  // A block av cannot read has nothing to edit: its keys are edited in the note. The key opens the
  // fields, so the bar keeps the one control it had, and a field the owner is typing in keeps its e.
  const editable = state.setup !== null && state.setup.editable === true;
  useEffect(() => {
    const hear = (event) => {
      if (event.key !== "e" || event.metaKey || event.ctrlKey || event.altKey || event.defaultPrevented || !editable) return;
      if (event.target.closest?.("input, textarea, select, [contenteditable], dialog[open], #rd-menu, #rd-bar")) return;
      event.preventDefault();
      setEditing((was) => !was);
    };
    document.addEventListener("keydown", hear);
    return () => document.removeEventListener("keydown", hear);
  }, [editable]);
  const open = editing && editable;
  return (
    <div className="rd-setup">
      <div className="rd-setup-what">
        {open ? <Editor setup={state.setup} /> : <Values setup={state.setup} />}
      </div>
      <div className="rd-setup-controls" onKeyDown={pressedHere}>
        {/* Which session answers, and through what: the id is long, so the whole of it is in the title. */}
        {state.boundSession && (
          <p className="av-status rd-setup-bound" title={state.boundSession}>{words.bound(state.boundSession, state.harness)}</p>
        )}
        {/* It is there while empty, and not drawn (Setup.css): a reader's software is told when the
            words arrive. */}
        <p className="av-status rd-setup-answers" role="status">{words.answers(state.agentConnected)}</p>
        <Export />
        <Help />
      </div>
    </div>
  );
}


// The help of a riddle note's page, in the one help modal of every page (components/HelpOverlay.jsx):
// the root says the page has help of its own, and the header's help button, heard as `av:help`, opens
// it. Each section of the help is a short list, one sentence an item, and the keys are a table.

const TITLE = "How to use this page";
// The section the key table stands in for: its sentences name the same keys.
const KEYS_SECTION = "Keys";
const KEYS = [
  { press: "Tab", label: "Go to the note, then on to the cards and the bar" },
  { press: "↑ ↓", label: "Move between the note's passages" },
  { press: "Enter", label: "Open the calls on a passage" },
  { press: "/", label: "Go to the field in the bar" },
  { press: "Esc", label: "Close the menu, or go back to where you were" },
  { press: "Cmd/Ctrl+Enter", label: "Send" },
];

// A section's text, one sentence an item: it ends at a full stop that a space and a capital, or an
// opening quote, follow.
const sentences = (text) => text.split(/(?<=\.)\s+(?=[A-Z“"])/);

export function Help() {
  const [open, setOpen] = useState(false);
  const closed = useCallback(() => setOpen(false), []);
  usePageHelp(() => setOpen(true));

  // The open dialog has the keyboard: a key pressed in it, Esc too, is no shortcut of the page's.
  return (
    <HelpModal open={open} title={TITLE} onClose={closed} keepKeys>
      {words.helpSections().map((section) => (
        <section key={section.title} className="av-help-section">
          <h3>{section.title}</h3>
          {section.title === KEYS_SECTION ? (
            <KeyTable rows={KEYS} />
          ) : (
            <ul>
              {sentences(section.text).map((sentence) => (
                <li key={sentence}>{sentence}</li>
              ))}
            </ul>
          )}
        </section>
      ))}
    </HelpModal>
  );
}
