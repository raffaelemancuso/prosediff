"""A PDF read with PDFium (pypdfium2), into paragraphs of styled text.

A PDF says where each character is on a page, not what a paragraph is. So
its lines are put together again, into the same prosediff.document.Document
the Word and OpenDocument readers make:

- the characters of each page make lines; the cells of a table row, on one
  baseline and far apart, one row;
- running heads, page numbers and line numbers are left out;
- two lines in a row are joined, or a paragraph ends between them, by the
  space between them, their indents, their type, and whether the next line's
  first word would have fitted on the line before (Joint). Where the page
  does not say (a full line, a full stop at its end, the next page), the
  joint is unsure, and settle asks the other version compared: laid out
  otherwise, the same text is then cut in the same paragraphs, while a
  paragraph clearly split on the page shows as split;
- a word divided at a line's end is joined, its hyphen kept when the
  documents write the word with it elsewhere;
- headings are told by their type and their numbers, footnotes by the
  number they and the text both have, bold and italic by the fonts;
- annotations with text (highlights, sticky notes, ...) are comments, on the
  passage they mark, as are the replies to them; Acrobat's state
  "Completed" makes a comment resolved.

The text of images is not read: a scan has none, and needs OCR first.
"""

import ctypes
import math
import re
import statistics
import threading
import unicodedata
from bisect import bisect_right
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from itertools import pairwise

from prosediff import document
from prosediff.document import (
    BULLET,
    EM,
    STRIKE,
    STRONG,
    SUB,
    SUP,
    UNDERLINE,
    Block,
    CommentEnd,
    CommentMark,
    Document,
    NoteRef,
    Text,
    comment_runs,
    lines,
    spaced,
)

# PDFium is not made for threads: one PDF is read at a time.
LOCK = threading.RLock()

PLAIN: frozenset[str] = frozenset()
# The bullets of the symbol fonts, in the private use area, and of others.
BULLETS = "\u2022\u2023\u25aa\u25cf\u25e6\u2043\u27a2\u2751\uf0b7\uf0a7\uf076\uf0d8\uf0fc\uf0a8"
# What stands for a hyphen at a line's end (PDFium's own mark, a soft hyphen
# drawn, the hyphen proper).
HYPHENS = "\x02\ufffe\u00ad\u2010\u2011"
BOLD_FONT = re.compile(r"bold|black|heavy|demi|cmbx|sfbx", re.IGNORECASE)
ITALIC_FONT = re.compile(r"italic|oblique|slanted|cmti|cmsl|sfti", re.IGNORECASE)
# Text that ends a sentence, or announces what comes after it.
SENTENCE_END = re.compile(r"[.!?:;\u2026][\"')\]\u2019\u201d\u00bb]*$")
# A heading's or a list item's number: "2.", "2.1", "A.3.", "(a)", "iv)".
NUMBER = re.compile(r"(?:(?:\d+|[A-Z])(?:\.\d+)*\.?|\(?(?:\d+|[a-z]|[ivx]+)[.)])\s+(?=\S)")
HEADING_NUMBER = re.compile(r"((?:\d{1,2}|[A-Z])(?:\.\d{1,2})*)\.?\s+(?=[^\W\d_])")
PAGE_NUMBER = re.compile(
    r"(?:page\s+)?[-\u2013\u2014 ]*(?:\d{1,4}|[ivxl]+)[-\u2013\u2014 ]*(?:(?:of|/)\s*\d{1,4})?",
    re.IGNORECASE,
)
MARKER = re.compile(r"\u2022|\(?[\w.]{1,8}[.)]?")
CAPTION = re.compile(r"(?:table|figure|fig\.|tab\.|tabella|figura)\s", re.IGNORECASE)
NOTE_REFERENCE = re.compile(r"\[\^[^\]\s]+\]")
# What only an address has: a slash, an @, a full stop between letters.
ADDRESS = re.compile(r"\w[/@_]\w|\w\.\w")
WEB_ADDRESS = re.compile(r"://|\bwww\.|\w\.\w+/")
ASIAN = re.compile("[\u2e80-\u9fff\uac00-\ud7af\uf900-\ufaff\uff00-\uffef]")
# More characters than this, and than a tenth of the document, in one size
# are its text (the references, a table), not its headings.
TEXT = 2000
# How many lines before and after a joint say how far apart lines are there.
NEAR = 4
# How much of the text on each side of a joint is looked for in the other
# version, in letters: the more the surer.
CONTEXT = (40, 20, 12)

# The annotations that are comments, by PDFium's numbers (fpdf_annot.h):
# text, free text, line, square, circle, polygon, polyline, highlight,
# underline, squiggly, strikeout, stamp, caret, ink.
COMMENT_SUBTYPES = {1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15}


class PdfError(RuntimeError):
    """A PDF that cannot be read, or has no text."""


# The page as PDFium gives it ------------------------------------------------------


@dataclass(slots=True)
class Char:
    """A character and where it is, y upwards; base: its baseline."""

    text: str
    left: float
    right: float
    bottom: float
    top: float
    base: float
    size: float
    styles: frozenset[str] = PLAIN
    # a space PDFium saw in a gap, not one written in the file
    guessed: bool = False
    # the comments that start before it, and those that end after it
    before: list = field(default_factory=list)
    after: list = field(default_factory=list)


@dataclass
class Annotation:
    """An annotation as the file has it: the boxes it marks (left, bottom,
    right, top), or its own; reply_to: the one it answers, by its place on
    the page."""

    boxes: list[tuple[float, float, float, float]]
    marks_text: bool
    contents: str
    author: str
    date: str
    reply_to: int | None
    state: str


@dataclass
class Page:
    """A page's characters, None where PDFium ends a line, its annotations,
    and its height."""

    chars: list[Char | None]
    annotations: list[Annotation]
    height: float


def clean(char: str) -> str:
    """A character as prosediff compares it: ligatures and mathematical
    letters as plain ones, control characters left out, and none of the
    private use characters, which stand for comments and footnotes."""
    if char in BULLETS:
        return "\u2022"
    if char in HYPHENS:
        return "-"
    code = ord(char)
    if 0xFB00 <= code <= 0xFB06 or 0x1D400 <= code <= 0x1D7FF:
        return unicodedata.normalize("NFKC", char)
    category = unicodedata.category(char)
    if category == "Zs":
        return " "
    if category == "Co" or category == "Cs":
        return "\ufffd"
    return "" if category in ("Cc", "Cf", "Cn") else char


