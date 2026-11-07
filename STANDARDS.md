# Project Standards (index)

Use the [shared standards index](skills/STANDARDS.md) for topic routing and decision guidance.
The project decisions below override shared standards.

## Project-Specific Additions

### bootstrap - Added 2026-10-22

- **Stack:** bash, Lua and Python; no distributable Python package.
  `pyproject.toml` declares project metadata, pytest/xdist development dependencies, uv settings, pytest configuration, ruff and mypy.
  No setup-step tests: tests cover runtime code (`wezterm/lib`, `iterm2/agent.py`, `notify.sh`, the opencode plugin). Setup facts live in `BOM.md`.
- **Architecture decisions:**
  - iTerm2 and WezTerm are interchangeable; a behavior change lands in both halves or is recorded as a gap in `PARITY.md`.
  - Packs (`lib/packs.sh`, `work_template/`) are the integration point for work-specific layering; base stays generic.
  - Third-party payload (plugin code, themes, plists) is never committed; Obsidian installs plugins by id.
  - Each tool keeps its own theme on purpose; the color says which tool is in front.
- **Resolved questions:**
  - Commit signing is off for this repo by design (`commit.gpgsign=false` in the repo and account config); do not propose enabling it.
  - Windows manages WezTerm as its only terminal frontend (Herdr default, tmux/native backups); do not re-add Windows Terminal without an explicit decision.
  - No wrapper CLI, no flag per setup step; a new tool is a Brewfile or `BOM.md` line.
- **Static analysis:** commits are blocked by pre-commit hooks (`gitleaks`, `ruff --fix`, `mypy`, `edit-check`, `shellcheck -S warning` for bash, `selene` for Lua). Run everything: `pre-commit run -a`. Enable per clone: `pre-commit install` (or `./bootstrap.sh --git-hooks`).
  Mechanical rules become hooks or lint config; judgement calls go here.
  Shellcheck runs at the warning tier; `.shellcheckrc` disables only the tests' `$(cmd; echo $?)` and `VAR= cmd` idioms (SC2319, SC1007); zsh files are excluded (shellcheck does not parse zsh).
  mypy runs with `check_untyped_defs`, so the bodies of unannotated functions are type-checked too.
  The ratchet (`edit-check`, `skills/hooks/edit_check.py --staged`) holds changed lines to the stricter ruff rules in `[tool.edit_check]` in `pyproject.toml`; untouched lines are not held to them.
  selene lints Lua against `selene.toml`, with the Lua 5.4 standard library in `lua54.yml`.
- **Identifiers:** planning-system IDs (ticket numbers, ADR labels, slice slugs) belong in commit messages and PR threads, never in committed prose or code.
