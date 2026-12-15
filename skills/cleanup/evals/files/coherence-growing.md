# Coherence evidence: growing repository

- Commits on the default branch grew from 400 to 900 over the comparison period.
- The repository had two configuration loaders with different answers for the same
  setting (`src/config/legacy.py` and `src/config/settings.py`).
- The migration deleted `legacy.py` and its callers; `settings.py` is now the only
  loader, and the old path's tests were removed with it.
- One ordinary change traces from the documented entry point to that single loader.
- The strongest counterexample: logging still has two formatters, owned by two
  callers that deliberately pass different fields.
