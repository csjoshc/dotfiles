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
  - Packs (`utils/lib/packs.sh`, `work_template/`) are the integration point for work-specific layering; base stays generic.
  - Third-party payload (plugin code, themes, plists) is never committed; Obsidian installs plugins by id.
  - Each tool keeps its own theme on purpose; the color says which tool is in front.
- **Resolved questions:**
  - Commit signing is off for this repo by design (`commit.gpgsign=false` in the repo and account config); do not propose enabling it.
  - WezTerm is the only Windows frontend; do not propose retiring WezTerm.
  - No wrapper CLI, no flag per setup step; a new tool is a Brewfile or `BOM.md` line.
- **Static analysis:** commits are blocked by pre-commit hooks (`gitleaks`, `ruff --fix`, `mypy`, `edit-check`, `coupling`, `shellcheck -S warning` for bash, `selene` for Lua). Run everything: `pre-commit run -a`. Enable per clone: `pre-commit install` (or `dt hooks`).
  Mechanical rules become hooks or lint config; judgement calls go here.
  Shellcheck runs at the warning tier; `.shellcheckrc` disables only the tests' `$(cmd; echo $?)` and `VAR= cmd` idioms (SC2319, SC1007); zsh files are excluded (shellcheck does not parse zsh).
  mypy runs with `check_untyped_defs`, so the bodies of unannotated functions are type-checked too.
  The ratchet (`edit-check`, `lib/tools/edit_check.py --staged`) holds changed lines to the stricter ruff rules in `[tool.edit_check]` in `pyproject.toml`; untouched lines are not held to them.
  The coupling check (`coupling`, `lib/tools/coupling.py --staged`) fails a staged change that puts two top-level folders on a loop they were not on: a new link where the folder read already reaches the reader. It fails a new loop between two files of one top-level folder the same way. It is judged against HEAD, and a reason on the line, `link-ok: <reason>`, lets it through.
  selene lints Lua against `selene.toml`, with the Lua 5.4 standard library in `lua54.yml`.
- **Clean-code tooling inventory:** `skills/controls/CONTROL_MAP.md` lists every hook, gate script and clean-code skill by the property it automates or enforces (decoupling, blast radius, testability), its language scope, and whether it blocks or only advises. A new hook or `lib/tools/` script needs its row in the same change: `tests/repo/control_map_test.py` fails until it has one.
- **Identifiers:** planning-system IDs (ticket and gate ids, ADR and AP labels, slice slugs) are local bookkeeping kept in `.agent-local/`: never in committed prose or code, commit subjects or bodies, or PR text.
  On GitHub refer to PR numbers only; `todo.py land` refuses a ticket commit that names one.
