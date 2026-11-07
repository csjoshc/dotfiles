// Fresh follows the shared light/dark state that Cmd+Shift+T flips (wezterm/lib/look.lua M.STATE):
// one word in $XDG_STATE_HOME/dotfiles/appearance, where anything but "light" means dark.
const stateHome = editor.getEnv("XDG_STATE_HOME") || editor.pathJoin(editor.getHomeDir(), ".local/state");
const statePath = editor.pathJoin(stateHome, "dotfiles/appearance");
let applied = "";

function followAppearance(): void {
  const theme = editor.readFile(statePath)?.trim() === "light" ? "catppuccin-latte" : "catppuccin-mocha";
  // Not applyTheme: it saves the theme to config.json, which is linked into this repo.
  if (theme !== applied && editor.setSetting("theme", theme)) applied = theme;
}

registerHandler("dotfiles_follow_appearance", followAppearance);
editor.on("focus_gained", "dotfiles_follow_appearance");
// focus_gained needs terminal focus reporting, and a flip from another pane never refocuses this one.
editor.setInterval(2000, "dotfiles_follow_appearance");
followAppearance();