def _string(read: Callable) -> str:
    """A UTF-16 string of PDFium's, read (buffer, its bytes) -> bytes needed."""
    n = read(None, 0)
    if n <= 2:
        return ""
    buffer = ctypes.create_string_buffer(n)
    read(ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ushort)), n)
    return buffer.raw[: n - 2].decode("utf-16-le", "replace")


@dataclass(frozen=True)
class Type:
    """What a text object's characters share: size, styles, and the angle
    they are written at, in quarters of a turn."""

    size: float
    styles: frozenset[str]
    quarter: int


def _type_of(c, textpage, index: int, text_object) -> Type:
    """The type of the character at index, of text_object."""
    matrix = c.FS_MATRIX()
    c.FPDFText_GetMatrix(textpage, index, matrix)
    scale = math.hypot(matrix.c, matrix.d) or 1.0
    size = c.FPDFText_GetFontSize(textpage, index) * scale
    quarter = round(math.atan2(matrix.b, matrix.a) / (math.pi / 2)) % 4
    font = c.FPDFTextObj_GetFont(text_object)
    name = ""
    if font:
        n = c.FPDFFont_GetBaseFontName(font, None, 0)
        buffer = ctypes.create_string_buffer(max(n, 1))
        c.FPDFFont_GetBaseFontName(font, buffer, n)
        name = buffer.value.decode("utf-8", "replace")
    styles = set()
    if BOLD_FONT.search(name) or (font and c.FPDFFont_GetWeight(font) >= 600):
        styles.add(STRONG)
    if ITALIC_FONT.search(name):
        styles.add(EM)
    return Type(size, frozenset(styles), quarter)


def _turned(x: float, y: float, quarter: int) -> tuple[float, float]:
    """A point of a page whose text runs quarter turns from level, once the
    page is turned to have it level."""
    return ((x, y), (y, -x), (-x, -y), (-y, x))[quarter]


def _turned_box(box: tuple, quarter: int) -> tuple[float, float, float, float]:
    (x1, y1), (x2, y2) = _turned(*box[:2], quarter), _turned(*box[2:], quarter)
    return min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)


def _read_page(c, page) -> Page:
    """A page, turned to have most of its text level; the text at other
    angles (a stamp in the margin) is left out."""
    textpage = page.get_textpage()
    left, right, bottom, top, x, y = (ctypes.c_double() for _ in range(6))
    types: dict[int, Type] = {}
    found: list[tuple[str, tuple, float, float, Type, bool] | None] = []
    current = None
    high = 0
    for i in range(textpage.count_chars()):
        code = c.FPDFText_GetUnicode(textpage, i)
        if code in (10, 13):
            found.append(None)
            continue
        if 0xD800 <= code < 0xDC00:  # half of a character, its other half next
            high = code
            continue
        if 0xDC00 <= code < 0xE000 and high:
            code = 0x10000 + ((high - 0xD800) << 10) + (code - 0xDC00)
        high = 0
        char = clean(chr(code)) if code else ""
        if not char:
            continue
        text_object = c.FPDFText_GetTextObject(textpage, i)
        if text_object:
            key = ctypes.addressof(text_object.contents)
            if key not in types:
                types[key] = _type_of(c, textpage, i, text_object)
            current = types[key]
        if current is None:
            continue
        c.FPDFText_GetCharBox(textpage, i, left, right, bottom, top)
        c.FPDFText_GetCharOrigin(textpage, i, x, y)
        box = (left.value, bottom.value, right.value, top.value)
        guessed = char == " " and c.FPDFText_IsGenerated(textpage, i) == 1
        found.append((char, box, x.value, y.value, current, guessed))
    textpage.close()
    turns = Counter(f[4].quarter for f in found if f and f[0].strip())
    quarter = turns.most_common(1)[0][0] if turns else 0
    width, height = page.get_size()
    if page.get_rotation() in (90, 270):  # as shown; the text is as in the file
        width, height = height, width
    x0, y0, _, high_edge = _turned_box((0, 0, width, height), quarter)

    def placed(box: tuple) -> tuple[float, float, float, float]:
        x1, y1, x2, y2 = _turned_box(box, quarter)
        return x1 - x0, y1 - y0, x2 - x0, y2 - y0

    chars: list[Char | None] = []
    for f in found:
        if f is None:
            chars.append(None)
        elif f[4].quarter == quarter:
            text, box, ox, oy, kind, guessed = f
            x1, y1, x2, y2 = placed(box)
            base = _turned(ox, oy, quarter)[1] - y0
            chars.append(Char(text, x1, x2, y1, y2, base, kind.size, kind.styles, guessed))
    return Page(chars, list(_annotations(c, page, placed)), high_edge - y0)


def _annotations(c, page, placed: Callable) -> Iterator[Annotation]:
    """The annotations of a page, those that are no comments too, as the
    replies count them."""
    for k in range(c.FPDFPage_GetAnnotCount(page)):
        annotation = c.FPDFPage_GetAnnot(page, k)
        if not annotation:
            yield Annotation([], False, "", "", "", None, "")
            continue

        def value(key: bytes, annotation=annotation) -> str:
            return _string(lambda b, n: c.FPDFAnnot_GetStringValue(annotation, key, b, n))

        if c.FPDFAnnot_GetSubtype(annotation) not in COMMENT_SUBTYPES:
            yield Annotation([], False, "", "", "", None, "")
            c.FPDFPage_CloseAnnot(annotation)
            continue
        boxes = []
        for q in range(c.FPDFAnnot_CountAttachmentPoints(annotation)):
            p = c.FS_QUADPOINTSF()
            if c.FPDFAnnot_GetAttachmentPoints(annotation, q, p):
                xs, ys = (p.x1, p.x2, p.x3, p.x4), (p.y1, p.y2, p.y3, p.y4)
                boxes.append(placed((min(xs), min(ys), max(xs), max(ys))))
        marks_text = bool(boxes)
        rect = c.FS_RECTF()
        if not boxes and c.FPDFAnnot_GetRect(annotation, rect):
            boxes = [placed((rect.left, rect.bottom, rect.right, rect.top))]
        reply_to = None
        if parent := c.FPDFAnnot_GetLinkedAnnot(annotation, b"IRT"):
            index = c.FPDFPage_GetAnnotIndex(page, parent)
            reply_to = index if index >= 0 else None
            c.FPDFPage_CloseAnnot(parent)
        yield Annotation(
            boxes,
            marks_text,
            value(b"Contents"),
            value(b"T"),
            _date(value(b"M") or value(b"CreationDate")),
            reply_to,
            value(b"State") if value(b"StateModel") else "",
        )
        c.FPDFPage_CloseAnnot(annotation)


