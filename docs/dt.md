# dt cli script

Run `dt` after `git pull` in macOS or WSL.
In native Windows PowerShell, run `python -B tools/dt.py` from the primary checkout.
Pass `--json` for machine-readable output.
It lists each component as `ok`, `changed`, `unknown`, `drift`, `pending-activation` or `skip`, with the reason and how the change becomes live.
`dt up [<id>...]` applies what changed and records it in `~/.local/state/dotfiles/applied.json` only after the component's own check passes.
Restarting a live service is never automatic: `up` leaves it `pending-activation` with a hint, and `dt up --activate <id>` records that you did it.
A component with `risk: ask` needs explicit `--yes <id>`.
`dt lint` fails when a tracked file belongs to no component, which is how a new directory cannot go unnoticed.
The manifest is `components.json`; one component is one set of owned paths plus the check, apply and activation for them.
`vscode` and `obsidian` are notify-only: a change shows up as `pending-activation` with the migration hint, and `dt` writes nothing there.
Windows and WSL each use a ledger under their own home.
A missing ledger shows the components as `unknown`.
The native Windows planner checks host and WSL setup and can apply WezTerm configuration.
Use WSL `dt` for Linux runtime and agent configuration.
The `harness` (Mac) and `wsl-harness` components check managed registrations and defaults through `harness/apply.py --check`.
These checks do not launch agents or verify effective execution.
On drift, use `dt up harness` or `dt up wsl-harness`; `harness/apply.py` remains the only writer of managed registrations.
The `herdr-reviewr` component (Mac) is report only: it skips a machine without the reviewr plugin and prints the pinned reinstall command for an off-pin one, which `dt up` never runs because it is a networked third-party build.
Claude and OMP include pack-declared profiles; select an OMP profile with `OMP_PROFILE` or `omp --profile <name>`.
See [OMP profiles](#omp-profiles) for supported directories and profile selection.
Run `python3 -B ~/dotfiles/harness/<harness>_probe.py` separately for isolated CLI runtime evidence, where `<harness>` is `codex`, `claude`, `omp` or `opencode`.
It uses the installed CLI, a local scripted model, a disposable Git repository and a fresh profile containing only managed guards.
The probe excludes inherited credentials, user hooks, extensions, MCP servers, named-profile settings and remote or custom config sources.
It checks an allowed shell command and separate merge-gate and cc-safety-net denials.
This proves isolated CLI routing; it does not verify the effective user profile, Codex hook trust, system policy, model credentials or executable health during status.
Codex trust is granted only inside the disposable probe profile; use `/hooks` in the real Codex profile to review its trust.
These checks cover CLI shell tools, not Desktop, nested code-mode calls, MCP tools or Devin.
Native Windows guard integrations remain unsupported; use WSL agents and run `dt` there.
The Windows host adapter runs the WSL `dt` planner and native owner checks; it never calls setup scripts.
Its component permits 120 seconds for the nested checks; `DT_CHECK_TIMEOUT` overrides component timeouts.
Run apply operations from the primary checkout.
A moved or recloned checkout needs `dt up --adopt-repo` once.
`./bootstrap.sh --git-hooks` and `./bootstrap-wsl.sh --git-hooks` opt into a read-only `post-merge` and `post-rewrite` report.
Run Git in the environment that installed the shared checkout's pre-commit hook.
`dt` preserves the non-failing `secrets:` advice for missing or empty declared names; no values are printed.
Status reads literal assignments without sourcing env files; shell expressions are reported as unverified.
Bootstrap status flags are retired on all platforms; use `dt` or `python -B tools/dt.py`.
