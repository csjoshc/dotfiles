// The one help of every page, a modal the header's help button opens (pages.py). A page whose client
// has help of its own hears the press as `av:help`, takes it with preventDefault, and fills the help's
// body itself (web/src/components/HelpOverlay.jsx). Every other page shows the shell's keys here.

const SHELL_KEYS = [
  ["c", "Turn Comment on or off: point at a passage or an element to comment on it"],
  ["Esc", "Turn Comment off, and close the comment box"],
  ["Enter", "Send the message you typed"],
  ["Shift+Enter", "A new line in the message"],
  ["Cmd/Ctrl+Enter", "Add the comment you typed to the drafts"],
];

const keyTable = (rows) => {
  const table = document.createElement("dl");
  table.className = "av-keys";
  for (const [press, label] of rows) {
    const key = document.createElement("dt");
    key.append(Object.assign(document.createElement("kbd"), { textContent: press }));
    table.append(key, Object.assign(document.createElement("dd"), { textContent: label }));
  }
  return table;
};

export function mountHelp() {
  const dialog = document.querySelector("#av-help-dialog");
  const body = dialog.querySelector("#av-help-body");
  document.querySelector("#av-help").addEventListener("click", () => {
    if (!document.dispatchEvent(new CustomEvent("av:help", { cancelable: true }))) return;
    dialog.querySelector("#av-help-title").textContent = "Keyboard shortcuts";
    body.replaceChildren(keyTable(SHELL_KEYS));
    dialog.showModal();
  });
  dialog.querySelector(".av-help-close").addEventListener("click", () => dialog.close());
  // A press on the scrim, which is the dialog's own box outside its content, closes it.
  dialog.addEventListener("click", (e) => { if (e.target === dialog) dialog.close(); });
}
