# shellcheck shell=bash
# bootstrap.sh --orca. Needs REPO, DRY, STAMP and INCOMPLETE, utils/lib/common.sh (run) and
# utils/lib/status.sh (APPS_DIR).

# Orca, only with --orca (BOM.md, Orca): the app, the shortcut preset merged into the user's file,
# Orca's own agent hooks off (harness/ is the one writer of agent hooks) and the forwarding plugin
# loaded. Each is safe to repeat. Orca's settings live in its profile database: they stay by hand.
# shellcheck disable=SC2034  # INCOMPLETE is read by bootstrap.sh
orca_setup() {
  local keys=$HOME/.orca/keybindings.json tool=$REPO/utils/tools/orca_plugin.py out rc=0
  # The cask links the app's command; an app installed by hand has none until Orca installs it.
  if command -v orca >/dev/null 2>&1; then echo "ok       Orca installed"
  elif [[ -d $APPS_DIR/Orca.app ]]; then echo "orca: Orca is installed without its orca command on PATH"
  else run brew install --cask orca || INCOMPLETE=1; fi
  if (( DRY )); then
    python3 -B "$tool" --merge "$keys" --check || rc=$?
    if (( rc == 1 )); then echo "[dry-run] merge orca/keybindings.json into $keys"; fi
    echo "[dry-run] orca agent hooks off; orca plugin dev load $REPO/orca/plugin"
    return 0
  fi
  python3 -B "$tool" --merge "$keys" --stamp "$STAMP" || INCOMPLETE=1
  if ! command -v orca >/dev/null 2>&1; then
    echo "orca: no orca command on PATH; the hooks and the plugin wait for it (BOM.md, Orca)"
    INCOMPLETE=1
    return 0
  fi
  # Both talk to the running app, and a closed app makes them fail with Orca's own reason.
  if out=$(orca agent hooks off 2>&1); then echo "ok       orca agent status hooks are off"
  else echo "orca: agent status hooks not turned off: ${out%%$'\n'*}"; INCOMPLETE=1; fi
  python3 -B "$tool" --load || INCOMPLETE=1
  echo "orca: the settings in orca/settings.json are set by hand in Orca (BOM.md, Orca)"
}
