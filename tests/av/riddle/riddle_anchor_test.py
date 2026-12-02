"""riddle/anchor.py: the note's words as av's page shows them, and where a quote stands in them.
Pure: the HTML is what cmark-gfm renders the sample note to, kept here as a string."""

import json
from pathlib import Path

import pytest
from avlib.riddle import anchor
from avlib.riddle.anchor import Block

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


# def test_a_text_belongs_to_the_nearest_block_above_it():
#     inline = '<li data-sourcepos="1:1-2:0">Run <code>av open</code> first</li>'
#     assert anchor.shown(inline) == [Block("1", "Run av open first")]
#     # A loose item holds paragraphs, and each names fewer lines than the item does.
#     loose = (
#         '<li data-sourcepos="5:1-8:0">\n'
#         '<p data-sourcepos="5:3-5:14">A loose item</p>\n'
#         '<p data-sourcepos="7:3-7:14">goes on here</p>\n'
#         "</li>"
#     )
#     assert anchor.shown(loose) == [Block("5", "A loose item"), Block("7", "goes on here")]
#     nested = (
#         '<li data-sourcepos="11:1-13:23">Outer starts\n'
#         '<ul data-sourcepos="12:3-12:15">\n'
#         '<li data-sourcepos="12:3-12:15">Nested item</li>\n'
#         "</ul>\n"
#         "and the outer goes on</li>"
#     )
#     assert anchor.shown(nested) == [
#         Block("11-13", "Outer starts\n"),
#         Block("12", "Nested item"),
#         Block("11-13", "\nand the outer goes on"),
#     ]


# def test_a_block_ending_at_column_zero_ends_a_line_earlier():
#     html = '<li data-sourcepos="12:1-13:0">Second item</li><p data-sourcepos="9:1-11:4">Three\nlines\nhere</p>'
#     assert anchor.shown(html) == [Block("12", "Second item"), Block("9-11", "Three\nlines\nhere")]


# def test_references_are_text_and_stray_text_is_left_out():
#     html = (
#         "stray before"
#         '<p data-sourcepos="1:1-1:40">R&amp;D &lt;b&gt; caf&eacute; &#8212; &#x2713;</p>\n'
#         '<section class="footnotes"><ol><li>stray in an item'
#         '<p data-sourcepos="3:7-3:15">The note.</p> and after it</li></ol></section>\n'
#         "stray after"
#     )
#     assert anchor.shown(html) == [Block("1", "R&D <b> café — ✓"), Block("3", "The note.")]


BLOCKS = [
    Block("9", "The new search is faster because p50 latency dropped & held."),
    Block("11", "First item with code"),
    Block("12", "Second item"),
    Block("14", "A naïve café plan cut 180 ms to 120 ms."),
]
# Each quote and the lines it is found on, None when it is not found. The page's unit carries the
# same cases (tests/av/riddle/client/quote.test.mjs): a change here is a change there.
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


# def test_a_quote_is_found_by_its_letters():
#     assert anchor.letters("A naïve Café, 2 cups") == "anaïvecafé2cups"
#     lines = {quote: (found := anchor.find(BLOCKS, quote)) and found.lines for quote in CASES}
#     assert lines == CASES
#     # Two items hold the word, and the first match wins.
#     assert anchor.find(BLOCKS, "item") == Found("11", "item")


# def test_a_quote_across_blocks_names_all_their_lines():
#     assert anchor.find(BLOCKS, "held. First item") == Found("9-11", "held. First item")
#     # The page shows a footnote at its end, and the file has it higher up.
#     footnote = [Block("30", "as the trial showed."), Block("5", "Trial of 2023.")]
#     assert anchor.find(footnote, "showed. Trial") == Found("5-30", "showed. Trial")


# def test_found_words_are_the_notes_own():
#     assert anchor.find(BLOCKS, "P50 LATENCY, dropped") == Found("9", "p50 latency dropped")


