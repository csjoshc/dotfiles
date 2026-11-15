---
tags: [vscode, settings, extensions]
---
# VS Code

Tracked defaults are `vscode/settings.json` and `vscode/extensions.txt`.
`dt` reports drift but never writes settings; the patch procedure is in [dt settings migration](./dt.md#settings-migration).
Patch the target profile by key; never rewrite the whole file or touch unrelated settings.

## Settings locations

| Host | Default settings file |
|---|---|
| macOS | `~/Library/Application Support/Code/User/settings.json` |
| Windows | `%APPDATA%\Code\User\settings.json` |
| Linux | `$XDG_CONFIG_HOME/Code/User/settings.json` (or `~/.config/Code/User/settings.json`) |

Named profiles, portable installations, Insiders and remote settings use different locations.
Do not copy macOS paths into a Windows profile or the reverse.
Read desired values from `vscode/settings.json`; this page keeps no second defaults table.

## Managed keys

- `python.defaultInterpreterPath`, `editor.formatOnSave`, `editor.defaultFormatter`, `prettier.requireConfig`, `telemetry.telemetryLevel`.
- `workbench.diffEditorAssociations.*md`: source diff for Markdown; keep other associations unchanged.

## Extensions

```sh
code --install-extension <id>              # add --profile <name> for a named profile
code --list-extensions [--profile <name>]
```

Install only what `vscode/extensions.txt` lists.
Do not uninstall unlisted extensions or touch workspace settings, themes, keybindings or credentials.

## Checks

- A Markdown diff opens as source, not rendered.
- A configured TypeScript project applies the intended formatter on save.
- In an existing Python workspace, check **Python: Select Interpreter** separately; changing the default does not replace a selected interpreter.

*See also: [line endings](./line-endings.md) · [secrets](./secrets-summary.md) · [Windows terminal](./windows/terminal.md)*
