"""The rendered page: layout, escaping, tooltips, counts, accessibility, views
and print styles (their behaviour: test_browser.py).
"""

import re

import docx as python_docx
import pytest
from conftest import RepoBuilder
from helpers import docx, strip_tags, two_files

from prosediff import Options, compare, compare_paths, render
from prosediff.diff import Heading, heading_path, heading_titles

MOVED = "This sentence travels to the end of the file."


def gap_file(changed):
    return "".join(f"{i}\n" for i in range(50)).replace("25\n", changed)


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    """A Markdown file gaining markup to escape, from a commit whose subject
    needs escaping too, a file that grew by 1,500 lines, one with a line
    moved, one with a long unchanged stretch and one with a line changed,
    removed and added; the repository, the commits and the HTML report built once,
    as no test changes them."""
    b = RepoBuilder(tmp_path_factory.mktemp("page") / "repo")
    b.write_all(
        {
            "doc.md": "Hello world.\nSecond line.\n",
            "big.txt": "",
            "moved.txt": f"{MOVED}\nkeep one\nkeep two\n",
            "gap.txt": gap_file("25\n"),
            "signs.txt": "keep\nthe old line of text\ngone\n",
        }
    )
    base = b.commit("first <draft>")
    b.write_all(
        {
            "doc.md": "Hello there.\nSecond line.\n<script>x</script>\n",
            "big.txt": "".join(f"{i}\n" for i in range(1500)),
            "moved.txt": f"keep one\nkeep two\n{MOVED}\n",
            "gap.txt": gap_file("X\n"),
            "signs.txt": "keep\nthe new line of text\nadded\n",
        }
    )
    target = b.commit("second")
    c = compare(b.path, base, target)
    yield b, base, target, c, render(c)
    b.repo.close()


def test_render_side_by_side(page):
    """A self-contained page, its content and commit subjects escaped, the
    changes without tooltips (the highlighting says it), counts with
    thousand separators, and a footer that names the program."""
    html = page[4]
    assert html.startswith("<!DOCTYPE html>")
    assert '<tr class="replace' in html
    assert "<ins>there</ins>" in html and "<del>world</del>" in html
    assert '<td class="code right">' in html
    tables = re.findall(r"<table\b.*?</table>", html, re.S)
    # (but the links that open the files: test_links.py)
    tables = [re.sub(r'<a class="open"[^>]*>', "", t) for t in tables]
    assert tables and not any("title=" in t for t in tables)
    assert 'href="#file-doc-md"' in html and 'id="file-doc-md"' in html
    assert not re.search(r'<(script|link)\b[^>]*(src|href)="http', html)
    assert "<script>x</script>" not in html
    assert "&lt;script&gt;x&lt;/script&gt;" in html
    assert "first &lt;draft&gt;" in html
    assert "+1,500" in html
    footer = re.search(r"<footer>(.*?)</footer>", html, re.S).group(1)
    assert 'by <a href="https://github.com/raffaelemancuso/prosediff">prosediff</a>' in footer


def test_render_compared_paths(page, tmp_path):
    """The report names in full what it compared: the repository, or the two
    files outside git."""
    b, html = page[0], page[4]
    assert f'<span class="full-path">{b.path.resolve()}</span>' in html
    old, new = tmp_path / "a.txt", tmp_path / "b.txt"
    old.write_text("one\n")
    new.write_text("two\n")
    html = render(compare_paths(old, new))
    for p in (old, new):
        assert f'<span class="full-path">{p.resolve()}</span>' in html


def test_view_label_only_for_prose(page, tmp_path):
    """A report of prose says it compared paragraph by paragraph, by an
    icon (no button to another view it does not hold); one of other files,
    compared line by line, says nothing of views."""
    assert 'class="view-switch"' not in page[4]
    old, new = tmp_path / "a.md", tmp_path / "b.md"
    old.write_text("One.\n")
    new.write_text("Two.\n")
    html = render(compare_paths(old, new))
    switch = re.search(r'<span class="view-switch".*?<span class="view-name">', html, re.S)[0]
    assert (
        '<span class="shown" role="img" aria-label="Paragraph view, shown" '
        'title="Paragraph view, shown: the prose compared paragraph by paragraph"><svg'
    ) in switch
    assert "<button" not in switch
    assert '<span class="view-name">Paragraph view</span>' in html


