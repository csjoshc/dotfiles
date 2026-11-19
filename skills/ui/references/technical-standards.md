# Technical Standards — Implementer Defaults

Defaults when DESIGN.md is silent or when running Vibe Mode without a spec. Adapt to the project's CSS approach. Tailwind v4 (`@theme`) and v3 (`darkMode: "class"`) both supported.
Forms, content and performance rules borrow from vercel-labs/web-interface-guidelines (MIT).

## Contents

- Web platform guides
- Colors
- Typography
- Components
- Forms and interaction
- Content
- Performance
- Layout
- Text and overflow
- Accessibility
- Avoid AI aesthetic
- WCAG 2.2 AA checklist
- Operational Directives

## Web platform guides

`modern-web-guidance` holds about 200 guides on HTML, CSS, client-side JS, performance and accessibility from the Chrome, Edge, Firefox and MDN teams, with fallbacks keyed to Baseline browser support.
`dt setup` installs it at a pinned version.

1. `modern-web-guidance search "<query>"`: 2-5 words naming one capability or UI primitive (`light dismiss dialog`, `responsive data table`), with no framework or product names. Split a compound task into one search per capability; when the results miss, rephrase once with the component noun.
2. `modern-web-guidance retrieve "<id>,<id>"` for the matching results, plus the discipline guide that applies (`css`, `forms`, `accessibility`, `performance`). Output over 9.5 KB goes to a temp file whose path it prints; read that file in full.
3. Guides link to each other as `npx -y modern-web-guidance@latest retrieve "<id>"`; run the bare `modern-web-guidance retrieve "<id>"` instead, which stays on the pinned version.
4. Adapt the guide's vanilla code to the stack and keep its platform feature. Apply its fallbacks unless the project's `.mwgrc` sets a browser target (`{"baseline": "widely"}`, `"newly"`, a year, or `"limited"`).

Precedence: `DESIGN.md`, the project's installed libraries and the bans in [craft-floor.md](craft-floor.md) win over a guide; a guide wins over a default on this page.
Done when each widget, feature or metric that prompted a search has its guide applied, or no guide matched.
If `modern-web-guidance` is not on PATH, say so and use this page alone.

## Colors

Express tokens as CSS custom properties with semantic names. In Tailwind, reference via `rgb(var(--name) / <alpha-value>)` to preserve opacity modifiers. Define `:root` (light) and `.dark` (dark) sets — never compute one from the other.

## Typography

Google Fonts import with `display=swap`. Minimum 2 families (body + mono). 4-tier hierarchy:
1. Page title — `text-2xl` `font-semibold`
2. Section title — `text-base` `font-semibold`
3. Body / labels — `text-sm`
4. Helper — `text-xs` muted

## Components

Project's existing component hierarchy and usage patterns drive structure. Extract shared primitives where patterns repeat (Button, Card, Input, Badge, Skeleton, SectionLabel). Each consumes semantic tokens, never raw colors.

State catalog per component:
- Default / hover / focus / pressed / disabled / loading / error

Interactive widgets (dialog, menu, toast, drawer, command menu) and all motion follow [components-and-motion.md](components-and-motion.md).

## Forms and interaction

- Mobile inputs at 16px or larger so iOS doesn't zoom; never disable zoom (`maximum-scale=1`, `user-scalable=no`)
- Correct `type`, `inputmode`, `autocomplete` and `name`; spellcheck off for emails, codes and usernames
- Accept any typing and validate after; errors sit inline next to the field, and submit focuses the first one
- Submit stays enabled until the request starts, then shows a spinner beside the original label
- Enter submits a focused input; Cmd/Ctrl+Enter submits a `<textarea>`
- Checkbox and radio labels share one hit target with the control
- Destructive actions confirm or offer Undo; warn before navigating away from unsaved changes
- URL holds shareable state (filters, tabs, pagination, open panels); Back restores scroll
- Navigation uses `<a>` or the router `<Link>` so Cmd-click and middle-click work
- Autofocus only a single primary input on desktop

