# Coherence evidence: extensive AI-generated code

- About 70 percent of the current tree arrived in large AI-generated commits.
- The pull requests contain generated summaries but no maintainer explanation of
  the design, and no handoff asks a maintainer to predict behavior.
- Nobody on the team has demonstrated, in a teach-back or a worked example, what
  the retry and buffering rules in `src/worker.py` will do on a partial failure.
- The consequential decision: whether a retried item can be delivered twice.
