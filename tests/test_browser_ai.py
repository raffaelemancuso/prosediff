"""The HTML report's AI review (problems, fixes, the documents with them),
driven in a real (headless) browser; apart from test_browser.py so that the
two run side by side (pytest-xdist, one file per worker).

Skipped when Playwright's Chromium is not installed
(uv run playwright install chromium).
"""

import zipfile

import pytest
from helpers import (
    ADVICE,
    FIXED,
    assessment,
    authors_of,
    co_authored,
    comments_of,
    docx,
    highlighted,
    lines,
    open_report,
    pair,
)

from prosediff import Options, compare_paths
from prosediff.aidocs import FIX_APPLIED, FIX_APPLIED_HOW
from prosediff.odt import read_odt
from prosediff.word import read_docx

sync_api = pytest.importorskip("playwright.sync_api")


def save_document(page, label="fixes"):
    """The download of a document from its button in the top bar: the one
    with the AI's fixes, or ("comments") the changes tracked with its
    comments."""
    text = "With AI fixes" if label == "fixes" else "Tracked changes"
    page.click(".toolbar .save-button")  # in the Save menu
    with page.expect_download() as d:
        page.click(f".toolbar .ai-download:has-text('{text}')")
    return d.value


def download_tip(page) -> str:
    """The tooltip of the top bar's download buttons (the first's)."""
    b = page.locator(".toolbar .ai-download").first
    return b.get_attribute("data-help") or b.get_attribute("title")


def test_problems_marked_by_the_ai(browser, tmp_path):
    """The problems the AI marked are found in the text of their side,
    whatever the quotes and the hyphenation: a numbered badge before each,
    and a card beside its row telling the problem and the solution; one
    found nowhere has neither, and review mode lists it as such. Each pins
    as a comment does, from its badge or its card; the top bar's arrows (a,
    Shift+A) step through those found, pinning each, the counter saying
    which."""
    from prosediff.assess import Annotation, Assessment

    old, new = tmp_path / "a.md", tmp_path / "b.md"
    old.write_text("A sentence kept.\n\nThe old “quoted” claim went away.\n", encoding="utf-8")
    new.write_text(
        "A sentence kept, and extended with considerably longer words.\n\n"
        "A new paragraph, placed here.\n",
        encoding="utf-8",
    )
    a = Assessment("claude", "## Verdict\n**Mixed**.", "m")
    a.annotations = [
        Annotation("new", "extended with", "longer words.", "Wordy.", "Cut it."),
        Annotation("new", "words nowhere", "at all", "Missing.", ""),
        Annotation("old", 'The old "quoted"', "went away.", "Lost.", "Keep it."),
    ]
    c = compare_paths(old, new, Options(context=None))
    page = open_report(browser, tmp_path, c, assessment=a)
    marks = page.locator(".ai-mark")
    # numbered in reading order, the one found nowhere last
    assert marks.all_inner_texts() == ["⚠ 1", "⚠ 2"]
    cards = page.locator(".card.problem")
    assert cards.locator(".chip").all_inner_texts() == ["⚠ Problem 1", "⚠ Problem 2"]
    assert "Wordy." in cards.first.inner_text() and "Proposed: Cut it." in cards.first.inner_text()
    assert "AI, old version" in cards.last.inner_text() and "Lost." in cards.last.inner_text()
    # the passages highlighted only when pinned
    assert page.evaluate("CSS.highlights.size") == 0
    # pinned from its badge, until clicked again, its card ringed
    marks.first.click()
    page.wait_for_function('CSS.highlights.has("pin")', timeout=5_000)
    assert highlighted(page).replace("­", "") == "extended with considerably longer words."
    assert "active" in cards.first.get_attribute("class")
    marks.first.click()
    page.wait_for_function('!CSS.highlights.has("pin")', timeout=5_000)
    # and from its card
    cards.last.click()
    page.wait_for_function('CSS.highlights.has("pin")', timeout=5_000)
    assert highlighted(page).replace("­", "") == "The old “quoted” claim went away."
    page.keyboard.press("Escape")
    # the top bar: those found, in turn, the missing one skipped
    counter = page.locator(".ai-counter")
    assert counter.inner_text() == "⚠ 3 problems"
    page.click('[data-ai-nav="1"]')
    assert counter.inner_text() == "⚠ 1 / 3"
    page.keyboard.press("a")
    assert counter.inner_text() == "⚠ 2 / 3"
    assert highlighted(page).replace("­", "") == "The old “quoted” claim went away."
    page.keyboard.press("a")  # round again
    assert counter.inner_text() == "⚠ 1 / 3"
    page.keyboard.press("Shift+A")
    assert counter.inner_text() == "⚠ 2 / 3"
    page.keyboard.press("Escape")
    # review mode lists the one found nowhere, not to be chosen
    page.keyboard.press("r")
    missing = page.locator("#review-list button", has_text="Missing.")
    assert missing.is_disabled() and "not found in the text" in missing.inner_text()
    page.context.close()


