"""The HTML report's interactive parts, driven in a real (headless) browser.

Skipped when Playwright's Chromium is not installed
(uv run playwright install chromium).
"""

import pytest
from conftest import RepoBuilder
from helpers import (
    commented_documents,
    highlighted,
    open_report,
    two_files,
)

from prosediff import Options, compare, compare_paths, render

sync_api = pytest.importorskip("playwright.sync_api")

NOTE = '[Old remark.]{.comment-start id="1" author="Anna" date="2026-09-23T10:15:00Z"}'


@pytest.fixture(scope="module")
def page_file(tmp_path_factory):
    """An HTML report with two changes far apart in a Markdown file (so unchanged
    lines are folded between them), bold text, and a new comment between
    them; built once, as no test changes it."""
    tmp_path = tmp_path_factory.mktemp("page")
    builder = RepoBuilder(tmp_path / "repo")
    lines = [f"Line {i} of the text." for i in range(40)]
    builder.write("doc.md", "\n".join(lines) + "\n")
    base = builder.commit("first")
    lines[20] += NOTE  # a new comment, on a line whose text did not change
    lines[1] = "Line 1 with **bold** words."
    lines[38] = "Line 38 changed."
    builder.write("doc.md", "\n".join(lines) + "\n")
    target = builder.commit("second")
    out = tmp_path / "page.html"
    out.write_text(
        render(compare(builder.path, base, target, Options(context=3))), encoding="utf-8"
    )
    return out


@pytest.fixture
def page(browser, page_file):
    context = browser.new_context()
    p = context.new_page()
    # an error in the report's script fails the test: it stops all the rest
    errors = []
    p.on("pageerror", lambda e: errors.append(e))
    p.goto(page_file.as_uri())
    yield p
    context.close()
    assert not errors, errors


def test_the_margin_holds_a_card_for_each_comment(page):
    """Beside the row it is in, a card for each comment: whether it is new,
    who wrote it and when, and what it says; the top bar counts them."""
    card = page.locator(".card")
    assert card.count() == 1
    assert card.locator(".chip").inner_text() == "new comment"
    assert card.locator(".who").inner_text() == "Anna"
    assert card.locator(".when").inner_text() == "2026-09-23 10:15"
    assert "Old remark." in card.locator(".body").inner_text()
    row = card.locator("xpath=ancestor::tr")
    assert "Line 20" in row.inner_text() and row.is_visible()
    # beside its row, level with it
    assert abs(card.bounding_box()["y"] - row.bounding_box()["y"]) < 12
    assert page.locator(".comment-counter").inner_text() == "1"
    # comments are no tooltips: the card says it all
    page.locator("td.code .comment").first.hover()
    assert not page.locator("#tip").is_visible()


def test_printed_page(browser, page_file):
    """Printed, even from a browser in dark mode: light colours, the top bar
    left out, the cards beside their rows, quiet folds, the column headings
    of each file repeated on every page."""
    context = browser.new_context(color_scheme="dark")
    p = context.new_page()
    p.goto(page_file.as_uri())

    def style(selector, prop, pseudo="null"):
        return p.locator(selector).first.evaluate(
            f"e => getComputedStyle(e, {pseudo}).getPropertyValue('{prop}')"
        )

    assert style("body", "background-color") != "rgb(255, 255, 255)"
    assert style("thead.print", "display") == "none"
    p.emulate_media(media="print")
    assert style("body", "background-color") == "rgb(255, 255, 255)"
    assert style(".toolbar", "display") == "none"
    assert style("thead.print", "display") == "table-header-group"
    assert style(".expand .verb", "display") == "none"
    assert style(".expand", "content", "'::before'") == "none"  # no arrow on paper
    assert style(".card", "display") == "block" and style(".stack", "position") == "static"
    assert style("tr.skip td", "background-color") == "rgba(0, 0, 0, 0)"
    context.close()


def test_next_and_previous_change(page):
    counter = page.locator(".toolbar .counter")
    # two edits, and a paragraph that only gained a comment, in between
    assert counter.inner_text() == "3"
    assert counter.get_attribute("data-help") == "3 changes"
    page.keyboard.press("n")
    assert counter.inner_text() == "1 / 3"
    assert counter.get_attribute("data-help") == "Change 1 of 3"
    page.keyboard.press("n")
    assert counter.inner_text() == "2 / 3"
    assert "Line 20" in page.locator("tr.current").inner_text()
    page.keyboard.press("n")
    page.keyboard.press("n")  # wraps around
    assert counter.inner_text() == "1 / 3"
    page.keyboard.press("p")
    assert counter.inner_text() == "3 / 3"
    page.click('[data-nav="-1"]')
    assert counter.inner_text() == "2 / 3"


def test_unchanged_lines_and_a_file_open_and_close(page):
    """A fold opens on its own and closes again, its arrow saying which; a
    file closes by its heading, its arrow too, and jumping to a change opens
    it. One file has no list of files and no buttons for all of them; no
    moved passage, no switch for them."""
    arrow = "e => getComputedStyle(e, '::before').content"
    assert page.locator('[data-toggle="passages"]').count() == 0
    hidden = page.locator("tbody[hidden]").first
    assert not hidden.is_visible()
    folds = page.locator("tbody[hidden]").count()
    fold = page.locator(".expand").first
    assert fold.evaluate(arrow) == '"▸"' and "show" in fold.inner_text()
    fold.click()
    assert page.locator("tbody[hidden]").count() == folds - 1
    assert page.get_by_text("Line 10 of the text.").first.is_visible()
    assert fold.evaluate(arrow) == '"▾"' and "hide" in fold.inner_text()
    fold.click()
    assert page.locator("tbody[hidden]").count() == folds
    assert not page.get_by_text("Line 10 of the text.").first.is_visible()
    assert fold.evaluate(arrow) == '"▸"' and fold.get_attribute("aria-expanded") == "false"
    assert page.locator('[data-files], nav[aria-label="Changed files"]').count() == 0
    summary = page.locator("details.file > summary")
    assert summary.evaluate(arrow) == '"▾"'
    summary.click()
    assert not page.evaluate("document.querySelector('details.file').open")
    assert summary.evaluate(arrow) == '"▸"'
    page.keyboard.press("n")
    assert page.evaluate("document.querySelector('details.file').open")


def test_files_listed_and_opened_and_closed_all_at_once(browser, tmp_path):
    """Two files: listed, each linked, and closed and opened all at once."""
    old, new = tmp_path / "old", tmp_path / "new"
    for side, text in ((old, "One.\n"), (new, "Two.\n")):
        side.mkdir()
        (side / "a.md").write_text(text, encoding="utf-8")
        (side / "b.md").write_text(text, encoding="utf-8")
    page = open_report(browser, tmp_path, compare_paths(old, new))
    assert page.locator("nav a").all_inner_texts() == ["a.md", "b.md"]
    assert "2 files changed" in page.inner_text(".files-changed")
    switch = page.locator("[data-files]")  # one switch: all files open, or all closed
    assert switch.get_attribute("aria-pressed") == "true"
    switch.click()
    assert page.evaluate("[...document.querySelectorAll('details.file')].every(d => !d.open)")
    assert switch.get_attribute("aria-pressed") == "false"
    page.locator("details.file > summary").first.click()  # one opened: not all
    assert switch.get_attribute("aria-pressed") == "false"
    switch.click()
    assert page.evaluate("[...document.querySelectorAll('details.file')].every(d => d.open)")
    assert switch.get_attribute("aria-pressed") == "true"


