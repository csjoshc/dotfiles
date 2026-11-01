#!/usr/bin/env bash
# Tests for the ~/.gitconfig handling in bootstrap.sh: a real local file with a managed block,
# never a link into the repo. Every case runs against a throwaway $HOME with stub brew and gh.
set -u
here=$(cd "$(dirname "$0")" && pwd)
repo=$(dirname "$here")
boot=$repo/bootstrap.sh
tracked=$repo/git/gitconfig
pass=0
failures=()

check() { # check <name> <condition exit status>
  if [[ $2 -eq 0 ]]; then pass=$((pass + 1)); else failures+=("$1"); fi
}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/bin"
printf '#!/bin/sh\nexit 0\n' >"$tmp/bin/brew"
printf '#!/bin/sh\nexit 0\n' >"$tmp/bin/gh"
# Bootstrap installs VS Code extensions through whatever `code` is on PATH.
printf '#!/bin/sh\nexit 0\n' >"$tmp/bin/code"
chmod +x "$tmp/bin/brew" "$tmp/bin/gh" "$tmp/bin/code"
python_bin=$(command -v python3.12 || command -v python3)
ln -s "$python_bin" "$tmp/bin/python3"
cat >"$tmp/bin/omp" <<'OMP'
#!/bin/sh
[[ $1 == --version ]] && { echo 'omp/18.12.2'; exit 0; }
exit 0
OMP
chmod +x "$tmp/bin/omp"
seed_home() {
  mkdir -p "$1/.local/bin"
  [[ -e $1/AGENTS.md ]] || : >"$1/AGENTS.md"
}
run() { seed_home "$1"; HOME=$1 PATH=$tmp/bin:$PATH "$boot" "${@:2}" 2>&1; }
cfg() { HOME=$1 git config --global --includes "${@:2}"; } # cfg <home> <args>
before=$(shasum "$tracked")

# 1. Dry run writes nothing but says what it would do.
h=$tmp/dry; mkdir -p "$h"
out=$(run "$h" --dry-run)
check "dry run creates no ~/.gitconfig" "$([[ ! -e $h/.gitconfig ]]; echo $?)"
check "dry run says it would write" "$(grep -q "^write .*$h/.gitconfig" <<<"$out"; echo $?)"

# 2. Fresh home: a real file that includes the tracked config and points gh at an absolute path.
h=$tmp/fresh; mkdir -p "$h"
out=$(run "$h")
check "~/.gitconfig is a real file, not a link" "$([[ -f $h/.gitconfig && ! -L $h/.gitconfig ]]; echo $?)"
check "it includes the tracked config" "$([[ $(cfg "$h" --get-all include.path | head -1) == "$repo/git/gitconfig" ]]; echo $?)"
check "LFS from the tracked file is in effect" "$([[ $(cfg "$h" --get filter.lfs.required) == true ]]; echo $?)"
check "terminal diffs use delta" "$([[ $(cfg "$h" --get core.pager) == delta ]]; echo $?)"
check "delta keeps unified diffs for narrow panes" "$([[ $(cfg "$h" --get delta.side-by-side) == false ]]; echo $?)"
check "conflicts show the common ancestor" "$([[ $(cfg "$h" --get merge.conflictStyle) == zdiff3 ]]; echo $?)"
check "conflict resolutions are remembered" "$([[ $(cfg "$h" --get rerere.enabled) == true ]]; echo $?)"
check "reused resolutions still require staging" "$([[ $(cfg "$h" --get rerere.autoupdate) == false ]]; echo $?)"
check "fetch prunes stale remote refs" "$([[ $(cfg "$h" --get fetch.prune) == true ]]; echo $?)"
printf '[core]\n\tpager = less\n' >"$h/.gitconfig.local"
check "local pager preference overrides shared defaults" "$([[ $(cfg "$h" --get core.pager) == less ]]; echo $?)"
check "the gh helper is an absolute path" "$([[ $(cfg "$h" --get-all credential.https://github.com.helper | tail -1) == "!$tmp/bin/gh auth git-credential" ]]; echo $?)"
check "no key, so signing stays off" "$([[ -z $(cfg "$h" --get commit.gpgsign) ]]; echo $?)"
check "missing .gitconfig.local prints the hint" "$(grep -q '^git: no ~/.gitconfig.local' <<<"$out"; echo $?)"

# 3. A tool writing global config must not touch the repo.
cfg "$h" --global user.email leak@example.test 2>/dev/null || HOME=$h git config --global user.email leak@example.test
check "git config --global lands in ~/.gitconfig" "$(grep -q 'leak@example.test' "$h/.gitconfig"; echo $?)"
check "the tracked file is unchanged" "$([[ $(shasum "$tracked") == "$before" ]]; echo $?)"

# 4. A second run changes nothing and makes no backup.
out=$(run "$h")
check "second run reports ok" "$(grep -q "^ok .*$h/.gitconfig" <<<"$out"; echo $?)"
check "second run makes no backup" "$(! ls "$h"/.gitconfig.pre-bootstrap.* >/dev/null 2>&1; echo $?)"
check "the user's own line survives the rerun" "$(grep -q 'leak@example.test' "$h/.gitconfig"; echo $?)"

