"""The report's links to the files it compares (prosediff.links): to each
file, to each heading of a hunk's path bar, and the prosediff: scheme that
opens a Word document at a heading. Word itself is driven only in a private
instance, hidden, never the user's."""

import faulthandler
import re
import subprocess
import sys
from html import unescape
from pathlib import Path
from types import SimpleNamespace

import docx as python_docx
import pytest
from conftest import delete_key
from helpers import two_files, two_folders

from prosediff import Options, compare, compare_paths, render
from prosediff.cli import main
from prosediff.diff import Heading
from prosediff.links import (
    LinkError,
    Links,
    find_heading,
    goto_heading,
    handler_command,
    link_key,
    open_link,
    open_url,
    parse_link,
    registered_command,
    vscode_url,
)
from prosediff.render import write_output

BODY = "\n\n".join(f"Paragraph {i}." for i in range(20))
WINDOWS = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")


def links_of(html: str) -> list[tuple[str, str, str]]:
    """Each link that opens a file: its href, title and text."""
    return [
        (unescape(m[1]), unescape(m[2]), re.sub(r"<[^>]+>", "", m[3]))
        for m in re.finditer(r'<a class="open" href="([^"]*)" title="([^"]*)">(.*?)</a>', html)
    ]


def word_document(path, heading="Data", text="The data come from a survey."):
    d = python_docx.Document()
    d.add_heading("Methods", level=1)
    for i in range(10):
        d.add_paragraph(f"This is paragraph number {i} of the methods section.")
    d.add_heading(heading, level=2)
    d.add_paragraph(text)
    d.save(path)
    return path


def test_markdown_links_open_the_file_at_each_headings_line(tmp_path):
    """A text file's name opens it in VS Code; each heading of a hunk's path
    bar opens it at the heading's line in the file itself, the blank lines
    prosediff leaves out and the sentences it splits counted as the file
    has them; each side's header opens its own file."""
    old = f"# Intro\n\n{BODY}\n\n## Aims\n\nOld aims. Two sentences.\n"
    new = f"Preface.\n\n# Intro\n\n{BODY}\n\n## Aims\n\nNew aims. Two sentences.\n"
    a, b = two_files(tmp_path, old, new)
    for by_sentence in (False, True):
        html = render(compare_paths(a, b, Options(by_sentence=by_sentence)))
        found = links_of(html)
        assert (vscode_url(b), "Open the file", "b.md") in found  # the file bar
        assert (vscode_url(a), "Open the file", "a.md") in found  # the old side's header
        assert (vscode_url(b, 3), "Open in VS Code at line 3", "1. Intro") in found
        aims = new.splitlines().index("## Aims") + 1
        assert (vscode_url(b, aims), f"Open in VS Code at line {aims}", "1.1. Aims") in found


def test_a_heading_removed_opens_the_old_file_and_a_removed_file_too(tmp_path):
    """A hunk whose first change is a line removed names the old side's
    headings, and links to the old file; a file gone links to its old self,
    a renamed one to its new name."""
    old = f"# Intro\n\n{BODY}\n\n# Gone\n\nRemoved paragraph.\n"
    new = f"# Intro\n\n{BODY}\n"
    o, n = two_folders(tmp_path, "doc.md", old, new)
    (o / "removed.md").write_text("# Old\n\nText.\n", encoding="utf-8")
    (o / "before.md").write_text("Same text.\n", encoding="utf-8")
    (n / "after.md").write_text("Same text.\n", encoding="utf-8")
    c = compare_paths(o, n)
    files = {f.path: f for f in c.files}
    (path,) = files["doc.md"].hunk_paths.values()
    assert path == [Heading("2.", "Gone", "left", 22, 1)]
    links = Links(c)
    assert links.heading(files["doc.md"], path[0]).href == vscode_url(o / "doc.md", 43)
    assert links.file(files["removed.md"]).href == vscode_url(o / "removed.md")
    assert links.file(files["after.md"]).href == vscode_url(n / "after.md")
    assert links.file(files["removed.md"], "right") is None


def test_git_headings_link_to_the_working_tree_at_its_own_lines(builder):
    """In a git repository a heading opens the working tree's file, at the
    heading's line there, though the version compared has it elsewhere; a
    heading the working tree has not opens the file only."""
    builder.write("doc.md", f"# Intro\n\n{BODY}\n\n# Methods\n\nOld text.\n")
    base = builder.commit("first")
    builder.write("doc.md", f"# Intro\n\n{BODY}\n\n# Methods\n\nNew text.\n")
    target = builder.commit("second")
    work = builder.path / "doc.md"
    work.write_text(f"Added on top.\n\n# Intro\n\n{BODY}\n\n# Methods\n\nNew text.\n")
    c = compare(builder.path, base, target)
    (f,) = c.files
    (path,) = f.hunk_paths.values()
    links = Links(c)
    line = work.read_text().splitlines().index("# Methods") + 1
    assert links.heading(f, path[0]).href == vscode_url(work.resolve(), line)
    # in git the old side is no backup: not read-only
    assert links.file(f, "left").href == vscode_url(work.resolve())
    work.write_text("No headings now.\n")
    assert Links(c).heading(f, path[0]).title == "Open the file"