# def test_found_words_end_with_the_combining_marks_of_their_last_letter():
#     # "é" written as e and a combining acute: the mark is no letter, and it is part of the one before it.
#     blocks = anchor.shown(
#         '<p data-sourcepos="3:1-3:40">Over cafe\u0301 man\u0303ana, then.</p>\n'
#         '<p data-sourcepos="5:1-5:17">सब को नमस्ते कहा।</p>'
#     )
#     for quote in ("Over cafe\u0301", "cafe\u0301 man\u0303ana", "को नमस्ते"):
#         found = anchor.find(blocks, quote)
#         assert found is not None and found.words == quote, ascii(quote)
#         assert anchor.find(blocks, found.words) == found, ascii(quote)
#     # The marks never decide, and the note's own are answered: here the quote has none.
#     assert anchor.find(blocks, "OVER CAFE", "3") == Found("3", "Over cafe\u0301")
#     # The last letter ends its block, and a mark of the block after it is not taken.
#     ends = [Block("7", "A cafe"), Block("8", "\u0301 plan")]
#     assert anchor.find(ends, "cafe") == Found("7", "cafe")


# def test_a_quote_with_no_letter_is_found_by_its_characters():
#     # A passage of emoji alone has no letter to be matched by: it is matched by what is written.
#     thumbs = [Block("3", "Good 👍🏿 so far ✓"), Block("9", "👍🏿 also here, done ✓.")]
#     assert anchor.find(thumbs, " 👍🏿\n") == Found("3", "👍🏿")
#     assert anchor.find(thumbs, "👎") is None
#     # Where it stands twice the lines decide, as they do for words.
#     assert anchor.find(thumbs, "👍🏿", "9") == Found("9", "👍🏿")
#     assert anchor.find(thumbs, "👍🏿", "7") == Found("9", "👍🏿")
#     # Copied from the source as a link, it is the link's text, which is what the page shows.
#     assert anchor.find(thumbs, "[✓](https://x.test/done)") == Found("3", "✓")
#     # From one block into the next, with nothing but white space between, and what was found is found again.
#     across = anchor.find(thumbs, "✓👍🏿")
#     assert across == Found("3-9", "✓ 👍🏿")
#     assert anchor.find(thumbs, across.words) == across


# A note of signs. Each sign of SIGNS stands in it, and none shows by itself as a picture or a symbol:
# punctuation, a soft hyphen, a zero-width space, a combining accent, the selector of the heart, the
# joiner of the coder, the tone of the thumb, and a key cap whose base is punctuation.
SIGNED = [
    Block("3", "Ship it 👍🏽 on Friday. We ❤\ufe0f speed, the team 👩\u200d💻 agrees... cafe\u0301 first;"),
    Block("5", "soft\u00adhyphen and zero\u200bwidth (see above). Press #\ufe0f\u20e3 to end."),
]
SIGNS = [".", "...", ").", ";", "\u00ad", "\u200b", "\u0301", "\ufe0f", "\u200d", "\U0001f3fd", "#\ufe0f\u20e3", ". \u200d\ufe0f", " \n\t"]


# @pytest.mark.parametrize("quote", SIGNS, ids=[ascii(sign) for sign in SIGNS])
# def test_a_quote_of_signs_that_show_nothing_by_themselves_stands_nowhere(quote):
#     assert all(sign in SIGNED[0].text + SIGNED[1].text for sign in quote if not sign.isspace())  # each is in the note
#     assert anchor.find(SIGNED, quote) is None
#     assert anchor.find(SIGNED, quote, "3") is None


# def test_an_emoji_is_found_with_the_rest_of_its_character():
#     # Quoted as its base alone, each is found as the note has it: with its tone, its selector, and what it is joined to.
#     assert anchor.find(SIGNED, "👍") == Found("3", "👍🏽")
#     assert anchor.find(SIGNED, "❤") == Found("3", "❤\ufe0f")
#     assert anchor.find(SIGNED, "👩") == Found("3", "👩\u200d💻")
#     # What was found is found again, on its lines.
#     for quote in ("👍", "❤", "👩"):
#         found = anchor.find(SIGNED, quote)
#         assert found is not None and anchor.find(SIGNED, found.words, found.lines) == found, quote
#     # The rest of a character is looked for in its own block alone.
#     ends = [Block("7", "Fine 👍"), Block("8", "🏽 then")]
#     assert anchor.find(ends, "👍") == Found("7", "👍")


# The cases the page's rule is held to as well: tests/av/riddle/client/quote.test.mjs reads the same
# file. Each text is one block, on the line of its number. One given as a list is a block that markup
# cuts into text nodes: the page looks in the nodes, and the server reads the block's text whole. A
# case with a `prefix` has the text that stood before the quote when it was selected, and both sides
# look in all the texts.
SHARED = json.loads((Path(__file__).parent / "client" / "quote_cases.json").read_text())


