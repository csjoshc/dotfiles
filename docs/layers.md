---
tags: [layers, bootstrap, packs]
---
# Layers

Setup runs in four ordered layers; later layers build on earlier ones without making the base depend on private repositories.

## Bootstrap phases

1. **Base:** `brew.sh`, shell, Git and terminal setup from this repository.
2. **Shared skills:** the checked-out `skills/` tree.
3. **Packs:** every registered pack, applied in `NN` name order.
4. **Sync:** skill links and missing local MCP definition files.

## MCP and credentials

Native MCP bindings are agent-reconciled using the [credential contract](./secrets-summary.md).
Bootstrap never invokes legacy MCP generators.
The one automated writer of project-scoped MCP definitions is `harness/repo_mcp.py` (see [pack rules](./packs.md#pack-rules)).

*See also: [packs](./packs.md) · [setup](./setup.md#bootstrap)*