def test_settings_at_the_top(tmp_path):
    """The options that change what the report shows are named once, at its
    top: a document's tracked changes and resolved comments, the unchanged
    lines around each change, moved passages, whitespace; none in the file
    headers."""
    old = docx(tmp_path / "a.docx", [[("run", "The first draft.")], [("run", "Unchanged.")]])
    new = docx(tmp_path / "b.docx", [[("run", "The second draft.")], [("run", "Unchanged.")]])
    c = compare_paths(old, new)
    assert c.settings == [
        "tracked changes accepted",
        "resolved comments left out",
        "0 unchanged paragraphs around each change",
        "moved passages looked for",
    ]
    html = render(c)
    assert (
        '<p class="summary settings"><b>Settings:</b> tracked changes accepted · '
        "resolved comments left out · 0 unchanged paragraphs around each change · "
        "moved passages looked for</p>"
    ) in html
    header = re.search(r"<summary>(.*?)</summary>", html, re.S)[1]
    assert "tracked changes" not in header
    options = Options(
        docx_changes="show",
        skip_resolved=False,
        context=None,
        move_passages=False,
        ignore_whitespace=True,
    )
    assert compare_paths(old, new, options).settings == [
        "tracked changes shown",
        "resolved comments shown",
        "every paragraph shown",
        "moved passages not looked for",
        "whitespace ignored",
    ]
    # no document, nothing on tracked changes; code by lines, prose by sentences
    a, b = two_files(tmp_path, "One.\n", "Two.\n")
    assert compare_paths(a, b, Options(by_sentence=True)).settings == [
        "0 unchanged sentences around each change",
        "moved passages looked for",
    ]
    a, b = two_files(tmp_path, "x\n", "y\n", ".txt")
    assert compare_paths(a, b).settings[0] == "3 unchanged lines around each change"


def test_moved_rendered(page):
    c, html = page[3], page[4]
    assert c.counts.moved == 1
    assert '<tr class="moved-out' in html and '<tr class="moved-in' in html
    assert "1 moved line" in html


def test_left_out_gap_rendered(page):
    """An unchanged stretch longer than max_hidden is left out of the HTML report,
    not hidden in it."""
    b, base, target, _, html = page
    assert "left out of the HTML report" not in html
    html = render(compare(b.path, base, target, Options(max_hidden=5), paths=["gap.txt"]))
    assert "left out of the HTML report" in html
    assert "<tbody hidden>" not in html


def test_signs_screen_reader_text_and_print_styles(page):
    """What the HTML report offers without the browser tests' script: signs beside
    the colours, text for screen readers, a print layout."""
    html = page[4]
    assert '<span class="sign" aria-hidden="true">~</span>' in html
    assert '<span class="sr">changed line, old: </span>' in html
    assert '<caption class="sr" lang="en">Changes in signs.txt' in html
    assert 'aria-live="polite"' in html and 'aria-pressed="false"' in html
    assert "@media print" in html and "beforeprint" in html


def test_heading_titles_and_paths():
    """The headings of each format, their markup left out, and the path of
    those a line is under, the outermost first; plain text has none."""
    assert heading_titles(["## Aims **now**", "Text.", "#hashtag"], "a.md", True) == {
        1: (2, "Aims now")
    }
    typst = ["= Intro <intro>", "Text.", "== Data", "  === Sources"]
    assert heading_titles(typst, "a.typ", False) == {
        1: (1, "Intro"),
        3: (2, "Data"),
        4: (3, "Sources"),
    }
    latex = [r"\section{Intro}\label{sec:intro}", r"\subsection*{The \emph{new} data}", "x"]
    assert heading_titles(latex, "a.tex", False) == {1: (3, "Intro"), 2: (4, "The new data")}
    assert heading_titles(["# Not a heading", "= Nor this"], "a.txt", False) == {}
    titles = {1: (1, "A"), 2: (2, "B"), 5: (2, "C"), 7: (3, "D"), 9: (1, "E")}
    numbers = {1: ("1.", 1), 5: ("1.2.", 2)}
    assert [h[:2] for h in heading_path(titles, numbers, 8)] == [
        ("1.", "A"),
        ("1.2.", "C"),
        ("", "D"),
    ]
    # each with its side, line and level, and how many before it share its text
    assert heading_path(titles, numbers, 9, "left") == [Heading("", "E", "left", 9, 1)]
    twice = {1: (1, "Notes"), 3: (1, "Notes")}
    assert heading_path(twice, {}, 3)[0].nth == 1
    assert heading_path(titles, numbers, 0) == []