def test_a_comment_over_an_ai_mark_leaves_its_badge_out(browser, tmp_path):
    """A comment anchored to the words the AI also marked highlights those
    words, pinned, but not the AI's badge before them, nor the other
    comment's marker."""
    from prosediff.assess import Annotation, Assessment

    old, new = tmp_path / "a.md", tmp_path / "b.md"
    old.write_text("# A title\n", encoding="utf-8")
    one = '[First.]{.comment-start id="1" author="A" date="2026-09-25T10:00:00Z"}'
    two = '[Second.]{.comment-start id="2" author="A" date="2026-09-25T10:05:00Z"}'
    ends = '[]{.comment-end id="1"}[]{.comment-end id="2"}'
    new.write_text(f"# {one}{two}A new title{ends}\n", encoding="utf-8")
    a = Assessment("claude", "## Verdict\n**Mixed**.", "m")
    a.annotations = [Annotation("new", "A new title", "A new title", "Vague.", "")]
    page = open_report(
        browser, tmp_path, compare_paths(old, new, Options(context=None)), assessment=a
    )
    assert page.locator("td.code .ai-mark").count() == 1
    page.locator('td.code .comment[data-text="First."]').first.click()
    page.wait_for_function('CSS.highlights.has("pin")', timeout=5_000)
    assert highlighted(page).replace("­", "") == "A new title"
    assert page.locator(".ai-mark.pinned").count() == 0
    page.context.close()


def test_ai_marks_in_a_moved_passage_row(browser, tmp_path):
    """A row holding a moved passage is written twice, with the passage
    shown as moved and without: a problem marked in it has a badge in the
    one shown, whether moved passages are on or off, and one card."""
    from prosediff.assess import Annotation, Assessment

    old, new = tmp_path / "a.md", tmp_path / "b.md"
    moved = "This sentence moves to the end of the text."
    old.write_bytes(f"The first sentence stays here. {moved}\n\nA middle one stays.\n".encode())
    new.write_bytes(f"The first sentence stays here.\n\nA middle one stays. {moved}\n".encode())
    a = Assessment("claude", "## Verdict\n**Mixed**.", "m")
    a.annotations = [Annotation("new", "A middle one", "of the text.", "Moved.", "")]
    c = compare_paths(old, new, Options(context=None))
    page = open_report(browser, tmp_path, c, assessment=a)
    shown = page.locator(".ai-mark:visible")
    assert page.locator("td.right .pv-on").count() > 0  # the row has two versions
    assert shown.all_inner_texts() == ["⚠ 1"]
    assert page.locator(".card.problem").count() == 1
    shown.click()
    page.wait_for_function('CSS.highlights.has("pin")', timeout=5_000)
    assert highlighted(page).replace("­", "") == f"A middle one stays. {moved}"
    page.keyboard.press("Escape")
    page.keyboard.press("v")  # moved passages on: the other version, its own badge
    assert shown.all_inner_texts() == ["⚠ 1"]
    assert shown.evaluate("m => !!m.closest('.pv-on')")
    page.click('[data-ai-nav="1"]')
    page.wait_for_function('CSS.highlights.has("pin")', timeout=5_000)
    assert page.locator(".card.active:visible").count() == 1
    page.context.close()


