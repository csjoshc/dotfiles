// The macros Herdr has no command for, heard as `dotfiles.<command>` keys (keys.json), and the
// focused pane's folder and branch in the status row. A helper in the dotfiles checkout answers
// what a mod cannot: exact argv, worktree leases, files on disk. One copy sits in the layout; the
// pane pickers open a second one as a dialog, which takes no commands.
import { View, div } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import { agents, appHome, checking, closeOverlay, exec, focused, nextCommand, notify, openOverlay, panes, props, readTextFile, run, setBadge, spaces, theme, window, writeTextFile } from "herdr";

// command -> the helper's arguments for the focused pane.
const HELPED = {
  "clone-right": (f) => ["clone", "right", f.terminal],
  "clone-down": (f) => ["clone", "down", f.terminal],
  "fan-out": (f) => ["fan-out", f.terminal, f.pane],
  "close": (f) => ["close", f.terminal, f.pane],
  "to-tab": (f) => ["to-tab", f.terminal],
  "to-space": (f) => ["to-space", f.terminal],
  "scrollback": (f) => ["scrollback", f.terminal],
  "review": (f) => ["review", f.terminal],
  "resize-left": (f) => ["resize", "left", f.pane],
  "resize-right": (f) => ["resize", "right", f.pane],
  "resize-up": (f) => ["resize", "up", f.pane],
  "resize-down": (f) => ["resize", "down", f.pane],
};
// Home row first: the letter a pane gets in the pickers.
const LETTERS = "asdfghjklqwertyuiopzxcvbnm";
const say = (body, level = "info") => notify({ title: "dotfiles", body, level });

export default class Dotfiles extends View {
  init(_props, cx) {
    // What the layout or the overlay gave this copy: a picker gets { pick, origin, tab }.
    this.given = props() ?? {};
    this.paths = null;
    this.mode = null;
    this.badge = null;
    this.waiting = new Set();
    if (this.given.pick) {
      this.handle = cx.focus_handle();
      this.handle.focus();
      // A dialog takes the keyboard a moment after it opens.
      cx.timer.after(60, () => this.handle.focus());
      return;
    }
    if (checking()) return;
    cx.spawn(async (cx) => {
      // Written by setup: the helper of the checkout it ran from, its interpreter and the appearance word's file.
      try { this.paths = JSON.parse((await readTextFile(`${appHome()}/mods/dotfiles/paths.json`)) ?? "null"); } catch { this.paths = null; }
      await this.follow();
      for (;;) {
        const command = await nextCommand();
        try { await this.act(command); } catch (error) { say(`${command}: ${error}`, "error"); }
        cx.notify();
      }
    });
    // A timer, not render: a window behind another app draws no frames, and that is when a wait
    // needs its notification. The same tick takes a light or dark toggle made in another terminal.
    cx.timer.every(2000, (cx) => {
      this.attention(cx);
      cx.spawn(async () => { await this.follow(); });
    });
  }

  async helper(args) {
    if (!this.paths) {
      say("no paths.json: run the Herdr app setup from a dotfiles checkout", "error");
      return null;
    }
    let done;
    try {
      done = await exec(this.paths.python, ["-B", this.paths.helper, ...args], { timeout: 60000 });
    } catch (error) {
      say(String(error), "error");
      return null;
    }
    if (done.code !== 0) {
      say(done.stderr.trim().split("\n").pop() || `${args[0]} failed`, "error");
      return null;
    }
    try { return JSON.parse(done.stdout); } catch { return {}; }
  }

  async act(command) {
    const f = focused();
    if (command === "pane-next" || command === "pane-prev") return this.cycle(f, command === "pane-next" ? 1 : -1);
    if (command === "pick" || command === "swap") return this.pick(f, command);
    if (command === "tab-last") {
      // Cmd+9 is the last tab in every terminal here, not the ninth.
      const tabs = (spaces().find((s) => s.active)?.tabs ?? []).filter((tab) => !tab.settled);
      if (tabs.length) run("tab.select", { id: tabs[tabs.length - 1].id });
      return;
    }
    if (command === "appearance") {
      const answer = await this.helper(["appearance"]);
      if (answer?.mode) await this.appearance(answer.mode);
      return;
    }
    const build = HELPED[command];
    if (!build) return say(`no such command: ${command}`, "warning");
    if (!f?.terminal || !f.pane) {
      // A mod pane has no terminal to ask about; it still closes.
      if (command === "close") run("pane.close");
      return;
    }
    const answer = await this.helper(build(f));
    if (answer?.notice) say(answer.notice);
  }

