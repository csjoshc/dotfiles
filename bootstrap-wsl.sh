#!/usr/bin/env bash
# Linux-first Ubuntu WSL2 setup behind the native WezTerm frontend.
set -euo pipefail
DRY=0 HOOKS=0 GITHOOKS=0 SYNC=1 INCOMPLETE=0
NO_PACKAGES=0 ACTION='' VALUE='' ORDER=50 UPDATE=0
usage() { printf '%s\n' 'usage: bootstrap-wsl.sh [--dry-run] [--no-packages] [--no-sync] [--git-hooks] [--agent-hooks]' '       [--add-pack DIR [--order NN]] | --secrets | --remove-pack NAME' '       --add-vault DIR [--update] | --capture-vault DIR | --remove-vault DIR' 'Status: run dt'; }
bad() { printf '%s\n' "$*" >&2; usage >&2; exit 2; }
operations=0 order_set=0 update_set=0
while (($#)); do
  # shellcheck disable=SC2034  # DRY is read by utils/lib/common.sh and wsl/lib/packages.sh
  case $1 in
    --dry-run) DRY=1 ;;
    --no-packages) NO_PACKAGES=1 ;;
    --no-sync) SYNC=0 ;;
    --git-hooks) GITHOOKS=1 ;;
    --agent-hooks) HOOKS=1 ;;
    --secrets) ACTION=${1#--}; operations=$((operations+1)) ;;
    --add-pack|--remove-pack|--add-vault|--capture-vault|--remove-vault)
      (($# >= 2)) && [[ -n $2 && $2 != --* ]] || bad "$1 requires a value"
      ACTION=${1#--}; VALUE=$2; operations=$((operations+1)); shift ;;
    --order) (($# >= 2)) || bad '--order requires NN'; ORDER=$2; order_set=1; shift ;;
    --update) UPDATE=1; update_set=1 ;;
    --help|-h) usage; exit 0 ;;
    *) bad "unknown option: $1" ;;
  esac
  shift
done
((operations <= 1)) || bad 'configuration operations must run separately'
[[ $ORDER =~ ^[0-9]{2}$ ]] || bad '--order requires two digits'
((!order_set)) || [[ $ACTION == add-pack ]] || bad '--order only goes with --add-pack'
((!update_set)) || [[ $ACTION == add-vault ]] || bad '--update only goes with --add-vault'
if [[ -n $ACTION && $ACTION != add-pack ]]; then
  (( !HOOKS && !GITHOOKS && SYNC && !NO_PACKAGES )) || bad 'standalone operations cannot be combined with setup flags'
fi
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# shellcheck disable=SC2034  # read by utils/lib/common.sh
STAMP=$(date +%Y%m%d-%H%M%S)
. "$REPO/wsl/lib/packages.sh"
wsl_platform
if [[ -z $ACTION || $ACTION == add-pack ]]; then
  ((NO_PACKAGES)) || wsl_install_packages
fi
[[ -f $REPO/wsl/lib/config.sh ]] || { echo 'WSL configuration module missing; checkout the complete bootstrap repository' >&2; exit 1; }
. "$REPO/wsl/lib/config.sh"
if [[ -n $ACTION ]]; then wsl_config_action "$ACTION" "$VALUE" "$ORDER" "$UPDATE"; fi
if [[ -z $ACTION || $ACTION == add-pack ]]; then wsl_configure; fi
((INCOMPLETE == 0))
