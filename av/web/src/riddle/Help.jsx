// The help of a riddle note's page: one button, `?`. Pointed at or reached by the keyboard it says
// how the page is used in one sentence; pressed, it opens the whole of it as a dialog, which holds
// the keyboard until it is closed and hands it back to the button.
import "./Help.css";

import { Dialog } from "@base-ui/react/dialog";
import { Tooltip } from "@base-ui/react/tooltip";
import { useEffect, useId, useRef } from "react";

import * as words from "../../../client/riddle/words.js";

const TITLE = "How to use this page";
const CLOSE = "Close";

export function Help() {
  const described = useId();
  // The dialog hands the keyboard back to the button when it closes. Nobody went to the button to
  // ask, so the tooltip stays shut then, until the keyboard has left the button and come again.
  const handedBack = useRef(false);

  const dialogChanged = (open) => {
    handedBack.current = !open;
  };
  const tooltipChanged = (open, change) => {
    if (open && change.reason === "trigger-focus" && handedBack.current) change.cancel();
  };
  const left = () => {
    handedBack.current = false;
  };

  // Not every close hands the keyboard back: after a press outside the dialog, a browser that cannot
  // focus without scrolling the page leaves it on no control. A key pressed after the close is the
  // owner's own, and so is the visit to the button it makes: the tooltip shows then.
  useEffect(() => {
    const pressed = () => {
      handedBack.current = false;
    };
    // Heard on its way down: the dialog keeps its keys from the document, and a key comes before the focus it moves.
    document.addEventListener("keydown", pressed, true);
    return () => document.removeEventListener("keydown", pressed, true);
  }, []);

  return (
    <Dialog.Root onOpenChange={dialogChanged}>
      <Tooltip.Root onOpenChange={tooltipChanged}>
        {/* One button is both triggers: the tooltip's, and through `render` the dialog's. */}
        <Tooltip.Trigger
          render={<Dialog.Trigger />}
          className="av-button rd-setup-control"
          aria-label={TITLE}
          aria-describedby={described}
          onBlur={left}
        >
          ?
        </Tooltip.Trigger>
        <Tooltip.Portal>
          <Tooltip.Positioner className="rd-tip-place" positionMethod="fixed" side="bottom" align="end" sideOffset={6}>
            <Tooltip.Popup className="rd-tip">{words.help()}</Tooltip.Popup>
          </Tooltip.Positioner>
        </Tooltip.Portal>
      </Tooltip.Root>
      {/* The tooltip is drawn only while shown, so the button's description is kept here for a
          reader's software, which reads it though it is hidden. */}
      <span id={described} hidden>{words.help()}</span>
      <Dialog.Portal>
        <Dialog.Backdrop className="rd-help-backdrop" />
        {/* The open dialog has the keyboard: a key pressed in it, Esc too, is no shortcut of the page's. */}
        <Dialog.Popup className="rd-help" onKeyDown={(event) => event.stopPropagation()}>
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
