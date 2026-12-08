# shellcheck shell=bash
# git: ~/.gitconfig as a real local file with a managed block, and this repo's pre-commit hooks.
# Needs REPO, DRY, STAMP, run(), GITCONFIG_SRC (the tracked gitconfig to include) and GH_GUARD_SRC (the gh guard to skip).

# ~/.gitconfig stays a real local file; only its managed block is regenerated and backed up.
git_global_block() {
  local gh key=$HOME/.ssh/id_ed25519.pub url
  gh=$(type -ap gh | while IFS= read -r candidate; do
    [[ $candidate -ef "$GH_GUARD_SRC" ]] && continue
    printf '%s\n' "$candidate"
    break
  done)
  echo "# bootstrap: begin (managed block, rewritten on each run; put your own settings below it)"
  if [[ -f $key ]]; then
    printf '[gpg]\n\tformat = ssh\n[gpg "ssh"]\n\tallowedSignersFile = ~/.ssh/allowed_signers\n'
    printf '[commit]\n\tgpgsign = true\n[user]\n\tsigningkey = %s\n' "$key"
  fi
  printf '[include]\n\tpath = %s\n' "$GITCONFIG_SRC"
  if [[ -n $gh ]]; then
    # Absolute path: GUI apps start git with a minimal PATH that lacks Homebrew.
    for url in https://github.com https://gist.github.com; do
      printf '[credential "%s"]\n\thelper =\n\thelper = !%s auth git-credential\n' "$url" "$gh"
    done
  fi
  echo "# bootstrap: end"
}

git_global_setup() {
  if [[ -z ${GITCONFIG_SRC-} || -z ${GH_GUARD_SRC-} ]]; then echo "git_global_setup: GITCONFIG_SRC and GH_GUARD_SRC must be set by the caller" >&2; return 1; fi
  local dst=$HOME/.gitconfig new rest
  # A tracked-file link must become a real file before machine settings are added.
  if [[ -L $dst && $dst -ef "$GITCONFIG_SRC" ]]; then
    echo "unlink   $dst (was a link into this repo)"
    run rm "$dst"
  elif [[ -L $dst ]]; then
    echo "SKIP     $dst is a link to somewhere else; writing through it is not safe, fix it by hand"
    return
  fi
  rest=""
  [[ -f $dst && ! -L $dst ]] && rest=$(sed '/^# bootstrap: begin/,/^# bootstrap: end/d' "$dst")
  new=$(git_global_block; if [[ -n $rest ]]; then printf '%s\n' "$rest"; fi)
  if [[ -f $dst && ! -L $dst && "$new" == "$(cat "$dst")" ]]; then
    echo "ok       $dst"
    return
  fi
  if [[ -f $dst && ! -L $dst ]]; then
    echo "backup   $dst -> $dst.pre-bootstrap.$STAMP"
    run cp "$dst" "$dst.pre-bootstrap.$STAMP"
  fi
  echo "write    $dst (managed block)"
  (( DRY )) || printf '%s\n' "$new" > "$dst"
}

# Optional: turn on the gitleaks pre-commit hook in this repo. Opt-in because it writes
# into each repo's .git/hooks; pre-commit install is safe to repeat.
git_hooks() {
  command -v pre-commit >/dev/null || { echo "git-hooks: pre-commit not installed (brew bundle adds it)"; return; }
  # -e, not -d: in a git worktree .git is a file pointing at the main repo. A tar export has files but no
  # .git and gets no hooks; the config the hooks need ships in every checkout that holds this script.
  [[ -e $REPO/.git ]] || return 0
  echo "hook     pre-commit install in $REPO"
  (( DRY )) || (cd "$REPO" && pre-commit install --hook-type pre-commit --hook-type pre-push \
    --hook-type post-merge --hook-type post-rewrite >/dev/null)
  # pre-commit regenerates pre-push, which drops the shared guard: put it back ahead of it (onboard 0g).
  (( DRY )) || python3 "$REPO/lib/tools/apply_prepush_guard.py" "$REPO" \
    || echo "hook: the pre-push guard was not integrated (the reason is above)"
}
