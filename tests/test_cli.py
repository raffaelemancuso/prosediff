"""The command line: its options reach the comparison, and its errors."""

import re
import sys

import pytest
from conftest import two_versions
from helpers import docx_xml, run, two_files

from prosediff.cli import main


def test_cli_writes_report(two_commits, tmp_path, capsys):
    b, base, target = two_commits
    out = tmp_path / "report.html"
    assert main(["--git", str(b.path), base, target, "--align", "justify", "-o", str(out)]) == 0
    html = out.read_text(encoding="utf-8")
    assert ">world</del>" in html and "text-align: justify" in html
    assert b"\r\n" not in out.read_bytes()
    assert "+2 -1" in capsys.readouterr().out
    # -p restricts the comparison, and can be given more than once
    assert main(["--git", str(b.path), base, target, "-p", "nothing_here", "-o", str(out)]) == 0
    assert "No differences" in out.read_text(encoding="utf-8")
    assert (
        main(["--git", str(b.path), base, target, "-p", "nothing", "-p", "doc.md", "-o", str(out)])
        == 0
    )
    assert ">world</del>" in out.read_text(encoding="utf-8")


def test_cli_worktree_index_and_untracked(builder, tmp_path, capsys):
    b, _, target = two_versions(builder)
    (b.path / "doc.md").write_text("Changed on disk.\n", encoding="utf-8")
    (b.path / "u.txt").write_text("untracked\n")
    out = tmp_path / "r.html"
    assert main(["--git", str(b.path), "HEAD", "--untracked", "-o", str(out)]) == 0
    html = out.read_text(encoding="utf-8")
    assert "working tree" in html and "disk" in html and "u.txt" in html
    assert f"{target[:7]}..working tree" in capsys.readouterr().out
    # a re-indented line staged: the index differs, but not when -w ignores it
    b.write("doc.md", "Hello there.\n  Second line.\n<script>x</script>\n")
    assert main(["--git", str(b.path), "HEAD", "--cached", "-o", str(out)]) == 0
    assert f"{target[:7]}..index: 1 file, +1 -1" in capsys.readouterr().out
    assert main(["--git", str(b.path), "HEAD", "--cached", "-w", "-o", str(out)]) == 0
    assert "index: 0 files, +0 -0" in capsys.readouterr().out


def test_cli_summary_counts_moves_and_formatting(tmp_path, capsys):
    """A line only moved, or only reformatted, counts in neither + nor -: the
    summary line says so, instead of a bare +0 -0 that reads as no change
    (a table row moved to the end and made bold, 2026-12-18)."""
    moved = "This sentence travels to the end of the file."
    a, b = two_files(tmp_path, f"{moved}\na\n", f"a\n{moved}\n")
    assert main(["--files", str(a), str(b), "-o", str(tmp_path / "m.html")]) == 0
    assert "1 file, +0 -0, 1 moved ->" in capsys.readouterr().out
    old = docx_xml(tmp_path / "old.docx", f"<w:p>{run('A plain claim.')}</w:p>")
    bold = "<w:rPr><w:b/></w:rPr>"
    new = docx_xml(
        tmp_path / "new.docx", f"<w:p>{run('A ')}{run('plain', bold)}{run(' claim.')}</w:p>"
    )
    assert main(["--files", str(old), str(new), "-o", str(tmp_path / "f.html")]) == 0
    assert "1 file, +0 -0, 1 reformatted ->" in capsys.readouterr().out
    # nothing changed: the line as before
    assert main(["--files", str(a), str(a), "-o", str(tmp_path / "s.html")]) == 0
    assert re.search(r"0 files, \+0 -0 -> ", capsys.readouterr().out)