# @pytest.mark.parametrize("case", SHARED, ids=[case["why"] for case in SHARED])
# def test_the_server_finds_what_the_page_finds(case):
#     blocks = [Block(f"{line}", text if isinstance(text, str) else "".join(text)) for line, text in enumerate(case["texts"], 1)]
#     found = anchor.find(blocks, case["quote"], prefix=case.get("prefix", ""))
#     assert (found and [found.lines, found.words]) == case["found"]


# def test_a_quote_copied_from_the_source_is_found():
#     blocks = anchor.shown(SAMPLE, after_line=5)
#     link = "because [p50 latency](https://x.test/p50) dropped"
#     assert anchor.find(blocks, link) == Found("9", "because p50 latency dropped")
#     assert anchor.find(blocks, "1. First item with `code`") == Found("11", "First item with code")
#     assert anchor.find(blocks, '```python\nprint("hi")\n```') == Found("18-20", 'print("hi')


# def test_a_quote_that_is_not_in_the_words_is_not_found():
#     blocks = anchor.shown(SAMPLE, after_line=5)
#     for quote in ("...!?", "", "```", "p99 latency", "Decide by Friday"):
#         assert anchor.find(blocks, quote) is None, quote
#     # The goal is in the front matter alone: read without after_line it is words like any other.
#     assert anchor.find(anchor.shown(SAMPLE), "Decide by Friday") == Found("1-5", "Decide by Friday")


# def test_what_was_found_is_found_again():
#     # Words the note shows. In a quote copied from the source the first would start with a list
#     # number and the second would hold a link's address, and neither is read that way when the
#     # quote is found as it stands.
#     year = [Block("3", "2024. Revenue grew by a third")]
#     assert anchor.find(year, "2024. Revenue grew by a third") == Found("3", "2024. Revenue grew by a third")
#     written = [Block("5", "Write [label](https://x.test/a) for a link")]
#     assert anchor.find(written, "Write [label](https://x.test/a) for a link") == Found(
#         "5", "Write [label](https://x.test/a) for a link"
#     )
#     # The quote is one line, and the note's own words for it start a line with the number.
#     wrapped = [Block("3-4", "We shipped it in\n2024. Then usage doubled.")]
#     assert anchor.find(wrapped, "shipped it in 2024. Then usage") == Found("3-4", "shipped it in\n2024. Then usage")
#     # Every quote a test of this file finds, with the blocks it is found in.
#     sample = anchor.shown(SAMPLE, after_line=5)
#     found_cases = [
#         (year, "2024. Revenue grew by a third"),
#         (written, "Write [label](https://x.test/a) for a link"),
#         (wrapped, "shipped it in 2024. Then usage"),
#         *((BLOCKS, quote) for quote, lines in CASES.items() if lines),
#         (BLOCKS, "item"),
#         (BLOCKS, "P50 LATENCY, dropped"),
#         ([Block("30", "as the trial showed."), Block("5", "Trial of 2023.")], "showed. Trial"),
#         (sample, "because [p50 latency](https://x.test/p50) dropped"),
#         (sample, "1. First item with `code`"),
#         (sample, '```python\nprint("hi")\n```'),
#         (anchor.shown(SAMPLE), "Decide by Friday"),
#     ]
#     for blocks, quote in found_cases:
#         found = anchor.find(blocks, quote)
#         assert found is not None, quote
#         assert anchor.find(blocks, found.words) == found, quote


# Words that stand twice. A thought on the second passage was stored on line 10, before a paragraph was added above it.
TWICE = [
    Block("4", "Why a cache"),
    Block("6", "One entry serves every user."),
    Block("8", "A paragraph added since."),
    Block("12", "Here too one entry serves every user, so a miss is paid once."),
]
SERVES = "one entry serves every user"


# def test_with_no_match_on_the_lines_the_nearest_one_is_found():
#     assert anchor.find(TWICE, SERVES, "10") == Found("12", "one entry serves every user")
#     assert anchor.find(TWICE, SERVES, "7") == Found("6", "One entry serves every user")
#     # As close to both: the earlier one.
#     assert anchor.find(TWICE, SERVES, "9") == Found("6", "One entry serves every user")
#     # The first line given is the one that counts, whatever follows it.
#     assert anchor.find(TWICE, SERVES, "10-11") == Found("12", "one entry serves every user")
#     assert anchor.find(TWICE, SERVES, "7-11") == Found("6", "One entry serves every user")
#     assert anchor.find(TWICE, SERVES, "14-12") == Found("12", "one entry serves every user")
#     # A match's first line is the one that counts too: this one starts on 2, and 12 is nearer 8.
#     long = [Block("2-9", "One entry\nserves every user."), Block("12", "One entry serves every user.")]
#     assert anchor.find(long, SERVES, "8") == Found("12", "One entry serves every user")


