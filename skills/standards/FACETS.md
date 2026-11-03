# Facets

Design schools contradict each other as global rules but mostly agree once each owns one kind of subproblem.
A facet is what code does; `standards/LAYERS.md` says where it lives, and one layer can hold several facets.

## Routing table

Classify by behavior, not by language, framework or file name.

| Facet | Signal | Governing rule | Hands off at |
|---|---|---|---|
| Transformation | Computes outputs from inputs: parsing, mapping, validation, pricing, rendering | Plain data and pure functions; no I/O, clock or global state (functional core, data-oriented programming) | The caller that supplies the data |
| Invariant | Rules that must hold together: totals match lines, state machine transitions, uniqueness | One owner enforces them in one place; change goes through it (DDD aggregate) | The owner's interface |
| Orchestration | Sequences effects: call A, then B, retry, compensate, log | Thin and explicit; holds order and error policy, not business rules (imperative shell) | The transformation and invariant owners it calls |
| I/O edge | Talks to something outside the process: network, disk, subprocess, UI, another team's service | A port the core owns, one adapter per side; testing strategy by `cleanup/ARCHITECTURE_DEPTH.md#deepening-by-dependency-category` (ports and adapters) | The port interface |
| Shared state over time | Data that outlives the process or crosses machines: schemas, caches, queues, replicas, files other tools read | Name the guarantee (ordering, idempotency, consistency); plan schema change as old and new readers coexisting (DDIA) | The storage or message contract |

Module shape (`standards/MODULARITY.md`) applies inside every facet; it is not a facet of its own.
Orchestration and shared state over time also follow `standards/STATE.md`.
When no row fits, say so and use the repo's standards; do not force a facet.

## Conflicting advice

This section is the one home for the procedure; callers link here instead of restating it.

1. Name the facet of the code each piece of advice targets.
2. Different facets: both apply, each inside its own facet; a rule never crosses into another facet, such as ports and adapters inside a pure transformation.
3. Same facet: the facet's governing rule decides; the caller's own tiebreak applies only if it still ties.
4. One piece of code carrying two facets: replace both items with one about where the seam belongs, and split only when both facets have real code today.
