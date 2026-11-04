# Task sequence: pullcheck

## T1 Load components.toml

- Scope: parse `components.toml` into component names and path prefixes; exit 2 on a missing or empty file.
- Depends on: none.
- Criteria: Given the three-component `components.toml`, When pullcheck loads it, Then it holds shell, editor and git with their prefixes.

## T2 Map changed paths to components

- Scope: run `git diff --name-only <old> <new>`; give each path to the component whose prefix it starts with; skip paths that match no component.
- Depends on: T1.
- Criteria: Given a pull that changes `zsh/aliases.zsh` and `git/config`, When pullcheck runs, Then it reports shell and git.

## T3 Print the report

- Scope: print each changed component's name on its own line, sorted; print nothing and exit 0 when none changed.
- Depends on: T2.
- Criteria: Given a pull that changes only `README.md`, When pullcheck runs, Then stdout is empty and it exits 0.