def _date(date: str) -> str:
    """A PDF's date, D:20260923234000+02'00', as an ISO one."""
    m = re.match(r"D:(\d{4})(\d\d)(\d\d)(?:(\d\d)(\d\d)(\d\d)?)?", date)
    if not m:
        return ""
    day = "-".join(m.groups()[:3])
    return f"{day}T{m[4]}:{m[5]}:{m[6] or '00'}" if m[4] else day


def open_pdf(data: bytes):
    """A PDF opened with pypdfium2 (hold LOCK); PdfError says why not."""
    import pypdfium2 as pdfium

    try:
        return pdfium.PdfDocument(data)
    except pdfium.PdfiumError as e:
        if "password" in str(e).lower():
            raise PdfError("it is protected by a password") from None
        raise PdfError(str(e)) from None


def _read_pages(data: bytes) -> list[Page]:
    import pypdfium2.raw as c

    with LOCK:
        pdf = open_pdf(data)
        try:
            pages = []
            for page in pdf:
                pages.append(_read_page(c, page))
                page.close()
            return pages
        finally:
            pdf.close()


# Lines ----------------------------------------------------------------------------


@dataclass(eq=False)
class Line:
    """A line of a page; cells: where in chars each cell of a table row but
    the first starts."""

    chars: list[Char]
    page: int
    cells: list[int] = field(default_factory=list)
    # the right edge of its column, as the lines around it say
    edge: float = 0.0

    def __post_init__(self) -> None:
        self.measure()

    def measure(self) -> None:
        """What its characters say of it, once they are settled."""
        seen = [ch for ch in self.chars if ch.text.strip()]
        self.text = "".join(ch.text for ch in self.chars).strip()
        self.left, self.right = seen[0].left, max(ch.right for ch in seen)
        sizes = Counter(round(ch.size, 1) for ch in seen)
        self.size = max(sizes, key=lambda s: (sizes[s], s))
        own = [ch for ch in seen if abs(ch.size - self.size) < 0.6] or seen
        self.base = statistics.median_low(ch.base for ch in own)
        letters = [ch for ch in seen if ch.text.isalnum()] or seen
        self.strong = all(STRONG in ch.styles for ch in letters)
        self.em = all(EM in ch.styles for ch in letters)
        # as far as a line may end: an address is not divided
        address = re.match(r"\(?(?:https?:|www\.|doi:)\S+", self.text)
        word = (address or re.match(r"[^\s\-\u2013\u2014]*[-\u2013\u2014]?", self.text))[0]
        k = max(len(word), 1)
        self.first_word = seen[min(k, len(seen)) - 1].right - self.left
        spaces = [ch.right - ch.left for ch in self.chars if ch.text == " "]
        usual = statistics.median(spaces) if spaces else 0.25 * self.size
        self.space = min(max(usual, 0.2 * self.size), 0.6 * self.size)

    @property
    def row(self) -> bool:
        return bool(self.cells)

    @property
    def item(self) -> bool:
        return self.text.startswith("\u2022")

    @property
    def ends_sentence(self) -> bool:
        shown = "".join(ch.text for ch in self.chars if SUP not in ch.styles)
        return bool(SENTENCE_END.search(shown.rstrip()))

    @property
    def starts_lower(self) -> bool:
        first = next((ch for ch in self.text if ch.isalnum()), "")
        return first.islower()


def _page_lines(page: Page, number: int) -> list[Line]:
    """The lines of a page, in the order the file writes them."""
    pieces: list[list[Char]] = [[]]
    last = None  # the last character seen, not a space
    for ch in page.chars:
        if ch is None:
            pieces.append([])
            last = None
            continue
        if ch.text.strip():
            if last is not None and (
                ch.left < last.left - 0.5 * ch.size
                or abs(ch.base - last.base) > max(ch.size, last.size)
            ):
                pieces.append([])
            last = ch
        pieces[-1].append(ch)
    rows: list[list[Char | None]] = []
    for piece in pieces:
        if not any(ch.text.strip() for ch in piece):
            continue
        if rows and _same_line(rows[-1], piece):
            rows[-1] += [None, *piece]
        else:
            rows.append(piece)
    return [_line(row, number) for row in rows]


def _same_line(a: list[Char | None], b: list[Char]) -> bool:
    """Whether b, which PDFium has as a line of its own, goes on with a: to
    its right, on its baseline, or a superscript of it."""
    a = [ch for ch in a if ch is not None and ch.text.strip()]
    x, y = (max((ch for ch in p if ch.text.strip()), key=lambda ch: ch.size) for p in (a, b))
    end = max(ch.right for ch in a)
    start = next(ch for ch in b if ch.text.strip()).left
    size = max(x.size, y.size)
    if start < end - 0.2 * size:
        return False
    apart = abs(x.base - y.base)
    if abs(x.size - y.size) > 0.2 * size:  # a superscript, not the next column
        return apart < 0.6 * size and start - end < 0.5 * size
    return apart < 0.3 * size


