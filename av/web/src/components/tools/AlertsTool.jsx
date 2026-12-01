// The header's switch for desktop alerts: whether the owner hears them (the choice itself is kept
// in localStorage by the alerts effect), and the browser's own say. While permission has not been
// asked, a press asks and turns the switch on when the owner grants; while it is denied, the tool
// takes no press and its tip says how to allow the site again.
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
const NO_API = "This browser cannot show desktop notifications.";

export function AlertsTool({ state, dispatch }) {
  // The browser's say is kept in state, not read while drawing: an answer to the prompt redraws
  // the tool at once, and so does a change the owner makes in the browser's settings and comes
  // back to — the read runs again each time the page regains focus.
  const [permission, setPermission] = useState(() =>
    typeof Notification === "undefined" ? null : Notification.permission,
  );
  useEffect(() => {
    if (typeof Notification === "undefined") return undefined;
    const read = () => setPermission(Notification.permission);
    window.addEventListener("focus", read);
    return () => window.removeEventListener("focus", read);
  }, []);

  const on = permission === "granted" && state.alerts;
  // A switch: its state is set on the button directly, as Tool takes no extra attributes.
  useEffect(() => {
    document.getElementById("header-notify")?.setAttribute("aria-pressed", on ? "true" : "false");
  });
  const press = () => {
    if (permission === "default") {
      Notification.requestPermission().then((answer) => {
        setPermission(answer);
        if (answer === "granted") dispatch(setAlerts(true));
      });
    } else if (permission === "granted") {
      dispatch(setAlerts(!state.alerts));
    }
  };
  return (
    <Tool
      id="header-notify"
      icon={on ? ICON : ICON_OFF}
      label={on ? "Alerts on" : "Alerts off"}
      tip={
        permission === null
          ? NO_API
          : permission === "denied"
            ? DENIED
            : on
              ? "Turn the desktop alerts off"
              : permission === "default"
                ? "Turn the desktop alerts on: the browser asks first"
                : "Turn the desktop alerts on"
      }
      disabled={permission === null || permission === "denied"}
      onPress={press}
    />
  );
}