def test_view_menu_opens_and_closes(page):
    """The View menu holds the switches few use: its button opens it, a
    switch leaves it open, Escape or a click outside closes it. In a
    browser it has no Zoom, the browser's own zooming the page."""
    panel = page.locator("#view-menu")
    button = page.locator(".menu-button[aria-controls=view-menu]")
    assert not panel.is_visible()
    button.click()
    assert panel.is_visible() and button.get_attribute("aria-expanded") == "true"
    names = panel.locator(".label:visible").all_inner_texts()
    assert names == [
        "Lines between moves",
        "One column",
        "Formatted",
        "Heading numbers",
        "Change highlights",
        "Formatting changes",
        "Paragraph spacing",
    ]
    page.keyboard.press("Control+Equal")
    assert page.inner_text(".zoom-value") == "100%"
    page.click('[data-toggle="formats"]')
    assert panel.is_visible() and "formats" not in page.evaluate("document.body.className")
    page.keyboard.press("Escape")
    assert not panel.is_visible() and button.get_attribute("aria-expanded") == "false"
    button.click()
    page.mouse.click(5, 300)
    assert not panel.is_visible()


def test_change_highlights_switched_off(browser, tmp_path):
    """Change highlights, on by default, off by its switch in the View menu
    or by h: no background on changed words, nor on a line removed or
    added; the gutters keep their tint. Remembered across a reload."""
    old, new = tmp_path / "a.md", tmp_path / "b.md"
    old.write_text("One word here.\n\nGone line.\n", encoding="utf-8")
    new.write_text("One other here.\n\nNew line added here.\n", encoding="utf-8")
    page = open_report(browser, tmp_path, compare_paths(old, new, Options(context=None)))

    def background(selector):
        return page.locator(selector).first.evaluate("e => getComputedStyle(e).backgroundColor")

    def tint(selector):
        return page.locator(selector).first.evaluate(
            "e => getComputedStyle(e).getPropertyValue('--tint').trim()"
        )

    clear = "rgba(0, 0, 0, 0)"
    assert background("ins") != clear and background("del") != clear
    assert page.get_attribute('[data-toggle="highlights"]', "aria-pressed") == "true"
    page.click(".menu-button[aria-controls=view-menu]")
    page.click('[data-toggle="highlights"]')
    assert background("ins") == clear and background("del") == clear
    assert tint("tr.replace td.code.right") == "transparent"
    for row in ("tr.insert td.code.right", "tr.delete td.code.left"):
        if page.locator(row).count():
            assert tint(row) == "transparent"
    assert tint("tr.replace td.no.r") != "transparent"  # the gutter still marks it
    page.reload()
    assert background("ins") == clear
    page.keyboard.press("h")
    assert background("ins") != clear
    page.context.close()


def test_views_are_remembered(page):
    """One column (u) and raw Markdown (f): each switched on by its key,
    remembered across a reload, switched off by its button. An edited line
    is never tinted as a whole: only its changed words are."""

    def edited_line_colour():
        cell = page.locator("tr.replace td.right").first
        return cell.evaluate("e => getComputedStyle(e).getPropertyValue('--tint').trim()")

    # the defaults: two columns, formatted
    assert "unified" not in page.evaluate("document.body.className")
    assert not page.locator(".s-syn").first.is_visible()
    assert page.get_attribute('[data-toggle="formatted"]', "aria-pressed") == "true"
    assert page.locator(".s-strong").first.evaluate("e => getComputedStyle(e).fontWeight") == "700"
    assert edited_line_colour() == "transparent"
    for key in "uf":
        page.keyboard.press(key)
    # an unchanged row shows its new side only, its cards beside it
    left = page.locator("tr.equal td.left").first
    assert left.evaluate("e => getComputedStyle(e).display") == "none"
    assert page.locator(".s-syn").first.is_visible()
    assert edited_line_colour() == "transparent"
    assert page.locator(".card").is_visible()
    assert page.get_attribute('[data-toggle="unified"]', "aria-pressed") == "true"
    page.reload()
    assert "unified" in page.evaluate("document.body.className")
    assert page.locator(".s-syn").first.is_visible()
    page.click(".menu-button[aria-controls=view-menu]")  # in the View menu
    page.click('[data-toggle="unified"]')
    assert "unified" not in page.evaluate("document.body.className")


def test_toolbar_help_tooltips(page):
    """The toolbar's buttons explain themselves on hover; a change, or the
    row it is in, shows nothing."""
    tip = page.locator("#tip")
    # no browser tooltip
    assert page.locator(".toolbar [title], table [title]").count() == 0
    page.locator("ins").first.hover()
    assert not tip.is_visible()
    box = page.locator("tr.replace td.code.right").first.bounding_box()
    page.mouse.move(box["x"] + box["width"] - 3, box["y"] + box["height"] - 3)
    assert not tip.is_visible()
    page.click(".menu-button[aria-controls=view-menu]")
    page.hover('[data-toggle="formatted"]')
    assert tip.is_visible()
    assert tip.locator("b").inner_text() == "Formatted"
    assert tip.locator(".when").inner_text() == "key: f"
    page.hover('[data-toggle="highlights"]')
    assert tip.locator("b").inner_text() == "Change highlights"
    page.mouse.move(0, 300)
    assert not tip.is_visible()
    page.hover("[data-review]")
    assert tip.locator("b").inner_text() == "Review"
    page.click("[data-review]")  # clicked, its help goes
    assert not tip.is_visible()


def test_space_between_paragraphs(page):
    cell = page.locator("tr.replace td.right").first
    gap = "e => parseFloat(getComputedStyle(e).paddingBottom)"
    default = cell.evaluate(gap)
    assert default > 0
    assert page.inner_text(".gap-value") == "0.75"
    page.click(".menu-button[aria-controls=view-menu]")  # in the View menu
    page.click('[data-gap="1"]')
    assert cell.evaluate(gap) > default
    assert page.inner_text(".gap-value") == "1.00"
    page.reload()  # remembered
    assert page.locator("tr.replace td.right").first.evaluate(gap) > default
    for _ in range(20):
        page.keyboard.press("[")
    assert page.locator("tr.replace td.right").first.evaluate(gap) == 0
    assert page.is_disabled('[data-gap="-1"]')
    # an ARIA spinbutton: focused, the arrow keys, Page Up and End step it
    page.click(".menu-button[aria-controls=view-menu]")
    spin = page.get_by_role("spinbutton", name="Space between paragraphs")
    spin.focus()
    page.keyboard.press("ArrowUp")
    assert spin.get_attribute("aria-valuenow") == "0.25"
    assert spin.get_attribute("aria-valuetext") == "0.25 lines"
    page.keyboard.press("PageUp")
    assert spin.get_attribute("aria-valuenow") == "1.25"
    page.keyboard.press("End")
    assert spin.inner_text() == "3.00" and page.is_disabled('[data-gap="1"]')
    page.keyboard.press("n")  # the HTML report's own keys still work from it
    assert page.locator("tr.current").count() == 1


