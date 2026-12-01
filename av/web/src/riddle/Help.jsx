// The help of a riddle note's page, in the one help modal of every page (components/HelpOverlay.jsx):
// the root says the page has help of its own, and the header's help button, heard as `av:help`, opens
// it. Each section of the help is a short list, one sentence an item, and the keys are a table.
import { useCallback, useEffect, useState } from "react";

import * as words from "../../../client/riddle/words.js";
import { HelpModal, KeyTable } from "../components/HelpOverlay.jsx";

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

  useEffect(() => {
    const root = document.documentElement;
    root.dataset.avHelp = "riddle";
    const asked = (event) => {
      event.preventDefault();
      setOpen(true);
    };
    document.addEventListener("av:help", asked);
    return () => {
      document.removeEventListener("av:help", asked);
      delete root.dataset.avHelp;
    };
  }, []);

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