def _line(chars: list[Char | None], page: int) -> Line:
    """A line of its characters: superscripts and subscripts told by their
    size and height, one space where PDFium has any, or where it had two
    lines (None) with a gap between them, the cells of a row."""
    seen = [ch for ch in chars if ch is not None and ch.text.strip()]
    size = max(ch.size for ch in seen)
    full = [ch.base for ch in seen if ch.size > 0.85 * size]
    base = statistics.median_low(full)
    text = _is_justified(seen, size)
    out: list[Char] = []
    cells = []
    last = None
    space = guessed = parted = False
    for ch in chars:
        if ch is None:
            parted = True
            continue
        if not ch.text.strip():
            space, guessed = space or not ch.guessed, True
            continue
        if ch.size < 0.85 * size:
            if ch.base > base + 0.12 * size:
                ch.styles |= {SUP}
            elif ch.base < base - 0.05 * size:
                ch.styles |= {SUB}
        if last is not None:
            gap = ch.left - last.right
            # a number or a bullet, then its text
            wide = gap > 1.5 * size and not text
            if wide and gap < 5 * size and len(out) <= 10:
                wide = not MARKER.fullmatch("".join(c.text for c in out))
            if wide:
                cells.append(len(out))
            elif space or _has_space(last, ch, gap / size, guessed, parted):
                styles = last.styles & ch.styles
                out.append(Char(" ", last.right, ch.left, base, base, base, ch.size, styles))
        out.append(ch)
        last, space, guessed, parted = ch, False, False, False
    return Line(out, page, cells)


def _has_space(a: Char, b: Char, gap: float, guessed: bool, parted: bool) -> bool:
    """Whether there is a space between two characters where the file writes
    none, by the gap between them (in sizes): one PDFium sees (guessed), but
    not around a superscript, which it takes for one; or between what it
    has as two lines (parted)."""
    if b.text in ".,;:)" or SUP in b.styles - a.styles:
        return gap > 0.25 and (guessed or parted)
    return guessed or (parted and gap > 0.1)


def _is_justified(seen: list[Char], size: float) -> bool:
    """Whether a line with wide gaps is text stretched to the margin, not a
    table's row: they are all as wide, and between words."""
    gaps = [b.left - a.right for a, b in pairwise(seen)]
    wide = [g for g in gaps if g > size]
    letters = sum(ch.text.isalpha() for ch in seen)
    return len(wide) >= 2 and max(wide) - min(wide) < 0.4 * size and letters > 0.6 * len(seen)


# What is not the text -------------------------------------------------------------


def _without_number_columns(found: list[Line]) -> list[Line]:
    """A page's lines without the columns of numbers a submission system
    prints in its margins, 1 to 60, whatever the lines beside them."""
    alone = [x for x in found if re.fullmatch(r"\d{1,3}", x.text)]
    margins = []
    run = alone[:1]
    for a, b in pairwise(alone):
        goes_on = int(b.text) == int(a.text) + 1 and b.left < a.right and b.right > a.left
        run = [*run, b] if goes_on else [b]
        if len(run) == 8:
            margins.append((min(x.left for x in run) - a.size, max(x.right for x in run) + a.size))
    return [
        x
        for x in found
        if x not in alone or not any(m < x.left and x.right < n for m, n in margins)
    ]


def _without_line_numbers(pages: list[list[Line]]) -> list[list[Line]]:
    """The lines without the numbers a manuscript has in its margin: those
    of pages where nearly every line starts with one, each the last's next."""

    def number(line: Line) -> int | None:
        m = re.match(r"(\d{1,4})(?!\S)", line.text)
        return int(m[1]) if m else None

    def numbered(found: list[Line]) -> bool:
        numbers = [n for line in found if (n := number(line)) is not None]
        steps = sum(b == a + 1 for a, b in pairwise(numbers))
        return steps >= max(3, 0.8 * (len(found) - 1))

    pages = [_without_number_columns(found) for found in pages]
    full = [found for found in pages if len(found) >= 4]
    if not full or sum(map(numbered, full)) < 0.5 * len(full):
        return pages
    out = []
    for found in pages:
        kept = []
        for line in found:
            if (n := number(line)) is not None:
                cut = len(str(n))
                rest = line.chars[cut:]
                if not any(ch.text.strip() for ch in rest):
                    continue
                kept.append(_line(rest, line.page))
            else:
                kept.append(line)
        out.append(kept)
    return out


def _without_furniture(pages: list[list[Line]], heights: list[float]) -> list[list[Line]]:
    """The lines without the running heads and the page numbers: those near
    the top or the bottom that come back, numbers aside, at the same height
    on other pages, and a number alone at an edge."""

    def edge(line: Line) -> bool:
        return not 0.12 < line.base / heights[line.page] < 0.88

    def key(line: Line) -> tuple:
        return re.sub(r"\d+", "#", line.text), round(line.base / 3)

    seen = Counter(k for found in pages for k in {key(x) for x in found if edge(x)})
    enough = max(2, min(3, len(pages)))
    out = []
    for found in pages:
        top = max((x.base for x in found), default=0)
        low = min((x.base for x in found), default=0)
        out.append(
            [
                x
                for x in found
                if not edge(x)
                or not (
                    seen[key(x)] >= enough
                    or (x.base in (top, low) and PAGE_NUMBER.fullmatch(x.text))
                )
            ]
        )
    return out


@dataclass
class Note:
    """A footnote: its number among them, and its lines."""

    number: int
    lines: list[Line]


def _split_notes(pages: list[list[Line]], body: float) -> tuple[list[list[Line]], list[Note]]:
    """The footnotes taken out of the pages: the small lines at the foot of
    a page, or of a column, from the one starting with a number the text
    above has as a superscript. The number in the text becomes a reference
    to the note, numbered through the document."""
    notes: list[Note] = []
    out = []
    for found in pages:
        small = [x.size < 0.94 * body for x in found]
        references: dict[int, list[tuple[Line, int, int]]] = {}
        for line, is_small in zip(found, small, strict=True):
            if not is_small:
                for number, start, end in _superscript_numbers(line):
                    references.setdefault(number, []).append((line, start, end))
        kept, current = [], None
        waiting = 0  # a note's number on a line of its own, its text next
        matched: list[tuple[Line, int, int, int]] = []
        for line, is_small in zip(found, small, strict=True):
            foot = is_small and not any(
                x.base < line.base and x.left < line.right and x.right > line.left
                for x, s in zip(found, small, strict=True)
                if not s
            )
            m = re.match(r"\d{1,3}", line.text) if foot else None
            if (m and int(m[0]) in references) or (foot and waiting):
                number, rest = waiting, line.chars
                if m and int(m[0]) in references:
                    number, rest = int(m[0]), line.chars[len(m[0]) :]
                if not any(ch.text.strip() for ch in rest):
                    waiting = number
                    continue
                waiting = 0
                current = Note(len(notes) + 1, [_line(rest, line.page)])
                notes.append(current)
                line_of, start, end = references.pop(number)[0]
                matched.append((line_of, start, end, current.number))
                continue
            if foot and current is not None:
                current.lines.append(line)
                continue
            if foot and notes and not notes[-1].lines[-1].ends_sentence and line.starts_lower:
                notes[-1].lines.append(line)  # a note that goes on over the page
                continue
            kept.append(line)
        # from the last, so that the places of the others stay
        for line, start, end, number in sorted(matched, key=lambda m: (id(m[0]), -m[1])):
            first = line.chars[start]
            line.chars[start:end] = [
                Char(
                    chr(0xF0000 + number),
                    first.left,
                    line.chars[end - 1].right,
                    first.bottom,
                    first.top,
                    first.base,
                    first.size,
                    frozenset({SUP}),
                )
            ]
            line.cells = [k - (end - start - 1) if k > start else k for k in line.cells]
        out.append(kept)
    return out, notes


