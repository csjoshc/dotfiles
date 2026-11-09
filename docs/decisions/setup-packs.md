---
tags: [decisions, setup, packs]
---
# Decisions: setup and packs

## DRY-009 - No version pins or download scripts for Homebrew tools (2026-11-01)

A pin needing a PR per bump is the wrong tool.
OMP not pinned either - 18.15.0 ran gateway profile, model routing and merge gate unchanged after claiming newer changed the profile format.
`bootstrap.sh` installs latest when missing; `omp update` moves it.

## DRY-010 - One-time setup gets no wrapper CLI (2026-10-27)

Once reconciling after a pull recurs (`dt` owns it), the "one-time" premise died.
Facts go in `BOM.md`; the agent handles stale state.
A platform adapter may mirror bootstrap's flags to bridge OS boundaries; `dt` is now the entrance.

## DRY-015 - Packs stay permanent (2026-10-22)

`lib/packs.sh` and `work_template/` are Helm-chart-style integration for work-specific layering.
Base is generic, packs graft on.

## DRY-017 - `secrets/` stays beside `work_template/secrets/` (2026-11-09)

`secrets/*.env.example` is the base template that `lib/secrets.sh` reads in place from the repo, while `work_template/secrets/*.example` is a pack overlay that `lib/packs.sh` links into `~/.config/secrets/templates.d`; they have different owners and consumers, so merging would make the base name a pack.

Rejected: one merged folder; base is generic and packs graft on, so a merged folder would make the base name a pack.


*See also: [decisions index](../decisions.md)*