# 5. Signing is enabled only when the key exists.
h=$tmp/key; mkdir -p "$h/.ssh"; : >"$h/.ssh/id_ed25519.pub"
run "$h" >/dev/null
check "with a key, commits are signed" "$([[ $(cfg "$h" --get commit.gpgsign) == true ]]; echo $?)"
check "the signing key points at the home dir" "$([[ $(cfg "$h" --get user.signingkey) == "$h/.ssh/id_ed25519.pub" ]]; echo $?)"

# 6. An existing real file is backed up and its settings are kept.
h=$tmp/existing; mkdir -p "$h"; printf '[user]\n\tname = Keep Me\n' >"$h/.gitconfig"
run "$h" >/dev/null
check "the existing file is backed up" "$(ls "$h"/.gitconfig.pre-bootstrap.* >/dev/null 2>&1; echo $?)"
check "its settings are kept" "$([[ $(cfg "$h" --get user.name) == "Keep Me" ]]; echo $?)"

# 7. The old layout link into ~/bootstrap becomes a real managed file.
h=$tmp/oldlink; mkdir -p "$h/bootstrap/git"; cp "$tracked" "$h/bootstrap/git/gitconfig"
ln -s "$h/bootstrap/git/gitconfig" "$h/.gitconfig"
run "$h" >/dev/null
check "the old link is replaced by a real file" "$([[ -f $h/.gitconfig && ! -L $h/.gitconfig ]]; echo $?)"
check "the old gitconfig link creates no stale backup" "$(! compgen -G "$h/.gitconfig.pre-bootstrap.*" >/dev/null; echo $?)"
check "the new managed config is active" "$([[ $(cfg "$h" --get filter.lfs.required) == true ]]; echo $?)"
check "the tracked file is still unchanged" "$([[ $(shasum "$tracked") == "$before" ]]; echo $?)"

# 8. A link to somewhere else is never written through.
h=$tmp/foreign; mkdir -p "$h"; : >"$tmp/elsewhere"; ln -s "$tmp/elsewhere" "$h/.gitconfig"
out=$(run "$h")
check "a foreign link is skipped with a message" "$(grep -q '^SKIP .*gitconfig' <<<"$out"; echo $?)"
check "the foreign target is untouched" "$([[ ! -s $tmp/elsewhere ]]; echo $?)"

# 9. --git-hooks runs pre-commit install in the repos that have a config, and only with the flag.
printf '#!/bin/sh\necho "$PWD" >> "$HOOKLOG"\n' >"$tmp/bin/pre-commit"; chmod +x "$tmp/bin/pre-commit"
export HOOKLOG=$tmp/hooklog
h=$tmp/hooks
run "$h" >/dev/null
check "no hooks are installed without the flag" "$([[ ! -s $HOOKLOG ]]; echo $?)"
out=$(run "$h" --dry-run --git-hooks)
check "dry run installs nothing" "$([[ ! -s $HOOKLOG ]]; echo $?)"
run "$h" --git-hooks >/dev/null
check "the flag installs hooks in the one repo" "$([[ $(cat "$HOOKLOG") == "$repo" ]]; echo $?)"

# 10. The global ignore file keeps local planning dirs out of every repo, with no per-repo edit.
h=$tmp/ignore; mkdir -p "$h/.config/git"; printf 'old\n' >"$h/.config/git/ignore"
run "$h" >/dev/null
check "~/.config/git/ignore links to the tracked file" "$([[ $h/.config/git/ignore -ef $repo/git/ignore ]]; echo $?)"
check "the old ignore file is backed up" "$(ls "$h"/.config/git/ignore.pre-bootstrap.* >/dev/null 2>&1; echo $?)"
r=$h/proj; git init -q "$r"
for p in .plan/PRD.md .tickets/01-a.md .handoff/plan-x.md sub/.claude/settings.local.json .memory.md sub/dir/.memory.md .agent-local/memory.md sub/.agent-local/x .agent-local/plan/x .agent-local/tickets/x .agent-local/handoff/x; do
  check "$p is ignored in a fresh repo" "$(HOME=$h git -C "$r" check-ignore -q "$p"; echo $?)"
done
check "ordinary files are not ignored" "$(! HOME=$h git -C "$r" check-ignore -q src/plan.md; echo $?)"

check "the tracked gitconfig refuses a guessed identity" "$([[ $(git config --file "$repo/git/gitconfig" --get user.useConfigOnly) == true ]]; echo $?)"
check "the identity example sets nothing until edited" "$([[ -z $(git config --file "$repo/git/gitconfig.local.example" --get user.email) ]]; echo $?)"

echo "GIT TEST: $pass passed, ${#failures[@]} failed"
for f in ${failures[@]+"${failures[@]}"}; do echo "  FAIL: $f"; done
[[ ${#failures[@]} -eq 0 ]]