def _superscript_numbers(line: Line) -> Iterator[tuple[int, int, int]]:
    """The numbers written as superscripts in a line: number, start, end."""
    k = 0
    while k < len(line.chars):
        end = k
        while end < len(line.chars) and (
            line.chars[end].text.isdecimal() and SUP in line.chars[end].styles
        ):
            end += 1
        if 0 < end - k <= 3:
            yield int("".join(ch.text for ch in line.chars[k:end])), k, end
        k = max(end, k + 1)


# Comments -------------------------------------------------------------------------


def _attach_comments(pages: list[Page], found: list[list[Line]]) -> None:
    """The annotations with text, on the characters they mark; one on a page
    without text, on the last of the text before it (or the first after)."""
    texts = [[ch for x in ls for ch in x.chars if ch.text.strip()] for ls in found]
    for n, page in enumerate(pages):
        if not any(a.contents.strip() for a in page.annotations):
            continue
        near = next((t for t in reversed(texts[:n]) if t), None)
        after = next((t for t in texts[n + 1 :] if t), None)
        done = {a.reply_to for a in page.annotations if a.state.casefold() == "completed"}

        def thread(k: int, annotations=page.annotations) -> list[int]:
            """An annotation, the one it answers, and on to the first."""
            chain = [k]
            while (k := annotations[k].reply_to) is not None and k not in chain:
                if k >= len(annotations):
                    break
                chain.append(k)
            return chain

        for k, a in enumerate(page.annotations):
            if a.state or not a.contents.strip():
                continue
            chain = thread(k)
            if texts[n]:
                first, last = _marked(texts[n], page.annotations[chain[-1]])
            elif near or after:
                first = last = near[-1] if near else after[0]
            else:
                continue
            name = f"{n + 1}.{k + 1}"
            rich = comment_runs([Text(p)] for p in re.split(r"\r\n?|\n", a.contents))
            resolved = any(link in done for link in chain)
            first.before.append(
                CommentMark(name, a.author, spaced(a.contents), a.date, rich, resolved)
            )
            last.after.append(CommentEnd(name))


def _marked(chars: list[Char], annotation: Annotation) -> tuple[Char, Char]:
    """The first and the last character an annotation is on: those in its
    boxes when it marks text, else the word nearest to it."""
    if annotation.marks_text:
        inside = [
            ch
            for ch in chars
            if any(
                left <= (ch.left + ch.right) / 2 <= right
                and bottom <= (ch.bottom + ch.top) / 2 <= top
                for left, bottom, right, top in annotation.boxes
            )
        ]
        if inside:
            return inside[0], inside[-1]
    left, bottom, right, top = annotation.boxes[0] if annotation.boxes else (0, 0, 0, 0)
    x, y = (left + right) / 2, (bottom + top) / 2

    def away(ch: Char) -> float:
        # a line higher or lower is farther than a word on the same line
        dx = max(ch.left - x, x - ch.right, 0)
        dy = max(ch.bottom - y, y - ch.top, 0)
        return dx + 5 * dy

    k = min(range(len(chars)), key=lambda k: away(chars[k]))
    start = end = k

    def together(a: Char, b: Char) -> bool:
        return a.base == b.base and -a.size < b.left - a.right < 0.2 * a.size

    while start and together(chars[start - 1], chars[start]):
        start -= 1
    while end + 1 < len(chars) and together(chars[end], chars[end + 1]):
        end += 1
    return chars[start], chars[end]


# Paragraphs -----------------------------------------------------------------------


@dataclass
class Joint:
    """Between two lines in a row: whether they are one paragraph, and
    whether the page says so (sure) or it is only the likelier."""

    join: bool
    sure: bool = True


def _set_edges(found: list[Line]) -> None:
    """Each line's right edge: how far the lines of its column go, on its
    page and the ones beside it, a few longer lines (a title above two
    columns) aside."""
    by_page: dict[int, list[Line]] = {}
    for line in found:
        by_page.setdefault(line.page, []).append(line)
    for line in found:
        rights: list[float] = []
        # the pages beside it only when it has few lines: their margins may differ
        for near in ((line.page,), (line.page - 1, line.page + 1)):
            if len(rights) < 6:
                rights += (
                    x.right
                    for n in near
                    for x in by_page.get(n, ())
                    if not x.row
                    and abs(x.size - line.size) < 0.6
                    and x.left < line.left + 5 * x.size
                    and x.right > line.left
                )
        rights.sort()
        line.edge = line.right
        needed = max(2, 0.1 * len(rights))
        for k in range(len(rights) - 1, -1, -1):
            below = bisect_right(rights, rights[k] - 1.5 * line.size)
            if k + 1 - below >= needed:
                line.edge = rights[k]
                break
        else:
            if rights:
                line.edge = rights[-1]


def _gaps(found: list[Line]) -> list[float | None]:
    """How far below each line the next is; None when it is not below it in
    the same column, or is of another size."""
    out: list[float | None] = []
    for a, b in pairwise(found):
        below = (
            a.page == b.page
            and b.base < a.base
            and b.left < a.right
            and b.right > a.left
            and abs(a.size - b.size) < 0.6
        )
        out.append(a.base - b.base if below else None)
    return out


