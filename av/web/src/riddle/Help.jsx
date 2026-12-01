// The help of a riddle note's page, opened by the help button in the shell's header (pages.py): the
// root says the page has help of its own, and the button's press, heard as `av:help`, opens the
// whole of it as a dialog, which holds the keyboard until it is closed and hands it back to the button.
import "./Help.css";

import { Dialog } from "@base-ui/react/dialog";
import { useEffect, useState } from "react";

import * as words from "../../../client/riddle/words.js";

const TITLE = "How to use this page";
const CLOSE = "Close";
// The shell's help button, where the keyboard goes back to.
const BUTTON = "av-help";

const button = () => document.getElementById(BUTTON);

export function Help() {
  const [open, setOpen] = useState(false);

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

  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Portal>
        <Dialog.Backdrop className="rd-help-backdrop" />
        {/* The open dialog has the keyboard: a key pressed in it, Esc too, is no shortcut of the page's. */}
        <Dialog.Popup className="rd-help" finalFocus={button} onKeyDown={(event) => event.stopPropagation()}>
          {/* Close is first and at the top: it takes the keyboard when the dialog opens, and the
              text below it starts where it is read from. */}
          <div className="rd-help-head">
            <Dialog.Title className="rd-help-title">{TITLE}</Dialog.Title>
            <Dialog.Close className="av-button rd-help-close">{CLOSE}</Dialog.Close>
          </div>
          {words.helpSections().map((section) => (
            <section key={section.title} className="rd-help-section">
              <h3>{section.title}</h3>
              <p>{section.text}</p>
            </section>
          ))}
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
