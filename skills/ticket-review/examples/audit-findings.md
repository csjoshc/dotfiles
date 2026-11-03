# Audit finding examples

Illustrative findings; cite the actual ticket and evidence in a real review.

```markdown
FAIL T-1: The ticket exposes file reads without constraining the requested path.

## T-1
- BLOCKER AP-28: The request path reaches the file reader without an allowed-root check (ticket Scope; `src/files.py:42`).
  Fix: Define and verify the permitted file boundary.
```

```markdown
FAIL T-2: The image startup change has no runtime check.

## T-2
- BLOCKER AP-23: The ticket changes the entrypoint but only builds the image (ticket AC-1).
  Fix: Run the built image with the relevant configuration and verify startup.
```
