#!/usr/bin/env bash
# Checks that <primary>/.agent-local/notes is a symlink to an existing vault folder, where
# <primary> is the main worktree of <checkout>, or <checkout> itself outside git.
# Obsidian indexes only real files, so a real directory there is a silent second copy
# (see BOM.md#obsidian and skills/onboard step 0h). Exit codes: 0 ok, 1 missing (or its primary is),
# 2 real directory, 3 dangling or not a directory, 4 WSL link into the Linux filesystem.
set -u
# Inherited from a hook or alias, these would make git -C answer for another repository.
unset GIT_DIR GIT_WORK_TREE

quiet=0
if [[ ${1:-} == -q ]]; then quiet=1; shift; fi
checkout=${1:-$PWD}
# Worktrees resolve through the primary: no worktree tool seeds the link (treehouse writes a file).
first=$(git -C "$checkout" worktree list --porcelain 2>/dev/null | sed '/^$/q')
if [[ $first == "worktree "* && $first != *$'\n'bare* ]]; then
  checkout=${first%%$'\n'*}
  checkout=${checkout#worktree }
elif [[ -z $first ]]; then
  # git refuses a linked worktree whose primary is gone; without this the worktree's own link is checked.
  top=$checkout
  until [[ -e $top/.git || $top == / || $top == . ]]; do top=$(dirname -- "$top"); done
  gitdir=
  [[ -f $top/.git ]] && gitdir=$(sed -n 's/^gitdir: //p' "$top/.git")
  if [[ -n $gitdir && ! -e $gitdir ]]; then
    # <primary>/.git/worktrees/<name>, or <repo>.git/worktrees/<name> for a bare primary.
    primary=${gitdir%/worktrees/*}
    echo "notes-store: primary checkout ${primary%/.git} is missing (the worktree $top points at it); restore it, or run git worktree repair in it if it moved" >&2
    exit 1
  fi
fi
link=$checkout/.agent-local/notes

if [[ ! -e $link && ! -L $link ]]; then
  echo "notes-store: $link is missing; create it: ln -s <vault>/$(basename -- "$checkout") $link" >&2
  exit 1
fi
if [[ ! -L $link ]]; then
  echo "notes-store: $link is a real directory or file; compare it with the vault before replacing it" >&2
  exit 2
fi
target=$(readlink -f -- "$link" 2>/dev/null) || target=
if [[ -z $target || ! -d $target ]]; then
  echo "notes-store: $link points at ${target:-$(readlink -- "$link")}, which is not a directory; recreate it against the vault folder" >&2
  exit 3
fi
# Obsidian runs on Windows and cannot index a WSL-home vault, so the link has to reach /mnt.
if [[ -n ${WSL_DISTRO_NAME:-} && $target != /mnt/* ]]; then
  echo "notes-store: $target is on the Linux filesystem; Obsidian on Windows cannot index it, so keep the vault on the Windows side and link /mnt/c/... instead" >&2
  exit 4
fi
((quiet)) || echo "$target"