@pytest.mark.parametrize(
    ("suffix", "text"),
    [(".typ", "= Methods\n\n== Data <data>"), (".tex", "\\section{Methods}\n\\subsection{Data}")],
)
def test_typst_and_latex_headings_link_to_their_lines(tmp_path, suffix, text):
    lines = "\n".join(f"Line {i}." for i in range(20))
    a, b = two_files(tmp_path, f"{text}\n{lines}\nOld.\n", f"{text}\n{lines}\nNew.\n", suffix)
    found = links_of(render(compare_paths(a, b)))
    data = 3 if suffix == ".typ" else 2
    assert (vscode_url(b, data), f"Open in VS Code at line {data}", "Data") in found


def test_word_links_use_the_prosediff_scheme(tmp_path):
    """A Word document's name and headings are prosediff: links, the old
    side's read-only; every heading of the path bar has one."""
    o, n = tmp_path / "old", tmp_path / "new"
    o.mkdir(), n.mkdir()
    word_document(o / "paper.docx")
    word_document(n / "paper.docx", text="The data come from two surveys.")
    html = render(compare_paths(o, n, Options(language="en")))
    found = links_of(html)
    new, old = n / "paper.docx", o / "paper.docx"
    assert (open_url(new), "Open the file", "paper.docx") in found
    assert (open_url(old, readonly=True), "Open the file, read-only", "paper.docx") in found
    data = Heading("1.1.", "Data", "right", 0, 2)
    assert (open_url(new, data), "Open in Word at this heading", "1.1. Data") in found
    bar = re.search(r'<tr class="hunk">.*?</tr>', html, re.S)[0]
    assert bar.count('<a class="open"') == 2  # Methods and Data
    request = parse_link(open_url(old, data, readonly=True))
    assert (request.path, request.heading, request.number, request.level, request.readonly) == (
        old,
        "Data",
        "1.1.",
        2,
        True,
    )


def test_the_scheme_survives_any_path_and_heading(tmp_path):
    """Spaces, &, #, %, + and accented letters in the path and the heading
    come back as they were."""
    folder = tmp_path / "a & b #1 50% +x è"
    folder.mkdir()
    path = word_document(folder / "café notes.docx")
    heading = Heading("2.", "Costs & benefits: 50% + #1 «è»", "right", 4, 1)
    url = open_url(path, heading)
    assert re.fullmatch(r"prosediff:open\?[A-Za-z0-9%&=._~-]+", url)
    request = parse_link(url)
    assert (request.path, request.heading, request.level) == (path, heading.text, 1)


def test_links_refused(tmp_path):
    """Only local Word and OpenDocument files that exist: a link may come
    from any page."""
    exe = tmp_path / "tool.exe"
    exe.write_bytes(b"MZ")
    for url in (
        "https://example.org/open?file=x.docx",
        "prosediff:delete?file=" + str(word_document(tmp_path / "a.docx")),
        open_url(exe),
        open_url(tmp_path / "missing.docx"),
        "prosediff:open?file=relative.docx",
    ):
        with pytest.raises(LinkError):
            parse_link(url)
    if sys.platform == "win32":
        with pytest.raises(LinkError, match="not a local file"):
            parse_link(open_url(Path("//server/share/a.docx")))


def test_the_link_opened_dry_run(tmp_path, capsys):
    """--open-link says what it opens; with --dry-run it opens nothing."""
    path = word_document(tmp_path / "paper.docx")
    url = open_url(path, Heading("1.1.", "Data", "left", 3, 2), readonly=True)
    assert main(["--open-link", url, "--dry-run"]) == 0
    out = capsys.readouterr().out
    app = "Word" if sys.platform == "win32" else "the program that opens it"
    assert out.startswith(f"would open {path} in {app}, read-only")
    if sys.platform == "win32":
        assert out.strip().endswith("at the heading 1.1. Data (level 2)")
    assert open_link(open_url(tmp_path / "paper.docx"), dry_run=True).startswith("open ")
    assert main(["--open-link", open_url(tmp_path / "gone.docx"), "--dry-run"]) == 1
    assert "no such file" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["--dry-run"])