def test_a_card_pins_its_comment_and_the_top_bar_steps_through_them(page):
    """A card clicked pins its comment: its paragraph (where its text ends is
    not known) and its marker marked, the card ringed, until clicked again;
    the top bar's comment arrows (c) do the same, saying which."""
    card = page.locator(".card")
    card.click()
    assert page.locator("td.code.right.pinned").count() == 1
    assert page.locator(".comment.pinned").count() == 1
    assert "active" in card.get_attribute("class")
    card.click()
    assert page.locator("td.code.pinned, .comment.pinned, .card.active").count() == 0
    page.keyboard.press("c")
    assert page.locator(".comment-counter").inner_text() == "1 / 1"
    assert page.locator(".comment.pinned").count() == 1 and "active" in card.get_attribute("class")
    page.keyboard.press("Escape")
    assert page.locator(".comment.pinned, .card.active").count() == 0


def anchored_report(browser, tmp_path, **context_options):
    """A report of a comment added on a few words of one paragraph, and one
    whose words run on into the next paragraph."""
    old, new = tmp_path / "a.md", tmp_path / "b.md"
    old.write_text("One two three four.\n\nFive six seven.\n", encoding="utf-8")
    one = '[Here.]{.comment-start id="1" author="A" date="2026-09-25T10:00:00Z"}'
    two = '[Across.]{.comment-start id="2" author="A" date="2026-09-26T10:00:00Z"}'
    new.write_text(
        f'One {one}two three[]{{.comment-end id="1"}} {two}four.\n\n'
        'Five six[]{.comment-end id="2"} seven.\n',
        encoding="utf-8",
    )
    out = tmp_path / "page.html"
    out.write_text(render(compare_paths(old, new, Options(context=None))), encoding="utf-8")
    page = browser.new_context(**context_options).new_page()
    page.goto(out.as_uri())
    return page


def test_a_comment_pins_the_words_it_is_anchored_to(browser, tmp_path):
    """A comment's card, or its marker, clicked highlights the words it is
    anchored to, not its paragraph, across paragraphs too, until clicked
    again; another comment takes its place; Esc lets go."""
    page = anchored_report(browser, tmp_path)
    here = page.locator(".card", has_text="Here.")
    here.click()
    page.wait_for_function('CSS.highlights.has("pin")', timeout=5_000)
    assert highlighted(page).replace("­", "") == "two three"
    assert page.locator("td.code.pinned").count() == 0
    assert page.locator(".comment.pinned").count() == 1
    assert page.locator(".card.active").all_inner_texts()[0].find("Here.") >= 0
    page.locator(".card", has_text="Across.").click()
    page.wait_for_function(
        'CSS.highlights.get("pin") && CSS.highlights.get("pin").size == 2',
        timeout=5_000,
    )
    first, second = highlighted(page).replace("­", "").split("|")
    assert first == "four." and second.startswith("Five six")
    assert "seven" not in second
    assert page.locator(".comment.pinned, .card.active").count() == 2  # one of each
    page.locator(".card", has_text="Across.").click()
    page.wait_for_function('!CSS.highlights.has("pin")', timeout=5_000)
    assert page.locator(".comment.pinned, .card.active").count() == 0
    # the marker in the text pins as its card does: clicked, Enter, Esc
    marker = page.locator('td.code .comment[data-text="Here."]').first
    marker.click()
    page.wait_for_function('CSS.highlights.has("pin")', timeout=5_000)
    assert highlighted(page).replace("­", "") == "two three"
    assert "Here." in page.locator(".card.active").inner_text()
    marker.click()
    page.wait_for_function('!CSS.highlights.has("pin")', timeout=5_000)
    page.locator('td.code .comment[data-text="Across."]').first.focus()
    page.keyboard.press("Enter")
    page.wait_for_function('CSS.highlights.has("pin")', timeout=5_000)
    page.keyboard.press("Escape")
    page.wait_for_function('!CSS.highlights.has("pin")', timeout=5_000)


def test_comment_whose_words_are_gone_rings_its_marker_only(browser, tmp_path):
    """A comment whose words went (its text ends where it starts) rings its
    marker and highlights nothing: not its paragraph either."""
    old, new = tmp_path / "a.md", tmp_path / "b.md"
    old.write_text("One two.\n", encoding="utf-8")
    note = '[Gone.]{.comment-start id="1" author="A" date="2026-09-25T10:00:00Z"}'
    new.write_text(f'One two.{note}[]{{.comment-end id="1"}}\n', encoding="utf-8")
    page = open_report(browser, tmp_path, compare_paths(old, new, Options(context=None)))
    page.locator(".card").first.click()
    page.wait_for_selector(".comment.pinned", timeout=5_000)
    assert highlighted(page) is None
    assert page.locator("td.code.pinned").count() == 0


def test_tracked_and_formatting_changes(browser, tmp_path):
    """A tracked change kept as markup says who made it and when. Off by
    default, the formatting changes of a document stay out of sight; the
    switch (m) unfolds the lines that have them, marks them and says on
    hover what changed."""
    from helpers import docx_xml, run

    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    new.mkdir()
    (old / "p.md").write_text("The cat sat on the mat.\n", encoding="utf-8")
    (new / "p.md").write_text(
        'The cat [slept]{.insertion author="Riccardo" date="2026-09-25T10:15:00Z"} on the mat.\n',
        encoding="utf-8",
    )
    docx_xml(old / "d.docx", f"<w:p>{run('Some words.')}</w:p><w:p>{run('Old.')}</w:p>")
    docx_xml(
        new / "d.docx",
        f"<w:p>{run('Some ')}{run('words', '<w:rPr><w:b/></w:rPr>')}{run('.')}</w:p>"
        f"<w:p>{run('New.')}</w:p>",
    )
    page = open_report(browser, tmp_path, compare_paths(old, new))
    tip = page.locator("#tip")
    tracked = page.locator(".s-tc-ins").first
    assert "underline" in tracked.evaluate("e => getComputedStyle(e).textDecorationLine")
    tracked.hover()
    assert tip.locator("b").inner_text() == "Tracked insertion"
    assert "by Riccardo" in tip.inner_text() and "2026-09-25 10:15" in tip.inner_text()
    page.mouse.move(0, 0)
    # formatting changes: shown by default, their lines unfolded
    mark = page.locator(".fmt").first
    assert mark.is_visible() and page.locator(".fmt-count").is_visible()
    assert mark.evaluate("e => getComputedStyle(e).borderBottomStyle") == "dotted"
    mark.hover()
    assert tip.locator("b").inner_text() == "Formatting changed"
    assert 'made "words" bold' in tip.inner_text()
    page.mouse.move(0, 0)
    page.keyboard.press("m")  # hidden: no mark, no count
    assert mark.evaluate("e => getComputedStyle(e).borderBottomStyle") == "none"
    assert not page.locator(".fmt-count").is_visible()
    page.context.close()


