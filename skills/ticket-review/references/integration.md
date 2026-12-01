# Integration

## With `/todo`

Full mode: challenge → spec → build.
Lite mode: spec → build.
Ticket review is optional in both modes and runs when requested.
It reports failing tickets for repair; write a critic report only when requested.

Ticket Critic does not change ticket stages. New tickets start at `Stage: NEW`;
`/todo`'s `todo.py dispatch` sets `Stage: BUILD` when implementation starts.

## With other skills

- `/tdd` may be used directly without Ticket Critic when no ticket workflow is
  needed.
- `onboard` may provide repository standards. Ticket Critic uses
  those standards when resolving findings.
- `cleanup` reviews existing code. Ticket Critic reviews ticket readiness;
  use the [shared quality rubric](../../shared/QUALITY_RUBRIC.md) only when a
  ticket explicitly needs quality-dimension acceptance criteria.
