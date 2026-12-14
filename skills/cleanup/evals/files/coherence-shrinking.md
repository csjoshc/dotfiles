# Coherence evidence: shrinking repository

- Commits on the default branch fell from 900 to 450 over the comparison period;
  two services were deleted.
- `src/config/settings.py` is the documented loader, but a surviving service still
  reads settings from `src/config/legacy.py`, which was never deleted.
- Both loaders answer the same setting differently, and the surviving service's
  tests pass only because they bypass the documented loader.
- Tracing one ordinary change now stops at two competing sources of truth.
