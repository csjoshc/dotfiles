# Components and motion

Library picks and motion rules for interactive UI.
Read it before hand-building an interactive widget or adding motion.
Distilled from emilkowalski/skills (MIT), Jakubantalik/transitions.dev (Transitions.dev License, ideas only, no snippets) and vercel-labs/web-interface-guidelines (MIT); the native picks follow GoogleChrome/modern-web-guidance (Apache 2.0).

Precedence: the project's `DESIGN.md`, its motion tokens and its installed libraries win over every pick and value below.

## Pick a library before building

1. Use the component the project already has, including a shadcn/ui wrapper over Radix, Base UI, Sonner, Vaul or cmdk.
2. Otherwise use the pick below instead of hand-building focus traps, dismissal, positioning or gesture physics. Retrieve the guide for a native pick before writing its markup ([web platform guides](technical-standards.md#web-platform-guides)).
3. A new dependency is a stack change: name the pick in one question unless the user already asked for it.
4. If the project uses a competitor (Radix instead of Base UI, react-window instead of Virtuoso), keep it.

| Need | Pick |
|---|---|
| Modal or non-modal dialog | Native `<dialog>`, opened with `showModal()` for modal |
| Popover, toggletip, simple tooltip | Native `popover`, placed with CSS anchor positioning plus the guide's fallback |
| Disclosure or accordion | Native `<details>` and `<summary>`; `name` makes a group exclusive |
| Menu with submenus, select, combobox, tabs, anything with typeahead or roving focus | Base UI (`@base-ui/react`); Radix where already installed |
| Focus, selection, popup, typeahead or drag-and-drop behavior outside React (Vue, Svelte, Solid, Web Components) | UI SDK (`@ui-sdk/core` plus the framework's adapter); beta, APIs may change |
| Drawer or bottom sheet | Base UI Drawer; Vaul only where already installed (unmaintained) |
| Toast | Sonner |
| Command menu (Cmd+K) | cmdk |
| One-time code input | input-otp |
| Springs, layout, exit and gesture animation | Motion (`motion`, formerly `framer-motion`) |
| Animated numbers | NumberFlow (`@number-flow/react`) |
| Drag and drop | dnd kit |
| Lists over ~50 rows | Virtuoso (`react-virtuoso`) |
| Theme switching without a flash (Next.js) | next-themes |

UI SDK ships no styling and its primitives are composed, not imported; `npx skills add vercel-labs/ui --skill ui-sdk` installs its authoring guide before first use.

Common hand-builds to replace: a toast built on a modal, a `<div>` dropdown with manual focus handling, a number animated by re-rendering text, a 1,000-row list rendered directly.

## Decide whether to animate

- Animate only for a named purpose: spatial continuity, state change, feedback, explanation, or softening an abrupt change.
- Skip motion on keyboard-initiated actions and anything seen 100+ times a day (command menu toggle, list navigation).
- Pick the lightest surface that fits: an inline resize over a panel, a dropdown over a modal.

## Values

- Durations: press feedback 100-160ms, tooltip 125-200ms, dropdown 150-250ms, modal or drawer 200-500ms. Keep UI motion under 300ms; only full-edge sheets reach 500ms.
- Closes run faster and quieter than opens (dropdown 250ms open, 150ms close). Reversible pairs (tabs, accordion, icon swap, page slide) keep one duration both ways.
- Easing: enter and exit `ease-out`, on-screen movement `ease-in-out`, hover and color `ease`, constant motion `linear`.
- Use a strong curve such as `cubic-bezier(0.23, 1, 0.32, 1)` for ease-out; built-in keywords are weak.
- Never `ease-in` on UI; it delays the moment the user is watching. Overshoot belongs to entrances only.
- Enter from `scale(0.95)` or higher plus `opacity: 0`, never `scale(0)`. Small hints barely scale (0.98-0.99).
- Travel 4-12px for swaps and reveals; over ~40px reads sluggish on anything but a panel or drawer.
- Blur 2-3px only to mask a crossfade or slide, never on a plain fade.
- Stagger 30-80ms per item, at most ~300ms total. Never block interaction while it plays.
- Delay only to filter accidental triggers (first tooltip ~80ms) or to sequence. Never delay a close or hover-out; trim duration instead.
- Pressable elements: `transform: scale(0.97)` on `:active`.
- First tooltip waits; adjacent tooltips open instantly with no animation.

## Mechanics

- Animate `transform` and `opacity`. Avoid layout properties (`width`, `height`, `top`, `left`, `margin`).
- List transition properties explicitly; never `transition: all`.
- Popovers scale from their trigger (`transform-origin: var(--transform-origin)` in Base UI). Modals stay centered.
- Use transitions, not `@keyframes`, for anything retriggered or interruptible; keyframes restart from zero.
- Use springs for gestures and anything the user can catch mid-motion. Never put a keyframe on an element a gesture can touch.
- CSS for predetermined motion, Web Animations API next, a JS library last. CSS keeps running smoothly while the main thread loads a page.
- Enter without JS via `@starting-style`.
- Position by own size with percentages (`translateY(100%)`).
- Drive per-frame values on the moving element's `transform`, not a CSS variable on a parent; the variable restyles every child.
- SVG: transform a `<g>` wrapper with `transform-box: fill-box`.
- Gate hover motion behind `@media (hover: hover) and (pointer: fine)`.
- `overscroll-behavior: contain` on modals and drawers.

## Reduced motion

- Under `prefers-reduced-motion: reduce`, remove movement and scale; keep short opacity and color changes that aid comprehension.
- Everything ends at rest and visible.

## Check

- Watch each new animation at slowed playback (DevTools Animations panel) for wrong origin, out-of-sync properties or two states overlapping.
- Done when every new animation has a purpose, uses values within the ranges above or the project's tokens, and has a reduced-motion path.
