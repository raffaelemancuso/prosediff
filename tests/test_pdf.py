"""PDFs: their lines made paragraphs again, compared with each other and with
Word documents, their annotations as comments."""

import threading

import pytest
from helpers import docx, docx_xml, pdf_file, pdf_typeset

from prosediff import Options, compare_paths, render
from prosediff.cli import main
from prosediff.document import BULLET, CommentMark, NoteRef, comments_in, lines
from prosediff.gui import Settings, settings_from_args
from prosediff.links import Links, parse_link
from prosediff.pdf import PdfError, clean, read_pdf
from prosediff.sources import SourceError

FALL = (
    "A body in free fall near the ground gains the same speed in every second of its fall, "
    "whatever its weight, as long as the air does not hold it back. Galileo argued so from "
    "balls rolling down a slope, which fall slowly enough to be timed with a water clock."
)
AIR = (
    "The air does hold it back, and the more the faster it falls. A feather soon stops gaining "
    "speed, and drifts down at an even pace. A stone would need a longer fall."
)
MOON = (
    "On the Moon, where there is no air, a hammer and a feather dropped together landed "
    "together. The experiment was filmed in 1971."
)
# The width of a character of pdf_file's fonts, at 12 points.
CHAR = 7.2


def texts(doc, comment=lambda c: ""):
    return [str(line) for line in lines(doc, comment)]


def read(path):
    return read_pdf(path.read_bytes())


def compared(old, new, **options):
    return compare_paths(str(old), str(new), Options(**options))


def changed(comparison):
    """How many lines a comparison adds and removes."""
    return sum(f.additions + f.deletions for f in comparison.files)


# Reading --------------------------------------------------------------------------


def test_lines_come_back_as_paragraphs(tmp_path):
    path = pdf_typeset(tmp_path / "a.pdf", [FALL, AIR, MOON])
    assert texts(read(path)) == [FALL, AIR, MOON]


def test_paragraphs_told_apart_without_space_between_them(tmp_path):
    """By the short last line of each, and by the indent of the next."""
    path = pdf_typeset(tmp_path / "a.pdf", [FALL, AIR, MOON], gap=0)
    assert texts(read(path)) == [FALL, AIR, MOON]
    indented = [
        (90, 720, "The first line of this paragraph starts further right"),
        (72, 706, "and its last line ends about as far right as the first."),
        (90, 692, "The next one is told by its indent, as in most books,"),
        (72, 678, "and has two lines as well."),
    ]
    found = texts(read(pdf_file(tmp_path / "b.pdf", [indented])))
    assert [t.split()[1] for t in found] == ["first", "next"]


def test_hanging_indents_of_a_reference_list(tmp_path):
    entries, y = [], 720
    for name in ("Adams", "Baker", "Clark"):
        for x, line in (
            (72, f"{name}, J., 2020. On the fall of bodies in still air, in wind"),
            (100, "and in water, with tables of the speeds measured from a"),
            (100, "tower. Journal of Falling Bodies 12, 1-20."),
        ):
            entries.append((x, y, line))
            y -= 14
    found = texts(read(pdf_file(tmp_path / "a.pdf", [entries])))
    assert [t.split(",")[0] for t in found] == ["Adams", "Baker", "Clark"]


def test_a_paragraph_goes_on_over_the_page(tmp_path):
    path = pdf_typeset(tmp_path / "a.pdf", [FALL, AIR], page_lines=2)
    assert texts(read(path)) == [FALL, AIR]


def test_running_heads_page_and_line_numbers_are_left_out(tmp_path):
    words = " ".join([FALL, AIR, MOON]).split()[:64]
    pages = []
    for k in range(4):
        page = [(72, 760, "J. Smith / Journal of Falls"), (300, 30, str(k + 1))]
        for n in range(8):
            at = (k * 8 + n) * 2
            page.append((40, 700 - 14 * n, str(k * 8 + n + 1), 8))
            page.append((72, 700 - 14 * n, " ".join(words[at : at + 2])))
        pages.append(page)
    assert " ".join(texts(read(pdf_file(tmp_path / "a.pdf", pages)))).split() == words


