# Traced change for teach-back

- `scripts/push.sh` refuses a push when the pushed tree differs from the tree a
  finished test log was recorded for, even when the local tests pass.
- The local test run and the push gate read the same tree at different times.
- The maintainer has not yet been asked to explain when a passing local run
  still cannot push.
