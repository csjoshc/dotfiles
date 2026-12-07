"""The shell's rules for a markdown doc's rendered text, which `pages._css()` writes into its
stylesheet, held in a module of their own so pages.py stays under its line limit.

One constant and no imports: anything a doc rule needs is a palette variable the shell declares.
"""

DOC_CSS = """/* Doc rules: sizes and spacing as in GitHub's rendered markdown, colours from the palette. */
.av-doc { box-sizing: border-box; max-width: 980px; margin: 0 auto; padding: 45px 45px 6rem; flex: 1; min-width: 0;
  line-height: 1.5; overflow-wrap: break-word; }
.av-doc > :first-child { margin-top: 0; }
.av-doc :is(h1, h2, h3, h4, h5, h6) { margin: 24px 0 16px; font-weight: 600; line-height: 1.25; }
.av-doc h1 { font-size: 2em; }
.av-doc h2 { font-size: 1.5em; }
.av-doc h3 { font-size: 1.25em; }
.av-doc h4 { font-size: 1em; }
.av-doc h5 { font-size: .875em; }
.av-doc h6 { font-size: .85em; }
.av-doc :is(h1, h2) { padding-bottom: .3em; border-bottom: 1px solid var(--s1); }
.av-doc :is(p, ul, ol, table, pre) { margin-top: 0; margin-bottom: 16px; }
.av-doc :is(ul, ol) { padding-left: 2em; }
.av-doc :is(ul, ol) :is(ul, ol) { margin-bottom: 0; }
.av-doc li + li { margin-top: .25em; }
.av-doc li > p { margin-top: 16px; }
.av-doc li:has(> input[type="checkbox"]) { list-style: none; }
.av-doc li > input[type="checkbox"] { appearance: none; width: 1em; height: 1em; margin: 0 .2em .25em -1.4em;
  vertical-align: middle; border: 1px solid var(--dim); border-radius: 3px; }
/* The browser's own checkbox is not in palette colours, so the box is drawn here.
   A ticked one is filled, and the tick is a hole cut in the fill. */
.av-doc li > input[type="checkbox"]:checked { background: var(--accent); border-color: var(--accent);
  clip-path: polygon(evenodd, 0 0, 100% 0, 100% 100%, 0 100%, 0 0,
    20% 52%, 42% 74%, 82% 26%, 72% 18%, 42% 54%, 30% 42%, 20% 52%); }
/* In a loose list cmark-gfm puts the box before the item's paragraph, not inside it. */
.av-doc li > input[type="checkbox"] + p { display: inline; }
.av-doc pre { background: var(--bg2); padding: 16px; border-radius: 6px; overflow: auto; line-height: 1.45; }
.av-doc code { font-family: ui-monospace, monospace; font-size: 85%; }
.av-doc :not(pre) > code { background: var(--s0); padding: .2em .4em; border-radius: 6px; }
.av-doc blockquote { margin: 0 0 16px; padding: 0 1em; border-left: .25em solid var(--s1); color: var(--dim);
  font-weight: var(--quiet-weight); font-size: calc(1em * var(--quiet-scale)); }
.av-doc blockquote > :last-child { margin-bottom: 0; }
.av-doc img { max-width: 100%; }
.av-doc table { display: block; width: max-content; max-width: 100%; overflow: auto; border-collapse: collapse; }
.av-doc th, .av-doc td { border: 1px solid var(--s1); padding: 6px 13px; }
.av-doc th { font-weight: 600; }
.av-doc tr:nth-child(2n) { background: var(--bg2); }
/* Blue is a link, with a line under it for whoever cannot tell the hue; a heading is told by weight alone. */
.av-doc a { color: var(--link); text-decoration-line: underline; text-underline-offset: .2em; }
/* Front matter folds under a small disclosure (render.py), ringed like the shell's controls on focus. */
.av-front > summary { font-size: var(--type-small); color: var(--quiet-ink); cursor: pointer; margin-bottom: 16px; min-height: 1.5rem; }
.av-front > summary:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.av-doc .footnotes { font-size: 12px; border-top: 1px solid var(--s1); }
.av-doc .footnotes ol { padding-left: 16px; }"""