# Two matches start on line 6, and the second runs into line 7.
RUNS_ON = [Block("6", "One entry serves every user: one entry serves"), Block("7", "every user, whoever asks.")]


# def test_a_match_on_exactly_the_lines_wins():
#     # red-first: exempt the rule as it was before the nearest match was preferred, kept
#     assert anchor.find(TWICE, SERVES, "12") == Found("12", "one entry serves every user")
#     assert anchor.find(TWICE, SERVES, "6") == Found("6", "One entry serves every user")
#     # Both start on the first line given, and the later one is on exactly the lines.
#     assert anchor.find(RUNS_ON, SERVES, "6-7") == Found("6-7", "one entry serves every user")
#     assert anchor.find(RUNS_ON, SERVES, "6") == Found("6", "One entry serves every user")


# Words that stand once on line 4, twice on line 9 and once on line 14, in other capitals each time:
# the words found tell the place. BEFORE is the text that stands before the second of line 9.
PER = [Block("4", "Costs PER seat."), Block("9", "We cache results Per query or per user."), Block("14", "Per day.")]
BEFORE = "We cache results Per query or "


# def test_of_the_matches_on_the_lines_the_one_the_prefix_stands_before_is_found():
#     assert anchor.find(PER, "per", "9") == Found("9", "Per")
#     assert anchor.find(PER, "per", "9", BEFORE) == Found("9", "per")
#     assert anchor.find(PER, "per", "9", "We cache results ") == Found("9", "Per")
#     # It stands before neither, since the text before the quote was edited: the first, as with no prefix.
#     assert anchor.find(PER, "per", "9", "We keep answers per request or ") == Found("9", "Per")
#     # The lines decide first: this prefix stands before the match on line 4, which is not on the lines.
#     assert anchor.find(PER, "per", "9", "Costs ") == Found("9", "Per")
#     # A prefix that reaches back into the block before is held against the letters of both blocks.
#     assert anchor.find(PER, "per", "9", "Costs PER seat. We cache results ") == Found("9", "Per")
#     assert anchor.find(PER, "per", "9", "Costs PER seat. We cache results Per query or ") == Found("9", "per")


# def test_a_prefix_decides_wherever_the_first_of_several_matches_would_win():
#     # With no lines, or none that can be read, every match is as good.
#     assert anchor.find(PER, "per") == Found("4", "PER")
#     assert anchor.find(PER, "per", prefix=BEFORE) == Found("9", "per")
#     assert anchor.find(PER, "per", "x", BEFORE) == Found("9", "per")
#     # With no match on the lines the nearest still wins: the prefix decides between the two as near on line 9,
#     # and it does not take the thought to a line further off.
#     assert anchor.find(PER, "per", "10", BEFORE) == Found("9", "per")
#     assert anchor.find(PER, "per", "5", BEFORE) == Found("4", "PER")
#     # Lines 4 and 14 are as near line 9, whose paragraph is gone: the earlier one, or the one the prefix stands before.
#     gone = [PER[0], PER[2]]
#     assert anchor.find(gone, "per", "9") == Found("4", "PER")
#     assert anchor.find(gone, "per", "9", "PER seat. ") == Found("14", "Per")
#     assert anchor.find(gone, "per", "9", BEFORE) == Found("4", "PER")


# A quote copied from markdown source. WRITTEN shows it as it stands on line 12 and as the link it
# is on line 4; DRAWN shows the link alone, twice.
LINK = "Write [label](https://x.test/a) for a link"
WRITTEN = [Block("4", "Write label for a link"), Block("12", "Write [label](https://x.test/a) for a link")]
DRAWN = [Block("4", "Write label for a link"), Block("12", "Write label for a link")]


