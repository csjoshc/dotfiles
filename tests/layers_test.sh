#!/usr/bin/env bash
# Tests for the layering in bootstrap.sh: base, then the skills repo, then registered packs, then
# the agent-sync call-out. Covers lib/packs.sh and work_template/. Every case runs against a
# throwaway $HOME with a no-op brew and stub sync scripts; nothing real is touched.
set -u
here=$(cd "$(dirname "$0")" && pwd)
repo=$(dirname "$here")
boot=$repo/bootstrap.sh
pass=0
failures=()

check() { # check <name> <condition exit status>
  if [[ $2 -eq 0 ]]; then pass=$((pass + 1)); else failures+=("$1"); fi
}
. "$here/lib/fixture.sh"
fixture_init
mkdir -p "$tmp/badbin"
ln -s "$(command -v python3.12 || command -v python3)" "$tmp/badbin/python3"
# Fails only for a pack's Brewfile: a broken base Brewfile is meant to stop the run.
printf '#!/bin/sh\ncase "$*" in */packs/*) exit 1 ;; esac\nexit 0\n' >"$tmp/badbin/brew"
cp "$tmp/bin/code" "$tmp/badbin/code"
chmod +x "$tmp/badbin/brew"
seed_home() {
  mkdir -p "$1/.local/bin"
  [[ -e $1/AGENTS.md ]] || : >"$1/AGENTS.md"
}
run() { seed_home "$1"; HOME=$1 PATH=$tmp/bin:$PATH "$boot" "${@:2}" 2>&1; }
new_home() { local h; h=$(mktemp -d "$tmp/h.XXXX"); echo "$h"; }
new_pack() { # new_pack <name>: a copy of the template under a lowercase folder name
  mkdir -p "$tmp/packs"; cp -R "$repo/work_template" "$tmp/packs/$1"; echo "$tmp/packs/$1"
}
pk=$(new_pack acme-pack)
stub claude 'exit 0' # installed, so harness/ creates and gates the pack's Claude profile
# Not in the template: an unchanged copy would make harness/ report a missing example profile.
mkdir -p "$pk/harness" && echo '{"claude": ["~/.acme-claude"]}' >"$pk/harness/profiles.json"

# 1. Dry run registers nothing and creates no links, but says what it would do.
h=$(new_home)
out=$(run "$h" --add-pack "$pk" --dry-run)
check "dry run writes no registry entry" "$([[ ! -e $h/.config/bootstrap && ! -L $h/.config/bootstrap/packs.d/50-acme-pack ]]; echo $?)"
check "dry run creates no pack links" "$([[ ! -L $h/.zshrc.d/50-acme-pack-example.zsh ]]; echo $?)"
check "dry run still plans the pack's links" "$(grep -q '^link .*50-acme-pack-example.zsh' <<<"$out"; echo $?)"
check "default dry run skips WezTerm install" "$(! grep -q 'wezterm@nightly\|WezTerm installed' <<<"$out"; echo $?)"
out=$(run "$h" --add-pack "$pk" --wezterm --dry-run)
check "--wezterm dry run installs WezTerm" "$(grep -q 'wezterm@nightly\|WezTerm installed' <<<"$out"; echo $?)"

# 2. Real add: every piece lands in its drop-in point under the NN-<pack>-<file> name.
run "$h" --add-pack "$pk" >/dev/null
check "registry entry points at the pack" "$([[ $h/.config/bootstrap/packs.d/50-acme-pack -ef $pk ]]; echo $?)"
check "shell fragment linked" "$([[ $h/.zshrc.d/50-acme-pack-example.zsh -ef $pk/shell/example.zsh ]]; echo $?)"
check "secret names linked" "$([[ $h/.config/secrets/templates.d/50-acme-pack-work.env.example -ef $pk/secrets/work.env.example ]]; echo $?)"
check "MCP drop-in linked" "$([[ $h/.secrets/mcp.d/50-acme-pack-mcp.example.json -ef $pk/mcp/mcp.example.json ]]; echo $?)"
check "harness profiles drop-in linked" "$([[ $h/.config/bootstrap/harness.d/50-acme-pack-profiles.json -ef $pk/harness/profiles.json ]]; echo $?)"
check "the new pack's profile is gated in the same run" "$(grep -q merge-gate "$h/.acme-claude/settings.json" 2>/dev/null; echo $?)"
check "wezterm local.lua linked" "$([[ $h/.config/wezterm/local.lua -ef $pk/wezterm/local.lua ]]; echo $?)"
check "gitconfig.local created" "$([[ -f $h/.gitconfig.local ]]; echo $?)"
check "the identity example is inert" "$([[ -z $(HOME=$h git config --file "$h/.gitconfig.local" --get user.email) ]]; echo $?)"
check "the pack's names reach work.env" "$(run "$h" --secrets | grep -q 'EXAMPLE_TOKEN: empty'; echo $?)"
check "work.env is mode 600" "$([[ $(stat -f %Lp "$h/.config/secrets/work.env") == 600 ]]; echo $?)"

