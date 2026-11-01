# iTerm2 footguns

Read before editing anything here. The WezTerm list is `wezterm/docs/api-gotchas.md`.

## Profiles and prefs

- The bootstrap profile is a Dynamic Profile, a JSON file iTerm2 re-reads on change. GUI edits to it are lost on the next `install.sh`; edit `lib/iterm_profile.py` instead.
- A second file in `DynamicProfiles/` carrying the same GUID stops every dynamic profile from loading. Backups go to `bootstrap-backups/`, never beside the profile.
- `com.googlecode.iterm2.plist` is state (window frames, `NoSync*`, AI endpoints, discovered models) mixed with settings. Manage a setting through `PREFERENCES`; never track or restore the plist.
- `defaults write` is read at launch. A running iTerm2 keeps its in-memory values; the daemon re-applies `PREFERENCES` live at startup for that reason.
- `Option Key Sends` and the color keys live in the profile, not the app domain; a stray app-level copy in the plist is ignored.
- Shifted letters in the key map use the shifted character: Cmd+Shift+E is `E`, not `e`. The same chord twice raises in `keyboard_map()`.
- Select Menu Item actions store `title\nidentifier`; the identifier survives localization, the title does not.

## Daemon

- AutoLaunch runs a snapshot under `~/Library/Application Support/bootstrap/iterm2/`, not the checkout, so a branch switch cannot break it. After editing `agent.py` or `lib/`, rerun `install.sh`; it swaps the running daemon.
- The Python runtime is a one-time GUI install (Scripts > Manage > Install Python Runtime). Until then every RPC key does nothing and `--check` warns.
- A second daemon (AutoLaunch plus a manual start) steals the socket and double-applies visuals. Start it from Scripts > AutoLaunch only when `--check` says it is not running.
- RPCs must return at once; iTerm2 times them out at 5 s. Spawn work as tasks and log failures.
- Session variables (`user.agent_status`, `user.agent_seen`) outlive the daemon; visuals rebuild from them, so a missed datagram is not fatal.
- `pgrep` misses the iTerm2 app process on macOS 27; `ps -axo comm=` sees it.
- Scripts run through `~/.config/iterm2/AppSupport`, a space-free link to Application Support; match either path when looking for the daemon.
- Stderr lands in Scripts > Manage > Console, not in any terminal.

## Testing

- `tests/install_test.sh` uses a throwaway `HOME`, `ITERM2_SKIP_DEFAULTS=1` and a recording `ITERM2_OSASCRIPT`, so it never writes real prefs or drives the real app. Keep those guards when adding a check.
- `tests/daemon_test.py` runs against `tests/fake_iterm2.py`; a new API call needs a fake first.
