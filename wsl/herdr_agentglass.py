"""The agentglass inspector in a Herdr-owned split; no agent TUI modifications."""
import fcntl
import os
import shlex

from herdr_backend import HerdrError, runtime_directory

PLUGIN = "agentglass"
SOURCE = "dotfiles:agentglass"
TOKEN = "dotfiles_inspector"
# Reviewed upstream agentglass-herdr revision (2026-10-07, plain shell, no build step); a commit,
# because a tag can move. wezterm/herdr/agentglass_plugin.py installs it for both bootstraps.
COMMIT = "e6c10faebeef88110258a1f95692fb75dff2d6b5"
INSTALL = shlex.join(["herdr", "plugin", "install", "BjoernSchotte/agentglass-herdr", "--ref", COMMIT])


def toggle(client):
    """Toggle one inspector in the current tab without closing or relaunching an agent."""
    lock_fd = os.open(runtime_directory(client.env) / "agentglass.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(lock_fd, "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        origin = client.current()
        panes = client.call("pane.list", workspace_id=origin["workspace_id"])["panes"]
        for pane in panes:
            if pane["tab_id"] == origin["tab_id"] and (pane.get("tokens") or {}).get(TOKEN):
                # Only a pane marked by this integration, never another user-owned agentglass.
                client.call("plugin.pane.close", pane_id=pane["pane_id"])
                return
        try:
            # No cwd: the plugin's command is `bin/ag-pane.sh`, relative to its checkout, and a
            # caller cwd makes the pane exit at once. AGH_TARGET alone selects the session.
            opened = client.call("plugin.pane.open", plugin_id=PLUGIN, entrypoint="open", placement="split",
                                 target_pane_id=origin["pane_id"], direction="right", focus=False,
                                 env={"AGH_TARGET": origin["pane_id"]})
        except HerdrError as error:
            if error.code in {"plugin_not_found", "plugin_disabled", "platform_unsupported"}:
                raise ValueError(f"agentglass plugin unavailable; install it inside macOS or WSL: {INSTALL}") from None
            raise
        inspector = opened["plugin_pane"]["pane"]["pane_id"]
        try:
            client.call("pane.report_metadata", pane_id=inspector, source=SOURCE,
                        tokens={TOKEN: origin["pane_id"]})
        except (HerdrError, OSError, ValueError):
            # If it cannot be identified later, do not leave an untoggleable pane behind.
            client.call("plugin.pane.close", pane_id=inspector)
            raise
