#!/usr/bin/env bash
# Fill only missing approved defaults without replacing profile choices.
set -euo pipefail

DEFAULT_MODEL=anthropic/claude-sonnet-5-5
DEFAULT_THINKING=high
DEFAULT_APPROVAL=yolo
CONFIG_FILE=${OMP_CONFIG_FILE:-$HOME/.omp/agent/config.yml}
if [[ -n ${OMP_BIN:-} ]]; then
  : # Tests and embedders may supply an explicit executable.
elif [[ -x $HOME/.local/bin/omp ]]; then
  OMP_BIN=$HOME/.local/bin/omp
else
  OMP_BIN=$(command -v omp || true)
fi
DRY_RUN=0
[[ ${1:-} == --dry-run ]] && DRY_RUN=1
[[ $# -le 1 && ( $# -eq 0 || $1 == --dry-run ) ]] || { echo 'usage: omp-defaults.sh [--dry-run]' >&2; exit 2; }

if [[ -e $CONFIG_FILE ]]; then
  if ! command -v yq >/dev/null 2>&1; then
    echo 'FAIL     OMP defaults not applied: yq is required to preserve existing profile values' >&2
    exit 1
  fi
  if ! yq '.' "$CONFIG_FILE" >/dev/null; then
    echo "FAIL     OMP defaults not applied: could not parse $CONFIG_FILE" >&2
    exit 1
  fi
else
  FRESH_PROFILE=1
  if (( DRY_RUN )); then
    echo "[dry-run] would seed OMP defaults in $CONFIG_FILE"
    exit 0
  fi
  mkdir -p "$(dirname "$CONFIG_FILE")"
fi

WROTE=()
set_default_if_missing() {
  local expression=$1 key=$2 value=$3
  if [[ ${FRESH_PROFILE:-0} != 1 ]] && yq -e "$expression" "$CONFIG_FILE" >/dev/null 2>&1; then
    return
  fi
  if (( DRY_RUN )); then
    echo "[dry-run] would set $key=$value"
    WROTE+=("$key=$value")
    return
  fi
  if [[ -z $OMP_BIN || ! -x $OMP_BIN ]]; then
    echo 'FAIL     OMP defaults not applied: OMP binary is missing' >&2
    return 1
  fi
  local version
  version=$("$OMP_BIN" --version 2>/dev/null | head -1 || true)
  local major minor patch
  if [[ ! $version =~ ^omp/([0-9]+\.[0-9]+\.[0-9]+)$ ]]; then
    echo "FAIL     OMP defaults not applied: requires omp/18.12.2 or newer, got ${version:-no version}" >&2
    return 1
  fi
  IFS=. read -r major minor patch <<< "${BASH_REMATCH[1]}"
  if ! awk -v major="$major" -v minor="$minor" -v patch="$patch" \
    'BEGIN { exit !(major > 18 || (major == 18 && (minor > 12 || (minor == 12 && patch >= 2)))) }'; then
    echo "FAIL     OMP defaults not applied: requires omp/18.12.2 or newer, got ${version:-no version}" >&2
    return 1
  fi
  if [[ $key == modelRoles.default ]]; then
    local roles merged
    if [[ ${FRESH_PROFILE:-0} == 1 ]]; then
      roles='{}'
    else
      roles=$(yq -o=json '.modelRoles // {}' "$CONFIG_FILE" 2>/dev/null || echo '{}')
    fi
    merged=$(jq -c --arg model "$value" '. + {default: $model}' <<<"$roles")
    "$OMP_BIN" config set modelRoles "$merged"
  else
    "$OMP_BIN" config set "$key" "$value"
  fi
  WROTE+=("$key=$value")
}

set_default_if_missing 'has("modelRoles") and (.modelRoles | has("default"))' modelRoles.default "$DEFAULT_MODEL"
set_default_if_missing 'has("defaultThinkingLevel")' defaultThinkingLevel "$DEFAULT_THINKING"
set_default_if_missing '(.tools // {}) | has("approvalMode")' tools.approvalMode "$DEFAULT_APPROVAL"
set_default_if_missing '(.startup // {}) | has("quiet")' startup.quiet true
if (( ${#WROTE[@]} == 0 )); then
  echo "OMP defaults: nothing missing in $CONFIG_FILE"
elif (( ! DRY_RUN )); then
  echo "OMP defaults: set ${WROTE[*]}"
fi
