"""Links from the HTML report to the files it compares: a file's name opens
the file, and each heading of a hunk's path bar opens it at that heading.

A Word document, an OpenDocument text or a PDF opens through prosediff's own URL
scheme, prosediff:open?file=…&heading=…, which prosediff registers for the
user, with no administrator rights (register_links, ensure_registered), and
handles (open_link): a Word document in the user's Word, at the heading; an
OpenDocument text or a PDF in the program that opens it. Any other text file opens
in VS Code at the heading's line (vscode://file/PATH:LINE).
"""

from __future__ import annotations

import os
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from rapidfuzz import fuzz

from prosediff.diff import (
    AUTO_ENCODING,
    Comparison,
    FileDiff,
    Heading,
    decode_text,
    heading_titles,
    split_lines,
)
from prosediff.frozen import program
from prosediff.sources import suffix_of

SCHEME = "prosediff"
# Where the scheme is registered, under HKEY_CURRENT_USER; PROSEDIFF_LINK_KEY
# names another key (the tests', so as not to touch the user's).
LINK_KEY = r"Software\Classes\prosediff"
KEY_ENV = "PROSEDIFF_LINK_KEY"
# The files a prosediff: link opens; any other is refused, as a link may
# come from any page.
WORD_SUFFIXES = {".docx"}
OPENED_SUFFIXES = WORD_SUFFIXES | {".odt", ".pdf"}


class LinkError(ValueError):
    """A prosediff: link that cannot be opened."""


@dataclass
class Link:
    href: str
    title: str


def open_url(path: Path, heading: Heading | None = None, readonly: bool = False) -> str:
    """The prosediff: link that opens a document, at a heading if given."""
    query: dict[str, str | int] = {"file": str(path)}
    if heading is not None:
        query |= {"heading": heading.text, "number": heading.number, "level": heading.level}
    if readonly:
        query["readonly"] = 1
    return f"{SCHEME}:open?" + urlencode(query, quote_via=quote)


def vscode_url(path: Path, line: int | None = None) -> str:
    """The link that opens a file in VS Code, at a line if given."""
    return "vscode://file/" + quote(path.as_posix(), safe="/:") + (f":{line}" if line else "")


class Links:
    """The links of a report's files, to their files on disk (render)."""

    def __init__(self, comparison: Comparison):
        self.c = comparison
        self._lines: dict[tuple[Path, bool], dict[str, list[int]]] = {}

    def path(self, f: FileDiff, side: str) -> Path | None:
        """The file on disk a side ("left", "right") of f is, absolute; None
        when it is not on disk. In a git repository it is the working tree's
        file, whichever version the side is."""
        c = self.c
        name = f.old_path if side == "left" else f.new_path
        if name is None:
            return None
        if c.location:
            path = Path(c.location) / name
        else:
            root = Path((c.base if side == "left" else c.target).hexsha)
            path = root if root.is_file() else root / name
        return path if path.is_file() else None

    def file(self, f: FileDiff, side: str | None = None) -> Link | None:
        """The link of f's name: the file of that side, or by default the new
        version's, or the old one's when the new one is gone."""
        for s in (side,) if side else ("right", "left"):
            if (path := self.path(f, s)) is not None:
                return self._link(f, path, s)
        return None

    def heading(self, f: FileDiff, h: Heading) -> Link | None:
        """The link of a heading of a hunk's path bar: its side's file, at it."""
        path = self.path(f, h.side)
        return None if path is None else self._link(f, path, h.side, h)

    def _link(self, f: FileDiff, path: Path, side: str, h: Heading | None = None) -> Link | None:
        # an old version beside a new one is a backup, not to edit by mistake
        readonly = side == "left" and not self.c.location
        suffix = suffix_of(path.name)
        if suffix in OPENED_SUFFIXES:
            at = h if suffix in WORD_SUFFIXES else None
            title = "Open in Word at this heading" if at else "Open the file"
            return Link(open_url(path, h, readonly), title + (", read-only" if readonly else ""))
        if f.binary:
            return None
        line = self.line(path, h, f.markdown) if h else None
        return Link(
            vscode_url(path, line), f"Open in VS Code at line {line}" if line else "Open the file"
        )

    def line(self, path: Path, h: Heading, prose: bool) -> int | None:
        """The heading's line in the file as it is on disk, from 1: the line
        of its text's nth heading there, as compared lines may not be the
        file's (blank lines left out, sentences split, a version from git)."""
        key = (path, prose)
        if key not in self._lines:
            found: dict[str, list[int]] = {}
            try:
                encoding = self.c.options.encoding if self.c.options else AUTO_ENCODING
                text, _ = decode_text(path.read_bytes(), encoding)
                for n, (_, title) in heading_titles(split_lines(text), str(path), prose).items():
                    found.setdefault(title, []).append(n)
            except (OSError, UnicodeError, LookupError):
                pass
            self._lines[key] = found
        lines = self._lines[key].get(h.text, [])
        return lines[h.nth] if h.nth < len(lines) else None


# Opening a link ---------------------------------------------------------------


