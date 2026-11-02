# Dotfiles

Mac machine setup: install shared tools and apply this repo's shell, Git, terminal, editor, and agent defaults.
Run it from this checkout on a new machine, then rerun it to apply committed setup changes.

```sh
./bootstrap.sh --dry-run
./bootstrap.sh
```

The script is safe to rerun: it adds Homebrew packages, links shared configuration, copies VS Code defaults only when missing, and moves conflicting files aside as `*.pre-bootstrap.<timestamp>` instead of deleting them.
Check `./bootstrap.sh --status` to inspect links and registered packs.

## Why it is structured this way

- Shared defaults live here and are linked into place, so edits to linked files take effect on this machine immediately and can be reviewed in Git.
- Personal and employer-specific setup belongs in a private pack, registered with `./bootstrap.sh --add-pack <dir>`. Packs plug into ordered install phases, keeping private names and configuration out of this public repo.
- Secrets stay in local files with restricted permissions. The repo tracks variable names and examples, never values; initialize them with `./bootstrap.sh --secrets`.
  When native credential lookup is unavailable, the small `~/dotfiles/skills/shared/credential_exec.py` CLI provides one tested launch boundary instead of repeated wrappers that expose the whole store.
  It handles credential delivery only; setup and permissions remain [consumer-specific reconciliation](docs/operations.md#secrets), not another configuration framework.
- Setup runs in layers: base tools and links, skills, private packs, then agent sync. Later layers can build on earlier ones without making the shared bootstrap depend on private repositories.
- OMP is installed when missing (latest release); its config defaults are listed in `BOM.md`. Agent config keys (notify hooks, merge gate, secret-store deny) are applied by `harness/apply.py`; `--git-hooks` separately opts into installing commit hooks.

`bootstrap.sh` is the macOS installer; on Windows, `bootstrap.ps1` sets up the native host and runs `bootstrap-wsl.sh` inside WSL. iTerm2 is the default Mac terminal; pass `--wezterm` to also install WezTerm. WezTerm stays maintained as the Windows terminal: iTerm2 is Mac only, and the WezTerm config translates every shortcut for Windows.

## More detail

[Operations guide](docs/operations.md) covers packs, secrets, agent notifications, WezTerm shortcuts, and troubleshooting.
[Pack template](work_template/README.md) documents the layout and contract for a private pack.
[WezTerm API gotchas](wezterm/docs/api-gotchas.md) records constraints to check before changing its Lua config.
