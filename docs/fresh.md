---
tags: [fresh, editor]
---
# fresh

fresh is the terminal editor this repo configures; `BOM.md` lists its install and links.

## Config

`fresh/` is linked into `~/.config/fresh` by `bootstrap.sh` and `bootstrap-wsl.sh`.
The config therefore applies from any directory, not only inside this repo.
The "dotfiles" strings in `fresh/init.ts` name a state directory (`$XDG_STATE_HOME/dotfiles/appearance`), not a repo path.

## One daemon per directory

A plain `fresh` starts or attaches to the daemon for its working directory.
A second `fresh` in the same directory therefore shows the same session.
List the daemons with:

```sh
fresh --cmd daemon list
```

## An independent instance

Pick one of three, depending on what should be shared:

```sh
fresh --simple FILE
```

This opens only what is named, with no session restored or saved and no daemon.

```sh
fresh --no-restore
```

This skips restoring the previous workspace; hot-exit content (unsaved files) is still restored.

```sh
fresh --cmd daemon new NAME
fresh -a NAME
```

This starts a named daemon, then attaches to it.
`fresh --cmd daemon kill NAME` ends it.

## Shortcuts

fresh uses Ctrl chords for copy, paste and the rest on Mac.
The Cmd chords never reach it, because the terminals bind them; the gap and its cause are a row in [PARITY.md](../PARITY.md).
Terminal shortcuts are in the [keybindings index](../utils/tools/generated/terminal-bindings/index.md), and the editing ones in [editing](../utils/tools/generated/terminal-bindings/editing.md).
Cmd+Shift+click on a file path opens it in fresh beside the pane; see the Herdr section of [PARITY.md](../PARITY.md).

## Known issue

A linked notes folder and the dotfiles repo sharing one session collided once.
That was not reproduced, and no cause is known.
