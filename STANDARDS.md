# Project Standards (index)

Resolve architecture questions here before blocking on a human.
This file is an index. Read only the topic file you need.
Global topic files live in `~/dotfiles/skills/standards/`; project decisions are below and win on conflict.

## How to use

**Agents:** before blocking on an assumption or open question:

1. Find the topic below and read that file.
2. If it answers the question, apply it and proceed.
3. If not, block for human clarification, then propose an addition.

**Humans:** when an agent blocks on a question you already decided, add the decision to the topic file (or to Project-Specific Additions below) and tell the agent to re-check.

## Topics

| Topic | Read when | File |
|---|---|---|
| Blocker detection, ticket review, template | Reviewing a ticket before marking it READY | `~/dotfiles/skills/standards/PRE_FLIGHT.md` |
| Block vs. proceed, assumption tiers | Unsure whether to ask or assume | `~/dotfiles/skills/standards/DECISIONS.md` |
| API, auth, data, testing, structure, file size, errors | Designing or placing code | `~/dotfiles/skills/standards/ARCHITECTURE.md` |
| Layer ownership (domain, service, application, infra) | Deciding where logic belongs | `~/dotfiles/skills/standards/LAYERS.md` |
| Security checklist, subprocess rules | Before implementing any feature | `~/dotfiles/skills/standards/SECURITY.md` |
| Performance budgets, cleanup | Setting or checking targets | `~/dotfiles/skills/standards/PERFORMANCE.md` |
| Docstrings and comment format | Writing or reviewing docs in code | `~/dotfiles/skills/standards/DOCSTRINGS.md` |
| Previously answered questions | Before asking the human | `~/dotfiles/skills/standards/RESOLVED.md` |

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

## Maintenance

Update the topic file when a human clarifies a blocking question, an architecture decision is made, a reusable security pattern appears, or a performance issue needs prevention.
Review every 3 months or when onboarding to a very different project.
