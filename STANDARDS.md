# Project Standards (index)

Use the [shared standards index](skills/STANDARDS.md) for topic routing and decision guidance.
The project decisions below override shared standards.

## Project-Specific Additions

### bootstrap - Added 2026-10-22

- **Stack:** bash, Lua and Python; no distributable Python package.
  `pyproject.toml` declares project metadata, pytest/xdist development dependencies, uv settings, pytest configuration, ruff and mypy.
  No setup-step tests: tests cover runtime code (`wezterm/lib`, `iterm2/agent.py`, `warp/lib`, `notify.sh`, the opencode plugin). Setup facts live in `BOM.md`.
- **Architecture decisions:**
  - iTerm2 and WezTerm are interchangeable; a behavior change lands in both halves or is recorded as a gap in `PARITY.md`.
  - Warp is opt-in on Mac and best effort: a behavior change updates `warp/lib/warp_config.py` or names the Warp gap; the binding reference rejects a behavior with neither.
  - Packs (`lib/packs.sh`, `work_template/`) are the integration point for work-specific layering; base stays generic.
  - Third-party payload (plugin code, themes, plists) is never committed; Obsidian installs plugins by id.
  - Each tool keeps its own theme on purpose; the color says which tool is in front.
- **Resolved questions:**
  - Commit signing is off for this repo by design (`commit.gpgsign=false` in the repo and account config); do not propose enabling it.
  - Windows supports Windows Terminal and WezTerm; do not propose retiring WezTerm.
  - No wrapper CLI, no flag per setup step; a new tool is a Brewfile or `BOM.md` line.
- **Static analysis:** commits are blocked by pre-commit hooks (`gitleaks`, `ruff --fix`, `mypy`, `shellcheck -S error` for bash). Run everything: `pre-commit run -a`. Enable per clone: `pre-commit install` (or `./bootstrap.sh --git-hooks`).
  Mechanical rules become hooks or lint config; judgement calls go here.
  Shellcheck runs at the error tier because the warning tier flags the tests' `$(cmd; echo $?)` and `VAR= cmd` idioms; zsh files are excluded (shellcheck does not parse zsh).
- **Identifiers:** planning-system IDs (ticket numbers, ADR labels, slice slugs) belong in commit messages and PR threads, never in committed prose or code.
