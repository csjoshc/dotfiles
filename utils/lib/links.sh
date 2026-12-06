# shellcheck shell=bash
# The base layer's link tables and their path helper, shared by bootstrap.sh (install) and utils/lib/admin.sh (fix-links),
# utils/lib/status.sh and linux/wsl/shell.sh. Needs REPO.

# Every link the installs own, as source then target: SHARED_LINKS on all three (the Mac, WSL and native
# Linux), MAC_LINKS on the Mac (bootstrap.sh) and WSL_LINKS on WSL (linux/wsl/shell.sh). The install and dt
# both read these lists, so a new link is checked the moment it is added.
# Each is sorted by source, then target (tests/repo/registry_format_test.py). Order carries no meaning:
# link_to never needs its source to exist, so a link may point at one made later in the loop.
# shellcheck disable=SC2034  # read by bootstrap.sh, utils/lib/status.sh and linux/wsl/shell.sh
SHARED_LINKS=(
  # The harness pointers go through ~/AGENTS.md, the global-agent-rules.md link below.
  # Freebuff reads only the home dot-file, so the same file needs a second name for it.
  "$HOME/AGENTS.md"                 "$HOME/.AGENTS.md"
  "$HOME/AGENTS.md"                 "$HOME/.codex/AGENTS.md"
  "$HOME/AGENTS.md"                 "$HOME/.config/opencode/AGENTS.md"
  # av: markdown/HTML pages that talk back to a running agent session (av/, BOM.md).
  av/av.py                          "$HOME/.local/bin/av"
  # av-attach: runs what an av-attach:// link of the board stands for, in this machine's terminal (BOM.md).
  av/av_attach.py                   "$HOME/.local/bin/av-attach"
  # Every guard the template's hooks exec by name; a missing pre-push guard blocks every push.
  bin/guard/protect-branches.sh "$HOME/.config/git/protect-branches"
  bin/guard/protect-refs.sh "$HOME/.config/git/protect-refs"
  bin/guard/reject-agent-trailer.sh "$HOME/.config/git/reject-agent-trailer"
  bin/guard/warn-leave-main.sh "$HOME/.config/git/warn-leave-main"
  bin/memory-context.sh       "$HOME/.local/bin/agent-memory-context"
  # Agents check the notes-store link before touching the vault (BOM.md#obsidian).
  bin/notes-store-check.sh    "$HOME/.local/bin/notes-store-check"
  # cc-safety-net's user policy: our secret stores on top of its built-in .env and SSH rules.
  config/cc-safety-net/policy.json "$HOME/.cc-safety-net/policy.json"
  # The one global agent memory file is versioned here so every machine gets the same rules.
  config/global-agent-rules.md "$HOME/AGENTS.md"
  # skillshare's global config; the file says why it is hand-written and never `skillshare init`.
  config/skillshare.yaml      "$HOME/.config/skillshare/config.yaml"
  # Freebuff reads agent definitions from ~/.agents; the root file there adds spawn_agents.
  freebuff/agents/buffy-subagents.ts "$HOME/.agents/buffy-subagents.ts"
  freebuff/agents/explorer.ts       "$HOME/.agents/explorer.ts"
  freebuff/agents/verifier.ts       "$HOME/.agents/verifier.ts"
  # fbs: claim a worktree (treehouse, or .worktrees/ fallback) before Freebuff starts.
  freebuff/launch.py                "$HOME/.local/bin/freebuff-worktree"
  fresh/config.json                 "$HOME/.config/fresh/config.json"
  fresh/init.ts                     "$HOME/.config/fresh/init.ts"
  fresh/themes                      "$HOME/.config/fresh/themes"
  git/ignore                        "$HOME/.config/git/ignore"
  git/template                      "$HOME/.config/git/template"
  # The global AGENTS.md tells agents to run `git tidy` after a merge, on every machine.
  git/tidy.sh                       "$HOME/.local/bin/git-tidy"
  # llm re-renders the provider parts merged from its provider record through this name, not a checkout path.
  harness/apply.py                  "$HOME/.local/bin/harness-apply"
  # Agents run it after claiming a worktree (skills/onboard/WORKTREES.md); a no-op outside Herdr.
  herdr/herdr_worktree.py           "$HOME/.local/bin/herdr-worktree"
  # The folder graph of any checkout: CCD, NCCD, each cycle, and what a change adds (the pre-commit hooks).
  lib/tools/coupling.py          "$HOME/.local/bin/coupling"  # link-ok: base package owns the repository tooling
  # Reruns only the test units whose inputs changed, in any repo with a test-impact.toml.
  lib/tools/impact.py   "$HOME/.local/bin/test-impact"  # link-ok: base package owns the repository tooling
  # The suite budget and fast gate: fails when commented-out tests grow or the fast tier misses its time.
  skills/tdd/scripts/tdd.py         "$HOME/.local/bin/tdd"
  # dt is not in this table: dt ensures its own ~/.local/bin/dt link on dt up/setup, so naming
  # it here made links -> dt, half of the utils cycle this table sat in.
  zsh/starship.toml                 "$HOME/.config/starship.toml"
)
# shellcheck disable=SC2034  # read through BASE_LINKS
MAC_LINKS=(
  # One notify router for every pane kind (bin/agent-notify.sh); WSL installs it as bootstrap-notify.
  bin/agent-notify.sh         "$HOME/.local/bin/wezterm-notify"
  bin/secrets.py              "$HOME/.local/bin/secrets"
  # `gh dash`'s sections, keys and diff pager; the extension itself is installed by bootstrap.sh.
  config/gh-dash/config.yml   "$HOME/.config/gh-dash/config.yml"
  # Warm Claude orange, so a Claude pane does not look like the Catppuccin WezTerm around it.
  theme/claude-orange.json          "$HOME/.claude/themes/claude-orange.json"
  wezterm/codex-notify.sh           "$HOME/.local/bin/wezterm-notify-codex"
  wezterm/herdr                     "$HOME/.config/wezterm/herdr"
  wezterm/lib                       "$HOME/.config/wezterm/lib"
  wezterm/opencode/wezterm-notify.js "$HOME/.config/opencode/plugins/wezterm-notify.js"
  wezterm/tmux                      "$HOME/.config/wezterm/tmux"
  wezterm/wezterm.lua               "$HOME/.config/wezterm/wezterm.lua"
  zsh/zprofile                      "$HOME/.zprofile"
  zsh/zshrc                         "$HOME/.zshrc"
)
# shellcheck disable=SC2034  # read by linux/wsl/shell.sh
WSL_LINKS=(
  bin/agent-notify.sh               "$HOME/.local/bin/bootstrap-notify"
  herdr/scrollback.py               "$HOME/.local/bin/bootstrap-save-scrollback"
  wsl/clone.sh                      "$HOME/.local/bin/bootstrap-clone"
  wsl/fanout.sh                     "$HOME/.local/bin/bootstrap-fanout"
  wsl/inline-image.py               "$HOME/.local/bin/bootstrap-inline-image"
  wsl/jump-agent.py                 "$HOME/.local/bin/bootstrap-jump-agent"
  wsl/omp/bootstrap-notify.js       "$HOME/.omp/agent/extensions/bootstrap-notify.js"
  wsl/open-file.py                  "$HOME/.local/bin/bootstrap-open-file"
  wsl/open-image.py                 "$HOME/.local/bin/bootstrap-open-image"
  wsl/opencode/bootstrap-notify.js  "$HOME/.config/opencode/plugins/bootstrap-notify.js"
  wsl/quick-select.py               "$HOME/.local/bin/bootstrap-quick-select"
  wsl/select-pane.py                "$HOME/.local/bin/bootstrap-select-pane"
  wsl/tmux.conf                     "$HOME/.tmux.conf"
  wsl/workspace.py                  "$HOME/.local/bin/bootstrap-workspace"
  wsl/zshrc                         "$HOME/.zshrc"
)
# The Mac list; bootstrap.sh and utils/lib/status.sh read only this name.
# shellcheck disable=SC2034  # read by bootstrap.sh and utils/lib/status.sh
BASE_LINKS=("${SHARED_LINKS[@]}" "${MAC_LINKS[@]}")
# Answers in REPLY, like the helpers in utils/lib/common.sh: a $(...) per link forked 33 times in base-links.
abs_src() { if [[ $1 == /* ]]; then REPLY=$1; else REPLY=$REPO/$1; fi; }

# Links every BASE_LINKS entry (a real file there is backed up) and gives Claude Code its @import line.
# Needs REPO, HOME, DRY and STAMP, and utils/lib/common.sh.
base_links_install() {
  local i
  for (( i = 0; i < ${#BASE_LINKS[@]}; i += 2 )); do
    abs_src "${BASE_LINKS[i]}"
    link_to "$REPLY" "${BASE_LINKS[i + 1]}" backup
  done
  # Claude Code gets an @import line instead of a link, and an existing CLAUDE.md is left alone.
  if [[ ! -e $HOME/.claude/CLAUDE.md && ! -L $HOME/.claude/CLAUDE.md ]]; then
    echo "create   $HOME/.claude/CLAUDE.md -> @$HOME/AGENTS.md"
    run mkdir -p "$HOME/.claude"
    (( DRY )) || printf '@%s/AGENTS.md\n' "$HOME" > "$HOME/.claude/CLAUDE.md"
  fi
}

# Repairs missing base links, and relinks one that points into this checkout or one of its worktrees (a
# moved source, or a run from a worktree; link_to's adopt). A real file or a link anywhere else, another
# clone included, is reported and left alone. Every base link ok counts toward success; a link link_to failed
# to make (its own error said why) is counted apart from one it left alone.
fix_links() {
  local i rc ok=0 skip=0 fail=0 failed=
  repo_roots || return 1
  for (( i = 0; i < ${#BASE_LINKS[@]}; i += 2 )); do
    abs_src "${BASE_LINKS[i]}"
    rc=0
    link_to "$REPLY" "${BASE_LINKS[i + 1]}" adopt || rc=$?
    case $rc in 0) ok=$((ok + 1)) ;; 3) skip=$((skip + 1)) ;; *) fail=$((fail + 1)) ;; esac
  done
  (( fail == 0 )) || failed=" fail=$fail"
  echo "base links ok=$ok skip=$skip$failed"
  (( skip + fail == 0 ))
}