@dataclass
class LinkRequest:
    path: Path
    heading: str = ""
    number: str = ""
    level: int = 0
    readonly: bool = False

    def describe(self) -> str:
        """What opening it does, in words (the dry run's output)."""
        app = "Word" if self.word else "the program that opens it"
        out = f"open {self.path} in {app}"
        if self.readonly:
            out += ", read-only"
        if self.heading and self.word:
            number = f"{self.number} " if self.number else ""
            out += f", at the heading {number}{self.heading} (level {self.level})"
        return out

    @property
    def word(self) -> bool:
        return suffix_of(self.path.name) in WORD_SUFFIXES and sys.platform == "win32"


def parse_link(url: str) -> LinkRequest:
    """A prosediff: link read and checked: a local Word or OpenDocument file,
    or a PDF, that exists (LinkError otherwise)."""
    parts = urlsplit(url.strip())
    if parts.scheme != SCHEME or parts.path.strip("/") != "open":
        raise LinkError(f"not a prosediff link: {url}")
    query = {k: v[0] for k, v in parse_qs(parts.query).items()}
    path = Path(query.get("file", ""))
    # a local file: a drive's on Windows (not \\server\share, which Word would fetch)
    local = path.drive[1:] == ":" if sys.platform == "win32" else path.is_absolute()
    if not (local and path.is_absolute()):
        raise LinkError(f"not a local file: {path}")
    if suffix_of(path.name) not in OPENED_SUFFIXES:
        raise LinkError(
            f"prosediff links open Word and OpenDocument files and PDFs only, not {path.name}"
        )
    if not path.is_file():
        raise LinkError(f"no such file: {path}")
    try:
        level = int(query.get("level") or 0)
    except ValueError:
        level = 0
    return LinkRequest(
        path,
        query.get("heading", ""),
        query.get("number", ""),
        level,
        query.get("readonly", "") == "1",
    )


def open_link(url: str, dry_run: bool = False) -> str:
    """Open what a prosediff: link names (parse_link); returns what it did,
    or would do with dry_run, in words."""
    request = parse_link(url)
    if not dry_run:
        if request.word:
            open_in_word(request)
        else:
            from prosediff.render import open_output  # render imports this module

            # shortcut: a PDF, an OpenDocument text, or a Word document outside
            # Windows, opens at its start, with no heading found; to do once
            # LibreOffice (UNO) or Word for Mac are driven too.
            open_output(request.path)
    return request.describe()


# Word, through COM (pywin32) --------------------------------------------------

WD_COLLAPSE_END = 0
WD_CHARACTER = 1
WD_FIND_STOP = 0
WD_MINIMIZED = 2
WD_NORMAL = 0
WD_REVISION_DELETE = 2
WD_REVISION_MOVED_FROM = 14
ASFW_ANY = -1


def squeezed(text: str) -> str:
    """Text as headings are compared: its letters and digits, in lower case."""
    return "".join(ch for ch in unicodedata.normalize("NFKC", text).casefold() if ch.isalnum())


def without_deletions(rng) -> str:
    """A Word range's text without its tracked deletions, which Range.Text
    holds when the window shows all markup or the original."""
    text, start = rng.Text, rng.Start
    cut = [
        (r.Range.Start - start, r.Range.End - start)
        for r in rng.Revisions
        if r.Type in (WD_REVISION_DELETE, WD_REVISION_MOVED_FROM)
    ]
    return "".join(ch for k, ch in enumerate(text) if not any(a <= k < b for a, b in cut))


def in_order(short: str, long: str) -> bool:
    """Whether short's characters are all in long, in order (long may hold
    deleted text short has not)."""
    it = iter(long)
    return all(ch in it for ch in short)


def paragraphs_at(doc, level: int):
    """The ranges of a Word document's paragraphs of an outline level (1-9),
    in order, found by Word's own search, as reading every paragraph's
    level one by one through COM is slow."""
    rng = doc.Content
    find = rng.Find
    find.ClearFormatting()
    find.Text = ""
    find.Format = True
    find.ParagraphFormat.OutlineLevel = level
    find.Forward = True
    find.Wrap = WD_FIND_STOP
    end = -1
    try:
        while find.Execute() and rng.End > end:
            end = rng.End
            for p in rng.Paragraphs:  # one hit may span headings in a row
                yield p.Range
            rng.Collapse(WD_COLLAPSE_END)
    finally:
        find.ClearFormatting()  # Word's Find dialog keeps it otherwise


def paragraph_with_text(doc, heading: str, want: str):
    """A paragraph of any style whose whole text is the heading (a title, a
    heading set in bold), found by Word's search for its text; None."""
    rng = doc.Content
    find = rng.Find
    find.ClearFormatting()
    text = heading[:250].replace("^", "^^")  # ^ starts Word's special characters
    for _ in range(100):
        if not find.Execute(
            FindText=text, MatchCase=False, MatchWildcards=False, Forward=True, Wrap=WD_FIND_STOP
        ):
            return None
        p = rng.Paragraphs(1).Range
        if squeezed(p.Text) == want:
            return p
        rng.Collapse(WD_COLLAPSE_END)
    return None


