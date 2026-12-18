"""Comparing outside git (--files): two files, two folders, Word documents."""

import pytest
from helpers import docx, docx_xml, two_files

from prosediff import Options, compare_paths, render
from prosediff.cli import main
from prosediff.sources import SourceError, document_to_markdown


def test_two_files_with_different_names(tmp_path):
    """Two files are compared as a rename, each side named after its file;
    identical files have no differences."""
    (tmp_path / "v1.md").write_text("Hello world.\n")
    (tmp_path / "v2.md").write_text("Hello there.\n")
    c = compare_paths(tmp_path / "v1.md", tmp_path / "v2.md")
    (f,) = c.files
    assert f.change == "renamed" and (f.old_path, f.new_path) == ("v1.md", "v2.md")
    assert f.additions == 1 and ">there</ins>" in str(f.rows[0].right)
    assert c.base.short == "v1.md" and c.target.short == "v2.md"
    assert c.base.subject == "file" and c.base.date
    # identical files have no differences
    (tmp_path / "v3.md").write_text("Hello there.\n")
    assert compare_paths(tmp_path / "v2.md", tmp_path / "v3.md").files == []


def test_two_folders(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    for d in (old, new):
        (d / "sub").mkdir(parents=True)
        (d / ".git").mkdir()
        (d / ".git" / "HEAD").write_text("ignored")
    (old / "same.txt").write_text("x\n")
    (new / "same.txt").write_text("x\n")
    (old / "mod.txt").write_text("a\n")
    (new / "mod.txt").write_text("b\n")
    (old / "gone.txt").write_text("bye\n")
    (new / "added.txt").write_text("hi\n")
    (old / "sub" / "moved.txt").write_text("content\n")
    (new / "moved_here.txt").write_text("content\n")
    c = compare_paths(old, new)
    by = {f.path: f.change for f in c.files}
    assert by == {
        "mod.txt": "modified",
        "gone.txt": "deleted",
        "added.txt": "added",
        "moved_here.txt": "renamed",
    }
    assert c.base.subject == "folder"
    c = compare_paths(old, new, paths=["sub"])
    assert [f.change for f in c.files] == ["deleted"]
    # only the files in both folders: none added, deleted or renamed
    c = compare_paths(old, new, common_only=True)
    assert {f.path: f.change for f in c.files} == {"mod.txt": "modified"}


def test_file_against_folder_is_an_error(tmp_path):
    (tmp_path / "f.txt").write_text("x")
    (tmp_path / "d").mkdir()
    with pytest.raises(SourceError, match="a file with a file"):
        compare_paths(tmp_path / "f.txt", tmp_path / "d")


def test_comment_on_deleted_text_is_kept(tmp_path):
    """Word writes the whole comment inside the deletion when the commented
    text is deleted: accepting drops the text, not the comment."""
    d = docx_xml(
        tmp_path / "a.docx",
        "<w:p><w:r><w:t>Keep</w:t></w:r>"
        '<w:del w:id="1" w:author="A"><w:commentRangeStart w:id="0"/>'
        '<w:r><w:delText>gone</w:delText></w:r><w:commentRangeEnd w:id="0"/>'
        '<w:r><w:commentReference w:id="0"/></w:r></w:del>'
        '<w:ins w:id="2" w:author="A"><w:r><w:t xml:space="preserve"> new</w:t></w:r></w:ins>'
        "</w:p>",
        comments='<w:comment w:id="0" w:author="Anna" w:date="2026-01-01T00:00:00Z">'
        "<w:p><w:r><w:t>Why?</w:t></w:r></w:p></w:comment>",
    )
    accepted = document_to_markdown(d.read_bytes(), "a.docx", "accept-all").decode()
    assert "gone" not in accepted and "Keep" in accepted and " new" in accepted
    assert '[Why?]{.comment-start id="0" author="Anna"' in accepted
    rejected = document_to_markdown(d.read_bytes(), "a.docx", "reject-all").decode()
    assert "gone" in rejected and "new" not in rejected and "Why?" in rejected


def test_compare_two_docx_with_a_new_comment(tmp_path):
    a = docx(tmp_path / "v1.docx", [[("run", "The first draft.")], [("run", "Unchanged.")]])
    b = docx(
        tmp_path / "v2.docx",
        [[("run", "The second draft.")], [("run", "Unchanged.")]],
        comment="Why second?",
    )
    c = compare_paths(a, b)
    (f,) = c.files
    # how its tracked changes were read is a setting of the whole report, not a note
    assert f.markdown and f.note == ""
    assert c.settings[0] == "tracked changes accepted"
    rejected = compare_paths(a, b, Options(docx_changes="reject-all"))
    assert rejected.files[0].note == "" and rejected.settings[0] == "tracked changes rejected"
    assert [(e.status, e.author, e.text) for e in c.comments] == [("new", "Anna", "Why second?")]
    html = render(c)
    assert 'class="comment new"' in html and 'data-author="Anna"' in html
    assert f'id="{c.comments[0].anchor}"' in html and '<td class="notes"></td>' in html


def test_inserted_paragraph_does_not_shift_the_pairing(tmp_path):
    """Blank lines between paragraphs match one another: left in, a paragraph
    inserted above shifts every paragraph below onto its neighbour."""
    notes = [f"[^{k}]: Footnote number {k} explains point {k} of the text." for k in (1, 2, 3)]
    old = "Body text.\n\n" + "\n\n".join(notes) + "\n"
    notes[1] += " With a longer explanation added in the new version."
    new = "Body text.\n\nA new closing paragraph.\n\n" + "\n\n".join(notes) + "\n"
    a, b = two_files(tmp_path, old, new)
    (f,) = compare_paths(a, b, Options(context=3)).files
    rows = [r for r in f.rows if r.kind != "skip"]
    assert [(r.kind, r.left_label, r.right_label) for r in rows] == [
        ("equal", "1", "1"),
        ("insert", "", "3"),
        ("equal", "3", "5"),
        ("replace", "5", "7"),
        ("equal", "7", "9"),
    ]


def test_word_documents_are_numbered_by_paragraph(tmp_path):
    paragraphs = [[("run", f"Paragraph {k} of the document.")] for k in range(1, 7)]
    a = docx(tmp_path / "a.docx", paragraphs)
    edited = [list(p) for p in paragraphs]
    edited[3] = [("run", "Paragraph 4 of the document, edited.")]
    b = docx(tmp_path / "b.docx", edited)
    (f,) = compare_paths(a, b, Options(context=None)).files
    rows = [r for r in f.rows if r.kind != "skip"]
    assert [r.left_label for r in rows] == ["1", "2", "3", "4", "5", "6"]
    assert next(r for r in rows if r.kind == "replace").right_label == "4"
    # sentences follow their paragraph's number
    c = compare_paths(a, b, Options(context=None, by_sentence=True))
    assert [r.left_label for r in c.files[0].rows][:2] == ["1", "2"]


def test_context_is_zero_for_prose_three_for_code_unless_set(tmp_path):
    lines = [f"Line {k} of the file." for k in range(20)]
    edited = list(lines)
    edited[10] = "Line 10, edited."
    for name in ("a", "b"):
        (tmp_path / name).mkdir()
    for folder, text in (("a", lines), ("b", edited)):
        for ext, sep in ((".md", "\n\n"), (".txt", "\n")):
            (tmp_path / folder / f"f{ext}").write_text(sep.join(text) + "\n")

    def shown(**kw):
        c = compare_paths(tmp_path / "a", tmp_path / "b", Options(**kw))
        return {f.path: sum(r.kind == "equal" for r in f.rows) for f in c.files}

    assert shown() == {"f.md": 0, "f.txt": 6}
    assert shown(context=1) == {"f.md": 2, "f.txt": 2}
    assert shown(context=None) == {"f.md": 19, "f.txt": 19}


def test_broken_docx_is_listed_as_binary(tmp_path):
    a, b = tmp_path / "a.docx", tmp_path / "b.docx"
    a.write_bytes(b"not a zip")
    b.write_bytes(b"not a zip either")
    (f,) = compare_paths(a, b).files
    assert f.binary and "not a readable Word document" in f.note


def test_folders_compare_prose_files_by_default(tmp_path):
    """Two folders are compared only in the files that match the include
    patterns: by default Word, OpenDocument, Markdown, Typst and text files,
    whatever the case of their names."""
    old, new = tmp_path / "old", tmp_path / "new"
    for d in (old, new):
        (d / "sub").mkdir(parents=True)
    for name in ("paper.md", "notes.TXT", "slides.typ", "sub/data.csv", "sub/run.py", "sub/a.md"):
        (old / name).write_text("a\n")
        (new / name).write_text("b\n")
    # the lock files of open documents are never compared
    (new / "~$paper.docx").write_bytes(b"\x00lock")
    (new / ".~lock.paper.odt#").write_text("lock")
    c = compare_paths(old, new)
    assert [f.path for f in c.files] == ["notes.TXT", "paper.md", "slides.typ", "sub/a.md"]
    c = compare_paths(old, new, include="*.py|sub/*.csv")
    assert [f.path for f in c.files] == ["sub/data.csv", "sub/run.py"]
    assert len(compare_paths(old, new, include="").files) == 6
    assert len(compare_paths(old, new, include=None).files) == 6
    # two files are compared whatever their names
    assert len(compare_paths(old / "sub" / "run.py", new / "sub" / "run.py").files) == 1


def test_cli_include(tmp_path, capsys):
    old, new = tmp_path / "old", tmp_path / "new"
    for d in (old, new):
        d.mkdir()
    for name in ("paper.md", "run.py"):
        (old / name).write_text("a\n")
        (new / name).write_text("b\n")
    out = tmp_path / "page.html"
    assert main(["--folders", str(old), str(new), "-o", str(out)]) == 0
    assert "run.py" not in out.read_text(encoding="utf-8")
    assert main(["--folders", str(old), str(new), "-o", str(out), "--include", "*.py"]) == 0
    page = out.read_text(encoding="utf-8")
    assert "run.py" in page and "paper.md" not in page
    with pytest.raises(SystemExit):
        main(["--git", str(tmp_path), "HEAD", "--include", "*.md"])
    assert "--include picks the files of two folders" in capsys.readouterr().err


def test_git_runs_without_a_console_window(tmp_path, monkeypatch):
    """git and filters are started with CREATE_NO_WINDOW (0 off Windows), so
    no terminal flashes up when the window of prosediff-gui compares."""
    import subprocess

    from prosediff import diff

    seen = []

    class Recording(subprocess.Popen):
        def __init__(self, *args, **kwargs):
            seen.append(kwargs.get("creationflags"))
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(diff.subprocess, "Popen", Recording)
    a, b = two_files(tmp_path, "Hello world.\n", "Hello there.\n")
    compare_paths(a, b, Options(md_filter="sort"))
    assert seen and set(seen) == {getattr(subprocess, "CREATE_NO_WINDOW", 0)}


def test_progress_names_each_file(tmp_path):
    """Comparing folders, progress is told each file as it is read, for the
    window's progress log."""
    old, new = tmp_path / "old", tmp_path / "new"
    for d in (old, new):
        d.mkdir()
        for name in ("a.md", "b.md"):
            (d / name).write_text(f"{d.name} {name}\n")
    told = []
    compare_paths(old, new, progress=told.append)
    assert told == ["File 1 of 2: a.md", "File 2 of 2: b.md"]


def test_folders_page_goes_into_the_new_folder(tmp_path, monkeypatch):
    """Without -o, the HTML report comparing two folders is prosediff.html in the
    new one; compared again, the folders leave it out, whatever --include
    says. With --open it goes to the temporary folder, as git difftool -d
    needs; two files, OLD_vs_NEW.html next to the new one."""
    old, new = tmp_path / "old", tmp_path / "new"
    for d in (old, new):
        d.mkdir()
    (old / "paper.md").write_text("a\n")
    (new / "paper.md").write_text("b\n")
    monkeypatch.chdir(tmp_path)
    assert main(["--folders", str(old), str(new)]) == 0
    page = new / "prosediff.html"
    assert page.is_file() and not (tmp_path / "diff.html").exists()
    (old / "prosediff.html").write_text("an old page")
    assert [f.path for f in compare_paths(old, new, include="").files] == ["paper.md"]
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    page.unlink()
    assert main(["--folders", str(old), str(new), "--open"]) == 0
    assert not page.exists() and "prosediff_" in opened[0]
    assert main(["--files", str(old / "paper.md"), str(new / "paper.md")]) == 0
    assert (new / "paper_vs_paper.html").is_file() and not (tmp_path / "diff.html").exists()


def test_a_hung_filter_is_stopped(tmp_path, monkeypatch):
    """A filter that never finishes is stopped at the time limit, with an
    error that says so, rather than hanging the comparison."""
    import sys

    from prosediff import diff
    from prosediff.diff import FilterError

    monkeypatch.setattr(diff, "FILTER_TIMEOUT", 1)
    a, b = two_files(tmp_path, "Hello world.\n", "Hello there.\n")
    sleeper = f'"{sys.executable}" -c "import time; time.sleep(30)"'
    with pytest.raises(FilterError, match=r"filter on b.md took more than 1 seconds"):
        compare_paths(a, b, Options(md_filter=sleeper))


def test_a_word_comment_dated_without_a_time_keeps_its_date(tmp_path):
    """The comments panel shows a Word comment's date to the minute, or the
    date alone when the comment has no time."""
    a = docx_xml(tmp_path / "a.docx", "<w:p><w:r><w:t>Text.</w:t></w:r></w:p>")
    body = (
        '<w:p><w:commentRangeStart w:id="0"/><w:r><w:t>Text.</w:t></w:r>'
        '<w:commentRangeEnd w:id="0"/><w:r><w:commentReference w:id="0"/></w:r></w:p>'
    )
    for date, shown in (("2026-01-01T09:30:00Z", "2026-01-01 09:30"), ("2026-01-01", "2026-01-01")):
        b = docx_xml(
            tmp_path / f"b_{len(date)}.docx",
            body,
            comments=f'<w:comment w:id="0" w:author="Anna" w:date="{date}">'
            "<w:p><w:r><w:t>Why?</w:t></w:r></w:p></w:comment>",
        )
        assert [e.date for e in compare_paths(a, b).comments] == [shown]


def test_a_file_differing_only_in_parts_not_compared_is_not_changed(tmp_path, capsys):
    """A Word file whose only change is a link made a cross-reference field
    around the same text has bytes that differ but nothing prosediff compares:
    it is not counted or listed as changed, has no section, and the report and
    the summary name it in one line."""
    link = '<w:hyperlink w:anchor="t"><w:r><w:t>Table 1</w:t></w:r></w:hyperlink>'
    field = '<w:fldSimple w:instr=" REF t "><w:r><w:t>Table 1</w:t></w:r></w:fldSimple>'
    for d, inner in (("old", link), ("new", field)):
        (tmp_path / d).mkdir()
        docx_xml(tmp_path / d / "appendix.docx", f"<w:p>{inner}</w:p>")
        docx(tmp_path / d / "table.docx", [[("run", "A" if d == "old" else "B")]])
    c = compare_paths(tmp_path / "old", tmp_path / "new")
    assert [f.path for f in c.files] == ["table.docx"]
    assert c.unchanged == ["appendix.docx"]
    html = render(c)
    assert "1 file differs only in parts not compared" in html and "appendix.docx" in html
    assert "Content unchanged" not in html
    both = [str(tmp_path / "old"), str(tmp_path / "new")]
    assert main(["--folders", *both, "-o", str(tmp_path / "r.html")]) == 0
    out = capsys.readouterr().out
    assert "1 file," in out and "1 file differs only in parts not compared" in out
    # alone, it leaves no differences
    only = compare_paths(tmp_path / "old" / "appendix.docx", tmp_path / "new" / "appendix.docx")
    assert only.files == [] and only.unchanged == ["appendix.docx"]
    assert "No differences" in render(only)