def test_each_hunk_names_the_headings_it_is_under(tmp_path):
    """A row before each hunk names the headings its first change is under,
    numbered as the headings are; a line removed, those of the old side; a
    change under no heading, no row."""
    body = "\n\n".join(f"Paragraph {i}." for i in range(20))
    old = (
        f"Preface.\n\n# Intro\n\n{body}\n\n## Aims **now**\n\nOld aims.\n\n{body}\n\n"
        f"# Methods\n\n{body}\n\nGone.\n"
    )
    new = (
        f"Preface, edited.\n\n# Intro\n\n{body}\n\n## Aims **now**\n\nNew aims.\n\n{body}\n\n"
        f"# Methods\n\n{body}\n"
    )
    c = compare_paths(*two_files(tmp_path, old, new))
    (f,) = c.files
    # headings that write their numbers themselves are given no others
    (tmp_path / "own").mkdir()
    own = [x.replace("# Intro", "# 1. Intro").replace("## Aims", "## 1.1 Aims") for x in (old, new)]
    (g,) = compare_paths(*two_files(tmp_path / "own", *own)).files
    assert [[h[:2] for h in p] for p in g.hunk_paths.values()] == [
        [("", "1. Intro"), ("", "1.1 Aims now")],
        [("", "Methods")],
    ]
    assert [[h[:2] for h in p] for p in f.hunk_paths.values()] == [
        [("1.", "Intro"), ("1.1.", "Aims now")],
        [("2.", "Methods")],
    ]
    # each heading a link to its place in the file (test_links.py)
    html = re.sub(r"</?a[^>]*>", "", render(c))
    assert html.count('<tr class="hunk">') == 2
    assert (
        '<tr class="hunk"><td colspan="4"><span class="sr">Under: </span>'
        '<span class="hnum">1.</span> Intro<span class="sep"> › </span>'
        '<span class="hnum">1.1.</span> Aims now</td></tr>'
    ) in html


@pytest.mark.parametrize(
    ("suffix", "heading"),
    [(".typ", "= Methods\n\n== Data <data>"), (".tex", "\\section{Methods}\n\\subsection{Data}")],
)
def test_hunks_of_typst_and_latex(tmp_path, suffix, heading):
    """Typst and LaTeX files, compared line by line, name their headings too,
    unnumbered."""
    lines = "\n".join(f"Line {i}." for i in range(20))
    old, new = f"{heading}\n{lines}\nOld.\n", f"{heading}\n{lines}\nNew.\n"
    (f,) = compare_paths(*two_files(tmp_path, old, new, suffix)).files
    assert [[h[:2] for h in p] for p in f.hunk_paths.values()] == [[("", "Methods"), ("", "Data")]]


def test_word_headings_name_the_hunks(tmp_path):
    """A Word document's Heading styles are its outline; its file header
    says nothing of how it was read, and shows its language by a flag only,
    whose tooltip says how it was found."""

    def document(path, text):
        d = python_docx.Document()
        d.add_heading("Methods", level=1)
        for i in range(10):
            d.add_paragraph(f"This is paragraph number {i} of the methods section.")
        d.add_heading("Data", level=2)
        d.add_paragraph(text)
        d.save(path)
        return path

    old = document(tmp_path / "a.docx", "The data come from a survey.")
    new = document(tmp_path / "b.docx", "The data come from two surveys.")
    c = compare_paths(old, new, Options(language="en"))
    (f,) = c.files
    assert [[h[:2] for h in p] for p in f.hunk_paths.values()] == [
        [("1.", "Methods"), ("1.1.", "Data")]
    ]
    html = render(c)
    header = re.search(r"<summary>(.*?)</summary>", html, re.S)[1]
    assert "read from" not in header and "language" not in strip_tags(header)
    assert re.search(r'<span class="flag flag-us" [^>]*title="English: as given', header)
    # each fold of unchanged lines says it is folded
    assert '<button type="button" class="expand" aria-expanded="false">' in html