  cycle(f, step) {
    const list = panes().filter((p) => p.tab === f?.tab);
    if (list.length < 2) return;
    const at = list.findIndex((p) => p.pane === f.pane);
    if (at < 0) return;
    run("pane.focus", { pane: list[(at + step + list.length) % list.length].pane });
  }

  pick(f, mode) {
    if (!f?.pane || !panes().some((p) => p.tab === f.tab && p.pane !== f.pane)) return;
    openOverlay({ mod: "dotfiles", kind: "dialog", width: 460, props: { pick: mode, origin: f.pane, tab: f.tab } });
  }

  // settings.json's `appearance` is the app's light or dark; the shared word is every terminal's.
  async appearance(mode) {
    this.mode = mode;
    const path = `${appHome()}/settings.json`;
    const text = await readTextFile(path);
    let now;
    try { now = JSON.parse(text ?? "{}"); } catch { return; }
    if (now.appearance === mode) return;
    now.appearance = mode;
    // Refused when the app or the person wrote in between; the next tick tries again.
    try { await writeTextFile(path, JSON.stringify(now, null, 2) + "\n", text); } catch { this.mode = null; }
  }

  async follow() {
    if (!this.paths?.appearance) return;
    // A tick that rejects would repeat every 2 s; a file that went away follows nothing.
    let text;
    try { text = await readTextFile(this.paths.appearance); } catch { return; }
    const word = (text ?? "").trim() === "light" ? "light" : "dark";
    if (word !== this.mode) await this.appearance(word);
  }

  // Herdr answers a wait with a toast in its window and a sound. Behind another app the toast
  // reaches nobody, so there a wait also becomes a macOS notification, and the Dock icon counts the waits.
  attention(cx) {
    const waiting = agents().filter((a) => a.status === "blocked");
    const badge = waiting.length ? String(waiting.length) : null;
    if (badge !== this.badge) {
      this.badge = badge;
      setBadge(badge);
    }
    for (const a of waiting) {
      if (this.waiting.has(a.address) || window().active) continue;
      // The texts go in as arguments, never as AppleScript; `--` ends osascript's own options.
      const argv = ["-e", "on run argv", "-e", "display notification (item 2 of argv) with title (item 1 of argv)", "-e", "end run",
        "--", `${a.program?.name ?? a.app ?? "An agent"} needs you`, `${a.space_name} / ${a.tab_name}`];
      cx.spawn(async () => { try { await exec("osascript", argv, { timeout: 10000 }); } catch { /* no notification is not worth a toast */ } });
    }
    this.waiting = new Set(waiting.map((a) => a.address));
  }

  picker(t) {
    const swap = this.given.pick === "swap";
    const list = panes().filter((p) => p.tab === this.given.tab && p.pane !== this.given.origin);
    const close = () => closeOverlay(props().overlay);
    const choose = (p) => {
      if (swap) run("pane.swap", { pane: this.given.origin, target: p.pane });
      else run("pane.focus", { pane: p.pane });
      close();
    };
    return v_flex().id("dotfiles-pick").track_focus(this.handle)
      .on_key_down((e) => {
        if (e.key === "escape" || e.key === "q") return close();
        const at = LETTERS.indexOf(e.key);
        if (at >= 0 && list[at]) choose(list[at]);
      })
      .p(14).gap(4).bg(t.popover).text_size(13)
      .child(div().pb(6).text_size(12).text_color(t.muted).child(swap ? "Swap with pane" : "Jump to pane"))
      .children(list.slice(0, LETTERS.length).map((p, i) =>
        h_flex().id(`dotfiles-pick-${i}`).gap(10).px(6).py(4).rounded(5).items_center().hover((s) => s.bg(t.hover)).on_click(() => choose(p))
          .child(div().w(14).font_semibold().text_color(t.accent).child(LETTERS[i]))
          .child(div().flex_none().text_color(t.foreground).child(p.program?.name ?? p.title ?? "pane"))
          .child(div().truncate().text_color(t.dim).child(p.cwd ?? ""))));
  }

  render() {
    const t = theme();
    if (this.given.pick) return this.picker(t);
    const f = focused();
    const pane = f?.pane ? panes().find((p) => p.pane === f.pane) : null;
    const folder = pane?.cwd ? pane.cwd.split("/").filter(Boolean).pop() ?? "/" : "";
    const text = pane?.branch ? `${folder}@${pane.branch}` : folder;
    return h_flex().size_full().px(14).items_center().justify_end().bg(t.chrome).border_t(1).border_color(t.border)
      .text_size(11.8).text_color(t.muted).child(div().truncate().child(text));
  }
}
