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
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/bin" "$tmp/badbin"
printf '#!/bin/sh\nexit 0\n' >"$tmp/bin/brew"
# A no-op code CLI: bootstrap installs VS Code extensions through whatever `code` is on PATH.
printf '#!/bin/sh\nexit 0\n' >"$tmp/bin/code"; chmod +x "$tmp/bin/code"
# Fails only for a pack's Brewfile: a broken base Brewfile is meant to stop the run.
printf '#!/bin/sh\ncase "$*" in */packs/*) exit 1 ;; esac\nexit 0\n' >"$tmp/badbin/brew"
cp "$tmp/bin/code" "$tmp/badbin/code" 2>/dev/null || true
chmod +x "$tmp/bin/brew" "$tmp/badbin/brew"
cat >"$tmp/bin/omp" <<'OMP'
#!/bin/sh
[[ $1 == --version ]] && { echo 'omp/18.12.2'; exit 0; }
exit 0
OMP
chmod +x "$tmp/bin/omp"
# SKILLS_REPO is empty so the default run never touches the network.
seed_home() {
  mkdir -p "$1/.local/bin"
  [[ -e $1/AGENTS.md ]] || : >"$1/AGENTS.md"
}
run() { seed_home "$1"; HOME=$1 PATH=$tmp/bin:$PATH SKILLS_REPO="${SKILLS_REPO-}" "$boot" "${@:2}" 2>&1; }
new_home() { local h; h=$(mktemp -d "$tmp/h.XXXX"); echo "$h"; }
new_pack() { # new_pack <name>: a copy of the template under a lowercase folder name
  mkdir -p "$tmp/packs"; cp -R "$repo/work_template" "$tmp/packs/$1"; echo "$tmp/packs/$1"
}
# A stub skills repo whose scripts log what they saw, so ordering can be checked.
stub_sync() { # stub_sync <home>
  local s=$1/.skills/sync
  mkdir -p "$s" "$1/.skills/.git"
  cat >"$s/sync.py" <<PY
import os, sys
open("$1/sync.log", "a").write("sync " + " ".join(sys.argv[1:]) + " zshrc.d=" + str(sorted(os.listdir("$1/.zshrc.d")) if os.path.isdir("$1/.zshrc.d") else []) + "\n")
PY
  cat >"$s/mcp_sync.py" <<PY
import os, sys
open("$1/sync.log", "a").write("mcp " + " ".join(sys.argv[1:]) + " mcp.d=" + str(sorted(os.listdir("$1/.secrets/mcp.d")) if os.path.isdir("$1/.secrets/mcp.d") else []) + "\n")
PY
}

pk=$(new_pack acme-pack)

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
check "registry entry points at the pack" "$([[ $(readlink "$h/.config/bootstrap/packs.d/50-acme-pack") == "$pk" ]]; echo $?)"
check "shell fragment linked" "$([[ $(readlink "$h/.zshrc.d/50-acme-pack-example.zsh") == "$pk/shell/example.zsh" ]]; echo $?)"
check "secret names linked" "$([[ $(readlink "$h/.config/secrets/templates.d/50-acme-pack-work.env.example") == "$pk/secrets/work.env.example" ]]; echo $?)"
check "MCP drop-in linked" "$([[ $(readlink "$h/.secrets/mcp.d/50-acme-pack-mcp.example.json") == "$pk/mcp/mcp.example.json" ]]; echo $?)"
check "wezterm local.lua linked" "$([[ $(readlink "$h/.config/wezterm/local.lua") == "$pk/wezterm/local.lua" ]]; echo $?)"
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
out=$(HOME=$h3 PATH=$tmp/badbin:$PATH SKILLS_REPO= "$boot" --add-pack "$pk" 2>&1); rc=$?
check "a failing brew does not abort the run" "$([[ $rc -eq 0 && -L $h3/.zshrc.d/50-acme-pack-example.zsh ]]; echo $?)"
check "the pack's brew failure is reported" "$(grep -q '^WARN .*brew bundle failed for acme-pack' <<<"$out"; echo $?)"

# 5. Private skill definitions stay in the pack for native consumer reconciliation.
h=$(new_home); mkdir -p "$h/.skills"; git init -q "$h/.skills"
run "$h" --add-pack "$pk" >/dev/null; run "$h" >/dev/null
check "private skill is not linked into ~/.skills" "$([[ ! -L $h/.skills/example-skill ]]; echo $?)"
check "private skill does not modify git excludes" "$(! grep -q '^/example-skill$' "$h/.skills/.git/info/exclude" 2>/dev/null; echo $?)"
check "git does not see the link as untracked" "$([[ -z $(git -C "$h/.skills" status --porcelain) ]]; echo $?)"
ln -s "$pk/skills/example-skill" "$h/.skills/example-skill"
out=$(run "$h" 2>&1); rc=$?
check "legacy shared skill blocks setup pending native migration" "$([[ $rc -ne 0 ]] && grep -q 'native' <<<"$out"; echo $?)"
check "legacy shared skill is preserved until approved retirement" "$([[ -L $h/.skills/example-skill ]]; echo $?)"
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
mkdir -p "$h/.skills"; git init -q "$h/.skills"
run "$h" >/dev/null
check "an empty skills dir prunes nothing it did not make" "$(ls "$h/.skills" | wc -l | tr -d ' ' | grep -q '^0$'; echo $?)"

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

