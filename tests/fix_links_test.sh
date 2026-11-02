#!/usr/bin/env bash
# Tests for bootstrap.sh --fix-links: missing and legacy links are repaired; a real file or a
# foreign link at a destination is reported and left alone. Runs a committed copy of this repo,
# so the dirty check does not depend on your working tree, against throwaway homes with a no-op
# brew. Nothing real is touched.
set -u
here=$(cd "$(dirname "$0")" && pwd)
repo=$(dirname "$here")
pass=0
failures=()

check() { # check <name> <condition exit status>
  if [[ $2 -eq 0 ]]; then pass=$((pass + 1)); else failures+=("$1"); fi
}
tmp=$(mktemp -d "$(cd -P "${TMPDIR:-/tmp}" && pwd)/fixlinks.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/bin"
python_bin=$(command -v python3.12 || command -v python3)
ln -s "$python_bin" "$tmp/bin/python3"
printf '#!/bin/sh\nexit 0\n' >"$tmp/bin/brew"
# A no-op code CLI: the real one writes logs under the throwaway HOME and breaks the idempotence diff.
cp "$tmp/bin/brew" "$tmp/bin/code"
chmod +x "$tmp/bin/brew" "$tmp/bin/code"
copy=$tmp/repo
rsync -a --exclude .git --exclude .worktrees "$repo/" "$copy/"
# Skill links are sync.py's own suite; a fresh --no-sync home has none, so the audit is a stub here.
printf 'import sys\nsys.exit(0)\n' >"$copy/skills/sync/sync.py"
git -C "$copy" init -q && git -C "$copy" add -A \
  && git -C "$copy" -c user.name=t -c user.email=t@t -c commit.gpgsign=false commit -qm copy
boot=$copy/bootstrap.sh
# The expected link count comes from BASE_LINKS itself, so adding a link does not break the test.
n=$(awk '/^BASE_LINKS=\(/,/^\)/' "$boot" | grep -c '^  [^#]')
# WEZTERM_CONFIG_FILE is unset because these tests usually run inside WezTerm, which sets it.
seed_home() {
  mkdir -p "$1/.local/bin"
  printf '#!/bin/sh\necho "omp/18.12.2"\n' >"$1/.local/bin/omp"
  chmod +x "$1/.local/bin/omp"
  mkdir -p "$1/.omp/agent"
  : >"$1/.omp/agent/config.yml"
}
test_path=$tmp/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin
# No installed apps: the iTerm2 and Warp checks read the real app and would judge this machine.
mkdir -p "$tmp/apps"
export BOOTSTRAP_APPS_DIR=$tmp/apps
run() { seed_home "$1"; HOME=$1 PATH=$test_path env -u WEZTERM_CONFIG_FILE "$boot" "${@:2}" 2>&1; }
status() { out=$(run "$1" --status); rc=$?; }

# Every link starts healthy; these three are the ones drift leaves behind in practice.
h=$(mktemp -d "$tmp/h.XXXX")
run "$h" --no-sync >/dev/null
links=(
  "$h/.local/bin/git-tidy"
  "$h/.local/bin/wezterm-notify-codex"
  "$h/.config/git/warn-leave-main"
)

# 1. A dry run names what it would link and creates nothing.
rm "${links[@]}"
out=$(run "$h" --fix-links --dry-run); rc=$?
check "a dry run still exits cleanly" "$rc"
check "a dry run names the missing links" "$(grep -q '^link     '"$h/.local/bin/git-tidy" <<<"$out"; echo $?)"
check "a dry run creates nothing" "$([[ ! -e ${links[1]} ]]; echo $?)"

# 2. A real run recreates the missing links and leaves --status green.
out=$(run "$h" --fix-links); rc=$?
check "missing links are recreated" "$([[ $(grep -c '^link     ' <<<"$out") -eq 3 ]]; echo $?)"
check "the run exits 0" "$rc"
check "all links count as ok" "$(grep -q "^base links ok=$n skip=0$" <<<"$out"; echo $?)"
check "the link points at the repo" "$([[ ${links[0]} -ef $copy/git/tidy.sh ]]; echo $?)"
check "managed links use relative targets" "$([[ $(readlink "${links[0]}") != /* ]]; echo $?)"
check "relative target resolves to the repo file" "$([[ -e ${links[0]} ]]; echo $?)"
status "$h"
check "a follow-up status is green" "$([[ $rc -eq 0 ]] && grep -q "^base links ok=$n problems=0$" <<<"$out"; echo $?)"

# 3. An old absolute managed link to the same source is converted without backup.
rm "${links[0]}"
ln -s "$copy/git/tidy.sh" "${links[0]}"
out=$(run "$h" --fix-links); rc=$?
check "an absolute managed link is migrated to relative" "$([[ $(readlink "${links[0]}") != /* ]]; echo $?)"
check "migrating a managed link creates no backup" "$(! compgen -G "${links[0]}.pre-bootstrap.*" >/dev/null; echo $?)"
check "the migrated link remains healthy" "$(status "$h" >/dev/null; echo $?)"

# 4. Directory links need the same migration without moving the replacement into their target.
dir_link=$h/.config/nvim
rm "$dir_link"
ln -s "$copy/nvim" "$dir_link"
out=$(run "$h" --fix-links); rc=$?
check "an absolute managed directory link becomes relative" "$([[ $(readlink "$dir_link") != /* && $dir_link -ef $copy/nvim && $rc -eq 0 ]]; echo $?)"
check "relinking a directory leaves no temporary link in its source" "$(! compgen -G "$copy/nvim/nvim.tmp-link.*" >/dev/null; echo $?)"

# 5. Re-running heals nothing more.
out=$(run "$h" --fix-links); rc=$?
check "an idempotent re-run exits 0" "$rc"
check "an idempotent re-run links nothing" "$(! grep -q '^link     ' <<<"$out"; echo $?)"

# 6. A real file or a foreign link at a destination is skipped, not replaced.
rm "${links[2]}" "$h/.config/git/protect-refs"
echo '# mine' >"$h/.config/git/protect-refs"
ln -sf /elsewhere.gitconfig "$h/.local/bin/git-tidy"
out=$(run "$h" --fix-links); rc=$?
check "a real file is named as a SKIP" "$(grep -q "^SKIP     $h/.config/git/protect-refs" <<<"$out"; echo $?)"
check "a foreign link is named as a SKIP" "$(grep -q "^SKIP     $h/.local/bin/git-tidy" <<<"$out"; echo $?)"
check "the real file survives untouched" "$(grep -q '^# mine' "$h/.config/git/protect-refs"; echo $?)"
check "the foreign link survives untouched" "$([[ $(readlink "$h/.local/bin/git-tidy") == /elsewhere.gitconfig ]]; echo $?)"
check "the real file is backed up by no one" "$(! ls "$h/.config/git/protect-refs".pre-bootstrap.* >/dev/null 2>&1; echo $?)"
check "skips fail the run" "$([[ $rc -eq 1 ]]; echo $?)"
check "the summary counts both skips" "$(grep -q "^base links ok=$((n - 2)) skip=2$" <<<"$out"; echo $?)"

# 7. Links into the retired bootstrap checkout are recognized as managed during cutover.
h_old=$(mktemp -d "$tmp/legacy.XXXX")
seed_home "$h_old"
mkdir -p "$h_old/bootstrap/zsh" "$h_old/bootstrap/git"
cp "$copy/zsh/zshrc" "$h_old/bootstrap/zsh/zshrc"
cp "$copy/git/gh-guard.sh" "$h_old/bootstrap/git/gh-guard.sh"
ln -s "$h_old/bootstrap/zsh/zshrc" "$h_old/.zshrc"
ln -s "$h_old/bootstrap/git/gh-guard.sh" "$h_old/.local/bin/gh"
cat >"$h_old/.gitconfig" <<EOF
# bootstrap: begin
[include]
  path = $h_old/bootstrap/git/gitconfig
# bootstrap: end
[user]
  name = Preserve
EOF
out=$(HOME=$h_old PATH="$h_old/.local/bin:$test_path" env -u WEZTERM_CONFIG_FILE "$boot" --fix-links 2>&1); rc=$?
check "an old bootstrap link is repointed" "$([[ $rc -eq 0 && $h_old/.zshrc -ef $copy/zsh/zshrc ]]; echo $?)"
check "the repointed legacy link is relative" "$([[ $(readlink "$h_old/.zshrc") != /* ]]; echo $?)"
check "retiring bootstrap creates no dangling link backup" "$(! compgen -G "$h_old/.zshrc.pre-bootstrap.*" >/dev/null; echo $?)"
check "the old source is left intact until retirement" "$([[ -f $h_old/bootstrap/zsh/zshrc ]]; echo $?)"
check "the existing gh guard link is repointed" "$([[ $h_old/.local/bin/gh -ef $copy/git/gh-guard.sh ]]; echo $?)"
check "the gh guard uses a relative target" "$([[ $(readlink "$h_old/.local/bin/gh") != /* ]]; echo $?)"
check "the old gitconfig include is replaced" "$(HOME=$h_old git config --global --includes --get-all include.path | grep -Fxq "$copy/git/gitconfig"; echo $?)"
check "the user's git identity setting is preserved" "$(HOME=$h_old git config --global --get user.name | grep -Fxq Preserve; echo $?)"
check "gitconfig has no retired checkout path" "$(! grep -Fq "$h_old/bootstrap" "$h_old/.gitconfig"; echo $?)"
check "the gh guard relink creates no stale backup" "$(! compgen -G "$h_old/.local/bin/gh.pre-bootstrap.*" >/dev/null; echo $?)"

# 8. A full bootstrap on a fresh home is idempotent and leaves a working, clean install.
# snap prints one line per path: type, link target or content hash, and mtime for files, so a
# second run that rewrites, relinks or even touches anything shows up in the diff.
snap() {
  python3 -I - "$1" <<'PY'
import hashlib, os, sys
root = sys.argv[1]
for d, dirs, files in os.walk(root):
    dirs.sort()
    for n in sorted(dirs + files):
        p = os.path.join(d, n)
        rel = os.path.relpath(p, root)
        if os.path.islink(p):
            print("L", rel, os.readlink(p))
        elif os.path.isdir(p):
            print("D", rel)
        else:
            h = hashlib.sha256(open(p, "rb").read()).hexdigest()[:16]
            print("F", rel, h, os.stat(p).st_mtime_ns)
PY
}
h2=$(mktemp -d "$tmp/idem.XXXX")
# Seed once and call bootstrap directly: run() reseeds omp on every call, which would touch mtimes.
seed_home "$h2"
fresh() { HOME=$h2 PATH=$test_path env -u WEZTERM_CONFIG_FILE "$boot" --no-sync 2>&1; }
fresh >/dev/null; rc1=$?
snap "$h2" >"$tmp/snap1"
sleep 1 # one tick, so a rewrite cannot hide inside the same mtime
out2=$(fresh); rc2=$?
snap "$h2" >"$tmp/snap2"
check "a fresh full run exits 0" "$rc1"
check "the second full run exits 0" "$rc2"
check "the install produced links to compare" "$([[ $(grep -c '^L ' "$tmp/snap1") -ge $n ]]; echo $?)"
check "a second run leaves the tree, link targets and mtimes unchanged" "$(diff -u "$tmp/snap1" "$tmp/snap2" >"$tmp/snapdiff"; echo $?)"
[[ -s $tmp/snapdiff ]] && head -20 "$tmp/snapdiff" >&2
check "a second run announces no change of any kind" "$(! grep -Eq '^(link|relink|unlink|backup|prune|write|copy|create|changed|hooks) ' <<<"$out2"; echo $?)"
grep -E '^(link|relink|unlink|backup|prune|write|copy|create|changed|hooks) ' <<<"$out2" >&2
check "the repo copy stays clean after two runs" "$([[ -z $(git -C "$copy" status --porcelain) ]]; echo $?)"

# Behavior of the result, not the installer's own list.
check "the new shell starts and exits 0" "$(HOME=$h2 PATH=$test_path TERM=xterm-256color env -u WEZTERM_CONFIG_FILE zsh -ic 'exit 0' >/dev/null 2>&1 </dev/null; echo $?)"
check "git-tidy resolves to an executable script" "$([[ -x $h2/.local/bin/git-tidy && -s $h2/.local/bin/git-tidy ]]; echo $?)"
check "the linked zshrc has the repo's content" "$(cmp -s "$h2/.zshrc" "$copy/zsh/zshrc"; echo $?)"
check "no link dangles" "$([[ -z $(find "$h2" -type l ! -exec test -e {} \; -print) ]]; echo $?)"
check "a fresh home gets no backup files" "$([[ -z $(find "$h2" -name '*.pre-bootstrap.*') ]]; echo $?)"
check "no temporary link is left behind" "$([[ -z $(find "$h2" "$copy" -name '*.tmp-link.*' -not -path '*/.git/*') ]]; echo $?)"
# Parent directories hold user data: a link into the repo here would write runtime files into it.
for d in .config .config/git .config/wezterm .local .local/bin .claude; do
  check "$d is a real directory, not a link into the repo" "$([[ -d $h2/$d && ! -L $h2/$d ]]; echo $?)"
done
# Files that must not exist: secrets and local identity are created by their own steps, not here.
for f in .secrets .gitconfig.local .config/secrets/work.env; do
  check "$f is absent after a plain bootstrap" "$([[ ! -e $h2/$f && ! -L $h2/$f ]]; echo $?)"
done

echo "FIX-LINKS TEST: $pass passed, ${#failures[@]} failed"
for f in ${failures[@]+"${failures[@]}"}; do echo "  FAIL: $f"; done
[[ ${#failures[@]} -eq 0 ]]
