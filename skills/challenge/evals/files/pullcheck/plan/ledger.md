# Ledger: pullcheck

- **Decided:** pullcheck reports and never runs setup scripts; the operator chooses when to re-apply.
- **Decided:** a component is a top-level directory with its own `setup.sh`, listed in `components.toml` with its prefixes; each path belongs to at most one component.
- **Decided:** stdout is component names only, one per line, because the operator pipes it into `xargs -n1 ./run-setup`.
- **Decided:** the seam is stdout plus exit code of `pullcheck <old> <new>`; exit 0 on success, 2 on bad input.
- **Non-goals:** watching for pulls.
- **Assumptions:** every file whose change needs a setup re-run sits under a component prefix, Tier 1.
