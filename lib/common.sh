# shellcheck shell=bash
# Helpers shared by bootstrap.sh and lib/*.sh. Source it; it only defines functions.
# The caller sets DRY (0 or 1) and STAMP first.

run() {
  if (( DRY )); then echo "[dry-run] $*"; else "$@"; fi
}

# link_to <absolute source> <destination> <backup|skip>
# backup: this repo owns the destination, so a real file is moved aside.
# skip:   a pack never replaces what it did not create, so it reports and leaves it.
link_to() {
  local src=$1 dst=$2 policy=$3
  if [[ -L $dst && "$(readlink "$dst")" == "$src" ]]; then
    echo "ok       $dst"
    return
  fi
  if [[ -e $dst || -L $dst ]]; then
    if [[ $policy == skip ]]; then
      echo "SKIP     $dst exists and is not a link to $src; fix it by hand"
      return
    fi
    run mkdir -p "$(dirname "$dst")"
    echo "backup   $dst -> $dst.pre-bootstrap.$STAMP"
    run mv "$dst" "$dst.pre-bootstrap.$STAMP"
  else
    run mkdir -p "$(dirname "$dst")"
  fi
  echo "link     $dst -> $src"
  run ln -s "$src" "$dst"
}
