---
name: ui
description: "Routes frontend design, implementation, audit, and testing through one UI workflow. Use when creating or changing a web interface, defining a reusable DESIGN.md, or reviewing UI behavior or appearance."
---

# ui

Handle frontend design and implementation from one entry. Infer the requested outcome from the user’s request and the project’s current state; do not present a mode menu when the task is clear.

## Route by outcome

1. **Create or revise a reusable design system** → read [design-spec.md](references/design-spec.md). Do this only when requested or when the feature needs durable cross-page design decisions; ordinary UI work does not require a `DESIGN.md`.
2. **Build or restyle UI** → read the project’s `AGENTS.md`, existing UI patterns, and root `DESIGN.md` if present. With a spec, follow [apply-mode.md](references/apply-mode.md). Without one, follow [vibe-mode.md](references/vibe-mode.md) and infer a direction from the product, content, and existing interface.
3. **Audit appearance** → read [audit-mode.md](references/audit-mode.md). Use `DESIGN.md` when present; otherwise audit against the user's criteria, existing product patterns, and relevant accessibility and responsive expectations.
4. **Test UI behavior or document a defect** → read [testing.md](references/testing.md), then only the relevant [setup](references/setup.md), [selector](references/selectors.md), [coverage](references/checklist.md), or [bug report](references/bug-report.md) reference.

When a request combines implementation and review, implement first and verify the changed surface. Keep each pass within the requested scope.

## Working rules

- Match the project’s stack and established patterns. Treat its `DESIGN.md` as the source of truth when present.
- For a new direction, inspect the product and its content, then make a concrete choice and proceed. Use the [decision matrix](references/decision-matrix.md) as inspiration when the direction is unclear. Ask one focused question only when a consequential decision cannot be inferred from the project or request.
- Prefer existing assets and design tokens. Use external reference images only when they materially improve the requested UI; respect their licenses and attribution requirements.
- Preserve the requested feature and avoid unrelated redesign. If a ticket or acceptance criteria were supplied, treat them as the scope and use the caller’s TDD/test sequence.
- Apply the [change-quality pass](../shared/CHANGE_QUALITY_PASS.md) before editing, when the requested surface first works, and on the final diff; reuse a current pass from the caller.
- Read [craft-floor.md](references/craft-floor.md) before building or restyling UI, and audit against it when no `DESIGN.md` defines the direction. Project specs override its floors, not its bans.
- Run relevant existing UI tests before adding custom browser automation. Read [technical-standards.md](references/technical-standards.md) when implementation needs design, accessibility, forms, or responsive guidance; adapt those defaults to the project.
- Read [components-and-motion.md](references/components-and-motion.md) before hand-building an interactive widget or adding motion.
- Query `modern-web-guidance` before hand-building a widget, adopting a browser feature newer than Baseline widely available, or fixing LCP, INP or CLS; [technical-standards.md](references/technical-standards.md#web-platform-guides) says how and what overrides it.
- When the app can run and browser tools are available, inspect the changed UI at 375px and 1280px widths, in each theme the app ships (checked separately, never inferred from the other), and with reduced motion when the change adds motion; confirm sticky or fixed bars hide neither content nor keyboard focus. Fix defects introduced by this change or required by the request; report unrelated visual defects separately. Capture the changed surface again and report any remaining issue. Call the Skill tool with `browser` for live browser work.
- Inspect each capture and identify the claim, route, viewport and state it shows.
- If rendered-browser evidence cannot be collected, state the concrete blocker and use available automated checks. Do not imply visual verification succeeded.
- For a new or revised `DESIGN.md`, follow the Stitch structure in [stitch-format.md](references/stitch-format.md), generate the preview artifacts, and call the Skill tool with `stop-slop` on generated prose. Infer choices and emit without section-by-section approvals; pause only for a consequential unresolved choice.

## Completion

Finish when the requested UI outcome is implemented or audited, relevant checks have run, and browser evidence has been captured when available. Report what changed, checks run, screenshots or findings, and any verification gap.

## References

- [design-spec.md](references/design-spec.md): reusable `DESIGN.md` authoring workflow.
- [apply-mode.md](references/apply-mode.md): implementation against an existing spec.
- [vibe-mode.md](references/vibe-mode.md): implementation when no spec exists.
- [audit-mode.md](references/audit-mode.md): evidence-based conformance audit.
- [testing.md](references/testing.md): existing E2E tests, custom Playwright, and defect reports.
- [craft-floor.md](references/craft-floor.md): quality floor and AI-tell bans.
- [technical-standards.md](references/technical-standards.md): conditional implementation guidance.
- [components-and-motion.md](references/components-and-motion.md): library picks and motion rules.
