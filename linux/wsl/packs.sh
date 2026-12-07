# shellcheck shell=bash
# Compatibility import for existing WSL pack callers; Linux owns the implementation.
. "${BASH_SOURCE[0]%/*}/../../lib/platform/packs.sh"  # link-ok: base package owns the platform library
