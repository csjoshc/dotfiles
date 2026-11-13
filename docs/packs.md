---
tags: [packs, layers]
---
# Packs

A pack is a private repository that plugs into the [bootstrap layers](./layers.md#bootstrap-phases).
The dotfiles repo is the generic base; packs graft on.

## Pack rules

`harness/repo_mcp.py` writes project-scoped MCP definitions inside repos registered with `dt repo add`.
It never writes native consumer config files (`BOM.md#apps`).
Layout, registration ordering, secret precedence and `SKIP` rules are in `work_template/README.md`.

## Shell banding

`~/.zshrc.d` files load by number:

| Range | Owner |
|---|---|
| `00-49` | your own machine files |
| `50-89` | packs |
| `90+` | load last (highlighting plugins must be last) |

## Inspect and remove

```sh
dt                          # layer order and link health
dt pack remove <name>       # remove a pack's links
```

*See also: [secrets](./secrets-summary.md) · [setup](./setup.md) · [decisions](./decisions/setup-packs.md#dry-015---packs-stay-permanent-2026-10-22)*