def test_cli_errors(two_commits, tmp_path, capsys):
    """A failure exits with 1 and says why."""
    b, base, target = two_commits
    (tmp_path / "plain").mkdir()
    fail = f'"{sys.executable}" -c "import sys; sys.exit(3)"'
    out = ["-o", str(tmp_path / "r.html")]
    for args, message in [
        (["--git", str(b.path), "HEAD", "nosuchrev", *out], "not a commit"),
        (["--git", str(tmp_path / "nope"), "a", "b"], "no such folder"),
        (["--git", str(tmp_path / "plain"), "a"], "--files or --folders"),
        (["--files", str(tmp_path / "plain"), str(tmp_path / "nope")], "no such file"),
        (
            ["--git", str(b.path), base, target, "--md-filter", fail, *out],
            "filter on doc.md failed (exit 3)",
        ),
    ]:
        assert main(args) == 1
        assert message in capsys.readouterr().err


@pytest.mark.parametrize(
    "args",
    [
        ["--git", ".", "HEAD", "HEAD", "--align", "center"],
        ["--git", ".", "HEAD", "HEAD", "-U", "-1"],
        ["--git", ".", "HEAD", "HEAD", "--move-similarity", "0"],
        ["--git", ".", "HEAD", "HEAD", "--encoding", "no-such-codec"],
        ["--git", ".", "HEAD", "HEAD", "--cached"],
        ["--git", ".", "HEAD", "--cached", "--untracked"],
        ["--files", "HEAD", "b", "c"],
        ["--files", "a", "b", "--cached"],
        ["--global"],
        ["--undo"],
        ["--setup-git", "a", "b"],
        ["--to-markdown", "x.docx", "a"],
        # one and only one of --git, --files and --folders
        [".", "HEAD"],
        ["--git", "--setup-git"],
        ["--files", "a"],
        ["--files", "a", "b", "-p", "x"],
    ],
)
def test_cli_rejects_bad_arguments(args):
    """Arguments that do not go together stop argparse, with its exit code 2."""
    with pytest.raises(SystemExit) as stop:
        main(args)
    assert stop.value.code == 2


def test_cli_version(capsys):
    with pytest.raises(SystemExit):
        main(["--version"])
    assert capsys.readouterr().out.startswith("prosediff ")


def test_cli_encoding(tmp_path, capsys):
    """A given encoding is used as it is, and said so."""
    old, new, out = tmp_path / "a.txt", tmp_path / "b.txt", tmp_path / "page.html"
    old.write_bytes("caf\xe9\n".encode("latin-1"))
    new.write_bytes("caff\xe8\n".encode("latin-1"))
    assert main(["--files", str(old), str(new), "-o", str(out), "--encoding", "latin-1"]) == 0
    page = out.read_text(encoding="utf-8")
    assert "\xe8" in page and "read as iso8859-1" in page


def test_cli_files_and_folders_are_told_apart(tmp_path, capsys):
    """--files takes two files and --folders two folders; the wrong one says
    which to use (a difftool set up by an older prosediff gave --files two
    folders)."""
    for d in ("a", "b"):
        (tmp_path / d).mkdir()
        (tmp_path / d / "p.md").write_text(f"{d}\n")
    folders = [str(tmp_path / "a"), str(tmp_path / "b")]
    files = [str(tmp_path / "a" / "p.md"), str(tmp_path / "b" / "p.md")]
    out = ["-o", str(tmp_path / "page.html")]
    with pytest.raises(SystemExit):
        main(["--files", *folders, *out])
    assert "use --folders" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["--folders", *files, *out])
    assert "use --files" in capsys.readouterr().err
    assert main(["--folders", *folders, *out]) == 0
    assert main(["--files", *files, *out]) == 0
    with pytest.raises(SystemExit):
        main(["--files", *files, "--common-only", *out])
    assert "--common-only picks the files of two folders" in capsys.readouterr().err
    assert main(["--folders", *folders, "--common-only", *out]) == 0


