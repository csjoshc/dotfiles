// The header's switch for desktop alerts: whether the owner hears them (the choice itself is kept
// in localStorage by the alerts effect), and the browser's own say. While permission has not been
// asked, a press asks and turns the switch on when the owner grants. While it is denied the tool
// stays pressable: its press opens the reason and where to allow the site again, and the browser's
// answer is read again when the page regains focus, so the switch returns as soon as it is granted.
import { Popover } from "@base-ui/react/popover";
import { useEffect, useState } from "react";
import { setAlerts } from "../../state/store.js";
import { Tool } from "../Tool.jsx";

// A speech bubble; the off switch adds a slash through it, so at a phone's width, where the label
// is clipped, on and off still differ by a mark and not by colour alone.
const ICON = "M2.5 3.5h11v7h-6l-3 2.5v-2.5h-2z";
const ICON_OFF = `${ICON}M3 2.5l10 11`;

const DENIED =
  "Notifications are off for this site in Chrome: allow them again under " +
  "Settings > Privacy and security > Site settings > Notifications.";
const AFTER =
  "Once they are allowed there, come back to this page: the tool reads the browser's answer " +
  "again when the page regains focus.";
const NO_API = "This browser cannot show desktop notifications.";

const labelOf = (permission, on) =>
  permission === "denied" ? "Alerts blocked" : on ? "Alerts on" : "Alerts off";

function tipOf(permission, on) {
  if (permission === null) return NO_API;
  if (permission === "denied") return DENIED;
  if (on) return "Turn the desktop alerts off";
  if (permission === "default") return "Turn the desktop alerts on: the browser asks first";
  return "Turn the desktop alerts on";
}

// The way back from a denied permission, opened by the tool's press: the reason and where to
// allow the site again.
function Denied({ open, onOpenChange }) {
  return (
    <Popover.Root open={open} onOpenChange={onOpenChange}>
      <Popover.Portal>
        <Popover.Positioner
          side="bottom"
          align="end"
          sideOffset={6}
          collisionPadding={8}
          anchor={() => document.getElementById("header-notify")}
        >
          <Popover.Popup
            id="notify-denied"
            className="header-more tool-tip"
            role="dialog"
            aria-label="Alerts are blocked"
          >
            <p>{DENIED}</p>
            <p>{AFTER}</p>
            <button type="button" className="av-button" onClick={() => onOpenChange(false)}>
              Close
            </button>
          </Popover.Popup>
        </Popover.Positioner>
      </Popover.Portal>
    </Popover.Root>
  );
}

export function AlertsTool({ state, dispatch }) {
  // The browser's say is kept in state, not read while drawing: an answer to the prompt redraws
  // the tool at once, and so does a change the owner makes in the browser's settings and comes
  // back to — the read runs again each time the page regains focus or is shown again.
  const [permission, setPermission] = useState(() =>
    typeof Notification === "undefined" ? null : Notification.permission,
  );
  useEffect(() => {
    if (typeof Notification === "undefined") return undefined;
    const read = () => setPermission(Notification.permission);
    window.addEventListener("focus", read);
    document.addEventListener("visibilitychange", read);
    return () => {
      window.removeEventListener("focus", read);
      document.removeEventListener("visibilitychange", read);
    };
  }, []);
  // Whether the denied explanation is open: only a press opens it, and a grant closes it.
  const [explaining, setExplaining] = useState(false);

  const on = permission === "granted" && state.alerts;
  const press = () => {
    if (permission === "denied") {
      setExplaining(true);
    } else if (permission === "default") {
      Notification.requestPermission().then((answer) => {
        setPermission(answer);
        if (answer === "granted") dispatch(setAlerts(true));
      });
    } else if (permission === "granted") {
      dispatch(setAlerts(!state.alerts));
    }
  };
  return (
    <>
      <Tool
        id="header-notify"
        icon={on ? ICON : ICON_OFF}
        label={labelOf(permission, on)}
        tip={tipOf(permission, on)}
        pressed={on}
        // A browser without the API has no path to offer; a denied one keeps its press, which
        // opens the way back.
        disabled={permission === null}
        onPress={press}
      />
      {permission === "denied" && <Denied open={explaining} onOpenChange={setExplaining} />}
    </>
  );
}
