#!/usr/bin/env bash
# Tests for VS Code defaults (lib/vscode.sh): settings and keybindings copied once, never
# overwritten; extensions added, never removed. Throwaway $HOME and user dir; a stub `code`.
set -u
here=$(cd "$(dirname "$0")" && pwd)
repo=$(dirname "$here")
boot=$repo/bootstrap.sh
pass=0
failures=()
check() { if [[ $2 -eq 0 ]]; then pass=$((pass + 1)); else failures+=("$1"); fi; }
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/bin"
printf '#!/bin/sh\nexit 0\n' >"$tmp/bin/brew"
# Records installs; reports anything in $tmp/have as already installed.
printf '#!/bin/sh\ncase "$1" in --install-extension) echo "$2" >>"%s/installed" ;; --list-extensions) cat "%s/have" 2>/dev/null ;; esac\nexit 0\n' "$tmp" "$tmp" >"$tmp/bin/code"
chmod +x "$tmp/bin/brew" "$tmp/bin/code"
python_bin=$(command -v python3.12 || command -v python3)
ln -s "$python_bin" "$tmp/bin/python3"
cat >"$tmp/bin/omp" <<'OMP'
#!/bin/sh
[[ $1 == --version ]] && { echo 'omp/18.12.2'; exit 0; }
exit 0
OMP
chmod +x "$tmp/bin/omp"

h=$(mktemp -d "$tmp/h.XXXX")
u=$h/vs
seed_home() {
  mkdir -p "$1/.local/bin"
  [[ -e $1/AGENTS.md ]] || : >"$1/AGENTS.md"
}
seed_home "$h"
run() { HOME=$h BOOTSTRAP_VSCODE_USER_DIR=$u PATH=$tmp/bin:$PATH "$boot" "$@" 2>&1; }

# 1. A fresh machine gets the defaults as real files, and every listed extension.
run --no-sync >/dev/null
check "settings copied as a real file" "$([[ -f $u/settings.json && ! -L $u/settings.json ]] && cmp -s "$repo/vscode/settings.json" "$u/settings.json"; echo $?)"
check "keybindings copied" "$(cmp -s "$repo/vscode/keybindings.json" "$u/keybindings.json"; echo $?)"
want=$(grep -v -e '^#' -e '^$' "$repo/vscode/extensions.txt" | sort)
check "every listed extension installed" "$([[ $(sort "$tmp/installed") == "$want" ]]; echo $?)"
check "fresh editor defaults use project environments and explicit formatting" "$(python3 - "$u/settings.json" <<'PY'
import json
import sys
from pathlib import Path

settings = json.loads("\n".join(line for line in Path(sys.argv[1]).read_text().splitlines() if not line.lstrip().startswith("//")))
assert settings["python.defaultInterpreterPath"] == "${workspaceFolder}/.venv"
assert settings["editor.formatOnSave"] is True
assert settings["editor.codeActionsOnSave"] == {"source.fixAll.eslint": "explicit"}
assert settings["prettier.requireConfig"] is True
assert settings.get("[typescript]", {}).get("editor.defaultFormatter", settings["editor.defaultFormatter"]) == "esbenp.prettier-vscode"
assert settings.get("[typescriptreact]", {}).get("editor.defaultFormatter", settings["editor.defaultFormatter"]) == "esbenp.prettier-vscode"
assert settings["[python]"]["editor.defaultFormatter"] == "ms-python.black-formatter"
assert settings["workbench.diffEditorAssociations"]["*.md"] == "default"
assert settings["telemetry.telemetryLevel"] == "off"
PY
echo $?)"
check "shell and TOML diagnostics are installed" "$([[ $want == *timonwong.shellcheck* && $want == *tamasfe.even-better-toml* ]]; echo $?)"
check "EditorConfig support is installed" "$([[ $want == *editorconfig.editorconfig* ]]; echo $?)"
check "formatting no longer needs the format-code-action extension" "$([[ $want != *rohit-gohri.format-code-action* ]]; echo $?)"

# 2. Edits made in VS Code survive a re-run: nothing is overwritten or backed up.
echo '{"editor.fontSize": 9}' >"$u/settings.json"
echo '[]' >"$u/keybindings.json"
out=$(run --no-sync)
check "edited settings kept" "$([[ $(cat "$u/settings.json") == '{"editor.fontSize": 9}' ]]; echo $?)"
check "edited keybindings kept" "$([[ $(cat "$u/keybindings.json") == '[]' ]]; echo $?)"
check "no backup made" "$(! compgen -G "$u/*.pre-bootstrap.*" >/dev/null; echo $?)"
check "says it left them" "$(grep -q 'vscode settings.json exists, left as is' <<<"$out"; echo $?)"

# 3. Installed extensions are not reinstalled, case-insensitively.
tr 'a-z' 'A-Z' <<<"$want" >"$tmp/have"
: >"$tmp/installed"
run --no-sync >/dev/null
check "installed extensions skipped" "$([[ ! -s $tmp/installed ]]; echo $?)"

# 4. A dry run on a fresh machine writes nothing.
h2=$(mktemp -d "$tmp/h.XXXX"); u2=$h2/vs; seed_home "$h2"
out=$(HOME=$h2 BOOTSTRAP_VSCODE_USER_DIR=$u2 PATH=$tmp/bin:$PATH "$boot" --dry-run --no-sync 2>&1)
check "dry run copies nothing" "$([[ ! -e $u2/settings.json ]] && grep -q "copy     vscode/settings.json" <<<"$out"; echo $?)"

echo "VSCODE TEST: $pass passed, ${#failures[@]} failed"
((${#failures[@]})) && printf '  FAIL: %s\n' "${failures[@]}"
exit ${#failures[@]}
