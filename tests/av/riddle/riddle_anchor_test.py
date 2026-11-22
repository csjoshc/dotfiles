"""riddle/anchor.py: the note's words as av's page shows them, and where a quote stands in them.
Pure: the HTML is what cmark-gfm renders the sample note to, kept here as a string."""

import pytest
from avlib.riddle import anchor
from avlib.riddle.anchor import Block, Found

pytestmark = pytest.mark.pure

# The render of a note whose front matter is lines 1 to 5: av draws that as a code block.
SAMPLE = """\
<pre data-sourcepos="1:1-5:3"><code class="language-yaml">riddle:
  goal: Decide by Friday
  persona: engineer
</code></pre>
<h1 data-sourcepos="7:1-7:16">Search rewrite</h1>
<p data-sourcepos="9:1-9:90">The new search is <strong>faster</strong> because \
<a href="https://x.test/p50">p50 latency</a> dropped &amp; held.</p>
<ol data-sourcepos="11:1-13:0">
<li data-sourcepos="11:1-11:25">First item with <code>code</code></li>
<li data-sourcepos="12:1-13:0">Second item</li>
</ol>
<table data-sourcepos="14:1-16:13">
<thead>
<tr data-sourcepos="14:1-14:9">
<th data-sourcepos="14:2-14:4">a</th>
<th data-sourcepos="14:6-14:8">b</th>
</tr>
</thead>
<tbody>
<tr data-sourcepos="16:1-16:13">
<td data-sourcepos="16:2-16:6">one</td>
<td data-sourcepos="16:8-16:12">two</td>
</tr>
</tbody>
</table>
<pre data-sourcepos="18:1-20:3"><code class="language-python">print(&quot;hi&quot;)
</code></pre>
"""


def test_shown_gives_each_block_its_lines_and_words():
    assert anchor.shown(SAMPLE, after_line=5) == [
        Block("7", "Search rewrite"),
        Block("9", "The new search is faster because p50 latency dropped & held."),
        Block("11", "First item with code"),
        Block("12", "Second item"),
        Block("14", "a"),
        Block("14", "b"),
        Block("16", "one"),
        Block("16", "two"),
        Block("18-20", 'print("hi")\n'),
    ]


def test_a_text_belongs_to_the_nearest_block_above_it():
    inline = '<li data-sourcepos="1:1-2:0">Run <code>av open</code> first</li>'
    assert anchor.shown(inline) == [Block("1", "Run av open first")]
    # A loose item holds paragraphs, and each names fewer lines than the item does.
    loose = (
        '<li data-sourcepos="5:1-8:0">\n'
        '<p data-sourcepos="5:3-5:14">A loose item</p>\n'
        '<p data-sourcepos="7:3-7:14">goes on here</p>\n'
        "</li>"
    )
    assert anchor.shown(loose) == [Block("5", "A loose item"), Block("7", "goes on here")]
    nested = (
        '<li data-sourcepos="11:1-13:23">Outer starts\n'
        '<ul data-sourcepos="12:3-12:15">\n'
        '<li data-sourcepos="12:3-12:15">Nested item</li>\n'
        "</ul>\n"
        "and the outer goes on</li>"
    )
    assert anchor.shown(nested) == [
        Block("11-13", "Outer starts\n"),
        Block("12", "Nested item"),
        Block("11-13", "\nand the outer goes on"),
    ]


def test_a_block_ending_at_column_zero_ends_a_line_earlier():
    html = '<li data-sourcepos="12:1-13:0">Second item</li><p data-sourcepos="9:1-11:4">Three\nlines\nhere</p>'
    assert anchor.shown(html) == [Block("12", "Second item"), Block("9-11", "Three\nlines\nhere")]


def test_references_are_text_and_stray_text_is_left_out():
    html = (
        "stray before"
        '<p data-sourcepos="1:1-1:40">R&amp;D &lt;b&gt; caf&eacute; &#8212; &#x2713;</p>\n'
        '<section class="footnotes"><ol><li>stray in an item'
        '<p data-sourcepos="3:7-3:15">The note.</p> and after it</li></ol></section>\n'
        "stray after"
    )
    assert anchor.shown(html) == [Block("1", "R&D <b> café — ✓"), Block("3", "The note.")]