def test_a_submission_systems_numbers_in_the_margin(tmp_path):
    """A column of numbers beside the text, not one to each of its lines."""
    page = [(10, 740 - 12 * n, str(n + 1), 10) for n in range(58)]
    page += [
        (72, 720, "A body in free fall near the ground gains the same speed in"),
        (72, 693, "every second of its fall, whatever its weight."),
    ]
    assert texts(read(pdf_file(tmp_path / "a.pdf", [page]))) == [
        "A body in free fall near the ground gains the same speed in every second of its fall, "
        "whatever its weight."
    ]


def test_words_divided_at_a_lines_end(tmp_path):
    """Joined again; but a hyphen of the word itself stays, as the rest of
    the document writes the word."""
    page = [
        (72, 720, "Nothing here says how the experi-"),
        (72, 706, "ment went. A long-term study and"),
        (72, 692, "another one, which was also long-"),
        (72, 678, "term, were both begun last year."),
    ]
    assert texts(read(pdf_file(tmp_path / "a.pdf", [page]))) == [
        "Nothing here says how the experiment went. A long-term study and another one, which "
        "was also long-term, were both begun last year."
    ]


def test_a_web_address_over_two_lines(tmp_path):
    """No program divides one with a hyphen: the hyphen is the address's."""
    page = [
        (72, 720, "The report is at https://www.example.org/benefits-for-"),
        (72, 706, "society/ and it can be read there by all who want to do"),
        (72, 692, "so."),
    ]
    assert texts(read(pdf_file(tmp_path / "a.pdf", [page]))) == [
        "The report is at https://www.example.org/benefits-for-society/ and it can be read there "
        "by all who want to do so."
    ]


def test_headings_and_their_levels(tmp_path):
    path = pdf_typeset(
        tmp_path / "a.pdf",
        [
            ("On falling bodies", 18, "bold"),
            ("1. Free fall", 12, "bold"),
            FALL,
            ("1.1. Air", 12, "italic"),
            AIR,
            ("2. The Moon", 12, "bold"),
            MOON,
        ],
    )
    assert [(b.kind, b.level) for b in read(path).blocks] == [
        ("heading", 1),
        ("heading", 1),
        ("p", 0),
        ("heading", 2),
        ("p", 0),
        ("heading", 1),
        ("p", 0),
    ]


def test_references_larger_than_the_text_are_no_headings(tmp_path):
    """A size much of the document is written in is not that of headings."""
    works = [
        f"Author{n}, A., 20{n}. On the fall of bodies in the air and out of it, timed by eye. https://doi.org/10.1000/{n}"
        for n in range(10, 50)
    ]
    path = pdf_typeset(
        tmp_path / "a.pdf",
        [
            ("1. Free fall", 16),
            *((f"{n}. {t}", 11) for n in "abcdefghijklmnopqrst" for t in (FALL, AIR, MOON)),
            *((x, 12) for x in works),
        ],
        width=80,
    )
    found = [b for b in read(path).blocks if b.kind == "heading"]
    assert [b.level for b in found] == [1]


def test_bold_and_italic(tmp_path):
    page = [
        (72, 720, "The word"),
        (72 + 9 * CHAR, 720, "speed", 12, "bold"),
        (72 + 15 * CHAR, 720, "and the word"),
        (72 + 28 * CHAR, 720, "fall", 12, "italic"),
        (72 + 33 * CHAR, 720, "differ."),
    ]
    (line,) = lines(read(pdf_file(tmp_path / "a.pdf", [page])), lambda c: "")
    assert line == "The word speed and the word fall differ."
    styles = {word: set(line.styles[line.index(word)]) for word in ("word", "speed", "fall")}
    assert styles == {"word": set(), "speed": {"strong"}, "fall": {"em"}}


def test_footnotes(tmp_path):
    """A footnote is a note, not a break in the paragraph that goes on over
    the page; the number in the text its reference."""
    pages = [
        [
            (72, 720, "The bodies fell for a long time, as the diary says,"),
            (72 + 51 * CHAR, 725, "1", 7),
            (72, 706, "and the wind, which was strong on that day, pushed them"),
            (72, 100, "1", 5),
            (77, 97, "The diary was found in 1950.", 9),
        ],
        [(72, 720, "to the east, by more than a metre.")],
    ]
    doc = read(pdf_file(tmp_path / "a.pdf", pages))
    assert texts(doc) == [
        "The bodies fell for a long time, as the diary says,[^1] and the wind, which was strong "
        "on that day, pushed them to the east, by more than a metre.",
        "[^1]: The diary was found in 1950.",
    ]
    assert any(isinstance(i, NoteRef) for i in doc.blocks[0].inlines)