def test_the_assessment_is_a_drawer(browser, tmp_path):
    """The AI's assessment opens from its verdict in the top bar, over the
    right of the page, and closes by its button or Esc; on paper it heads
    the report."""
    from prosediff.assess import Assessment

    old, new = tmp_path / "a.md", tmp_path / "b.md"
    old.write_text("One line.\n", encoding="utf-8")
    new.write_text("One changed line.\n", encoding="utf-8")
    a = Assessment("claude", "## Verdict\n**Improves**: tighter.", "m")
    page = open_report(browser, tmp_path, compare_paths(old, new), assessment=a)
    drawer, verdict = page.locator("#assessment"), page.locator(".verdict-button")
    assert not drawer.is_visible() and "Improves" in verdict.inner_text()
    verdict.click()
    assert drawer.is_visible() and verdict.get_attribute("aria-expanded") == "true"
    assert "tighter." in drawer.inner_text()
    page.keyboard.press("Escape")
    assert not drawer.is_visible()
    verdict.click()
    page.click("#assessment .close")
    assert not drawer.is_visible()
    page.emulate_media(media="print")
    assert drawer.is_visible()
    page.context.close()


@pytest.mark.parametrize("fmt", ["docx", "odt"])
def test_the_ai_documents_downloaded(browser, tmp_path, fmt):
    """The top bar's buttons save each document the AI's problems were put
    in, at once; a problem left out in review mode (its box unticked) is not
    in either: no comment of its, its fix rejected."""
    old, new = pair(tmp_path, fmt)
    c = compare_paths(str(old), str(new), Options())
    page = open_report(browser, tmp_path, c, assessment=assessment([FIXED, ADVICE]))
    assert page.locator("#documents").count() == 0  # no drawer

    def save(label, name):
        d = save_document(page, label)
        out = tmp_path / name
        d.save_as(out)
        assert (
            d.suggested_filename
            == f"new_{'with_AI_fixes' if 'fixes' in label else 'tracked_with_AI_comments'}.{fmt}"
        )
        return out

    assert "2 of 2 problems" in download_tip(page)
    fixed = save("fixes", f"all.{fmt}")
    assert "We find a small and significant effect." in lines(fixed, "accept-all")
    fixed_note = (
        f"{FIX_APPLIED}\nNothing supports a large effect.\nProposed: Say a small effect.\n"
        f"{FIX_APPLIED_HOW}"
    )
    assert fixed_note in comments_of(fixed, fmt)
    # the fixed problem left out in review mode
    page.keyboard.press("r")
    page.locator("#review-list .with-check", has_text="Nothing supports").locator("input").uncheck()
    page.keyboard.press("r")
    assert "1 of 2 problems" in download_tip(page)
    fewer = save("fixes", f"fewer.{fmt}")
    assert lines(fewer, "accept-all") == lines(new, "accept-all")
    texts = comments_of(fewer, fmt)
    assert not any(t.startswith("Nothing supports") for t in texts)
    assert "Which checks?\nProposed: Name them." in texts
    tracked = save("comments", f"tracked.{fmt}")
    assert lines(tracked, "reject-all") == lines(old, "accept-all")
    assert [t for t in comments_of(tracked, fmt) if "Nothing supports" in t] == []
    page.context.close()


@pytest.mark.parametrize("fmt", ["docx", "odt"])
def test_a_fix_left_out_gives_the_co_authors_words_back(browser, tmp_path, fmt):
    """A fix of words a co-author put in, left out in review mode: the
    downloaded file as the co-author left it, their insertion and deletion
    still tracked, all accepted the text unfixed, all rejected the text
    before them."""
    from prosediff.diff import review_file

    new = co_authored(pair(tmp_path, fmt)[1], fmt)
    page = open_report(
        browser, tmp_path, review_file(new, Options()), assessment=assessment([FIXED, ADVICE])
    )
    page.keyboard.press("r")
    page.locator("#review-list .with-check", has_text="Nothing supports").locator("input").uncheck()
    page.keyboard.press("r")
    d = save_document(page)
    out = tmp_path / f"out.{fmt}"
    d.save_as(out)
    assert lines(out, "accept-all") == lines(new, "accept-all")
    assert lines(out, "reject-all") == lines(new, "reject-all")
    assert "We find a very significant effect." in lines(out, "reject-all")
    assert authors_of(out, fmt) == {"Anna Rossi"}