## Content

- Design empty, sparse, dense and error states for every view; no dead ends without a next step
- Skeletons match the final layout so loading causes no shift
- `<title>` names the current view; a skip link reaches `<main>`; heading anchors get `scroll-margin-top`
- Format dates, times and numbers with `Intl.*` in the user's locale
- Use `…` not `...`; non-breaking space in `10&nbsp;MB` and `⌘&nbsp;K`; `translate="no"` on code and brand names
- Respect `env(safe-area-inset-*)` on fixed bars and full-bleed layouts

## Performance

- Explicit `width` and `height` (or `aspect-ratio`) on images and media; preload above-the-fold images, lazy-load the rest
- Batch DOM reads before writes; lay out with flex or grid, not JS measurement
- Prefer muted looping `<video>` over animated GIFs, with a still for reduced motion

## Layout

CSS Grid for complex composition, Flexbox for alignment. Break the grid with overlap or z-index where intentional. Mobile-first breakpoints (sm 640 / md 1024 / lg 1280 / xl 1536), drawer collapse at sm.

## Text and overflow

- Headings: `text-wrap: balance` (`text-balance`), with a bounded measure for browsers that ignore it
- Long unbroken strings (URLs, IDs, hashes): `overflow-wrap: anywhere`, plus `min-width: 0` (`min-w-0`) on the flex or grid child that holds them; those children default to `min-width: auto` and refuse to shrink
- Truncate only values whose length you don't control, never essential text; expose the full value to keyboard and pointer users (an expand control or focusable tooltip, not `title` alone)
- Chip and badge rows wrap, or collapse the overflow into a "+n" button that reveals the rest
- Count badges (cart, unread) announce one full message per change through `role="status"` ("3 items in cart"), not the bare number

## Accessibility

- WCAG AA contrast minimum in both modes
- Focus-visible rings on every interactive element
- Semantic HTML: `<button>` / `<nav>` / `<main>` / `<section>` (not `<div onClick>`)
- ARIA on custom interactive components (listbox, combobox, dialog)
- Touch targets ≥44×44px on touch breakpoints, ≥8px gap between adjacent

## Avoid AI aesthetic

See [craft-floor.md](craft-floor.md) for the bans, floors and the generic-defaults table.

## WCAG 2.2 AA checklist

- Contrast 4.5:1 normal text, 3:1 large text — both light and dark
- Every interactive element keyboard reachable; visible focus ring
- `<button>` / `<a>` for actions; not `<div onClick>`
- All form inputs have `<label htmlFor>` or `aria-label`
- Icon-only buttons carry `aria-label`
- Don't convey state by color alone (add icon or text)
- Don't skip heading levels; one `<h1>` per page
- Manage focus on dialog open/close; trap focus inside modal
- `role="status"` on empty/loading regions; `aria-busy` on skeletons
- Touch targets ≥44×44px; ≥8px gap. The AA floor (2.5.8) is 24×24 CSS px or spacing that clears it
- Sticky headers, footers and overlays never hide the focused element; offset with `scroll-padding` (2.4.11)
- Every drag (reorder, slider, pan) also works with single clicks or taps, such as move buttons or a menu (2.5.7)
- Help and contact links keep the same relative place on every page that has them (3.2.6)
- Don't ask again for data entered earlier in the same flow; prefill it or offer it as a choice (3.3.7)
- Sign-in allows paste and password managers; no puzzle or transcription test without an alternative such as a passkey or email link (3.3.8)

## Operational Directives

**Reasoning chain before code:**
```
[Audit existing stack] → [Gap analysis] → [Aesthetic / spec reference]
→ [Approach] → [Design] → [Implement]
```

**Production-grade:** real imports, responsive classes, a11y attrs, semantic tokens. No placeholder styling.

**Scope to mode:**
- Single component, no spec → Vibe Mode
- Existing DESIGN.md, build/restyle → Apply Mode
- Existing DESIGN.md, check conformance → Audit Mode
- Authoring a reusable spec → use the design-spec route in `/ui`