def folded_docx(tmp_path):
    """Two Word documents of 30 paragraphs: paragraph 12 made bold, the last
    one reworded, the rest unchanged."""
    from helpers import docx_xml, run

    old, new = tmp_path / "old.docx", tmp_path / "new.docx"
    paras = [run(f"Line {i} of the text.") for i in range(30)]
    docx_xml(old, "".join(f"<w:p>{p}</w:p>" for p in paras))
    paras[12] = run("Line 12 of the text.", "<w:rPr><w:b/></w:rPr>")
    paras[29] = run("Line 29 changed.")
    docx_xml(new, "".join(f"<w:p>{p}</w:p>" for p in paras))
    return old, new


def test_a_formatting_change_unfolds_its_line_alone(browser, tmp_path):
    """A line among unchanged ones whose formatting alone changed comes out
    of its fold, the lines before and after it left folded."""
    page = open_report(browser, tmp_path, compare_paths(*folded_docx(tmp_path)))
    split = page.locator("main")
    assert split.locator("tr.fmt-row").first.is_visible()
    folds = split.locator(".expand").all_inner_texts()
    assert [f.replace("show ", "") for f in folds][:2] == [
        "⋯ 12 unchanged lines",
        "⋯ 16 unchanged lines",
    ]
    assert not split.get_by_text("Line 11 of the text.").first.is_visible()
    assert not split.get_by_text("Line 13 of the text.").first.is_visible()
    page.context.close()


def test_paragraphs_with_only_links_added_stay_folded(browser, tmp_path):
    """A paragraph whose only change is a link added (or taken off) stays
    folded among the unchanged ones, unlike other formatting changes; Show
    link changes brings it out alone, Hide link changes folds it back in."""
    from helpers import docx_xml, run

    old, new = folded_docx(tmp_path)
    paras = [run(f"Line {i} of the text.") for i in range(30)]
    paras[5] = (
        f'{run("Line 5 ")}<w:hyperlink w:anchor="b">{run("of the")}</w:hyperlink>{run(" text.")}'
    )
    paras[12] = run("Line 12 of the text.", "<w:rPr><w:b/></w:rPr>")
    paras[29] = run("Line 29 changed.")
    docx_xml(new, "".join(f"<w:p>{p}</w:p>" for p in paras))
    page = open_report(browser, tmp_path, compare_paths(old, new))
    split = page.locator("main")
    link_row = split.locator("tr.links-only")

    def folds():
        return [f.replace("show ", "") for f in split.locator(".expand").all_inner_texts()]

    show = hide = page.locator("[data-links]")  # one switch, on and off
    assert show.get_attribute("aria-label") == "Link changes"
    # the switches at the end of the line of counts
    assert page.locator(".fold-buttons").locator("[data-links]").count() == 1
    assert not link_row.is_visible()
    assert split.locator("tr.fmt-row:not(.links-only)").is_visible()
    assert folds()[:2] == ["⋯ 12 unchanged lines", "⋯ 16 unchanged lines"]
    show.click()
    assert link_row.is_visible()
    assert folds()[:3] == ["⋯ 5 unchanged lines", "⋯ 6 unchanged lines", "⋯ 16 unchanged lines"]
    hide.click()
    assert not link_row.is_visible()
    assert folds()[:2] == ["⋯ 12 unchanged lines", "⋯ 16 unchanged lines"]
    # folded back into an opened fold: it shows, as the lines around it do
    show.click()
    split.locator(".expand").first.click()
    hide.click()
    assert link_row.is_visible() and folds()[0] == "⋯ hide 12 unchanged lines"
    page.context.close()


def test_show_and_hide_all_unchanged_lines(browser, tmp_path):
    """Unchanged lines, a switch drawn as an icon, opens every fold, and
    closes them all again; pressed only while all are open."""
    page = open_report(browser, tmp_path, compare_paths(*folded_docx(tmp_path)))
    split = page.locator("main")
    show = hide = page.locator("[data-unchanged]")
    assert show.get_attribute("aria-label") == "Unchanged lines"
    assert show.locator("svg").count() == 1 and show.inner_text() == ""
    assert show.get_attribute("aria-pressed") == "false"
    show.click()
    assert show.get_attribute("aria-pressed") == "true"
    assert page.locator("tbody[hidden]").count() == 0
    assert split.get_by_text("Line 11 of the text.").first.is_visible()
    assert all(
        v == "true"
        for v in split.locator(".expand").evaluate_all(
            "bs => bs.map(b => b.getAttribute('aria-expanded'))"
        )
    )
    split.locator(".expand").first.click()  # one fold closed: not all open
    assert show.get_attribute("aria-pressed") == "false"
    split.locator(".expand").first.click()
    hide.click()
    assert not split.get_by_text("Line 11 of the text.").first.is_visible()
    assert split.locator("tr.fmt-row").first.is_visible()  # a row brought out stays out
    page.context.close()
    # with several files, the switch of all the files open is an icon as well
    old, new = tmp_path / "o", tmp_path / "n"
    for side, text in ((old, "One.\n"), (new, "Two.\n")):
        side.mkdir()
        (side / "a.md").write_text(text, encoding="utf-8")
        (side / "b.md").write_text(text, encoding="utf-8")
    page = open_report(browser, tmp_path, compare_paths(old, new))
    assert page.locator("[data-files]").locator("svg").count() == 1
    assert not page.locator("[data-unchanged]").is_visible()  # no fold to open
    page.context.close()


def test_line_numbers_line_up(browser, tmp_path):
    """The numbers of the gutter end in one column, whether or not their line
    has a sign (~, +, −) and whether or not it came out of a fold."""
    page = open_report(browser, tmp_path, compare_paths(*folded_docx(tmp_path)))
    page.locator("[data-unchanged]").click()
    ends = page.locator("main td.no.l").evaluate_all("""tds => tds.filter(td => td.offsetParent)
      .map(td => [...td.childNodes].find(n => n.nodeType === 3 && /\\d/.test(n.textContent)))
      .filter(Boolean).map(n => { const r = document.createRange(); r.selectNode(n);
        return Math.round(r.getBoundingClientRect().right); })""")
    assert len(ends) == 30 and len(set(ends)) == 1, ends
    page.context.close()


def test_a_paragraph_folded_and_opened_by_its_number(browser, tmp_path):
    """A click on a paragraph's number folds it to one line; another click,
    on either side's number, opens it again."""
    old, new = tmp_path / "old.md", tmp_path / "new.md"
    words = " ".join(f"word{i}" for i in range(300))
    old.write_text(f"{words} end.\n", encoding="utf-8")
    new.write_text(f"{words} ending.\n", encoding="utf-8")
    page = open_report(browser, tmp_path, compare_paths(old, new))
    row = page.locator("main tr.replace").first
    tall = row.evaluate("r => r.getBoundingClientRect().height")
    row.locator("td.no.l").click()
    assert "folded" in row.get_attribute("class")
    short = row.evaluate("r => r.getBoundingClientRect().height")
    line = row.locator("td.code.left").evaluate("c => parseFloat(getComputedStyle(c).lineHeight)")
    assert short < tall and short < 2 * line + 30, (short, tall, line)
    row.locator("td.no.r").click()
    assert "folded" not in row.get_attribute("class")
    assert row.evaluate("r => r.getBoundingClientRect().height") == tall
    page.context.close()


