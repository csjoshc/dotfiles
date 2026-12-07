# shellcheck shell=bash
# Shared Linux packs: all links and registrations belong to the Linux HOME.  link-ok: the shared packs machinery stays in utils until its dispatch paths are caller-named
# shellcheck disable=SC2034  # PACK_PLATFORM is read by utils/lib/packs.sh.
PACK_PLATFORM=linux
if [[ -z ${PACKS_LIB-} ]]; then echo "lib/platform/packs.sh: PACKS_LIB is not set (the caller names the shared packs library)" >&2; return 1; fi
# shellcheck disable=SC1090  # the caller names the shared packs library
. "$PACKS_LIB"