# 10. Skills layer: bootstrap clones first, then sync sees only shared definitions.
# The sync is a call-out, run last, and --audit/--dry-run keep it read-only.
src=$tmp/skills_src; mkdir -p "$src/sync"; git init -q "$src"
printf 'import os, sys\nopen(os.environ["HOME"] + "/sync.log", "a").write("sync " + " ".join(sys.argv[1:]) + " skills=" + ",".join(sorted(os.listdir(os.environ["HOME"] + "/.skills"))) + "\\n")\n' >"$src/sync/sync.py"
printf 'import os, sys\nopen(os.environ["HOME"] + "/sync.log", "a").write("mcp " + " ".join(sys.argv[1:]) + "\\n")\n' >"$src/sync/mcp_sync.py"
git -C "$src" add -A; git -C "$src" -c user.name=t -c user.email=t@t commit -qm init
h=$(new_home); pl=$(new_pack clone-pack)
mkdir -p "$h/.secrets"; echo '{}' >"$h/.secrets/mcp.json"
out=$(SKILLS_REPO=$src run "$h" --add-pack "$pl")
check "the skills repo is cloned on a fresh home" "$([[ -d $h/.skills/.git ]]; echo $?)"
check "the pack's skill stays outside the shared store" "$([[ ! -L $h/.skills/example-skill ]]; echo $?)"
check "sync.py sees only shared skills" "$(grep -q '^sync  skills=' "$h/sync.log" && ! grep -q 'example-skill' "$h/sync.log"; echo $?)"
check "native MCP bindings are not regenerated" "$(grep -q '^sync ' "$h/sync.log" && ! grep -q '^mcp ' "$h/sync.log"; echo $?)"
check "sync runs after the packs" "$([[ $(grep -n '^== pack' <<<"$out" | head -1 | cut -d: -f1) -lt $(grep -n '^== agent-sync' <<<"$out" | head -1 | cut -d: -f1) ]]; echo $?)"
: >"$h/sync.log"
SKILLS_REPO=$src run "$h" --dry-run >/dev/null
check "a dry run only audits skills" "$(grep -q '^sync --audit' "$h/sync.log" && ! grep -q '^mcp ' "$h/sync.log"; echo $?)"
: >"$h/sync.log"
run "$h" --no-sync >/dev/null
check "--no-sync skips the call-out" "$([[ ! -s $h/sync.log ]]; echo $?)"
rm "$h/.secrets/mcp.json"; : >"$h/sync.log"
out=$(run "$h")
check "no MCP master: sync.py runs, mcp_sync.py does not" "$(grep -q '^sync ' "$h/sync.log" && ! grep -q '^mcp ' "$h/sync.log"; echo $?)"
check "the missing master gets a one-line hint" "$(grep -q '^sync: no MCP master' <<<"$out"; echo $?)"
h5=$(new_home)
out=$(run "$h5")
check "no skills repo: the current sync target is named in the hint" "$(grep -Fq "$h5/.skills/sync/sync.py not found" <<<"$out"; echo $?)"

# 11. The pack.sh hook runs last, with its context, and gets --dry-run on a dry run.
h=$(new_home); ph=$(new_pack hook-pack)
printf '#!/usr/bin/env bash\necho "ctx $PACK_NAME $PACK_ORDER $PACK_DIR $BOOTSTRAP_DIR args=$*" >> "$HOME/hook.log"\n' >"$ph/pack.sh"; chmod +x "$ph/pack.sh"
run "$h" --add-pack "$ph" --order 33 >/dev/null
check "pack.sh gets its context" "$(grep -q "^ctx hook-pack 33 $ph $repo args=\$" "$h/hook.log"; echo $?)"
: >"$h/hook.log"
run "$h" --dry-run >/dev/null
check "pack.sh gets --dry-run on a dry run" "$(grep -q 'args=--dry-run$' "$h/hook.log"; echo $?)"

echo "LAYERS TEST: $pass passed, ${#failures[@]} failed"
for f in ${failures[@]+"${failures[@]}"}; do echo "  FAIL: $f"; done
[[ ${#failures[@]} -eq 0 ]]
