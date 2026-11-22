// Forwards the chords WezTerm's Herdr mode binds: each types what WezTerm sends Herdr for that
// chord (forward.mjs, generated) into this workspace's Herdr terminal.
import forward from "./forward.mjs";

// Herdr titles the terminal it runs in "<space> - Herdr" (ui.window_title, wezterm/herdr/config.py).
const HERDR = / - Herdr$/;

const herdrTerminal = async (orca) => {
  const context = await orca.host.call("workspace.readContext", {});
  const found = (context?.terminals ?? []).filter((terminal) => HERDR.test(terminal.title ?? ""));
  // None or several is no target: in a guessed terminal the chord's bytes would run as shell input.
  if (found.length !== 1) throw new Error(`expected one Herdr terminal in this workspace, found ${found.length}`);
  return found[0].id;
};

export default function activate(orca) {
  for (const [command, text] of Object.entries(forward)) {
    orca.commands.register(command, async () => {
      const sent = await orca.host.call("terminal.sendText", { terminalId: await herdrTerminal(orca), text });
      // Orca shows a failed command; a chord that did nothing would look like a dead key.
      if (!sent?.accepted) throw new Error("the Herdr terminal did not take the chord");
    });
  }
}