def _widening(gaps: list[float | None], k: int, usual: float) -> float:
    """How much wider the gap at k is than those just before and just after
    it, whichever are wider: spaced lines may start or end there."""
    sides = []
    for near in (gaps[max(0, k - NEAR) : k], gaps[k + 1 : k + 1 + NEAR]):
        if known := [g for g in near if g]:
            sides.append(min(known))
    return gaps[k] / (max(sides) if sides else usual)


def _joints(found: list[Line]) -> list[Joint]:
    """The joint after each line but the last."""
    _set_edges(found)
    gaps = _gaps(found)
    by_size: dict[int, Counter] = {}
    for line, gap in zip(found, gaps, strict=False):
        if gap:
            by_size.setdefault(round(line.size), Counter())[round(gap, 1)] += 1
    out: list[Joint] = []
    first = 0  # the line the paragraph starts at
    for k, gap in enumerate(gaps):
        a, b = found[k], found[k + 1]
        wider = None
        if gap:
            usual = by_size[round(a.size)].most_common(1)[0][0]
            wider = _widening(gaps, k, usual)
        after = found[k + 2] if k + 2 < len(found) and gaps[k + 1] else None
        joint = _joint(a, b, after, k == first, wider)
        if joint.join is False and joint.sure and _in_narrow_block(found, gaps, k):
            joint = Joint(True, False)
        out.append(joint)
        if not joint.join:
            first = k + 1
    return out


def _in_narrow_block(found: list[Line], gaps: list[float | None], k: int) -> bool:
    """Whether the line at k only looks short, being in a block narrower
    than its column (a quotation, an abstract): the lines around it, evenly
    spaced, end where it does."""
    a, b = found[k], found[k + 1]
    if not gaps[k] or a.row or b.row or b.item or a.strong != b.strong:
        return False
    if a.edge - a.right < a.size or abs(a.left - b.left) > 0.5 * a.size:
        return False

    def ends_alike(at: int, step: int) -> int:
        """How many lines, from the one at k on, end where it does."""
        n = 0
        while 0 <= at < len(found) and abs(found[at].right - a.right) < 0.15 * a.size:
            between = gaps[at if step < 0 else at - 1]
            if not between or abs(between - gaps[k]) > 0.05 * gaps[k]:
                break
            n, at = n + 1, at + step
        return n

    return ends_alike(k - 1, -1) + 1 + ends_alike(k + 1, 1) >= 3


def _joint(a: Line, b: Line, after: Line | None, starts: bool, wider: float | None) -> Joint:
    """The joint of two lines in a row. after: the line below b; starts:
    whether a starts its paragraph; wider: the gap between them over the
    usual one, None on another page or column."""
    if a.row or b.row or b.item or abs(a.size - b.size) >= 0.6:
        return Joint(False)
    size = a.size
    room = a.edge - a.right - b.space - b.first_word
    fits = room > 0.1 * size  # b's first word would have fitted on a
    unfinished = not a.ends_sentence or b.starts_lower
    numbered = HEADING_NUMBER.match(b.text) is not None
    if a.strong != b.strong:
        return Joint(False, fits or numbered or HEADING_NUMBER.match(a.text) is not None)
    if numbered and (b.strong or b.em):
        return Joint(False)
    if wider is None:
        if fits:
            return Joint(False, room > 3 * size and not unfinished)
        return Joint(True, unfinished and b.starts_lower)
    if wider > 1.15:
        return Joint(False, wider > 1.5 or fits or not unfinished)
    middle = abs((a.left + a.right) - (b.left + b.right)) < 0.3 * size
    if middle and b.left - a.left > size and a.edge - a.right > size:
        return Joint(True, False)  # centred lines, of a title
    if fits:
        return Joint(False, room > 2 * size)
    shift = b.left - a.left
    if shift > 0.8 * size:
        hanging = starts and after is not None and abs(after.left - b.left) < 0.3 * size
        return Joint(True) if hanging or unfinished else Joint(False, False)
    if shift < -0.8 * size and not starts:
        return Joint(False)  # after the hanging lines of an entry
    # an entry of a list may end in a number or an address, with no full stop
    goes_on = b.starts_lower or a.text[-1].isalpha() or a.text[-1] in ",-"
    return Joint(True, unfinished and goes_on)


# The other version ----------------------------------------------------------------


def squeezed(text: str) -> str:
    """Text as the two versions are matched: its letters and digits, in
    lower case, its footnote references left out."""
    plain = unicodedata.normalize("NFKC", NOTE_REFERENCE.sub("", text)).casefold()
    return "".join(ch for ch in plain if ch.isalnum())


def tokens(text: str) -> Counter:
    """The words of a text, as written between spaces, their edges' marks
    left out."""
    return Counter(t for w in text.casefold().split() if (t := _bare(w)))


def _bare(word: str) -> str:
    return re.sub(r"^\W+|\W+$", "", word)


@dataclass
class Guide:
    """The other version of a PDF: its paragraphs, to settle what the page
    does not say; kinds: the kind and level of each paragraph, by its
    letters, when the other version knows them (no PDF does)."""

    text: str
    words: Counter
    kinds: dict[str, tuple[str, int]]

    @classmethod
    def of(cls, other: Document | list[str]) -> "Guide":
        kinds = {}
        if isinstance(other, Document):
            found = lines(other, lambda comment: "")
            if not isinstance(other, PdfDocument):
                blocks = [b for b in other.blocks if b.kind != "table"]
                for b in blocks:
                    text = "".join(lines(Document([b]), lambda comment: ""))
                    kinds.setdefault(squeezed(text), (b.kind, b.level))
        else:
            found = other
        plain = [str(line) for line in found]
        text = "\n".join(s for p in plain if (s := squeezed(p)))
        return cls(f"\n{text}\n", tokens(NOTE_REFERENCE.sub("", " ".join(plain))), kinds)

    def joined(self, before: str, after: str) -> bool | None:
        """Whether the text before and the text after, both squeezed, are
        in one paragraph of this version; None when it has neither."""
        for n in CONTEXT:
            a, b = before[-n:], after[:n]
            if a + b in self.text:
                return True
            if f"{a}\n{b}" in self.text:
                return False
        a, b = before[-CONTEXT[1] :], after[: CONTEXT[1]]
        if f"{a}\n" in self.text or f"\n{b}" in self.text:
            return False
        return True if a in self.text or b in self.text else None


