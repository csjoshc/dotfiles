# Dotfiles

Mac machine setup: install shared tools and apply this repo's shell, Git, terminal, editor, and agent defaults.
Run it once from this checkout on a new machine.
After that every command is `dt`: `dt up` applies committed setup changes and `dt setup` reruns the whole script.

```sh
./bootstrap.sh --dry-run
./bootstrap.sh
```

The script is safe to rerun: it adds Homebrew packages, links shared configuration, copies VS Code defaults only when missing, and moves conflicting files aside as `*.pre-bootstrap.<timestamp>` instead of deleting them.
Run `dt` to inspect links and registered packs.

## Why it is structured this way

- Shared defaults live here and are linked into place, so edits to linked files take effect on this machine immediately and can be reviewed in Git.
- Personal and employer-specific setup belongs in a private pack, registered with `dt pack add <dir>`. Packs plug into ordered install phases, keeping private names and configuration out of this public repo.
- Secrets stay in local files with restricted permissions. The repo tracks no values or names; create a store with `secrets edit work` and see `docs/secrets-summary.md`.
  When native credential lookup is unavailable, the small `~/dotfiles/skills/shared/credential_exec.py` CLI provides one tested launch boundary instead of repeated wrappers that expose the whole store.
  It handles credential delivery only; setup and permissions remain [consumer-specific reconciliation](docs/secrets-summary.md), not another configuration framework.
- Setup runs in layers: base tools and links, skills, private packs, then agent sync. Later layers can build on earlier ones without making the shared bootstrap depend on private repositories.
- OMP is installed when missing (latest release); its config defaults are listed in `BOM.md`. Agent config keys (notify hooks, merge gate, secret-store deny) are applied by `harness/apply.py`; `dt hooks` separately installs commit hooks.

`bootstrap.sh` sets up macOS; `bootstrap.ps1` sets up Windows and runs `bootstrap-wsl.sh` inside WSL.
iTerm2 is the default Mac terminal; pass `--wezterm` to also install WezTerm.
Windows uses WezTerm over WSL; WezTerm translates the Mac shortcuts for Windows.

## More detail

[Docs index](docs/overview.md) links every topic page: setup, `dt`, agents, hooks and guards, terminals, packs, secrets, VS Code, Windows and decisions.
[Pack template](work_template/README.md) documents the layout and contract for a private pack.
[WezTerm API gotchas](wezterm/docs/api-gotchas.md) records constraints to check before changing its Lua config.
