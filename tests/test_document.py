"""Documents compared as paragraphs of styled text, not as Markdown."""

import re

from helpers import docx_xml, run, strip_tags

from prosediff import Options, compare_paths, render
from prosediff.document import Line, concat, lines, sub
from prosediff.sources import read_document

BOLD = "<w:rPr><w:b/></w:rPr>"


def note(number):
    return f'<w:r><w:footnoteReference w:id="{number}"/></w:r>'


def footnote(number, text):
    return f'<w:footnote w:id="{number}"><w:p>{run(text)}</w:p></w:footnote>'


def test_styles_survive_the_pipeline(tmp_path):
    """Bold stays on its words through sentence splitting and footnote
    renumbering; asterisks and brackets typed in Word are text, never
    Markdown."""
    old = docx_xml(
        tmp_path / "old.docx",
        f"<w:p>{run('A ')}{run('bold', BOLD)}{run(' claim.')}{note(1)}"
        f"{run(' Typed *stars* and [brackets].')}</w:p>",
        footnotes=footnote(1, "First note.") + footnote(2, "Second note."),
    )
    new = docx_xml(
        tmp_path / "new.docx",
        f"<w:p>{run('A ')}{run('bold', BOLD)}{run(' claim.')}{note(2)}"
        f"{run(' Typed *stars* and [brackets], edited.')}</w:p>",
        footnotes=footnote(1, "Gone.") + footnote(2, "First note."),
    )
    html = render(compare_paths(old, new, Options(by_sentence=True, context=None)))
    assert '<span class="s-strong">bold</span>' in html
    classes = " ".join(re.findall(r'class="([^"]*)"', html))
    assert "*stars*" in html and "s-em" not in classes and "s-syn" not in classes
    assert "**" not in strip_tags(html)


def test_lines_of_a_document(tmp_path):
    """Each block a line: headings styled, list items bulleted, table rows
    with their cells, footnotes numbered."""
    doc = docx_xml(
        tmp_path / "d.docx",
        f"<w:p>{run('Plain ')}{run('bold', BOLD)}</w:p>"
        "<w:tbl><w:tr><w:tc><w:p>" + run("a") + "</w:p></w:tc>"
        "<w:tc><w:p>" + run("b|c") + "</w:p></w:tc></w:tr></w:tbl>",
    )
    got = lines(read_document(doc.read_bytes(), "d.docx"), lambda c: "")
    assert [str(x) for x in got] == ["Plain bold", "a | b|c"]
    assert got[0].styles[-4:] == [frozenset({"strong"})] * 4
    assert got[1].kind == "row"


def test_line_operations_keep_styles():
    line = Line("ab[^1]cd", [frozenset({"em"})] * 8, "it", "p")
    replaced = sub(re.compile(r"\[\^1\]"), lambda m: "X", line)
    assert (str(replaced), replaced.lang) == ("abXcd", "it")
    assert replaced.styles == [frozenset({"em"})] * 5
    joined = concat("  ", line.cut(0, 2))
    assert str(joined) == "  ab" and joined.styles[:2] == [frozenset()] * 2
    assert concat("a", "b") == "ab" and not isinstance(concat("a", "b"), Line)


UNDERLINE = '<w:rPr><w:u w:val="single"/></w:rPr>'


def test_formatting_changes(tmp_path):
    """Text made bold or underlined, its words the same, is a formatting
    change: marked on the row, described, counted in the file header, and
    shown unless the HTML report's switch is off (the rows stay equal)."""
    old = docx_xml(
        tmp_path / "old.docx",
        f"<w:p>{run('A plain claim, and a link.')}</w:p><w:p>{run('Other text.')}</w:p>",
    )
    new = docx_xml(
        tmp_path / "new.docx",
        f"<w:p>{run('A ')}{run('plain', BOLD)}{run(' claim, and a ')}{run('link', UNDERLINE)}"
        f"{run('.')}</w:p><w:p>{run('Other text, edited.')}</w:p>",
    )
    c = compare_paths(old, new, Options(context=None))
    (f,) = c.files
    first = f.rows[0]
    assert first.kind == "equal" and not first.changed
    assert first.format_changes == ['made "plain" bold', 'underlined "link"']
    assert f.formatted_rows == 1 and f.change_count == 1
    html = render(c)
    assert '<span class="fmt" data-fmt="made &#34;plain&#34; bold">' in html
    assert 'class="equal fmt-row"' in html
    assert "formatting changed in 1 paragraph" in html
    assert 'data-toggle="formats"' in html