def test_a_problem_left_out_from_its_card_and_the_review_list_resized(browser, tmp_path):
    """A problem's card has the box that puts it in the documents to
    download, ticked alike in the review list, the count on the download
    buttons; the review list starts with a jump to its problems, and its
    edge, dragged, widens it, remembered, back to its width on a
    double-click; the list has no horizontal scrollbar."""
    old, new = pair(tmp_path, "docx")
    c = compare_paths(str(old), str(new), Options())
    page = open_report(browser, tmp_path, c, assessment=assessment([FIXED, ADVICE]))
    assert "2 of 2 problems" in download_tip(page)
    card = page.locator(".card.problem", has_text="Nothing supports")
    card.locator(".keep-box").uncheck()
    assert "1 of 2 problems" in download_tip(page)
    page.evaluate("document.activeElement.blur()")  # keys typed in a box are its own
    page.keyboard.press("r")
    row = page.locator("#review-list .with-check", has_text="Nothing supports")
    assert not row.locator("input").is_checked()
    row.locator("input").check()
    assert card.locator(".keep-box").is_checked()
    assert page.locator("#review-list .jump").count() == 1
    assert page.evaluate(
        "(l => l.scrollWidth <= l.clientWidth)(document.getElementById('review-list'))"
    )
    handle = page.locator("#review-resizer")
    box = handle.bounding_box()
    page.mouse.move(box["x"] + 3, box["y"] + 100)
    page.mouse.down()
    page.mouse.move(box["x"] + 203, box["y"] + 100)
    page.mouse.up()
    width = page.locator("#review-list").bounding_box()["width"]
    assert width > box["x"] + 150
    assert page.evaluate("localStorage.getItem('prosediff-review-width')") is not None
    handle.dblclick()
    assert page.evaluate("localStorage.getItem('prosediff-review-width')") is None
    page.context.close()


def test_the_problems_filtered_and_the_fixes_applied_resolved(browser, tmp_path):
    """The top bar's button marks resolved the comments of the problems
    whose fix the version with the AI's fixes holds, greyed out once they
    all are. The Filter menu shows the problems in the download or left out,
    resolved or not: the others lose their card and their badge, leave
    Review's list, and the problems' previous and next skip them; a problem
    that stops matching goes at once."""
    old, new = pair(tmp_path, "docx")
    c = compare_paths(str(old), str(new), Options())
    page = open_report(browser, tmp_path, c, assessment=assessment([FIXED, ADVICE]))
    fixed = page.locator(".card.problem", has_text="Nothing supports")
    advice = page.locator(".card.problem", has_text="Which checks?")
    badges = page.locator(".ai-mark")

    def shown():
        return [fixed.is_visible(), advice.is_visible()]

    button = page.locator(".toolbar .resolve-applied")
    page.click(".toolbar .filter-button")  # in the Problems menu
    assert button.inner_text() == "✓ Resolve fixes applied (1)"
    button.click()
    assert fixed.locator(".resolve-box").is_checked()
    assert not advice.locator(".resolve-box").is_checked()
    assert button.is_disabled() and button.inner_text() == "✓ Resolve fixes applied"
    page.keyboard.press("Escape")
    # not resolved only: the fixed problem's card and badge go
    page.click(".toolbar .filter-button")
    page.locator(".filter-resolved").select_option("no")
    assert shown() == [False, True]
    assert sum(badges.nth(i).is_visible() for i in range(badges.count())) == 1
    assert page.locator(".filter-count").inner_text().strip() == "· 1 of 2"
    page.keyboard.press("Escape")
    page.click("[data-ai-nav='1']")
    page.click("[data-ai-nav='1']")
    assert "active" in advice.get_attribute("class")  # the only one: never the other
    # resolved there, it goes at once
    advice.locator(".resolve-box").check()
    assert shown() == [False, False]
    page.click(".toolbar .filter-button")
    page.locator(".filter-resolved").select_option("")
    page.locator(".filter-keep").select_option("out")
    page.keyboard.press("Escape")
    assert shown() == [False, False]
    # in Review: the list holds the problems shown; one put back in the
    # download by its card shows once the filter lets it
    page.evaluate("document.activeElement.blur()")
    page.keyboard.press("r")
    heading = page.locator("#review-list .problems-heading")
    assert heading.text_content() == "Problems · 0 of 2"
    page.keyboard.press("r")
    page.click(".toolbar .filter-button")
    page.locator(".filter-keep").select_option("in")
    page.keyboard.press("Escape")
    fixed.locator(".keep-box").uncheck()
    assert shown() == [False, True]
    page.evaluate("document.activeElement.blur()")
    page.keyboard.press("r")
    items = page.locator("#review-list .with-check")
    assert [items.nth(i).is_visible() for i in range(items.count())] == [False, True]
    assert heading.text_content() == "Problems · 1 of 2"
    page.context.close()


