# shellcheck shell=bash
SKILLS_REPO="${SKILLS_REPO-https://github.com/csjoshc/skills.git}"

wsl_layer_failure() { echo "FAIL     $*" >&2; INCOMPLETE=1; return 1; }

wsl_skills_setup() {
  local dir=$HOME/.skills top dirty
  [[ -n $SKILLS_REPO ]] || return 0
  if [[ ! -e $dir && ! -L $dir ]]; then
    run git clone "$SKILLS_REPO" "$dir" || { wsl_layer_failure 'skills clone failed'; return 1; }
    return 0
  fi
  top=$(git -C "$dir" rev-parse --show-toplevel 2>/dev/null) || top=''
  [[ -n $top && $top == "$(cd "$dir" 2>/dev/null && pwd -P)" ]] || {
    wsl_layer_failure 'skills is not a Git checkout; preserved'; return 1;
  }
  dirty=$(git -C "$dir" status --porcelain --untracked-files=all) || { wsl_layer_failure 'cannot inspect skills checkout'; return 1; }
  if [[ -n $dirty ]]; then echo 'skills: local changes; update skipped, edits preserved'; return 0; fi
  if ! git -C "$dir" symbolic-ref -q HEAD >/dev/null || ! git -C "$dir" rev-parse --verify '@{upstream}' >/dev/null 2>&1; then
    wsl_layer_failure 'skills needs a branch with an upstream; preserved'; return 1
  fi
  run git -C "$dir" pull --ff-only --no-rebase || { wsl_layer_failure 'skills fast-forward failed; preserved'; return 1; }
}

wsl_mcp_seed() {
  local sync=$HOME/.skills/sync master=$HOME/.secrets/mcp.json template
  if [[ ! -e $master && ! -L $master ]]; then
    template=$sync/references/mcp.example.json
    [[ -f $template ]] || { echo 'sync: MCP master and template missing; skipped'; return 0; }
    if ((DRY)); then echo "[dry-run] create $master (empty mcpServers, private modes)"; return 0; fi
    if ! python3 - "$template" "$master" <<'PY'
import json, os, sys
from pathlib import Path
template, master = map(Path, sys.argv[1:])
data = json.loads(template.read_text())
examples = data.pop('mcpServers')
for server in examples.values():
    server['enabled'] = False
data['_exampleServers'] = examples
data['mcpServers'] = {}
os.umask(0o077)
master.parent.mkdir(parents=True, exist_ok=True)
master.parent.chmod(0o700)
with master.open('x') as stream:
    json.dump(data, stream, indent=2)
    stream.write('\n')
PY
    then wsl_layer_failure 'cannot create private MCP starter'; return 1; fi
  fi
  [[ -f $master ]] || { wsl_layer_failure 'MCP master is not a regular config'; return 1; }
}

wsl_agent_sync() {
  local sync=$HOME/.skills/sync
  local args=()
  ((SYNC)) || { echo 'sync: skipped (--no-sync)'; return 0; }
  if [[ ! -f $sync/sync.py ]]; then
    if [[ -z $SKILLS_REPO ]] || { ((DRY)) && [[ ! -e $HOME/.skills ]]; }; then
      echo 'sync: skills checkout missing'; return 0
    fi
    wsl_layer_failure 'sync.py missing'; return 1
  fi
  ((!DRY)) || args=(--audit)
  python3 "$sync/sync.py" "${args[@]}" || { wsl_layer_failure 'sync.py failed'; return 1; }
  wsl_mcp_seed || return 1
  echo "MCP bindings: reconcile native entries using docs/operations.md#secrets; no automatic rewrite"
}

# The shared helper uses BSD stat. Scope the compatibility function to a subshell.
wsl_secrets_setup() (
  stat() {
    if [[ ${1:-} == -f && ${2:-} == %Lp ]]; then shift 2; command stat -c %a -- "$@";
    else command stat "$@"; fi
  }
  secrets_setup
)

wsl_agent_hooks() {
  ((HOOKS)) || return 0
  if ! python3 "$REPO/lib/claude_hooks.py" "$HOME/.claude/settings.json" "$HOME/.local/bin/bootstrap-notify" \
    "$STAMP" "$DRY" UserPromptSubmit=processing PermissionRequest=waiting Notification=waiting \
    Stop=done StopFailure=waiting PostToolBatch=processing
  then wsl_layer_failure 'Claude hook merge failed; settings preserved'; return 1; fi
  if ((DRY)); then
    echo '[dry-run] install local Claude interruption-status mod when supported'
  else
    python3 "$REPO/wsl/claude-status/install.py" || {
      wsl_layer_failure 'Claude interruption-status mod install failed'; return 1;
    }
  fi
  python3 "$REPO/wsl/codex_hooks.py" "${CODEX_HOME:-$HOME/.codex}/hooks.json" \
    "$REPO/wsl/codex_notify.py" "$STAMP" "$DRY" || {
      wsl_layer_failure 'Codex hook merge failed'; return 1;
    }
}

wsl_git_hooks() {
  local dir
  ((GITHOOKS)) || return 0
  command -v pre-commit >/dev/null || { wsl_layer_failure 'pre-commit is required for --git-hooks'; return 1; }
  command -v gitleaks >/dev/null && gitleaks version >/dev/null || {
    wsl_layer_failure 'working Linux gitleaks is required for --git-hooks'; return 1;
  }
  for dir in "$REPO" "$HOME/.skills"; do
    [[ -e $dir/.git && -f $dir/.pre-commit-config.yaml ]] || continue
    if ((DRY)); then echo "[dry-run] pre-commit install in $dir";
    elif ! (cd "$dir" && pre-commit install); then wsl_layer_failure "pre-commit install failed in $dir"; return 1; fi
  done
}