# def test_the_quote_as_shown_is_preferred_to_one_read_as_source():
#     # Line 4 is the nearer, and its match is of the quote read as source.
#     assert anchor.find(WRITTEN, LINK, "5") == Found("12", LINK)
#     assert anchor.find(WRITTEN, LINK, "4") == Found("4", "Write label for a link")
#     assert anchor.find(WRITTEN, LINK) == Found("12", LINK)
#     # As shown the quote is nowhere: the nearest of the matches read as source.
#     assert anchor.find(DRAWN, LINK, "10") == Found("12", "Write label for a link")
#     assert anchor.find(DRAWN, LINK, "5") == Found("4", "Write label for a link")


# def test_lines_that_cannot_be_read_find_the_first_match():
#     # red-first: exempt the rule as it was before the nearest match was preferred, kept
#     # The page shows a footnote at its end, so the first match is not the one on the lowest line.
#     footnote = [Block("30", "as the trial showed."), Block("5", "The trial showed it in 2023.")]
#     # The last is a number of more digits than `int` reads.
#     for lines in ("", "x", "-3", "9" * 5000):
#         assert anchor.find(footnote, "trial showed", lines) == Found("30", "trial showed"), lines[:9]
#     assert anchor.find(DRAWN, LINK, "x") == Found("4", "Write label for a link")


# def test_a_line_number_of_ten_digits_is_not_read():
#     # red-first: exempt the Base reads nine digits and no tenth, and no test holds where it stops: `{1,10}` is its red
#     twice = [Block("5", "The trial showed it in 2023."), Block("30", "As the trial showed.")]
#     # Ten digits are the line of no note: the first match wins, as with no lines given.
#     assert anchor.find(twice, "trial showed", "1234567890") == Found("5", "trial showed")
#     # Nine are read, and of the two matches line 30 is the nearer.
#     assert anchor.find(twice, "trial showed", "999999999") == Found("30", "trial showed")


# @pytest.mark.timing
# def test_the_notes_letters_are_built_once():
#     # red-first: exempt the speed assertion is unchanged; only its selection by the timing tier changed
#     # A note of 2,000 paragraphs of one line each, and a quote of every tenth one with its line.
#     passages = [f"Part {n}: entry {n} of the cache serves every user, so a miss is paid once" for n in range(1, 2001)]
#     html = "\n".join(f'<p data-sourcepos="{n}:1-{n}:{len(text)}">{text}</p>' for n, text in enumerate(passages, 1))
#     blocks = anchor.shown(html)
#     plain = list(blocks)
#     quotes = [(text, f"{n}") for n, text in enumerate(passages, 1)][9::10]
#     assert (len(plain), len(quotes), quotes[-1][1]) == (2000, 200, "2000")
#
#     def best_of_three(act):
#         took = []
#         for _ in range(3):
#             start = time.perf_counter()
#             answer = act()
#             took.append(time.perf_counter() - start)
#         return min(took), answer
#
#     one, found = best_of_three(lambda: anchor.find(plain, *quotes[-1]))
#     assert found == Found("2000", passages[-1])
#     many, all_found = best_of_three(lambda: [anchor.find(blocks, quote, lines) for quote, lines in quotes])
#     assert all_found == [Found(lines, quote) for quote, lines in quotes]
#     # Two times taken one after the other, so load moves both. With the letters built for every
#     # quote, the 200 take near 200 times the one.
#     assert many < 25 * one, f"200 quotes took {many / one:.0f} times one"


# def test_what_shown_answers_reads_as_the_list_of_its_blocks():
#     # red-first: exempt a caller reads the answer as the list it was before it held the letters
#     html = '<h1 data-sourcepos="1:1-1:7">Cache</h1>\n<p data-sourcepos="3:1-4:11">One entry serves\nevery user.</p>'
#     blocks = anchor.shown(html)
#     plain = [Block("1", "Cache"), Block("3-4", "One entry serves\nevery user.")]
#     assert blocks == plain and plain == blocks
#     assert len(blocks) == 2
#     assert (blocks[0], blocks[1], blocks[-1]) == (plain[0], plain[1], plain[1])
#     assert list(blocks) == plain and blocks[1:] == plain[1:]
#     assert anchor.shown("") == []
#     assert anchor.find(blocks, "cache. one entry") == Found("1-4", "Cache One entry")
#     for quote, lines in ((SERVES, ""), (SERVES, "3-4"), ("cache. one entry", "2"), ("cache", "9"), ("a miss", "")):
#         assert anchor.find(blocks, quote, lines) == anchor.find(plain, quote, lines), quote