def test_the_problems_filtered_by_whether_they_come_with_a_fix(browser, tmp_path):
    """The Filter menu shows the problems that come with a fix (the passage
    rewritten), or those without; in a report with no documents to
    download (two Markdown files), it is the menu's one filter."""
    old, new = tmp_path / "old.md", tmp_path / "new.md"
    old.write_text("We find an effect.\n\nRobustness checks confirm it.\n", encoding="utf-8")
    new.write_text(
        "We find a large and significant effect.\n\nRobustness checks confirm every result.\n",
        encoding="utf-8",
    )
    c = compare_paths(str(old), str(new), Options())
    page = open_report(browser, tmp_path, c, assessment=assessment([FIXED, ADVICE]))
    menu = page.locator("#filter-menu")
    assert menu.locator("select").count() == 1  # no download: no In the download, Resolved
    fixed = page.locator(".card.problem", has_text="Nothing supports")
    advice = page.locator(".card.problem", has_text="Which checks?")
    page.click(".toolbar .filter-button")
    menu.locator(".filter-fix").select_option("yes")
    assert fixed.is_visible() and not advice.is_visible()
    menu.locator(".filter-fix").select_option("no")
    assert advice.is_visible() and not fixed.is_visible()
    assert page.locator(".filter-count").inner_text().strip() == "· 1 of 2"
    page.context.close()


@pytest.mark.parametrize("fmt", ["docx", "odt"])
def test_a_problems_comment_marked_resolved_in_the_download(browser, tmp_path, fmt):
    """Its card's Resolved box marks the problem's comment resolved in the
    downloaded document (Word's w15:done, LibreOffice's loext:resolved), the
    others not; the box is greyed out while the problem is left out."""
    old, new = pair(tmp_path, fmt)
    c = compare_paths(str(old), str(new), Options())
    page = open_report(browser, tmp_path, c, assessment=assessment([FIXED, ADVICE]))
    card = page.locator(".card.problem", has_text="Which checks?")
    card.locator(".resolve-box").check()
    card.locator(".keep-box").uncheck()
    assert card.locator(".resolve-box").is_disabled()
    card.locator(".keep-box").check()
    assert card.locator(".resolve-box").is_enabled() and card.locator(".resolve-box").is_checked()
    d = save_document(page)
    out = tmp_path / f"resolved.{fmt}"
    d.save_as(out)
    page.context.close()
    reader = read_docx if fmt == "docx" else read_odt
    found = {}

    def walk(o):
        if hasattr(o, "resolved") and hasattr(o, "text"):
            found[o.text] = o.resolved
        elif isinstance(o, (list, tuple)):
            for x in o:
                walk(x)
        elif hasattr(o, "__dict__"):
            for x in vars(o).values():
                walk(x)

    walk(reader(out.read_bytes()))
    assert found["Which checks? Proposed: Name them."] is True
    assert not any(v for k, v in found.items() if not k.startswith("Which checks?"))


def test_a_fix_applied_shown_on_its_card(browser, tmp_path):
    """In the report of one file's fixes, a problem whose fix the version on
    the right holds says so, its card set apart; one without a fix does not."""
    from prosediff.diff import review_file
    from prosediff.pipeline import Run, fixes_shown

    path = tmp_path / "paper.docx"
    docx(
        path,
        [
            [("run", "We find a large and significant effect.")],
            [("run", "Robustness checks confirm every result.")],
        ],
    )
    a = assessment([FIXED, ADVICE])
    run = Run("review", str(path), tmp_path / "out.html")
    comparison, shown = fixes_shown(run, a)
    single = review_file(path, Options())
    page = open_report(browser, tmp_path, comparison, assessment=shown, documents_of=(single, a))
    applied = page.locator(".card.problem.applied")
    assert applied.count() == 1
    assert "Fix already applied" in applied.inner_text()
    assert "Nothing supports" in applied.inner_text()
    # no "Marked in the original": the card says the fix is applied
    assert "Marked in" not in applied.inner_text() and "old version" not in applied.inner_text()
    # its comment resolved in the documents from the start; the other not
    assert applied.locator(".resolve-box").is_checked()
    # a box clicked on a pinned card leaves it pinned
    applied.locator(".chip").click()
    assert "active" in applied.get_attribute("class")
    applied.locator(".resolve-box").uncheck()
    applied.locator(".resolve-box").check()
    applied.locator(".foot").click(position={"x": 2, "y": 2})
    assert "active" in applied.get_attribute("class")
    other = page.locator(".card.problem", has_text="Which checks?")
    assert "applied" not in other.get_attribute("class")
    assert not other.locator(".resolve-box").is_checked()
    assert "Marked in" not in other.inner_text()
    # and so in the file downloaded: one comment resolved, the fixed one's
    d = save_document(page)
    out = tmp_path / "fixed.docx"
    d.save_as(out)
    extended = zipfile.ZipFile(out).read("word/commentsExtended.xml").decode()
    assert extended.count('w15:done="1"') == 1
    page.context.close()