# 3. A second run changes nothing; a real file in the way is left alone and reported.
out=$(run "$h")
check "second run creates no new links" "$(! grep -q '^link ' <<<"$out"; echo $?)"
check "second run prunes nothing" "$(! grep -q '^prune ' <<<"$out"; echo $?)"
h2=$(new_home); mkdir -p "$h2/.zshrc.d"; echo mine >"$h2/.zshrc.d/50-acme-pack-example.zsh"; echo me >"$h2/.gitconfig.local"
out=$(run "$h2" --add-pack "$pk")
check "a real zshrc.d file is not replaced" "$([[ $(cat "$h2/.zshrc.d/50-acme-pack-example.zsh") == mine && ! -L $h2/.zshrc.d/50-acme-pack-example.zsh ]]; echo $?)"
check "the skip is reported" "$(grep -q '^SKIP .*50-acme-pack-example.zsh' <<<"$out"; echo $?)"
check "an existing gitconfig.local is kept" "$([[ $(cat "$h2/.gitconfig.local") == me ]]; echo $?)"

# 4. A failing brew only warns: the links still happen.
h3=$(new_home)
seed_home "$h3"
out=$(HOME=$h3 PATH=$tmp/badbin:$PATH "$boot" --add-pack "$pk" 2>&1); rc=$?
check "a failing brew does not abort the run" "$([[ $rc -eq 0 && -L $h3/.zshrc.d/50-acme-pack-example.zsh ]]; echo $?)"
check "the pack's brew failure is reported" "$(grep -q '^WARN .*brew bundle failed for acme-pack' <<<"$out"; echo $?)"

# 5. Private skill definitions stay in the pack for native consumer reconciliation.
h=$(new_home)
run "$h" --add-pack "$pk" >/dev/null; run "$h" >/dev/null
check "private skill setup does not create a second shared store" "$([[ ! -e $h/.skills && ! -L $h/.skills ]]; echo $?)"
h4=$(new_home)
out=$(run "$h4" --add-pack "$pk")
check "private skills get a native reconciliation hint" "$(grep -q 'skills: reconcile .*native' <<<"$out"; echo $?)"

# 6. Order: packs install in NN order, --order replaces the old entry, the number prefixes files.
h=$(new_home); pb=$(new_pack bravo); pa=$(new_pack alpha)
run "$h" --add-pack "$pb" --order 60 >/dev/null
out=$(run "$h" --add-pack "$pa" --order 20)
check "lower NN installs first" "$([[ $(grep -n '^== pack' <<<"$out" | head -1) == *alpha* ]]; echo $?)"
check "NN prefixes the pack's files" "$([[ -L $h/.zshrc.d/20-alpha-example.zsh && -L $h/.zshrc.d/60-bravo-example.zsh ]]; echo $?)"
run "$h" --add-pack "$pb" --order 10 >/dev/null
check "re-adding under a new order replaces the entry" "$([[ -L $h/.config/bootstrap/packs.d/10-bravo && ! -e $h/.config/bootstrap/packs.d/60-bravo && ! -L $h/.config/bootstrap/packs.d/60-bravo ]]; echo $?)"
check "the old numbered link is pruned" "$([[ ! -L $h/.zshrc.d/60-bravo-example.zsh && -L $h/.zshrc.d/10-bravo-example.zsh ]]; echo $?)"
out=$(run "$h" --add-pack "$tmp/packs/Nope" 2>&1); rc=$?
check "a missing pack folder is refused" "$([[ $rc -ne 0 ]]; echo $?)"
mkdir -p "$tmp/packs/BadName"
run "$h" --add-pack "$tmp/packs/BadName" >/dev/null; rc=$?
check "an uppercase pack name is refused" "$([[ $rc -ne 0 ]]; echo $?)"
run "$h" --add-pack "$pa" --order 5 >/dev/null; rc=$?
check "a one-digit order is refused" "$([[ $rc -ne 0 ]]; echo $?)"