def test_moved_line_numbers_tell_where(browser, tmp_path):
    """Hovering a moved line's number tells where it went; hovering the
    number where it arrived, where it came from; and whether it was edited
    on the way."""
    old, new = tmp_path / "a.md", tmp_path / "b.md"
    moved = "This paragraph is moved further down in the new version of the text."
    edited = "This paragraph is moved further down in the new version of this text."
    old.write_bytes(f"{moved}\n\nFirst kept paragraph.\n\nSecond kept paragraph.\n".encode())
    new.write_bytes(f"First kept paragraph.\n\nSecond kept paragraph.\n\n{edited}\n".encode())
    page = open_report(browser, tmp_path, compare_paths(old, new, Options(context=None)))
    tip = page.locator("#tip")
    page.locator("tr.moved-out td.no.l").hover()
    # a Markdown file's numbers are its lines, blank ones included
    assert tip.locator("b").inner_text() == "Moved to line 5"
    assert "edited on the way" in tip.inner_text()
    page.locator("tr.moved-in td.no.r").hover()
    assert tip.locator("b").inner_text() == "Moved from line 1"
    page.context.close()


def test_both_splits_switch_counts_and_move_lines(browser, tmp_path):
    """A report holding both splits shows one at a time, the toolbar (or s)
    switching; each tells its counts; a line joins a moved line's ends, and
    the toggle (l), off by default, shows them."""
    old, new = tmp_path / "a.md", tmp_path / "b.md"
    old.write_bytes(
        b"The first sentence stays here. This sentence moves to the end of the text.\n\n"
        b"A middle paragraph that stays.\n"
    )
    new.write_bytes(
        b"The first sentence stays here.\n\n"
        b"A middle paragraph that stays. This sentence moves to the end of the text.\n"
    )
    page = open_report(
        browser,
        tmp_path,
        compare_paths(old, new, Options(context=None)),
        sentences=compare_paths(old, new, Options(context=None, by_sentence=True)),
    )
    paragraphs = page.locator('.split[data-split="paragraph"]')
    sentences = page.locator('.split[data-split="sentence"]')
    assert paragraphs.is_visible() and not sentences.is_visible()
    assert "Paragraphs: 2 changed" in paragraphs.locator(".units").inner_text()
    page.keyboard.press("s")
    assert sentences.is_visible() and not paragraphs.is_visible()
    assert "1 moved" in sentences.locator(".units").inner_text()
    switch = page.locator("[data-split-switch]")
    assert switch.get_attribute("aria-label") == "Compared sentence by sentence"
    page.click(".menu-button[aria-controls=view-menu]")  # the switch in the View menu
    assert switch.locator("svg.sentences").is_visible()
    assert not switch.locator("svg.paragraphs").is_visible()
    sync_api.expect(sentences.locator("svg.move-links")).to_have_count(0)
    page.keyboard.press("l")
    # drawn on the next frame: the assertions wait for it
    sync_api.expect(sentences.locator("svg.move-links path")).to_have_count(1)
    page.keyboard.press("l")
    sync_api.expect(sentences.locator("svg.move-links")).to_have_count(0)
    page.locator("[data-split-switch]").click()
    assert paragraphs.is_visible()
    # each view says which it is by its icon, as does the toolbar, and the
    # other's icon switches to it, from the keyboard too
    shown = paragraphs.locator(".view-switch .shown")
    assert shown.get_attribute("aria-label") == "Paragraph view, shown"
    assert "paragraph by paragraph" in shown.get_attribute("title")
    assert switch.locator(".split-name").text_content() == "Paragraphs"
    other = paragraphs.locator(".view-switch [data-split-to]")
    assert other.get_attribute("aria-label").startswith("Sentence view")
    other.focus()
    page.keyboard.press("Enter")
    assert sentences.is_visible() and not paragraphs.is_visible()
    shown = sentences.locator(".view-switch .shown")
    assert shown.get_attribute("aria-label") == "Sentence view, shown"
    assert switch.locator(".split-name").text_content() == "Sentences"
    # on paper, the view's name instead of its icons
    page.emulate_media(media="print")
    assert sentences.locator(".view-name").inner_text() == "Sentence view"
    assert not shown.is_visible()
    page.context.close()


def test_a_fold_opened_hides_the_headings_below_it(browser, tmp_path):
    """The bar naming the headings of a change goes while the unchanged lines
    above it are unfolded, which show where it is, and comes back when they
    are folded again; the bar of another change stays."""
    body = "\n\n".join(f"Paragraph {i}." for i in range(10))
    old = f"# Intro\n\n{body}\n\nOld aims.\n\n# Methods\n\n{body}\n\nOld data.\n"
    new = f"# Intro\n\n{body}\n\nNew aims.\n\n# Methods\n\n{body}\n\nNew data.\n"
    page = open_report(browser, tmp_path, compare_paths(*two_files(tmp_path, old, new)))
    bars = page.locator("tr.hunk")
    # "Under:" is for screen readers only, so innerText sets it on a line of its own
    assert [" ".join(t.split()) for t in bars.all_inner_texts()] == [
        "Under: 1. Intro",
        "Under: 2. Methods",
    ]
    fold = page.locator(".expand").first
    fold.click()
    assert not bars.nth(0).is_visible() and bars.nth(1).is_visible()
    fold.click()
    assert bars.nth(0).is_visible()
    page.context.close()


def test_moved_passages_switch(browser, tmp_path):
    """The "Moved passages" switch, off by default: a sentence moved from one
    paragraph into another is removed in one place and added in the other,
    the counts without it; on, it is shown as moved and counted, hovering
    either end tells where it went or came from and lights up both, and a
    line joins them; the choice remembered, and the key v turns it back
    off."""
    old, new = tmp_path / "a.md", tmp_path / "b.md"
    moved = "This sentence moves to the end of the text."
    old.write_bytes(f"The first sentence stays here. {moved}\n\nA middle one stays.\n".encode())
    new.write_bytes(f"The first sentence stays here.\n\nA middle one stays. {moved}\n".encode())
    page = open_report(browser, tmp_path, compare_paths(old, new, Options(context=None)))
    switch = page.locator('[data-toggle="passages"]')
    summary = page.locator("details.file summary")
    assert switch.get_attribute("aria-pressed") == "false"
    assert not page.locator("td.left .moved").is_visible()
    assert page.locator("td.left del").filter(has_text="This sentence moves").is_visible()
    assert page.locator("td.right ins").filter(has_text="This sentence moves").is_visible()
    assert "moved passage" not in summary.inner_text()
    page.click(".menu-button[aria-controls=view-menu]")  # the switch in the View menu
    switch.click()
    page.keyboard.press("Escape")
    assert switch.get_attribute("aria-pressed") == "true"
    assert page.locator("td.left .moved").is_visible()
    assert "1 moved passage" in summary.inner_text()
    tip = page.locator("#tip")
    page.locator("td.left .moved").hover()
    assert tip.locator("b").inner_text() == "Moved to line 3"
    sync_api.expect(page.locator(".moved.pair-hot")).to_have_count(2)
    page.locator("td.right .moved").hover()
    assert tip.locator("b").inner_text() == "Moved from line 1"
    page.keyboard.press("l")  # the lines between moves
    sync_api.expect(page.locator("svg.move-links path")).to_have_count(1)
    page.reload()
    assert switch.get_attribute("aria-pressed") == "true"
    page.keyboard.press("v")
    assert not page.locator("td.left .moved").is_visible()
    assert "moved passage" not in summary.inner_text()
    page.context.close()