def test_two_columns(tmp_path):
    left = ("Bodies that fall in the left column", "go on to the end of it, and then at")
    right = ("the top of the right one, where the", "paragraph ends.")
    page = [(x, 720 - 14 * n, t, 9) for x, c in ((50, left), (320, right)) for n, t in enumerate(c)]
    assert texts(read(pdf_file(tmp_path / "a.pdf", [page]))) == [" ".join(left + right)]


def test_table_rows_and_lists(tmp_path):
    rows = (("Body", "Speed", "Time"), ("Stone", "9.8", "1.0"))
    page = [
        (x, 720 - 14 * n, cell)
        for n, row in enumerate(rows)
        for x, cell in zip((72, 200, 300), row, strict=True)
    ]
    page += [(72, 660, "\u2022 a first item of the list"), (72, 646, "\u2022 a second one")]
    doc = read(pdf_file(tmp_path / "a.pdf", [page]))
    assert texts(doc) == [
        "Body | Speed | Time",
        "Stone | 9.8 | 1.0",
        f"{BULLET}a first item of the list",
        f"{BULLET}a second one",
    ]
    assert [b.kind for b in doc.blocks] == ["table", "item", "item"]


def test_characters_prosediff_uses_for_itself_are_replaced():
    """A symbol font's private-use characters are what the comments and the
    footnotes are folded into: none is let through."""
    assert clean("\uf0b7") == "\u2022"
    assert clean("\ue000") == clean("\U000f0001") == clean("\U00100001") == "\ufffd"
    assert clean("\ufb01") == "fi" and clean("\u00a0") == " " and clean("\x03") == ""


def test_a_pdf_that_cannot_be_read(tmp_path):
    with pytest.raises(PdfError, match="OCR"):
        read(pdf_file(tmp_path / "scan.pdf", [[], []]))
    with pytest.raises(PdfError):
        read_pdf(b"%PDF-1.4\nnothing more")
    encrypted = (
        "/Encrypt << /Filter /Standard /V 1 /R 2 /P -4 "
        f"/O <{'41' * 32}> /U <{'42' * 32}> >> /ID [<00> <00>]"
    )
    with pytest.raises(PdfError, match="password"):
        read(pdf_file(tmp_path / "locked.pdf", [[(72, 720, "Secret.")]], trailer=encrypted))