@WINDOWS
def test_registered_and_run_as_a_clicked_link_runs_it(tmp_path):
    """--register-links writes the scheme for the user (the tests' own key);
    the command it registers, run as Windows runs it for a link clicked,
    opens the link (here as a dry run)."""
    import winreg

    assert link_key() != r"Software\Classes\prosediff"  # never the user's, in the tests
    delete_key(link_key())
    assert registered_command() is None
    assert main(["--register-links"]) == 0
    command = registered_command()
    assert command == handler_command()
    assert re.fullmatch(r'"[^"]+pythonw?\.exe" -m prosediff --open-link "%1"', command)
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, link_key()) as k:
        assert winreg.QueryValueEx(k, "URL Protocol")[0] == ""
    path = word_document(tmp_path / "paper.docx")
    url = open_url(path, Heading("1.1.", "Data", "right", 3, 2))
    done = subprocess.run(
        command.replace("%1", url) + " --dry-run", capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 0, done.stderr
    assert f"would open {path} in Word, at the heading 1.1. Data (level 2)" in done.stdout


def test_a_link_runs_the_ready_made_window(ready_made):
    """Registered by a ready-made program, a link clicked runs the one with
    no console, prosediff-gui, which opens links as the command line does."""
    suffix = ".exe" if sys.platform == "win32" else ""
    assert handler_command() == f'"{ready_made / f"prosediff-gui{suffix}"}" --open-link "%1"'


@WINDOWS
def test_a_report_with_word_links_registers_them(tmp_path):
    """Writing a report whose links are prosediff: links registers the scheme
    when it is missing or another prosediff's, and leaves it alone else."""
    import winreg

    delete_key(link_key())
    a, b = word_document(tmp_path / "a.docx"), word_document(tmp_path / "b.docx", "Sources")
    c = compare_paths(a, b, Options(language="en"))
    write_output(c, tmp_path / "r.html")
    assert registered_command() == handler_command()
    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER, link_key() + r"\shell\open\command", 0, winreg.KEY_SET_VALUE
    ) as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, '"C:\\other\\pythonw.exe" -m prosediff')
    write_output(c, tmp_path / "r.html")
    assert registered_command() == handler_command()
    # a report of text files only has none, and registers nothing
    delete_key(link_key())
    write_output(compare_paths(*two_files(tmp_path, "a\n", "b\n")), tmp_path / "t.html")
    assert registered_command() is None


@pytest.fixture(scope="module")
def word():
    """A private Word, hidden, never the user's (DispatchEx), as word.app;
    quit at the end."""
    if sys.platform != "win32":
        pytest.skip("Word through COM: Windows only")
    client = pytest.importorskip("win32com.client")
    import pythoncom

    pythoncom.CoInitialize()
    try:
        app = client.DispatchEx("Word.Application")
    except pythoncom.com_error as e:
        pytest.skip(f"Word not available: {e}")
    app.Visible = False
    app.DisplayAlerts = 0
    held = SimpleNamespace(app=app)
    del app
    yield held
    # Word gone, letting go of it fails inside COM, which recovers: Python's
    # crash handler would print that harmless error as a crash
    on = faulthandler.is_enabled()
    faulthandler.disable()
    try:
        held.app.Quit(SaveChanges=0)
        held.app = None
    finally:
        if on:
            faulthandler.enable()


def headings_document(path):
    """Headings of each kind a link may name: a title, Heading styles, one
    whose text holds a tracked deletion, one like a heading's text."""
    from copy import deepcopy

    from docx.oxml.ns import qn

    d = python_docx.Document()
    d.add_heading("A study of things", 0)  # the Title style: no outline level
    d.add_heading("Introduction", 1)
    d.add_paragraph("Data come from a survey; the main results are new.")
    d.add_heading("Data", 2)
    d.add_paragraph("More data here.")
    h = d.add_heading("Main ", 2)  # Main [old ]results: "old " deleted
    deleted = d.element.makeelement(
        qn("w:del"), {qn("w:id"): "1", qn("w:author"): "A", qn("w:date"): "2026-01-01T00:00:00Z"}
    )
    run = deepcopy(h.runs[0]._r)
    text = run.find(qn("w:t"))
    text.tag, text.text = qn("w:delText"), "old "
    text.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    deleted.append(run)
    after = deepcopy(h.runs[0]._r)
    after.find(qn("w:t")).text = "results"
    h.runs[0]._r.addnext(after)
    h.runs[0]._r.addnext(deleted)
    d.add_heading("Robustness checks", 2)
    d.add_heading("Results", 1)
    d.add_paragraph("Results again.")
    d.save(path)
    return path


def test_word_finds_the_heading_a_link_names(word, tmp_path):
    """In Word, a link's heading is found by its text whatever the markup
    shown (a tracked deletion in it), a title by its text alone, a heading
    nearly the same by likeness; selected, or the cursor at the start when
    there is none."""
    doc = word.app.Documents.Open(
        str(headings_document(tmp_path / "h.docx")), ReadOnly=True, AddToRecentFiles=False
    )
    try:
        doc.ActiveWindow.View.RevisionsFilter.Markup = 2  # all markup: deleted text in Range.Text
        assert find_heading(doc, "Main results", 2).Text == "Main old results\r"
        assert find_heading(doc, "introduction", 1).Text == "Introduction\r"
        assert find_heading(doc, "Results", 1).Text == "Results\r"
        assert find_heading(doc, "A study of things", 1).Text == "A study of things\r"
        assert find_heading(doc, "Robustness check", 2).Text == "Robustness checks\r"
        assert find_heading(doc, "Nothing like it", 1) is None
        assert goto_heading(doc, "Data", 2)
        assert word.app.Selection.Text == "Data"
        assert not goto_heading(doc, "Nothing like it", 2)
        assert word.app.Selection.Start == 0
    finally:
        doc.Close(SaveChanges=0)
