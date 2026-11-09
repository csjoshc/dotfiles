# VSCode settings migration

**Summary:** Patch the target profile by reconciling keys, installing extensions, and verifying behavior. Do not rewrite the whole file or alter unrelated settings. See [secrets summary](./secrets-summary.md) for credential access rules.

## Before patching

1. Identify the requested application, OS, active profile, and whether the target is local, WSL, SSH, or a container. Resolve symlinks; do not write through managed links into another repo.
2. Read the current file alongside tracked defaults at `vscode/settings.json`. Show key-level proposed changes and ask about conflicting user choices. Never expose tokens or account details.
3. If no approved difference exists, stop — do not write or create backups.
4. Make a timestamped sibling backup preserving permissions; record original encoding, BOM, line endings, and final-newline state.
5. Re-read before writing to detect concurrent edits. Apply minimal edits with the format's native parser (JSONC for VS Code), preserve comments, unrelated keys, and byte-format properties. Validate syntax against the backup before committing changes.

## Patch locations by host

| Host | Default settings file |
|---|---|
| macOS | `~/Library/Application Support/Code/User/settings.json` |
| Windows | `%APPDATA%\Code\User\settings.json` |
| Linux | `$XDG_CONFIG_HOME/Code/User/settings.json` (or `~/.config/Code/User/settings.json`) |

Named profiles, portable installations, Insiders, and remote settings use different locations. Do not copy macOS paths into a Windows profile or vice versa. Read desired values from `vscode/settings.json`; maintain no second defaults table here.

## Allowed key changes per profile

- `python.defaultInterpreterPath`, `editor.formatOnSave`, `editor.defaultFormatter`, `prettier.requireConfig`, `telemetry.telemetryLevel`
- `editor.codeActionsOnSave`: migrate the legacy `source.formatDocument`/`source.fixAll` array only when approved; retain unrelated actions as `"explicit"` entries. Converting to object format preserves each unrelated action.
- `workbench.diffEditorAssociations.*md`: source diff for Markdown files; preserve other associations unchanged.
- `editor.defaultFormatter` in `[typescript]` and `[typescriptreact]`: remove the override when it still equals the old `vscode.typescript-language-features` value so the shared formatter applies; keep other language-specific assignments.

Install missing extensions from `vscode/extensions.txt` using `code --install-extension <id>`. Add `--profile <name>` for named profiles. Check with `code --list-extensions [--profile <name>]`. Do not uninstall unlisted extensions, alter workspace settings, or modify themes/keybindings/credentials.

## Verification steps

- Confirm Markdown diff opens as source (not rendered).
- Run a configured TypeScript project and verify the intended formatter applies on save.
- For an existing Python workspace, check **Python: Select Interpreter** separately: changing the default does not replace an already-selected interpreter.
- Recompute the proposed migration to prove a second run would do nothing (idempotent). Report backup path and any required reload.

---

*See also: [line endings policy](./packs.md#line-endings-policy) · [agent-assisted migration entry point](./setup.md#reconciliation-prompt)*