BLOCKS = [
    Block("9", "The new search is faster because p50 latency dropped & held."),
    Block("11", "First item with code"),
    Block("12", "Second item"),
    Block("14", "A naïve café plan cut 180 ms to 120 ms."),
]
# Each quote and the lines it is found on, None when it is not found. The page's unit carries the
# same cases (av/web/src/riddle/lib/quote.test.js): a change here is a change there.
CASES = {
    "p50 latency dropped": "9",
    "P50 Latency, dropped!": "9",
    "search is faster because p50": "9",
    "held. First item": "9-11",
    "naïve café": "14",
    "180 ms to 120 ms": "14",
    "p99 latency": None,
    "...!?": None,
}


def test_a_quote_is_found_by_its_letters():
    assert anchor.letters("A naïve Café, 2 cups") == "anaïvecafé2cups"
    lines = {quote: (found := anchor.find(BLOCKS, quote)) and found.lines for quote in CASES}
    assert lines == CASES
    # Two items hold the word, and the first match wins.
    assert anchor.find(BLOCKS, "item") == Found("11", "item")


def test_a_quote_across_blocks_names_all_their_lines():
    assert anchor.find(BLOCKS, "held. First item") == Found("9-11", "held. First item")
    # The page shows a footnote at its end, and the file has it higher up.
    footnote = [Block("30", "as the trial showed."), Block("5", "Trial of 2023.")]
    assert anchor.find(footnote, "showed. Trial") == Found("5-30", "showed. Trial")


def test_found_words_are_the_notes_own():
    assert anchor.find(BLOCKS, "P50 LATENCY, dropped") == Found("9", "p50 latency dropped")


def test_a_quote_copied_from_the_source_is_found():
    blocks = anchor.shown(SAMPLE, after_line=5)
    link = "because [p50 latency](https://x.test/p50) dropped"
    assert anchor.find(blocks, link) == Found("9", "because p50 latency dropped")
    assert anchor.find(blocks, "1. First item with `code`") == Found("11", "First item with code")
    assert anchor.find(blocks, '```python\nprint("hi")\n```') == Found("18-20", 'print("hi')


def test_a_quote_that_is_not_in_the_words_is_not_found():
    blocks = anchor.shown(SAMPLE, after_line=5)
    for quote in ("...!?", "", "```", "p99 latency", "Decide by Friday"):
        assert anchor.find(blocks, quote) is None, quote
    # The goal is in the front matter alone: read without after_line it is words like any other.
    assert anchor.find(anchor.shown(SAMPLE), "Decide by Friday") == Found("1-5", "Decide by Friday")


def test_what_was_found_is_found_again():
    # Words the note shows. In a quote copied from the source the first would start with a list
    # number and the second would hold a link's address, and neither is read that way when the
    # quote is found as it stands.
    year = [Block("3", "2024. Revenue grew by a third")]
    assert anchor.find(year, "2024. Revenue grew by a third") == Found("3", "2024. Revenue grew by a third")
    written = [Block("5", "Write [label](https://x.test/a) for a link")]
    assert anchor.find(written, "Write [label](https://x.test/a) for a link") == Found(
        "5", "Write [label](https://x.test/a) for a link"
    )
    # The quote is one line, and the note's own words for it start a line with the number.
    wrapped = [Block("3-4", "We shipped it in\n2024. Then usage doubled.")]
    assert anchor.find(wrapped, "shipped it in 2024. Then usage") == Found("3-4", "shipped it in\n2024. Then usage")
    # Every quote a test of this file finds, with the blocks it is found in.
    sample = anchor.shown(SAMPLE, after_line=5)
    found_cases = [
        (year, "2024. Revenue grew by a third"),
        (written, "Write [label](https://x.test/a) for a link"),
        (wrapped, "shipped it in 2024. Then usage"),
        *((BLOCKS, quote) for quote, lines in CASES.items() if lines),
        (BLOCKS, "item"),
        (BLOCKS, "P50 LATENCY, dropped"),
        ([Block("30", "as the trial showed."), Block("5", "Trial of 2023.")], "showed. Trial"),
        (sample, "because [p50 latency](https://x.test/p50) dropped"),
        (sample, "1. First item with `code`"),
        (sample, '```python\nprint("hi")\n```'),
        (anchor.shown(SAMPLE), "Decide by Friday"),
    ]
    for blocks, quote in found_cases:
        found = anchor.find(blocks, quote)
        assert found is not None, quote
        assert anchor.find(blocks, found.words) == found, quote
