# Coherence and intellectual debt

Can a maintainer still explain what a change will affect and why?
Use `cleanup coherence [scope] [--since <duration>] [--teach-back]` for a read-only assessment.
Answer in chat. Leave files, issues and checks untouched.

## Establish the evidence

1. Read the project's instructions and exclusions. Default to the repository.
   Name the scope, current revision and comparison point. Keep unmerged work separate.
   For example, `--since 30d` compares with the last first-parent revision
   before the past 30 days on the same branch.
   Otherwise use the most recent relevant change and its parent. With no comparable
   history, assess the present and mark the trend unknown.
2. Check the diff, current callers and tests before drawing conclusions.
   Trace an ordinary change from the documented entry point to the decision that
   governs it. Then trace a failure or exception. For each, identify who owns
   the state, what a maintainer must know and where the outcome can be verified.
   For a large scope, sample a frequently changed area and a stable one.
3. Test the account in PRs and handoffs against those traces. For a claimed
   regression, compare the suspected commit with its parent before assigning cause.
   Cite a path and symbol, revision, or reproducible observation for each finding.
   Use private conversations only when authorized and relevant to this project.

## Judge the evidence

Keep three conclusions separate. For each, give the current condition, direction
of change and confidence. Say what would change the conclusion.

### System coherence

- **Concepts.** Where do two models answer the same question differently?
  Trace one input through both. Distinguish rules serving different purposes
  from competing sources of truth. Check whether a migration retired its old path.
- **Structure.** Does the code place decisions with their owners? Look for changes
  that require synchronized edits, hidden registration or knowledge of a caller's
  internals. Check what a refactor actually removed.

### Cognitive load

- **Legibility.** Follow the index as a new reader. Can they find the current
  rule and its rationale without reconstructing the full decision history?
  Name the first misleading or missing step.
- **Operations.** Which exceptions, tools and manual steps must someone remember
  to make the sampled change? Identify the failure each safeguard prevents.
  Compare that benefit with the work of maintaining the safeguard itself.

### Intellectual debt

Look for a maintainer's own explanation or prediction and check it against the
observed behavior. A wrong handoff establishes a documentation problem. It says
little about what the recipient understood. Delegation, PR volume and short
prompts alone cannot establish a knowledge gap.

If nobody has demonstrated their understanding, say **unassessed**. Identify
the consequential decision someone should be able to defend. Keep any observed
gap specific to that decision and acknowledge what the person got right.

### Trajectory

Compare the same task across revisions. Which decisions, translations or
exceptions disappeared? Which appeared? Include the strongest counterexample.
Use the same measurement method on both sides and report raw counts alongside
ratios. Verify actual measurements independently of configured limits.
If the scope, denominator or available evidence changed, explain how that
limits the comparison.

## Optional teach-back

With `--teach-back`, establish the evidence privately. Before revealing the
mechanism or report, ask one concrete prediction question and wait for the reply.

> A local test run passes, but the push is refused. What could explain that,
> and where would you look first?

Adapt the question to the traced change. Compare the reply with the source,
credit sound alternatives and distinguish a missing fact from a misleading
interface. Explain the smallest correction with evidence. If the user skips
the exercise, finish the report using only the evidence already available.

## Report

Lead with what became easier and what became harder. Give the three conclusions
without a combined score. For the most costly example, explain what complexity
earns its keep, what could be removed or consolidated, and what the maintainer
could then safely forget. End with one decision worth understanding before
expanding the system. If the evidence favors keeping the current design, say why.

The questions draw on [The Decoherence Trap](https://maevyn.codes/decoherence)
and [Intellectual Debt After Generative AI](https://www.noemamag.com/intellectual-debt-after-generative-ai/).
