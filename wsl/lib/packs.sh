# shellcheck shell=bash
# Linux pack adapter: the registry and every generated link belong in the Linux HOME.
# Packs use packages.linux and pack.linux.sh here; the rest is the shared lib/packs.sh.
# shellcheck disable=SC2034 # read by lib/packs.sh
PACK_PLATFORM=linux
. "${BASH_SOURCE[0]%/*}/../../lib/packs.sh"