def test_formatting_changes_alone_list_the_file(tmp_path):
    """A document whose only change is formatting still shows its rows."""
    old = docx_xml(tmp_path / "old.docx", f"<w:p>{run('Some words.')}</w:p>")
    new = docx_xml(
        tmp_path / "new.docx", f"<w:p>{run('Some ')}{run('words', BOLD)}{run('.')}</w:p>"
    )
    (f,) = compare_paths(old, new).files
    # the unchanged line is folded away, until the switch shows it
    rows = [row for r in f.rows for row in (r.hidden if r.kind == "skip" else [r])]
    assert [row.format_changes for row in rows] == [['made "words" bold']]


def test_a_paragraph_whose_only_change_is_a_link_added(tmp_path):
    """links_only: an unchanged paragraph whose only formatting changes are
    links added or taken off; a link with another change, or one in a
    reworded paragraph, is not."""
    link = f'<w:hyperlink w:anchor="b">{run("cited")}</w:hyperlink>'
    old = docx_xml(
        tmp_path / "old.docx",
        "".join(f"<w:p>{run(t)}</w:p>" for t in ("A cited work.", "B cited work."))
        + f"<w:p>{run('C ')}{link}{run(' work.')}</w:p>"
        + f"<w:p>{run('D cited work.')}</w:p>",
    )
    new = docx_xml(
        tmp_path / "new.docx",
        f"<w:p>{run('A ')}{link}{run(' work.')}</w:p>"
        f"<w:p>{run('B ')}{link}{run(' work', BOLD)}{run('.')}</w:p>"
        f"<w:p>{run('C cited work.')}</w:p>"
        f"<w:p>{run('D ')}{link}{run(' and ')}{link}{run('.')}</w:p>",
    )
    (f,) = compare_paths(old, new, Options(context=None)).files
    assert [r.links_only for r in f.rows] == [True, False, True, False]
    assert f.rows[0].format_changes == ['made "cited" a link']
    assert f.rows[2].format_changes == ['made "cited" not a link']


def field(instr, result):
    """A complex field: its instruction, then its result (XML)."""
    char = '<w:r><w:fldChar w:fldCharType="{}"/></w:r>'.format
    return (
        f"{char('begin')}<w:r><w:instrText>{instr}</w:instrText></w:r>"
        f"{char('separate')}{result}{char('end')}"
    )


def test_hyperlink_fields_are_links(tmp_path):
    """A HYPERLINK field is a link to its address, as a w:hyperlink is, its
    result read across the tracked change it sits in (as add-links-to-citations-and-exhibits
    writes citations in changed text) and run by run; a w:fldSimple too.
    Other fields (a page reference) stay plain text."""
    ins = '<w:ins w:id="1" w:author="A" w:date="2026-01-01T00:00:00Z">{}</w:ins>'.format
    zotero = 'HYPERLINK "zotero://open-pdf/library/items/K?page=1" \\o "Zotero: Aczel"'
    em = "<w:rPr><w:i/></w:rPr>"
    body = (
        f"<w:p>{run('See (')}"
        + field(zotero, ins(run("Aczel ") + run("et al.", em)))
        + run("; ")
        + f"<w:fldSimple w:instr=' HYPERLINK \"https://ex.org\" '>{run('Barrero')}</w:fldSimple>"
        + run(", p. ")
        + field("PAGEREF _Ref1 \\h", run("4"))
        + f"{run(').')}</w:p>"
    )
    new = docx_xml(tmp_path / "new.docx", body)
    from prosediff.document import to_markdown

    assert to_markdown(read_document(new.read_bytes(), "new.docx")) == (
        "See ([Aczel *et al.*](zotero://open-pdf/library/items/K?page=1); "
        "[Barrero](https://ex.org), p. 4).\n"
    )
    old = docx_xml(
        tmp_path / "old.docx",
        f"<w:p>{run('See (Aczel ')}{run('et al.', em)}{run('; Barrero, p. 4).')}</w:p>",
    )
    (f,) = compare_paths(old, new, Options(context=None)).files
    (row,) = f.rows
    assert row.links_only
    # one change over text of mixed formatting (the italic "et al.") reads once
    assert row.format_changes == ['made "Aczel et al." a link', 'made "Barrero" a link']


STYLES = (
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/>'
    "</w:style>"
    '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/>'
    '<w:basedOn w:val="Normal"/><w:rPr><w:b/></w:rPr></w:style>'
    '<w:style w:type="paragraph" w:styleId="Lead"><w:name w:val="Lead"/>'
    '<w:basedOn w:val="Normal"/><w:rPr><w:b/></w:rPr></w:style>'
)