# The document ---------------------------------------------------------------------


@dataclass
class PdfDocument(Document):
    """A PDF's document, which can be settled by another version (settle);
    body: the size of its type, text_sizes: every size much of it is in;
    empty_pages: the pages without text, from 1."""

    found: list[Line] = field(default_factory=list, repr=False)
    joints: list[Joint] = field(default_factory=list, repr=False)
    foot: list[Note] = field(default_factory=list, repr=False)
    body: float = 0.0
    text_sizes: frozenset[float] = frozenset()
    empty_pages: list[int] = field(default_factory=list)

    def settle(self, guide: Guide | None = None) -> None:
        """Cut the lines in paragraphs, the unsure joints as the guide says."""
        self.words = self._words()
        groups: list[list[Line]] = []
        for k, line in enumerate(self.found):
            join = False
            if k:
                joint = self.joints[k - 1]
                join = joint.join
                if guide is not None and not joint.sure:
                    said = guide.joined(squeezed(self._told(groups[-1])), self._ahead(k))
                    join = joint.join if said is None else said
            if join:
                groups[-1].append(line)
            else:
                groups.append([line])
        self._levels = self._heading_levels(groups)
        self.blocks = self._blocks(self._over_floats(groups, guide), guide)
        self.notes = [
            Block("note", self._inlines(n.lines, guide), number=n.number) for n in self.foot
        ]

    @staticmethod
    def _told(group: list[Line]) -> str:
        return " ".join(x.text for x in group[-4:])

    def _ahead(self, k: int) -> str:
        """The text from the line at k on, as far as the page is sure it is
        one paragraph, or enough to find it."""
        text = ""
        while k < len(self.found):
            text += squeezed(self.found[k].text)
            if len(text) >= CONTEXT[0] or k >= len(self.joints) or not self.joints[k].join:
                break
            k += 1
        return text

    def _words(self) -> Counter:
        """The words of the lines, without the parts of those divided at
        their ends."""
        out: Counter = Counter()
        for k, line in enumerate(self.found):
            text = line.text
            if k and self.found[k - 1].text.endswith("-"):
                text = text.partition(" ")[2]
            if text.endswith("-"):
                text = text.rpartition(" ")[0]
            out += tokens(text)
        return out

    def _over_floats(self, groups: list[list[Line]], guide: Guide | None) -> list[list[Line]]:
        """The paragraphs a table, a figure's caption or small print at the
        foot of a page cuts in two, put together before it."""
        out = list(groups)
        k = 0
        while k < len(out) - 2:
            a = out[k][-1]
            if self._floats(out[k]) or a.ends_sentence or a.strong:
                k += 1
                continue
            j = k + 1
            while j < len(out) and self._floats(out[j]):
                j += 1
            if k + 1 < j < len(out):
                b = out[j][0]
                alike = abs(a.size - b.size) < 0.6 and not b.strong and not b.item
                if alike and (
                    b.starts_lower
                    or (guide and guide.joined(squeezed(a.text), squeezed(b.text)) is True)
                ):
                    out[k] = out[k] + out.pop(j)
                    continue
            k += 1
        return out

    def _floats(self, group: list[Line]) -> bool:
        first = group[0]
        return first.row or first.size < 0.94 * self.body or CAPTION.match(first.text) is not None

    # Headings

    def _is_heading(self, group: list[Line]) -> bool:
        """Whether a paragraph is a heading: short, with no full stop, in
        larger or bold type, or numbered and in italics."""
        first = group[0]
        text = " ".join(x.text for x in group)
        if first.row or first.item or len(group) > 3 or len(text) > 250 or CAPTION.match(text):
            return False
        number = HEADING_NUMBER.match(text)
        if sum(ch.isalpha() for ch in text) < 3 or text.endswith((".", ",", ";", ":")):
            return False
        strong, em = (all(getattr(x, s) for x in group) for s in ("strong", "em"))
        larger = first.size > 1.15 * self.body and first.size not in self.text_sizes
        return strong or larger or (em and number is not None)

    def _heading_levels(self, groups: list[list[Line]]) -> dict[int, int]:
        """The level of each heading, by its first line's id: how deep its
        number is, or that of the numbered headings that look like it, or
        how large it is among the others."""
        headings = [g for g in groups if self._is_heading(g)]

        def look(group: list[Line]) -> tuple:
            return round(group[0].size), group[0].strong

        by_look: dict[tuple, Counter] = {}
        levels = {}
        for g in headings:
            if m := HEADING_NUMBER.match(g[0].text):
                level = m[1].count(".") + 1
                levels[id(g[0])] = level
                by_look.setdefault(look(g), Counter())[level] += 1
        looks = sorted({look(g) for g in headings}, reverse=True)
        for g in headings:
            if id(g[0]) not in levels:
                known = by_look.get(look(g))
                level = known.most_common(1)[0][0] if known else looks.index(look(g)) + 1
                levels[id(g[0])] = level
        return levels

    # Blocks

    def _blocks(self, groups: list[list[Line]], guide: Guide | None) -> list[Block]:
        out: list[Block] = []
        rows_end = None  # the last line of the table the last block is
        for g in groups:
            first = g[0]
            if first.row:
                row = self._cells(first, guide)
                if rows_end is not None and rows_end.page == first.page:
                    out[-1].rows.append(row)
                else:
                    out.append(Block("table", rows=[row]))
                rows_end = first
                continue
            rows_end = None
            level = self._levels.get(id(first), 0)
            kind = "heading" if level else "item" if first.item else "p"
            inlines = self._inlines(g, guide)
            if guide is not None and guide.kinds:
                kind, level, inlines = self._as_known(kind, level, inlines, guide)
            if kind == "item":
                inlines = _without_bullet(inlines)
            if kind == "heading":
                inlines = _plain(inlines)
            if any(not isinstance(i, Text) or i.text.strip() for i in inlines):
                out.append(Block(kind, inlines, level=level))
        return out

    @staticmethod
    def _as_known(kind: str, level: int, inlines: list, guide: Guide) -> tuple[str, int, list]:
        """A paragraph's kind and level as the other version has them, and
        without the number a word processor writes before it by itself."""
        text = "".join(i.text for i in inlines if isinstance(i, Text))
        if known := guide.kinds.get(squeezed(text)):
            return *known, inlines
        if (m := NUMBER.match(text)) and (known := guide.kinds.get(squeezed(text[m.end() :]))):
            return *known, _cut(inlines, m.end())
        return kind, level, inlines

    def _cells(self, line: Line, guide: Guide | None) -> list[list]:
        """A table row's cells, each its inlines."""
        ends = [*line.cells, len(line.chars)]
        starts = [0, *line.cells]
        return [
            self._inlines([line], guide, slice(a, b)) for a, b in zip(starts, ends, strict=True)
        ]

    def _inlines(self, group: list[Line], guide: Guide | None, part: slice = slice(None)) -> list:
        """The lines of a paragraph as inlines: runs of text, comments and
        footnote references."""
        out: list = []

        def add(text: str, styles: frozenset[str]) -> None:
            if out and isinstance(out[-1], Text) and out[-1].styles == styles:
                out[-1].text += text
            elif text:
                out.append(Text(text, styles))

        for k, line in enumerate(group):
            chars = line.chars[part]
            glue = self._glue(line, group[k + 1], guide) if k + 1 < len(group) else ""
            if glue is None:  # a divided word: without its hyphen
                last = chars.pop() if part == slice(None) else None
                after = last.after if last else []
            else:
                after = []
            for ch in chars:
                out += ch.before
                if ord(ch.text[0]) >= 0xF0000:
                    out.append(NoteRef(ord(ch.text[0]) - 0xF0000))
                else:
                    add(ch.text, ch.styles)
                out += ch.after
            out += after
            if glue:
                add(glue, chars[-1].styles & group[k + 1].chars[0].styles)
        return out

    def _glue(self, a: Line, b: Line, guide: Guide | None) -> str | None:
        """What goes between two lines of a paragraph: a space; nothing,
        when a word goes on (a long-term, an address); None, when the word
        was divided, and its hyphen goes."""
        end, start = a.text.rpartition(" ")[2], b.text.partition(" ")[0]
        if not end or not start:
            return " "
        if ASIAN.match(end[-1]) and ASIAN.match(start[0]):
            return ""
        if end[-1] == "-" and WEB_ADDRESS.search(end):
            return ""
        whole = _bare((end + start).casefold())
        divided = _bare((end[:-1] + start).casefold()) if end[-1] == "-" and end[:-1] else None
        for words in filter(None, (guide and guide.words, self.words)):
            if divided is None:
                if words[whole] and ADDRESS.search(end + start) and len(start) > 1:
                    return ""
            elif words[whole] != words[divided]:
                return "" if words[whole] > words[divided] else None
        if divided is not None and end[-2].isalnum() and start[0].isalpha():
            return None if start[0].islower() and end[-2].isalpha() else ""
        return "" if end[-1] in "\u2013\u2014/" and len(end) > 1 else " "


