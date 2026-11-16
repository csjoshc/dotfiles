# Example pack shell fragment, linked into ~/.zshrc.d as NN-<pack>-example.zsh. Replace it.
# The file knows its own pack folder (it is a symlink, so :A resolves it), so nothing is hardcoded.
_pack=${${(%):-%x}:A:h:h}
# Only EXAMPLE_TOKEN reaches this tool's process tree; the helper strips unrelated credentials.
example-tool() {
  # link-ok: the absolute path is the documented API - GUI MCP bridges have no PATH (docs/decisions.md)
  command python3 -I "$BOOTSTRAP_DIR/skills/shared/credential_exec.py" \
    --file "$HOME/.config/secrets/work.env" --var EXAMPLE_TOKEN -- example-tool "$@"
}
# A pack-owned bin dir, so the pack's scripts need no copy into the base repo.
[[ -d $_pack/bin ]] && export PATH="$_pack/bin:$PATH"
unset _pack