def para(style, text, props=""):
    return f'<w:p><w:pPr><w:pStyle w:val="{style}"/></w:pPr>{run(text, props)}</w:p>'


def test_bold_from_a_style_is_bold(tmp_path):
    """Text bold through its paragraph's style reads as text made bold on the
    run: no formatting change between the two. A heading's text is not
    marked with the bold its style gives it."""
    direct = '<w:rPr><w:b w:val="true"/></w:rPr>'
    old = docx_xml(
        tmp_path / "old.docx",
        para("Heading1", "A title.", direct) + para("Normal", "A lead.", direct),
        styles=STYLES,
    )
    new = docx_xml(
        tmp_path / "new.docx", para("Heading1", "A title.") + para("Lead", "A lead."), styles=STYLES
    )
    (f,) = compare_paths(old, new, Options(context=None)).files
    assert f.formatted_rows == 0
    got = lines(read_document(new.read_bytes(), "new.docx"), lambda c: "")
    assert got[0].styles == [frozenset({"h1"})] * len("A title.")
    assert got[1].styles == [frozenset({"strong"})] * len("A lead.")


def test_styles_read_and_written(tmp_path):
    """Underline, strikethrough, superscript and subscript are read from Word
    and written in pandoc's Markdown for git diff."""
    from prosediff.document import to_markdown

    props = {
        "u": '<w:rPr><w:u w:val="single"/></w:rPr>',
        "s": "<w:rPr><w:strike/></w:rPr>",
        "sup": '<w:rPr><w:vertAlign w:val="superscript"/></w:rPr>',
        "sub": '<w:rPr><w:vertAlign w:val="subscript"/></w:rPr>',
        "bu": '<w:rPr><w:b/><w:u w:val="single"/></w:rPr>',
    }
    body = "<w:p>" + " ".join(run(k, v) + run(" ") for k, v in props.items()) + "</w:p>"
    doc = read_document(docx_xml(tmp_path / "d.docx", body).read_bytes(), "d.docx")
    assert to_markdown(doc) == "[u]{.underline} ~~s~~ ^sup^ ~sub~ **[bu]{.underline}**\n"
    (line,) = lines(doc, lambda c: "")
    assert line.styles[0] == frozenset({"u"}) and line.styles[-1] == frozenset({"strong", "u"})


def test_odt_styles(tmp_path):
    from helpers import odt_xml

    from prosediff.document import to_markdown

    styles = "".join(
        f'<style:style style:name="{name}" style:family="text">'
        f"<style:text-properties {props}/></style:style>"
        for name, props in (
            ("U", 'style:text-underline-style="solid"'),
            ("S", 'style:text-line-through-style="solid"'),
            ("P", 'style:text-position="33% 58%"'),
            ("D", 'style:text-position="sub 58%"'),
        )
    )
    body = (
        "<text:p>"
        + " ".join(f'<text:span text:style-name="{n}">{n}</text:span>' for n in "USPD")
        + "</text:p>"
    )
    doc = read_document(odt_xml(tmp_path / "d.odt", body, styles).read_bytes(), "d.odt")
    assert to_markdown(doc) == "[U]{.underline} ~~S~~ ^P^ ~D~\n"


def test_unified_diff_of_documents(tmp_path):
    """A Word document's unified diff is that of its Markdown."""
    from prosediff.unified import unified

    old = docx_xml(tmp_path / "old.docx", f"<w:p>{run('Same.')}</w:p><w:p>{run('Old.')}</w:p>")
    new = docx_xml(
        tmp_path / "new.docx", f"<w:p>{run('Same.')}</w:p><w:p>{run('New', BOLD)}{run('.')}</w:p>"
    )
    text = unified(compare_paths(old, new))
    assert text.startswith("--- a/old.docx\n+++ b/new.docx\n@@")
    assert "-Old.\n+**New**.\n" in text


def test_a_comment_ending_where_a_paragraph_starts_ends_before_it():
    """Word ends the text of a comment on a whole paragraph after its mark,
    where the next paragraph starts: that end is put back at the end of the
    paragraph the text is in, so the next one does not look commented."""
    from prosediff.document import Block, CommentEnd, CommentMark, Document, Text

    doc = Document(
        blocks=[
            Block("p", [Text("First. "), CommentMark("1", "A", "Cut it."), Text("Second.")]),
            Block("p", [CommentEnd("1"), Text("Third.")]),
            Block("p", [Text("Fourth.")]),
        ]
    )
    shown = lines(doc, lambda i: "<" if isinstance(i, CommentMark) else ">")
    assert list(shown) == ["First. <Second.>", "Third.", "Fourth."]
