# Windows footguns

Failure modes the test machinery cannot catch. The gates cover: schema enums for
`windows/terminal.json` actions, `bash -n` / PowerShell AST syntax, and fixture
assertions. These facts live in newly written code, arguments we pass through
shells, or live-machine state — no gate sees them.

## wsl.exe argv handling
- **Never quote arguments after `--distribution`.** `wsl.exe` does not dequote its
  arguments: `--distribution "Ubuntu-24.04"` searches for a distro literally named
  `"Ubuntu-24.04"` and fails with `Wsl/Service/WSL_E_DISTRO_NOT_FOUND`. Store
  distro names contain no spaces; names with spaces (imported distros) cannot be
  passed name-based at all — use `--distribution-id <registry guid>` instead.
- **Shells disagree on quoting.** `cmd /c` passes embedded quotes through;
  PowerShell (`PSNativeCommandArgumentPassing`) may escape them; Terminal's own
  commandline parser preserves them. The only form that works everywhere is a
  flat, unquoted, no-space token. Prefer `env KEY=csv bash script` over
  `KEY="json" bash script` when values pass through more than one layer.
- **Measure Terminal identity in the actual WSL launch.** `WT_SESSION` and
  `WT_PROFILE_ID` reached the Bootstrap profile's WSL shells in a native Terminal
  desktop run, with distinct sessions for split panes. Do not assume every launch
  propagates them; use the TTY and process as independent identity evidence.

## Windows Terminal settings
- **One invalid enum value rejects the entire settings.json.** Terminal shows a
  GUI dialog and falls back to default settings; profile, keybindings and theme
  all disappear with no log file. The schema gate (`tests/test_apps.py`) knows
  the current actions only — when adding a new action, confirm its property
  values in Terminal's docs first; an unknown action fails the gate, an unknown
  enum inside a newly mapped action does not if we map it wrong.
- **settings.json edits hot-reload; fragment files may not.** After changing a
  fragment, a fresh Terminal window is the only reliable proof the machine
  picked it up.
- **Old windows keep stale in-memory profiles.** A repair looks broken until the
  user closes and reopens the window; ask for close/reopen before concluding.

## PowerShell
- **`-ErrorAction SilentlyContinue` is not honored on some provider cmdlets**
  (`Get-ItemPropertyValue`) while `$ErrorActionPreference='Stop'`: one missing
  property aborts the whole run with a raw error. Read via
  `Get-Item`/`GetValue`, guarded by `Test-Path`.
- **`@()` collapses collections — it is not a type check.** `@($object)` on a
  single JSON object yields a one-element array and passes array assertions.
  Test the raw `ConvertFrom-Json` result with `-is [object[]]` first.
- **`Get-Content`→`Set-Content` pipelines can truncate the file being edited**
  when the pipeline output is rewritten in place; use the `read`/`edit` tools or
  `git checkout --` first when a botched edit needs recovery.

## Live machine drift
- **Treat "still failing" as machine drift until proven code.** Interruptions
  leave half-states tests never model: fonts extracted without HKCU
  registration, receipts without files, stale in-memory Terminal windows.
  Run `python -B tools/dt.py` from the primary checkout before changing host settings, and `dt` inside WSL for Linux settings.
  See `docs/operations.md#after-a-pull-dt` for owner checks and activation; bootstrap no longer accepts `-Status`.
- **Registry distribution GUIDs change on re-registration** (they live under
  `HKCU\Software\Microsoft\Windows\CurrentVersion\Lxss`). Name-based unquoted
  launch survives them; `--distribution-id` fragments do not.
- **Obsidian's CLI needs the app running** and prefixes every answer with `=> `:
  launch `Obsidian.exe` (`%LOCALAPPDATA%\Programs\Obsidian\Obsidian.exe`) before
  any CLI check, and parse only through
  `ConvertFrom-BootstrapObsidianEvaluation`.
- **Plugin runtime writes happen the moment Obsidian opens.** A plugin writing a
  new key into its own `data.json` (e.g. TaskNotes' release marker) is drift
  for status unless the engine lists that key as vault-owned
  (`lib/vaults.sh`): extension is the fix, overwriting the vault is not.