def find_heading(doc, heading: str, level: int = 0):
    """The range of a Word document's paragraph that is the heading: among
    its headings (outline levels 1-9, level first), the one whose text is
    the heading's, ignoring case, spaces and punctuation, tracked deletions
    left out; else a paragraph of any style with that text; else the
    heading most like it (similarity 90 or more); else None.

    shortcut: of two headings with the same text, the first at that level
    is taken; to tell them apart, the link would carry which one it is."""
    want = squeezed(heading)
    if not want:
        return None
    levels = [level, *(n for n in range(1, 10) if n != level)] if 1 <= level <= 9 else range(1, 10)
    best, best_score = None, 0.0
    for n in levels:
        for rng in paragraphs_at(doc, n):
            got = squeezed(rng.Text)
            if got == want:
                return rng
            if (
                in_order(want, got)
                and rng.Revisions.Count
                and squeezed(without_deletions(rng)) == want
            ):
                return rng
            if (score := fuzz.ratio(want, got)) > best_score:
                best, best_score = rng, score
    found = paragraph_with_text(doc, heading, want)
    if found is not None:
        return found
    return best if best_score >= 90 else None


def goto_heading(doc, heading: str, level: int = 0) -> bool:
    """Select the heading in a Word document's window and scroll it to the
    top; at no such heading, put the cursor at the start. Whether found."""
    target = find_heading(doc, heading, level) if heading else None
    window = doc.Windows(1)
    if target is None:
        start = doc.Range(0, 0)
        window.ScrollIntoView(start, True)
        start.Select()
        return False
    if target.Text.endswith("\r"):
        target.MoveEnd(WD_CHARACTER, -1)  # the heading's text, not its paragraph mark
    end = doc.Content
    end.Collapse(WD_COLLAPSE_END)
    window.ScrollIntoView(end, True)  # from below, Word scrolls the heading to the top
    window.ScrollIntoView(target, True)
    target.Select()
    return True


def same_file(a: str, b: Path) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def open_in_word(request: LinkRequest) -> None:
    """Open a Word document in the user's Word, the one running or a new
    one, shown; the document already open there if it is, else opened
    (read-only if asked); at the heading, its window brought to the front."""
    import ctypes

    import pythoncom
    import win32com.client.dynamic

    pythoncom.CoInitialize()
    try:
        # Dispatch takes the Word running, if any, before starting one
        word = win32com.client.dynamic.Dispatch("Word.Application")
        word.Visible = True
        doc = next((d for d in word.Documents if same_file(d.FullName, request.path)), None)
        if doc is None:
            doc = word.Documents.Open(
                str(request.path), ReadOnly=request.readonly, AddToRecentFiles=not request.readonly
            )
        window = doc.Windows(1)
        if window.WindowState == WD_MINIMIZED:
            window.WindowState = WD_NORMAL
        window.Activate()
        goto_heading(doc, request.heading, request.level)
        # this process, started by the browser clicked, may hand Word the front
        ctypes.windll.user32.AllowSetForegroundWindow(ASFW_ANY)
        word.Activate()
    finally:
        pythoncom.CoUninitialize()


def show_error(text: str) -> None:
    """An error said in a message box: a link clicked has no console."""
    if sys.platform == "win32":
        import ctypes

        MB_ICONERROR, MB_SETFOREGROUND = 0x10, 0x10000
        ctypes.windll.user32.MessageBoxW(None, text, "prosediff", MB_ICONERROR | MB_SETFOREGROUND)


# The scheme's registration ----------------------------------------------------


def link_key() -> str:
    return os.environ.get(KEY_ENV) or LINK_KEY


def handler_command() -> str:
    """The command a prosediff: link runs: this prosediff, with no console."""
    if ready_made := program("prosediff-gui"):
        return f'"{ready_made}" --open-link "%1"'
    exe = Path(sys.executable)
    windowless = exe.with_name("pythonw.exe")
    return f'"{windowless if windowless.is_file() else exe}" -m prosediff --open-link "%1"'


def registered_command() -> str | None:
    """The command registered for prosediff: links, if any."""
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, link_key() + r"\shell\open\command") as k:
            return winreg.QueryValueEx(k, "")[0]
    except OSError:
        return None


def register_links() -> str:
    """Register the prosediff: scheme for the user (HKEY_CURRENT_USER, no
    administrator rights), run by this prosediff (handler_command); returns
    the command. Windows only.

    shortcut: Linux and macOS get no handler (an xdg-mime desktop entry, an
    app bundle); a report's document links do nothing there until they do."""
    import winreg

    command = handler_command()
    key = link_key()
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "URL:prosediff link")
        winreg.SetValueEx(k, "URL Protocol", 0, winreg.REG_SZ, "")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key + r"\shell\open\command") as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, command)
    return command


def ensure_registered() -> None:
    """Register prosediff: links when they are not, or are run by another
    prosediff; quietly, as a report is written whatever comes of it."""
    if sys.platform != "win32":
        return
    try:
        if registered_command() != handler_command():
            register_links()
    except OSError:
        pass
