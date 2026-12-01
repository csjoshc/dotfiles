// The board's keyboard shortcuts: every row of the keys table, and `c` with them, which is av's
// comment key on every page. Opened by ? or the header's Keys tool, closed by Esc, ? or its Close;
// the focus goes back to what had it.
import { useEffect, useRef } from "react";
import { KEYS } from "../keys.js";
import { closeDialog } from "../state/store.js";
import "./HelpOverlay.css";

export function HelpOverlay({ dispatch }) {
  const box = useRef(null);
  useEffect(() => {
    const was = document.activeElement;
    box.current?.focus();
    return () => {
      if (was?.isConnected) was.focus();
    };
  }, []);
  return (
    <div id="help-overlay" role="dialog" aria-label="Keyboard shortcuts" ref={box} tabIndex={-1}>
      <dl>
        {KEYS.map(({ press, label }) => (
          <div key={press} className="help-row">
            <dt>
              <kbd>{press}</kbd>
            </dt>
            <dd>{label}</dd>
          </div>
        ))}
      </dl>
      <button type="button" onClick={() => dispatch(closeDialog())}>
        Close
      </button>
    </div>
  );
}
