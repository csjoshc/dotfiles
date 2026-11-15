# Craft floor

Quality floor and AI-tell bans for UI work.
Read it before building or restyling UI, and use it as the rubric when an audit has no `DESIGN.md`.
Distilled from pbakaus/impeccable (Apache 2.0) and Leonxlnx/taste-skill (MIT), the addyosmani/agent-skills table and vercel-labs/web-interface-guidelines (MIT).

Precedence: the user's brief, the project's `DESIGN.md` and its established patterns override every floor and reflex below.
Bans override the brief only when marked **Ban**.
Existing-stack rules in `vibe-mode.md` still win over any library choice implied here.

## Process

- Write the real copy before the layout. The h1 names what it is and who it is for, with one concrete fact.
- Headings carry a noun. Buttons carry a verb plus an object. Errors name the problem and the recovery.
- Use the product's own language. Never invent customers, quotes, figures or claims; label illustrative values as such.
- Refine means keep identity, behavior and copy. Redesign means keep product truth and function, and replace the visual world without blending the old one in.
- Commit to one direction. When torn between refined and committed, commit.
- Check the rendered result at the sizes it ships at (375, 768, 1024, 1280). Batch the fixes from one look before looking again.

## Typography

- Body measure 65-75ch. Display text at most 6rem. Tracking no tighter than -0.04em.
- Balanced headings, a clear scale, and a visible weight step between tiers. Test real copy at every breakpoint.
- **Ban:** a kicker or eyebrow above a heading, repeated per section.
- No gradient text; emphasis comes from weight or size.
- Monospace is for code, data and measurements, not a signal for "technical".
- Use tabular numerals for figures that align in columns.

## Color

- Body and placeholder text at 4.5:1, large text at 3:1, in each shipped theme.
- On colored surfaces, tint secondary text from the surface hue, never plain gray.
- Choose light or dark from the use scene (who, where, ambient light), not the product category.
- Glass and blur only as a specific, justified effect, never as decoration.
- Hard offset shadows only inside a deliberately neobrutalist system.

## Elevation and shape

- Declare elevation once, as a border or a shadow. No 1px border under a wide soft shadow.
- A shadow needs an offset plus blur. A zero-offset colored halo is decoration.
- One radius scale from tokens, not `rounded-2xl` on everything.
- Nested radii are concentric: inner radius is the outer radius minus the gap between them.

## Layout

- Tight groupings, generous separation, more space above a heading than below it. Check computed values.
- **Ban:** colored side borders thicker than 1px on cards, list items, callouts or alerts.
- Never nest cards.
- No identical icon-heading-text card grids as page structure. Lay out by information priority.
- No hero-metric template (big number, small label, supporting stats).
- No sparklines, progress rings or numbered section markers as filler. Use them only when they carry data or real sequence.
- No modals for tasks that need neither interruption nor protected focus.
- One icon system with one stroke weight. No emoji or stray glyphs as icons, and no hand-drawn look-alike logos.
- Software UI shows real product screens built as live markup with plausible data, not gray bars or lorem numbers.

## Motion

- One authored moment per view, not the same entrance on every section.
- Animate from an already-visible default. Content must never wait on an animation to appear.
- No fade-in on scroll for content, scroll-jacking, parallax on text, carousels or timed tabs.
- Anything moving longer than 5 seconds needs a pause control.
- Durations, easing, mechanics and reduced motion live in [components-and-motion.md](components-and-motion.md).

## Generic defaults to reject

| AI default | Why it fails | Use instead |
|---|---|---|
| Purple/indigo everywhere | Every AI app looks the same | Project's actual palette |
| Excess gradients | Visual noise, clashes with system | Flat or subtle, system-driven |
| Generic hero sections | Template, not content | Content-first layout |
| Lorem ipsum | Hides wrap/overflow bugs | Realistic copy lengths |
| Equal oversized padding | No hierarchy, wasted space | Spacing scale |
| Heavy stacked shadows | Competes with content | Subtle or none unless spec'd |