@pytest.mark.parametrize("fmt", ["docx", "odt"])
def test_a_fix_shown_highlighted_and_undone(browser, tmp_path, fmt):
    """A problem that comes with a fix says so on its card, with the words
    it puts in; pinned, its fix's words in the version with the AI's fixes
    are highlighted too. Its button undoes the fix: the original words back
    on the right, the card saying so, and the document downloaded without
    the fix, its comment saying it was undone (its resolved mark kept);
    again, the fix is back."""
    from prosediff.diff import review_file
    from prosediff.pipeline import Run, fixes_shown

    path = pair(tmp_path, fmt)[1]
    a = assessment([FIXED, ADVICE])
    comparison, shown = fixes_shown(Run("review", str(path), tmp_path / "out.html"), a)
    single = review_file(path, Options())
    page = open_report(browser, tmp_path, comparison, assessment=shown, documents_of=(single, a))
    fixed = page.locator(".card.problem", has_text="Nothing supports")
    other = page.locator(".card.problem", has_text="Which checks?")
    assert fixed.locator(".fix-chip").inner_text() == "Fix"
    assert "Fix: “a small and significant effect.”" in fixed.inner_text()
    assert other.locator(".fix-chip").count() == 0 and other.locator(".fix-toggle").count() == 0
    fixed.locator(".chip").click()
    lit = page.evaluate("[...CSS.highlights.get('pin')].map(r => r.toString())")
    lit = [t.replace("\xad", "") for t in lit]
    assert "a large and significant effect." in lit and "a small and significant effect." in lit
    right = page.locator("td.code.right", has_text="significant effect").first
    button = fixed.locator(".fix-toggle")
    assert button.inner_text() == "↶ Undo fix"
    button.click()
    assert "a large and significant effect." in right.inner_text().replace("\xad", "")
    assert "small" not in right.inner_text()
    assert "Fix undone" in fixed.inner_text() and button.inner_text() == "↷ Redo fix"
    undone = tmp_path / f"undone.{fmt}"
    save_document(page).save_as(undone)
    assert "We find a large and significant effect." in lines(undone, "accept-all")
    texts = [t for t in comments_of(undone, fmt) if "Nothing supports" in t]
    assert len(texts) == 1 and texts[0].startswith("↶ Fix undone")
    assert "this document leaves it out" in texts[0]
    button.click()
    assert "small" in right.inner_text() and button.inner_text() == "↶ Undo fix"
    redone = tmp_path / f"redone.{fmt}"
    save_document(page).save_as(redone)
    assert "We find a small and significant effect." in lines(redone, "accept-all")
    page.context.close()


def test_a_fix_undone_keeps_the_original_formatting(browser, tmp_path):
    """A fix undone puts back the original words as the original shows them,
    a heading still a heading, without the original's change marks."""
    from prosediff.assess import Annotation
    from prosediff.pipeline import Run, fixes_shown

    path = pair(tmp_path, "docx")[1]
    title = Annotation(
        "new", "Introduction", "and aims", "Vague.", "Say which.", "Introduction and goals"
    )
    comparison, shown = fixes_shown(
        Run("review", str(path), tmp_path / "out.html"), assessment([title])
    )
    page = open_report(browser, tmp_path, comparison, assessment=shown)
    right = page.locator("td.code.right", has_text="Introduction").first
    page.locator(".card.problem .fix-toggle").click()
    put_back = right.locator(".fix-orig")
    assert put_back.inner_text().replace("\xad", "") == "Introduction and aims"
    assert put_back.locator(".s-h1").count() > 0
    assert put_back.locator("del, ins, .ai-mark").count() == 0
    page.context.close()