def test_hide_moved_switch(browser, tmp_path):
    """Hide moved (o), off by default, in the top bar: the two rows of a
    paragraph only moved left out, a paragraph moved and edited still shown,
    the next/previous change stepping over what is hidden; the choice
    remembered."""
    old, new = tmp_path / "a.md", tmp_path / "b.md"
    still = "This paragraph moves to the end of the text, word for word as it was."
    edited = "This other paragraph moves as well, and one of its words is changed."
    rest = ["A first paragraph that stays.", "A second paragraph that stays.", "A third one."]
    old.write_text("\n\n".join([still, edited, *rest]) + "\n", encoding="utf-8")
    new.write_text(
        "\n\n".join([*rest[:2], "A third one, edited.", edited.replace("one", "each"), still])
        + "\n",
        encoding="utf-8",
    )
    page = open_report(browser, tmp_path, compare_paths(old, new, Options(context=None)))
    switch = page.locator('[data-toggle="hidemoved"]')
    pure, kept = page.locator("tr.merely-moved"), page.locator("tr.moved-in:not(.merely-moved)")
    counter = page.locator(".toolbar .counter")
    assert switch.is_visible() and switch.get_attribute("aria-pressed") == "false"
    sync_api.expect(pure).to_have_count(2)
    assert pure.first.is_visible() and kept.is_visible()
    before = int(counter.inner_text())
    page.keyboard.press("o")
    assert switch.get_attribute("aria-pressed") == "true"
    assert not pure.first.is_visible() and not pure.last.is_visible() and kept.is_visible()
    assert int(counter.inner_text()) == before - 2
    for _ in range(before - 2):  # every stop is a row shown
        page.keyboard.press("n")
        assert page.locator("tr.current").is_visible()
    page.reload()
    assert switch.get_attribute("aria-pressed") == "true" and not pure.first.is_visible()
    switch.click()
    assert pure.first.is_visible() and int(counter.inner_text()) == before
    page.context.close()


def test_hide_moved_joins_the_folds_around_a_move(browser, tmp_path):
    """Hide moved leaves out the rows around a move hidden, and the fold
    after it is joined to the fold before: one fold counting both runs of
    unchanged lines, opening them all, the moved paragraph still hidden;
    switched off, the two folds come back."""
    old, new = tmp_path / "a.md", tmp_path / "b.md"
    move = "This paragraph moves into the middle of the text, word for word."
    a = [f"Paragraph A{i} stays where it is." for i in range(5)]
    b = [f"Paragraph B{i} stays where it is." for i in range(5)]
    old.write_text("\n\n".join([move, *a, *b, "The last one."]) + "\n", encoding="utf-8")
    new.write_text("\n\n".join([*a, move, *b, "The last one, edited."]) + "\n", encoding="utf-8")
    page = open_report(browser, tmp_path, compare_paths(old, new, Options(context=0)))
    folds = page.locator(".expand")

    def shown():  # the folds shown, as they read
        return folds.evaluate_all(
            "bs => bs.filter(b => b.offsetParent).map(b => b.textContent.replace('show ', ''))"
        )

    assert shown() == ["⋯ 5 unchanged lines", "⋯ 5 unchanged lines"]
    page.keyboard.press("o")
    assert shown() == ["⋯ 10 unchanged lines"]
    folds.first.click()
    assert page.get_by_text("Paragraph A0").first.is_visible()
    assert page.get_by_text("Paragraph B4").first.is_visible()
    assert not page.locator("tr.merely-moved").first.is_visible()
    assert "hide 10 unchanged lines" in folds.first.inner_text()
    folds.first.click()
    assert not page.get_by_text("Paragraph B4").first.is_visible()
    page.keyboard.press("o")
    assert shown() == ["⋯ 5 unchanged lines", "⋯ 5 unchanged lines"]
    page.context.close()


def test_joined_folds_follow_rows_brought_out_and_folded_back(browser, tmp_path):
    """With Hide moved on, Link changes brings a paragraph out of each of the
    two folds joined around a move, and folds it back: the folds are joined
    again each time, each counting what it opens, and a fold joined to
    another opens and closes with it."""
    from helpers import docx_xml, run

    move = run("This paragraph moves into the middle of the text, word for word.")
    a = [run(f"Paragraph A{i} stays where it is.") for i in range(6)]
    b = [run(f"Paragraph B{i} stays where it is.") for i in range(6)]
    old, new = tmp_path / "old.docx", tmp_path / "new.docx"
    docx_xml(old, "".join(f"<w:p>{p}</w:p>" for p in [move, *a, *b, run("The last one.")]))
    for paras, name in ((a, "A2"), (b, "B3")):  # a link added, nothing else: folded with the rest
        paras[int(name[1])] = (
            f'{run("Paragraph ")}<w:hyperlink w:anchor="x">{run(name)}'
            f"</w:hyperlink>{run(' stays where it is.')}"
        )
    docx_xml(new, "".join(f"<w:p>{p}</w:p>" for p in [*a, move, *b, run("The last, edited.")]))
    page = open_report(browser, tmp_path, compare_paths(old, new))
    folds = page.locator(".expand")

    def shown():  # the folds shown, as they read
        return folds.evaluate_all(
            "bs => bs.filter(b => b.offsetParent).map(b => b.textContent.replace('show ', ''))"
        )

    page.keyboard.press("o")
    assert shown() == ["⋯ 12 unchanged lines"]
    page.locator("[data-links]").click()  # A2 and B3 out of their folds
    assert shown() == ["⋯ 2 unchanged lines", "⋯ 6 unchanged lines", "⋯ 2 unchanged lines"]
    folds.filter(visible=True).nth(1).click()  # A3 to A5 and B0 to B2, together
    assert page.get_by_text("Paragraph A5").first.is_visible()
    assert page.get_by_text("Paragraph B2").first.is_visible()
    assert not page.get_by_text("Paragraph B5").first.is_visible()
    page.locator("[data-links]").click()  # folded back: one fold again
    assert shown() == ["⋯ 12 unchanged lines"]
    page.keyboard.press("o")
    assert shown() == ["⋯ 6 unchanged lines", "⋯ 6 unchanged lines"]
    page.context.close()


def test_margin_only_beside_files_with_cards(browser, tmp_path):
    """Of two files, only the one with a comment has a margin; the other's
    two versions take the whole width."""
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    new.mkdir()
    (old / "a.md").write_text("A line of the text.\n", encoding="utf-8")
    (new / "a.md").write_text(f"A line of the text.{NOTE}\n", encoding="utf-8")
    (old / "b.md").write_text("Another line.\n", encoding="utf-8")
    (new / "b.md").write_text("Another line, changed.\n", encoding="utf-8")
    page = open_report(browser, tmp_path, compare_paths(old, new, Options(context=None)))
    tables = page.locator("details.file table")
    with_card, without = tables.nth(0), tables.nth(1)
    assert with_card.locator("td.notes").first.is_visible()
    assert not without.locator("td.notes").first.is_visible()
    width = without.bounding_box()["width"]
    code = without.locator("td.code").evaluate_all("tds => tds.map(t => t.offsetWidth)")
    assert sum(code[:2]) > 0.8 * width  # the text, not an empty margin, takes the width
    page.context.close()