def test_cli_writes_a_unified_diff(tmp_path, monkeypatch):
    """--format diff, or an output ending in .diff or .patch, writes a
    unified diff instead of the HTML report, with -U lines of context; binary
    files are named, not shown."""
    for d in ("a", "b"):
        (tmp_path / d).mkdir()
    lines = [f"line {k}" for k in range(1, 11)]
    (tmp_path / "a" / "t.txt").write_text("\n".join(lines) + "\n")
    lines[4] = "line five"
    (tmp_path / "b" / "t.txt").write_text("\n".join(lines) + "\n")
    old, new = tmp_path / "a" / "t.txt", tmp_path / "b" / "t.txt"
    out = tmp_path / "changes.patch"
    assert main(["--files", str(old), str(new), "-o", str(out), "-U", "1"]) == 0
    assert out.read_bytes().decode() == (
        "--- a/t.txt\n+++ b/t.txt\n@@ -4,3 +4,3 @@\n line 4\n-line 5\n+line five\n line 6\n"
    )
    # --format diff names the default output .diff, next to the new file
    monkeypatch.chdir(tmp_path)
    assert main(["--files", str(old), str(new), "--format", "diff"]) == 0
    assert (tmp_path / "b" / "t_vs_t.diff").read_text().count("\n ") == 6
    # into the new folder, as prosediff.diff; an image is named, not shown
    (tmp_path / "a" / "p.png").write_bytes(b"\x89PNG\x00a")
    (tmp_path / "b" / "p.png").write_bytes(b"\x89PNG\x00b")
    folders = ["--folders", str(tmp_path / "a"), str(tmp_path / "b"), "--include", ""]
    assert main([*folders, "--format", "diff", "--full"]) == 0
    text = (tmp_path / "b" / "prosediff.diff").read_text()
    assert "Binary files a/p.png and b/p.png differ" in text
    assert "@@ -1,10 +1,10 @@" in text


def test_cli_split(tmp_path, capsys):
    """--split both writes both splits into the HTML report; a diff holds one
    only."""
    old, new = tmp_path / "a.md", tmp_path / "b.md"
    old.write_bytes(b"One sentence here. Another one there.\n")
    new.write_bytes(b"Another one there. One sentence here.\n")
    files = ["--files", str(old), str(new)]
    out = tmp_path / "r.html"
    assert main([*files, "--split", "both", "-o", str(out)]) == 0
    page = out.read_text(encoding="utf-8")
    assert 'data-split="paragraph"' in page and 'data-split="sentence"' in page
    assert main([*files, "--split", "sentence", "-o", str(out)]) == 0
    assert "data-split=" not in out.read_text(encoding="utf-8")
    for bad in (
        ["--split", "both", "-o", str(tmp_path / "r.diff")],
        ["--sentence-move-similarity", "1.5"],
    ):
        with pytest.raises(SystemExit):
            main([*files, *bad])
    err = capsys.readouterr().err
    assert "HTML report" in err and "--sentence-move-similarity: move similarity" in err


def test_cli_rerun(tmp_path, capsys):
    """--rerun runs the comparison an HTML report keeps again, the files as
    they are now: the new report in its place, the old one in old/, dated;
    a page that is no such report is refused."""
    old, new = tmp_path / "a.md", tmp_path / "b.md"
    old.write_text("One.\n\nTwo.\n", encoding="utf-8")
    new.write_text("One.\n\nThree.\n", encoding="utf-8")
    out = tmp_path / "r.html"
    assert main(["--files", str(old), str(new), "--split", "both", "-o", str(out)]) == 0
    page = out.read_text(encoding="utf-8")
    assert 'id="prosediff-run"' in page and "Four" not in page
    new.write_text("One.\n\nFour.\n", encoding="utf-8")
    assert main(["--rerun", str(out)]) == 0
    page = out.read_text(encoding="utf-8")
    assert "Four" in page and 'data-split="sentence"' in page  # its split kept
    kept = list((tmp_path / "old").glob("*_r.html"))
    assert len(kept) == 1 and "Three" in kept[0].read_text(encoding="utf-8")
    assert re.fullmatch(r"\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d_r\.html", kept[0].name)
    assert not list(tmp_path.glob("*.rerun.html"))
    other = tmp_path / "other.html"
    other.write_text("<!DOCTYPE html><p>Hello</p>", encoding="utf-8")
    assert main(["--rerun", str(other)]) == 1
    assert "is not a report of prosediff" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["--files", str(old), str(new), "--error-window"])
