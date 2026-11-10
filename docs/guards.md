---
tags: [guards, cc-safety-net, harness]
---
# Command guards

## cc-safety-net

cc-safety-net blocks `rm -rf` on dangerous targets, `git reset --hard`, force pushes, `curl | bash` and reads of secret files.
It runs in every agent (`BOM.md#agent-status-and-hooks`).
It is static command analysis, not a sandbox.
Shell globs like `cat ~/.ssh/*` and runtime-built paths bypass it.
A blocked command tells the agent why.
When one blocks real work, add a rule to `config/cc-safety-net/policy.json` or report upstream.

## Update and verify

```sh
npm update -g --prefix ~/.local cc-safety-net   # then run dt
python3 harness/apply.py --check                # DRIFT means hooks need a refresh after a Node move
```

## Windows

Native Windows agents get no guard; see [Windows hooks and guards](./windows/hooks-guards.md).

*See also: [hooks](./hooks.md#merge-gate) · [dt](./dt.md)*