def _plain(inlines: list) -> list:
    """A heading's inlines, its type (all bold, or all italic) left out."""
    return [Text(i.text, i.styles - {STRONG, EM}) if isinstance(i, Text) else i for i in inlines]


def _cut(inlines: list, n: int) -> list:
    """Inlines without their first n characters of text."""
    out = []
    for i in inlines:
        if n and isinstance(i, Text):
            text = i.text[n:]
            n -= min(n, len(i.text))
            if text:
                out.append(Text(text, i.styles))
        else:
            out.append(i)
    return out


def _without_bullet(inlines: list) -> list:
    text = "".join(i.text for i in inlines if isinstance(i, Text))
    m = re.match(rf"{BULLET.strip()}\s*", text)
    return _cut(inlines, m.end()) if m else inlines


def read_pdf(data: bytes) -> PdfDocument:
    """A PDF as a document; PdfError when it cannot be opened, or holds no
    text at all."""
    pages = _read_pages(data)
    found = [_page_lines(page, n) for n, page in enumerate(pages)]
    if not any(found):
        raise PdfError("no text in it (a scanned PDF needs OCR first)")
    empty = [n for n, ls in enumerate(found, 1) if not ls]
    found = _without_furniture(found, [p.height for p in pages])
    found = _without_line_numbers(found)
    sizes: Counter = Counter()
    for line in (x for ls in found for x in ls):
        sizes[round(line.size, 1)] += len(line.text)
    body = sizes.most_common(1)[0][0] if sizes else 0.0
    _attach_comments(pages, found)
    found, notes = _split_notes(found, body)
    flow = [x for ls in found for x in ls]
    doc = PdfDocument(
        found=flow,
        joints=_joints(flow) if flow else [],
        foot=notes,
        body=body,
        text_sizes=frozenset(
            x for x, n in sizes.items() if n > max(TEXT, sum(sizes.values()) / 10)
        ),
        empty_pages=empty,
    )
    doc.settle()
    return doc


# The spaces and hyphens of a kind of their own, which a page only shows.
SHOWN = {ord(ch): " " for ch in "\u00a0\u2002\u2003\u2007\u2009\u200a\u202f"} | {
    0x2010: "-",
    0x2011: "-",
}


# The styles read_pdf does not tell: a document beside a PDF loses them.
UNTOLD = frozenset({"link", UNDERLINE, STRIKE})


def as_shown(text: str) -> str:
    """A line of the other version as a page shows it, and as it is read
    here: a PDF does not say that a space or a hyphen keeps a line together,
    and its links and the lines under or through its text are not read."""
    shown = text.translate(SHOWN)
    if not isinstance(text, document.Line):
        return shown
    return text.replaced(shown, [styles - UNTOLD for styles in text.styles])


def settle(old: Document | list[str] | None, new: Document | list[str] | None) -> None:
    """Settle by each other two versions of which one or both are PDFs, the
    other a document or the lines of a text."""
    for side, other in ((new, old), (old, new)):
        if isinstance(side, PdfDocument) and other:
            side.settle(Guide.of(other))