def test_pdfs_read_by_several_threads(tmp_path):
    """PDFium is not made for threads: one PDF is read at a time."""
    data = pdf_typeset(tmp_path / "a.pdf", [FALL, AIR, MOON] * 5).read_bytes()
    found = []
    threads = [
        threading.Thread(target=lambda: found.append(texts(read_pdf(data)))) for _ in range(6)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert found == [[FALL, AIR, MOON] * 5] * 6


# Comparing ------------------------------------------------------------------------


@pytest.mark.parametrize("gap", [0, 8])
def test_the_same_text_on_other_pages_is_no_change(tmp_path, gap):
    paragraphs = [("1. Fall", 12, "bold"), FALL, AIR, MOON, FALL.replace("Galileo", "He"), AIR[:90]]
    old = pdf_typeset(tmp_path / "old.pdf", paragraphs, page_lines=5, gap=gap)
    new = pdf_typeset(tmp_path / "new.pdf", paragraphs, width=52, page_lines=7, gap=gap)
    assert changed(compared(old, new)) == 0


def test_a_change_between_two_pdfs(tmp_path):
    old = pdf_typeset(tmp_path / "old.pdf", [FALL, AIR, MOON])
    new = pdf_typeset(tmp_path / "new.pdf", [FALL, AIR.replace("feather", "leaf"), MOON], width=50)
    comparison = compared(old, new)
    assert [(f.additions, f.deletions) for f in comparison.files] == [(1, 1)]
    page = render(comparison)
    assert "leaf" in page and "tracked changes accepted" not in page


def test_a_word_document_and_its_pdf(tmp_path):
    """Where the page does not say whether a paragraph ends, the Word
    document does; a paragraph the PDF clearly splits is a change."""
    one = "The stone fell from the tower, and it took two seconds to touch land."
    two = "The feather fell from it as well, and it took more than one minute."
    # full lines, and a full stop at the end of the page: the page cannot tell
    pages = [
        [(72, 720, one[:34]), (72, 706, one[35:])],
        [(72, 720, two[:33]), (72, 706, two[34:])],
    ]
    pdf = pdf_file(tmp_path / "new.pdf", pages)
    docx(tmp_path / "apart.docx", [[("run", one)], [("run", two)]])
    docx(tmp_path / "whole.docx", [[("run", f"{one} {two}")]])
    assert changed(compared(tmp_path / "apart.docx", pdf)) == 0
    assert changed(compared(tmp_path / "whole.docx", pdf)) == 0
    split = pdf_typeset(tmp_path / "split.pdf", [one, two], width=34, gap=14)
    assert changed(compared(tmp_path / "whole.docx", split)) > 0


def test_a_markdown_file_and_its_pdf(tmp_path):
    (tmp_path / "old.md").write_bytes(f"{FALL}\n\n{AIR}\n".encode())
    pdf = pdf_typeset(tmp_path / "new.pdf", [FALL, AIR], page_lines=3)
    assert changed(compared(tmp_path / "old.md", pdf)) == 0


def test_what_a_pdf_does_not_say_is_no_change(tmp_path):
    """A line under the text, a space that keeps two words together."""
    text = "The fall of a stone is told by Galilei et al. in a book of long ago."
    rest = text.removeprefix("The fall ").replace("et al.", "et\u00a0al.")
    body = (
        '<w:p><w:r><w:rPr><w:u w:val="single"/></w:rPr><w:t xml:space="preserve">The fall </w:t>'
        f"</w:r><w:r><w:t>{rest}</w:t></w:r></w:p>"
    )
    docx_xml(tmp_path / "old.docx", body)
    comparison = compared(tmp_path / "old.docx", pdf_typeset(tmp_path / "new.pdf", [text]))
    assert not changed(comparison) and not any(f.rows for f in comparison.files)


def test_the_heading_numbers_word_writes_on_the_page(tmp_path):
    """Word writes a heading's automatic number on the page, not in the
    text: the number alone is no change."""
    body = (
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Free fall</w:t></w:r></w:p>'
        f"<w:p><w:r><w:t>{FALL}</w:t></w:r></w:p>"
    )
    styles = (
        '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/>'
        '<w:pPr><w:outlineLvl w:val="0"/></w:pPr></w:style>'
    )
    docx_xml(tmp_path / "old.docx", body, styles=styles)
    new = pdf_typeset(tmp_path / "new.pdf", [("1. Free fall", 12, "bold"), FALL])
    assert changed(compared(tmp_path / "old.docx", new)) == 0


def test_a_scan_is_listed_with_the_reason(tmp_path):
    old = pdf_typeset(tmp_path / "old.pdf", [FALL])
    new = pdf_file(tmp_path / "new.pdf", [[]])
    (f,) = compared(old, new).files
    assert f.binary and "OCR" in f.note


def test_a_page_without_text_is_named(tmp_path):
    old = pdf_typeset(tmp_path / "old.pdf", [FALL])
    new = pdf_file(tmp_path / "new.pdf", [[(72, 720, "Another text.")], [], []])
    (f,) = compared(old, new).files
    assert "no text on pages 2-3 of the new version" in f.note


def test_folders_compare_pdfs_only_when_asked(tmp_path):
    for side, text in (("old", FALL), ("new", AIR)):
        (tmp_path / side).mkdir()
        pdf_typeset(tmp_path / side / "a.pdf", [text])
    sides = str(tmp_path / "old"), str(tmp_path / "new")
    assert compare_paths(*sides).files == []
    assert [f.path for f in compare_paths(*sides, include="*.pdf").files] == ["a.pdf"]


# Around it ------------------------------------------------------------------------


def test_git_diff_shows_pdfs(builder, tmp_path):
    """Once git is set up, a PDF's changes show as text; a scan is a line
    that says so, and does not stop the diff."""
    for text, scan in ((AIR, []), (AIR.replace("feather", "leaf"), [[]])):
        a = pdf_typeset(tmp_path / "a.pdf", [FALL, text]).read_bytes()
        b = pdf_file(tmp_path / "b.pdf", [[], *scan]).read_bytes()
        builder.write_all({"a.pdf": a, "b.pdf": b})
        builder.commit("a version")
    assert main(["--setup-git", str(builder.path)]) == 0
    diff = builder.repo.git.diff("HEAD~1", "HEAD")
    assert f"-{AIR}" in diff and "leaf soon stops" in diff
    assert diff.count("OCR first); SHA-256") == 2


def test_the_language_of_a_pdf_is_guessed(tmp_path):
    old, new = (pdf_typeset(tmp_path / f"{n}.pdf", [FALL, t]) for n, t in enumerate((AIR, MOON)))
    (f,) = compared(old, new).files
    assert (f.language, f.language_source) == ("en", "guessed")
    with pytest.raises(SourceError, match="language document"):
        compared(old, new, language="document")


def test_the_reports_links_open_a_pdf(tmp_path):
    old, new = (pdf_typeset(tmp_path / f"{n}.pdf", [FALL, t]) for n, t in enumerate((AIR, MOON)))
    comparison = compared(old, new)
    link = Links(comparison).file(comparison.files[0])
    assert parse_link(link.href).path == new


def test_the_window_is_filled_in_with_two_pdfs(tmp_path):
    old, new = (pdf_typeset(tmp_path / f"{n}.pdf", [FALL]) for n in ("old", "new"))
    settings, error = settings_from_args([str(old), str(new)], Settings())
    assert not error and (settings.mode, settings.new) == ("files", str(new.resolve()))


# Annotations ----------------------------------------------------------------------

HIGHLIGHT = (
    "/Subtype /Highlight /Rect [136 716 180 732] "
    "/QuadPoints [136.8 731 172.8 731 136.8 717 172.8 717] "
    "/Contents (Which word?) /T (Anna) /M (D:20260923234000+02'00')"
)
WORDS = [(72, 720, "The word speed and the word fall differ.")]


def marks_of(doc):
    found = [c for b in doc.blocks for c in comments_in(b.inlines)]
    return [c for c in found if isinstance(c, CommentMark)]


def test_annotations_are_comments(tmp_path):
    doc = read(pdf_file(tmp_path / "a.pdf", [WORDS], [(0, HIGHLIGHT)]))
    (mark,) = marks_of(doc)
    assert (mark.author, mark.text, mark.date[:16]) == ("Anna", "Which word?", "2026-09-23T23:40")
    assert not mark.resolved
    shown = texts(doc, lambda c: "<" if isinstance(c, CommentMark) else ">")
    assert shown == ["The word <speed> and the word fall differ."]


def test_a_note_and_a_highlight_without_text(tmp_path):
    """A sticky note is a comment where it is stuck; a highlight nobody
    wrote on is none."""
    note = "/Subtype /Text /Rect [360 700 380 720] /Contents (Why?) /T (Bo)"
    mute = HIGHLIGHT.replace("/Contents (Which word?)", "")
    doc = read(pdf_file(tmp_path / "a.pdf", [WORDS], [(0, note), (0, mute)]))
    assert [(m.author, m.text) for m in marks_of(doc)] == [("Bo", "Why?")]


def test_replies_and_completed_comments(tmp_path):
    reply = "/Subtype /Text /Rect [0 0 0 0] /IRT {0} /Contents (This one.) /T (Bo)"
    state = (
        "/Subtype /Text /Rect [0 0 0 0] /IRT {0} /StateModel (Review) /State (Completed) "
        "/Contents (Completed set by Bo) /T (Bo)"
    )
    replied = [(0, HIGHLIGHT), (0, reply)]
    before = read(pdf_file(tmp_path / "a.pdf", [WORDS], replied))
    after = read(pdf_file(tmp_path / "b.pdf", [WORDS], [*replied, (0, state)]))
    both = ("Which word?", "This one.")
    assert [(m.text, m.resolved) for m in marks_of(before)] == [(t, False) for t in both]
    assert [(m.text, m.resolved) for m in marks_of(after)] == [(t, True) for t in both]


def test_a_comment_added_to_a_pdf_is_in_the_report(tmp_path):
    old = pdf_file(tmp_path / "old.pdf", [WORDS])
    new = pdf_file(tmp_path / "new.pdf", [WORDS], [(0, HIGHLIGHT)])
    comparison = compared(old, new)
    assert [(c.author, c.text, c.status) for c in comparison.comments] == [
        ("Anna", "Which word?", "new")
    ]
    assert not compared(old, new, comments="none").comments