def test_units_of_prose_and_plain_text_together(browser, tmp_path):
    """Prose and plain text compared together: the counts say lines and
    paragraphs, not lines alone."""
    old, new = tmp_path / "old", tmp_path / "new"
    for side, text in ((old, "One.\n"), (new, "Two.\n")):
        side.mkdir()
        (side / "a.md").write_text(text, encoding="utf-8")
        (side / "b.txt").write_text(text, encoding="utf-8")
    page = open_report(browser, tmp_path, compare_paths(old, new))
    assert page.inner_text(".units").startswith("Lines and paragraphs:")
    assert "lines and paragraphs," in page.inner_text(".files-changed")
    page.context.close()


def test_a_comment_card_shows_its_paragraphs_and_italics(browser, tmp_path):
    """A Word comment's card has a line for each of its paragraphs, the blank
    one too, and its italics."""
    old, new = commented_documents(tmp_path, "docx")
    page = open_report(browser, tmp_path, compare_paths(old, new, Options(context=None)))
    card = page.locator(".card").first
    lines = card.locator(".line")
    assert lines.all_inner_texts() == ["Please cite:", "", "See Research Policy, 49."]
    assert card.locator("i").inner_text() == "Research Policy"
    assert lines.nth(1).evaluate("e => e.getBoundingClientRect().height") > 0
    page.context.close()


def test_review_mode(page):
    """Review mode (r, or its button) lists the changes and the comments down
    the left, and shows the one row the chosen one is in, which a line
    names; Next and Previous (j, k) go through them all; r again ends it."""
    page.keyboard.press("r")
    assert "review" in page.evaluate("document.body.className")
    listing = page.locator("#review-list")
    assert listing.locator("h3").all_text_contents() == ["Changes · 3", "Comments · 1"]
    head = page.locator("#review-head")
    assert head.locator(".which").inner_text() == "Change 1 of 3"
    rows = page.locator("details.file tbody tr:visible")
    assert rows.count() == 1 and "Line 1" in rows.first.inner_text()
    page.click('[data-review-step="1"]')
    assert head.locator(".which").inner_text() == "Change 2 of 3"
    page.keyboard.press("j")
    page.keyboard.press("j")  # past the changes, the comment
    assert head.locator(".which").inner_text() == "Comment 1 of 1"
    assert "paragraph 21" in head.locator(".where").inner_text()
    assert page.locator(".card.active").count() == 1
    page.keyboard.press("k")
    assert head.locator(".which").inner_text() == "Change 3 of 3"
    listing.locator("button", has_text="Old remark.").click()
    assert head.locator(".which").inner_text() == "Comment 1 of 1"
    page.keyboard.press("r")
    assert "review" not in page.evaluate("document.body.className")
    assert page.locator("details.file tbody tr:visible").count() > 3


def test_a_note_on_an_unchanged_line_unfolds_that_line_alone(browser, tmp_path):
    """A problem marked on a line among unchanged ones brings that line out,
    its card beside it, the lines before and after it left folded."""
    from prosediff.assess import Annotation, Assessment

    lines = [f"Line {i} of the text." for i in range(30)]
    old, new = tmp_path / "a.md", tmp_path / "b.md"
    old.write_text("\n".join(lines) + "\n", encoding="utf-8")
    lines[29] = "Line 29 changed."
    new.write_text("\n".join(lines) + "\n", encoding="utf-8")
    a = Assessment("claude", "## Verdict\n**Mixed**.", "m")
    a.annotations = [Annotation("new", "Line 12 of", "the text.", "Vague.", "")]
    page = open_report(browser, tmp_path, compare_paths(old, new), assessment=a)
    split = page.locator("main")
    row = split.locator("tr", has_text="Line 12 of the text.").first
    assert row.is_visible() and split.locator(".card.problem").is_visible()
    folds = split.locator(".expand").all_inner_texts()
    assert [f.replace("show ", "") for f in folds][:2] == [
        "⋯ 12 unchanged lines",
        "⋯ 16 unchanged lines",
    ]
    assert not split.get_by_text("Line 11 of the text.").first.is_visible()
    # brought out, its passage is still highlighted when pinned
    split.locator(".card.problem").click()
    page.wait_for_function('CSS.highlights.has("pin")', timeout=5_000)
    assert highlighted(page).replace("­", "") == "Line 12 of the text."
    page.context.close()


def test_cards_run_on_down_the_margin(browser, tmp_path):
    """The cards of a row taller than it run on down the margin beside the
    rows below that have none, the rows as tall as their text; a row that
    has cards is moved down instead, so they start level with it, never
    after its end; none over another, the file holding them all."""
    old, new = tmp_path / "a.md", tmp_path / "b.md"
    old.write_text("First.\n\nMiddle.\n\nSecond.\n", encoding="utf-8")
    notes = "".join(
        f"[Note {k}, a comment long enough to take a few lines of the margin.]"
        f'{{.comment-start id="{k}" author="A" date="2026-09-25T10:0{k}:00Z"}}'
        for k in range(1, 4)
    )
    new.write_text(
        f'First.{notes}\n\nMiddle.\n\nSecond.[Last.]{{.comment-start id="9" author="B"}}\n',
        encoding="utf-8",
    )
    page = open_report(browser, tmp_path, compare_paths(old, new, Options(context=None)))
    stacks = page.locator(".stack")
    assert stacks.count() == 2
    one, two = stacks.nth(0).bounding_box(), stacks.nth(1).bounding_box()
    first = page.locator("tr", has_text="First.").first.bounding_box()
    middle = page.locator("tr", has_text="Middle.").first.bounding_box()
    second = page.locator("tr", has_text="Second.").first.bounding_box()
    assert first["height"] < one["height"]  # the first row kept its height
    assert one["y"] + one["height"] > middle["y"]  # its cards run on beside Middle
    assert two["y"] >= one["y"] + one["height"]  # under the first, not over it
    assert abs(two["y"] - second["y"]) < 8  # level with its own row
    file = page.locator("details.file").first.bounding_box()
    assert file["y"] + file["height"] >= two["y"] + two["height"]  # the file holds them
    page.context.close()


