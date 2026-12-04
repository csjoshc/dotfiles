"""What text a passage holds in a real Chrome, across the source's own markup. Every test names with
`# browser reason:` the one assertion a component or route test cannot make."""

import pytest
from browser_support import (
    ROW,
    WIDTH,
    at,
    html_page,
    line,
    placed,
    wait_for,
)
from page_support import (
    comment_mode,
    drag,
    select_row,
    send_comment,
)

pytestmark = pytest.mark.e2e


def test_a_selection_across_a_script_on_an_html_page_carries_only_what_is_shown(show, page, tmp_path):
    # browser reason: a real drag across a script and hidden blocks carries only painted text
    site = tmp_path / "site"
    site.mkdir()
    # Each paragraph's first word is in a box of a known width, so the place where the next word starts is known.
    lead = 150
    first_word = f'<span style="display:inline-block;width:{lead}px">{{}}</span>'
    # Between the two paragraphs: source the browser runs, a paragraph that is not rendered and one that is
    # invisible. The span around "text" has no box of its own, and its text is shown all the same.
    (site / "report.html").write_text(
        html_page(
            line(0, first_word.format("Intro ") + '<span style="display: contents">text</span> here.'),
            "<script>var hiddenChartCode = 1;</script>",
            "<style>.chart { color: teal; }</style>",
            "<p hidden>Kept for later.</p>",
            '<p style="visibility: hidden">Seen on hover.</p>',
            line(1, first_word.format("Outro") + " text <em>here</em>."),
        )
    )
    page.goto(show(site / "report.html"))
    comment_mode(page)
    # An earlier selection opened the comment box. The user closes it to select again: nothing the page says
    # changes what an open box is about.
    select_row(page, 1)
    wait_for(lambda: page.locator("#av-comment").is_visible(), "the comment box to open")
    page.locator("#av-comment .av-cancel").click()
    # From before "text" in the first paragraph to after "Outro" in the second.
    drag(page, at(0, lead + 1), at(1, lead + 1))
    filed = send_comment(page, site / "report.html", "say what changed").args
    # The source has nothing between the two paragraphs but what is not shown: the space is where they meet.
    assert filed["selection"] == "text here. Outro"
    assert filed["prefix"] == "Intro "
    # The frame holds the page alone: nothing of av's follows its text, not a line break.
    assert filed["suffix"] == " text here."


def test_the_labels_of_an_inline_svg_are_separated_by_one_space(show, page, tmp_path):
    # browser reason: the browser's text of adjacent SVG labels is one space apart
    site = tmp_path / "site"
    site.mkdir()
    # One label to a row, its letters across the middle of the row, each stretched to 100 pixels, so the place
    # where it ends is known. The source has no white space between two labels.
    labels = "".join(
        f'<text x="0" y="{row * ROW + 27}" textLength="100" lengthAdjust="spacingAndGlyphs">{label}</text>'
        for row, label in enumerate(["North", "South", "East", "West", "Centre"])
    )
    chart = (
        f'<svg style="position:absolute;left:0;top:0" width="{WIDTH}" height="{5 * ROW}" font-size="20">{labels}</svg>'
    )
    (site / "chart.html").write_text(html_page(chart))
    page.goto(show(site / "chart.html"))
    comment_mode(page)
    drag(page, at(2, 1), at(2, 99))  # from inside the first letter of "East" to inside its last
    filed = send_comment(page, site / "chart.html", "move this label").args
    assert filed["selection"] == "East"
    assert filed["prefix"] == "North South "
    assert filed["suffix"].rstrip() == " West Centre"


def test_a_word_written_as_two_inline_elements_stays_one_word(show, page, tmp_path):
    # browser reason: two inline halves of a word are one word in the browser's text
    site = tmp_path / "site"
    site.mkdir()
    # The source has no white space anywhere. The two cells and the two paragraphs are laid out apart; the two
    # halves of "March" share a line.
    (site / "report.html").write_text(
        html_page(
            f"<table {placed(0)}><tr><td>North</td><td>South</td></tr></table>",
            line(1, "<em>Mar</em><strong>ch</strong>"),
            line(2, "came in under plan"),
        )
    )
    page.goto(show(site / "report.html"))
    comment_mode(page)
    select_row(page, 1)
    filed = send_comment(page, site / "report.html", "say by how much").args
    assert filed["selection"] == "March"
    assert filed["prefix"] == "North South "
    assert filed["suffix"].rstrip() == " came in under plan"


@pytest.mark.parametrize(
    ("details", "passage"),
    [
        ("details", "Sales rose. Method Costs fell."),
        ("details open", "Sales rose. Method figures before rounding Costs fell."),
    ],
    ids=["closed", "open"],
)
def test_bare_text_in_a_closed_details_is_left_out_of_a_passage(show, page, tmp_path, details, passage):
    # browser reason: a closed details' bare text is not painted, so not selected
    site = tmp_path / "site"
    site.mkdir()
    # "figures before rounding" is in no element of its own: its parent is the details, which is rendered
    # open or closed. Open, the details shows it on the row below its summary.
    (site / "report.html").write_text(
        html_page(
            line(0, "Sales rose."),
            f"<{details} {placed(1)}><summary>Method</summary>figures before rounding</details>",
            line(3, "Costs fell."),
        )
    )
    page.goto(show(site / "report.html"))
    comment_mode(page)
    drag(page, at(0, 1), at(3, WIDTH - 1))  # from the start of the first paragraph to the end of the second
    filed = send_comment(page, site / "report.html", "say which figures").args
    assert filed["selection"] == passage
    # The selection takes in every text of the page, so the text before and after it has none of the details.
    assert (filed["prefix"], filed["suffix"].strip()) == ("", "")
