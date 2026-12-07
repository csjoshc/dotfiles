// The one help modal of every page is the shell's: a dialog over a scrim, with its title, a Close and a
// body that scrolls (avlib/pages.py, client/shell.js). `HelpModal` is how a page's client shows its own
// help in it: it names the dialog, draws its content into the body and opens it; Esc, Close or a press
// on the scrim close it and say so through `onClose`. `HelpOverlay` is the board's: every row of the
// keys table, and `c` with them, which is av's comment key on every page. Opened by ? or the header's
// help, closed by Esc, ? or Close; the keyboard goes back to what had it.
import { useEffect, useLayoutEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { KEYS } from "../keys.js";
import { closeDialog } from "../state/store.js";

const DIALOG = "av-help-dialog";

/** Listen for the shell's `av:help` event, cancelling the shell's own help and calling `open`. */
export function usePageHelp(open) {
  const latest = useRef(open);
  latest.current = open;
  useEffect(() => {
    const asked = (event) => {
      event.preventDefault();
      latest.current();
    };
    document.addEventListener("av:help", asked);
    return () => document.removeEventListener("av:help", asked);
  }, []);
}

/** A key table, as the help shows one: each key beside what it does. */
export function KeyTable({ rows }) {
  return (
    <dl className="av-keys">
      {rows.map(({ press, label }) => (
        <div key={press} className="help-row">
          <dt>
            <kbd>{press}</kbd>
          </dt>
          <dd>{label}</dd>
        </div>
      ))}
    </dl>
  );
}

/**
 * @param {object} props
 * @param {boolean} props.open whether the help shows
 * @param {string} props.title the dialog's title
 * @param {() => void} props.onClose told when the dialog closed by itself: Esc, Close or the scrim
 * @param {boolean} [props.keepKeys] keys pressed in the dialog stay out of the page's own shortcuts
 * @param {import("react").ReactNode} props.children what the body holds
 */
export function HelpModal({ open, title, onClose, keepKeys = false, children }) {
  const dialog = document.getElementById(DIALOG);

  useLayoutEffect(() => {
    if (!dialog || !open) return undefined;
    dialog.querySelector("#av-help-title").textContent = title;
    // The keyboard goes back to what had it, however the help closes.
    const was = document.activeElement;
    if (!dialog.open) dialog.showModal();
    const back = () => {
      if (was?.isConnected && (dialog.contains(document.activeElement) || document.activeElement === document.body)) was.focus();
    };
    dialog.addEventListener("close", back);
    return () => {
      dialog.removeEventListener("close", back);
      if (dialog.open) dialog.close();
      back();
    };
  }, [dialog, open, title]);

  useEffect(() => {
    if (!dialog || !open) return undefined;
    const closed = () => onClose();
    const kept = (event) => event.stopPropagation();
    dialog.addEventListener("close", closed);
    if (keepKeys) dialog.addEventListener("keydown", kept);
    return () => {
      dialog.removeEventListener("close", closed);
      dialog.removeEventListener("keydown", kept);
    };
  }, [dialog, open, onClose, keepKeys]);

  if (!dialog || !open) return null;
  return createPortal(children, dialog.querySelector("#av-help-body"));
}

export function HelpOverlay({ dispatch }) {
  return (
    <HelpModal open title="Keyboard shortcuts" onClose={() => dispatch(closeDialog())}>
      <div id="help-overlay">
        <KeyTable rows={KEYS} />
      </div>
    </HelpModal>
  );
}