def test_a_fold_moves_down_below_the_cards(browser, tmp_path):
    """Cards that run past their row's end never cross the fold of
    unchanged lines below it: the fold moves down, also when a long comment
    is shown whole, sliding open and shut, the page staying where it was."""
    lines = [f"Line {k} of the text." for k in range(1, 31)]
    old, new = tmp_path / "a.md", tmp_path / "b.md"
    old.write_text("\n".join(lines) + "\n", encoding="utf-8")
    long = " ".join(f"Remark {k} on this line, told at some length." for k in range(40))
    lines[4] = f'Line 5, changed.[{long}]{{.comment-start id="1" author="A"}}'
    new.write_text("\n".join(lines) + "\n", encoding="utf-8")
    page = open_report(browser, tmp_path, compare_paths(old, new))
    card = page.locator(".card").first

    def clear():
        # both read at once, and waited for: the page lays its cards out anew
        # when its fonts are ready
        return page.wait_for_function(
            """() => {
                const card = document.querySelector(".card").getBoundingClientRect();
                const folds = [...document.querySelectorAll("tr.skip")].filter(r => r.offsetParent);
                return card.bottom <= folds[1].getBoundingClientRect().top;  // after the change
            }""",
            timeout=2_000,
        )

    body = card.locator(".body")
    assert clear() and "clamped" in body.get_attribute("class")
    page.set_viewport_size({"width": 1400, "height": 500})
    page.evaluate("scrollTo(0, document.documentElement.scrollHeight)")  # its end
    at = page.evaluate("scrollY")
    card.get_by_text("Show all").click()
    assert "sliding" in body.get_attribute("class")  # it slides open
    page.wait_for_function(
        "!document.querySelector('.card .body').classList.contains('sliding')", timeout=2_000
    )
    assert card.get_by_text("Show less").is_visible() and clear()
    assert "clamped" not in body.get_attribute("class") and page.evaluate("scrollY") == at
    card.get_by_text("Show less").click()
    page.wait_for_function(
        "document.querySelector('.card .body').classList.contains('clamped')", timeout=2_000
    )
    assert card.get_by_text("Show all").is_visible() and clear()
    page.context.close()


def test_show_all_only_when_the_text_runs_past_its_lines(browser, tmp_path):
    """A card's text is cut to its first lines only when it runs past them
    at the margin's width: a comment that fits in a wide margin has no Show
    all, and gets one in a narrow one."""
    old, new = tmp_path / "a.md", tmp_path / "b.md"
    old.write_text("One line.\n", encoding="utf-8")
    text = " ".join(["A remark of some length on this line."] * 8)  # about 300 characters
    new.write_text(f'One line.[{text}]{{.comment-start id="1" author="A"}}\n', encoding="utf-8")
    page = open_report(browser, tmp_path, compare_paths(old, new))
    more = page.locator(".card .more")
    for width, shown in ((900, False), (200, True)):
        page.evaluate(f"localStorage.setItem('prosediff-notes-width', '{width}')")
        page.reload()
        page.wait_for_timeout(100)
        assert more.is_visible() is shown, width
    page.evaluate("localStorage.removeItem('prosediff-notes-width')")
    page.context.close()


def test_columns_resized_by_dragging_their_handles(page):
    """The line between the old and the new version, and the margin's edge,
    are handles: dragged, they resize the columns, remembered across a
    reload; double-clicked, the table's own widths come back."""
    split, notes = (
        page.locator('.col-resizer[data-resize="split"]'),
        page.locator('.col-resizer[data-resize="notes"]'),
    )
    old_cell = page.locator("tr.replace td.code.left").first
    new_cell = page.locator("tr.replace td.code.right").first
    margin = page.locator("td.notes").first
    before = old_cell.bounding_box()["width"], new_cell.bounding_box()["width"]
    box = split.bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + 40)
    page.mouse.down()
    page.mouse.move(box["x"] - 150, box["y"] + 40, steps=5)
    page.mouse.up()
    after = old_cell.bounding_box()["width"], new_cell.bounding_box()["width"]
    assert after[0] < before[0] - 100 and after[1] > before[1] + 100
    width = margin.bounding_box()["width"]
    box = notes.bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + 40)
    page.mouse.down()
    page.mouse.move(box["x"] - 100, box["y"] + 40, steps=5)
    page.mouse.up()
    assert margin.bounding_box()["width"] > width + 60
    kept = old_cell.bounding_box()["width"]  # its share of what the wider margin leaves
    page.reload()
    assert abs(page.locator("tr.replace td.code.left").first.bounding_box()["width"] - kept) < 3
    page.locator('.col-resizer[data-resize="split"]').dblclick()
    # the two versions sharing their width evenly again
    old_width = page.locator("tr.replace td.code.left").first.bounding_box()["width"]
    new_width = page.locator("tr.replace td.code.right").first.bounding_box()["width"]
    assert abs(old_width - new_width) < 3


def test_column_handles_when_the_table_starts_folded(browser, tmp_path):
    """A table that starts with unchanged lines folded away still has its
    handles, placed by the rows that show."""
    lines = [f"Line {k} of the text." for k in range(1, 31)]
    old, new = tmp_path / "a.md", tmp_path / "b.md"
    old.write_text("\n".join(lines) + "\n", encoding="utf-8")
    lines[24] = 'Line 25, changed.[A note.]{.comment-start id="1" author="A"}'
    new.write_text("\n".join(lines) + "\n", encoding="utf-8")
    page = open_report(browser, tmp_path, compare_paths(old, new))
    assert not page.get_by_text("Line 1 of the text.").first.is_visible()  # folded away
    split = page.locator('.col-resizer[data-resize="split"]')
    notes = page.locator('.col-resizer[data-resize="notes"]')
    assert split.is_visible() and notes.is_visible()
    cell = page.locator("tr.replace td.code.left").first.bounding_box()
    box = split.bounding_box()
    assert abs(box["x"] + box["width"] / 2 - (cell["x"] + cell["width"])) < 3
    page.context.close()


def test_the_margin_hidden_and_shown(page):
    """Margin (g) hides the margin, the two versions taking its width, and
    brings it back; remembered across a reload."""
    new_cell = page.locator("tr.replace td.code.right").first
    width = new_cell.bounding_box()["width"]
    assert page.locator(".card").is_visible()
    page.click('[data-toggle="margin"]')
    assert not page.locator(".card").is_visible()
    assert new_cell.bounding_box()["width"] > width + 100
    assert page.get_attribute('[data-toggle="margin"]', "aria-pressed") == "false"
    page.reload()
    assert not page.locator(".card").is_visible()
    page.keyboard.press("g")
    assert page.locator(".card").is_visible()


def test_a_link_in_a_bar_opens_and_toggles_nothing(browser, tmp_path):
    """The file's name in its bar and a heading in a hunk's path bar are
    links, underlined only when pointed at: clicked, they neither fold the
    file nor reach the page's own click handlers."""
    body = "\n\n".join(f"Paragraph {i}." for i in range(10))
    old = f"# Intro\n\n{body}\n\nOld aims.\n"
    new = f"# Intro\n\n{body}\n\nNew aims.\n"
    page = open_report(browser, tmp_path, compare_paths(*two_files(tmp_path, old, new)))
    name, heading = page.locator("details.file > summary a.open"), page.locator("tr.hunk a.open")
    assert name.get_attribute("href").startswith("vscode://file/")
    assert heading.get_attribute("href").endswith("b.md:1")
    assert name.evaluate("a => getComputedStyle(a).textDecorationLine") == "none"
    heading.hover()  # what it opens, in the report's own tooltip
    assert page.locator("#tip").inner_text() == "Open in VS Code at line 1"
    assert heading.evaluate("a => getComputedStyle(a).textDecorationLine") == "underline"
    # their targets (VS Code) swapped for the page's own, so that nothing is launched
    page.evaluate(
        """() => {
      document.querySelectorAll("a.open").forEach(function (a) { a.href = "#opened"; });
      window.bubbled = 0;
      document.addEventListener("click", function () { window.bubbled += 1; });
    }"""
    )
    name.click()
    assert page.evaluate("document.querySelector('details.file').open")
    heading.click()
    assert page.evaluate("[window.bubbled, location.hash]") == [0, "#opened"]
    page.context.close()