# 7. Prune: a renamed file loses its old link; foreign links and real files are never touched.
h=$(new_home); pr=$(new_pack prune-me)
run "$h" --add-pack "$pr" >/dev/null
ln -s /usr/bin/true "$h/.zshrc.d/90-foreign.zsh"
mv "$pr/shell/example.zsh" "$pr/shell/renamed.zsh"
out=$(run "$h")
check "the renamed file is linked" "$([[ -L $h/.zshrc.d/50-prune-me-renamed.zsh ]]; echo $?)"
check "the old link is pruned" "$([[ ! -L $h/.zshrc.d/50-prune-me-example.zsh ]] && grep -q '^prune .*50-prune-me-example.zsh' <<<"$out"; echo $?)"
check "a foreign link survives the prune" "$([[ -L $h/.zshrc.d/90-foreign.zsh ]]; echo $?)"
rm -r "$pr/skills/example-skill"
run "$h" >/dev/null
check "pack cleanup leaves no per-user skills store" "$([[ ! -e $h/.skills ]]; echo $?)"

# 8. Remove: links and registry entry go, the folder and foreign links stay.
out=$(run "$h" --remove-pack prune-me)
check "remove unregisters the pack" "$([[ ! -L $h/.config/bootstrap/packs.d/50-prune-me ]]; echo $?)"
check "remove drops its links" "$([[ ! -L $h/.zshrc.d/50-prune-me-renamed.zsh && ! -L $h/.secrets/mcp.d/50-prune-me-mcp.example.json ]]; echo $?)"
check "remove keeps the pack folder" "$([[ -f $pr/README.md ]]; echo $?)"
check "remove keeps a foreign link" "$([[ -L $h/.zshrc.d/90-foreign.zsh ]]; echo $?)"
run "$h" --remove-pack not-there >/dev/null; rc=$?
check "removing an unknown pack fails" "$([[ $rc -ne 0 ]]; echo $?)"

# 9. Status shows the layers and each pack's link health, and flags a missing pack folder.
h=$(new_home); ps=$(new_pack stat-pack)
run "$h" --add-pack "$ps" >/dev/null
out=$(run "$h" --status)
check "status names the base" "$(grep -q '^base ' <<<"$out"; echo $?)"
check "status counts the pack's links" "$(grep -Eq '^pack 50 +stat-pack .*links ok=[1-9][0-9]* broken=0' <<<"$out"; echo $?)"
mv "$ps" "$ps.gone"
out=$(run "$h" --status)
check "status flags a missing pack folder" "$(grep -q 'stat-pack  MISSING' <<<"$out"; echo $?)"
out=$(run "$h")
check "a normal run skips a missing pack and finishes" "$(grep -q '^SKIP .*stat-pack\|^SKIP .* is missing; ./bootstrap.sh --remove-pack stat-pack' <<<"$out" && grep -q '^Done' <<<"$out"; echo $?)"
mv "$ps.gone" "$ps"

# 10. Skills use the one repository root; legacy per-user data is left alone.
h=$(new_home); mkdir -p "$h/.skills"; echo legacy >"$h/.skills/marker"
out=$(run "$h" --dry-run)
check "sync audits skills from this repository" "$(grep -Fq "Skills: $repo/skills" <<<"$out"; echo $?)"
check "bootstrap does not clone or update ~/.skills" "$( [[ $(cat "$h/.skills/marker") == legacy && ! -e $h/.skills/.git ]]; echo $?)"
check "the old skills clone hint is gone" "$( [[ $out != *'git clone'* && $out != *SKILLS_REPO* ]]; echo $?)"

# 11. The pack.sh hook runs last, with its context, and gets --dry-run on a dry run.
h=$(new_home); ph=$(new_pack hook-pack)
printf '#!/usr/bin/env bash\necho "ctx $PACK_NAME $PACK_ORDER $PACK_DIR $BOOTSTRAP_DIR args=$*" >> "$HOME/hook.log"\n' >"$ph/pack.sh"; chmod +x "$ph/pack.sh"
pack_path=$(cd "$ph" && pwd -P)
run "$h" --add-pack "$ph" --order 33 >/dev/null
check "pack.sh gets its context" "$(grep -q "^ctx hook-pack 33 $pack_path $repo args=\$" "$h/hook.log"; echo $?)"
: >"$h/hook.log"
run "$h" --dry-run >/dev/null
check "pack.sh gets --dry-run on a dry run" "$(grep -q 'args=--dry-run$' "$h/hook.log"; echo $?)"

echo "LAYERS TEST: $pass passed, ${#failures[@]} failed"
for f in ${failures[@]+"${failures[@]}"}; do echo "  FAIL: $f"; done
[[ ${#failures[@]} -eq 0 ]]
