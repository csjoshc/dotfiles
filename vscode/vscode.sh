# shellcheck shell=bash
# VS Code: sensible defaults for a new machine, then hands off. Needs REPO, DRY and run().
#
# settings.json and keybindings.json are copied only when missing, never linked or rewritten:
# VS Code edits both from its UI, and those edits belong to the machine, not to this repo.
# extensions.txt only ever installs, never removes.

VSCODE_USER_DIR="${BOOTSTRAP_VSCODE_USER_DIR:-$HOME/Library/Application Support/Code/User}"

vscode_setup() {
  local f code have id
  for f in settings.json keybindings.json; do
    if [[ -e $VSCODE_USER_DIR/$f ]]; then
      echo "ok       vscode $f exists, left as is"
    else
      echo "copy     vscode/$f -> $VSCODE_USER_DIR/$f"
      run mkdir -p "$VSCODE_USER_DIR"
      run cp "$REPO/vscode/$f" "$VSCODE_USER_DIR/$f"
    fi
  done
  code=$(command -v code || true)
  [[ -n $code ]] || { echo "vscode: code CLI not on PATH (Cmd+Shift+P, Shell Command: Install 'code'); extensions skipped"; return 0; }
  have=$("$code" --list-extensions 2>/dev/null | tr 'A-Z' 'a-z') || true
  while read -r id; do
    [[ -z $id || $id == \#* ]] && continue
    if grep -qx "$(tr 'A-Z' 'a-z' <<<"$id")" <<<"$have"; then echo "ok       vscode ext $id"
    else run "$code" --install-extension "$id" >/dev/null || echo "WARN     vscode ext $id failed"; fi
  done <"$REPO/vscode/extensions.txt"
}
