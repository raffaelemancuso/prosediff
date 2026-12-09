"""Word documents read with python-docx, into paragraphs of styled text.

python-docx opens the document and resolves what the XML alone does not say:
paragraph and run styles, link targets, and the comments (author, date,
text); docx-plus resolves the bold, italic, underline and the like each run
shows, wherever they are set: on the run, in its character style, in the
paragraph's style or the document's defaults. The paragraphs are then walked element
by element, into a prosediff.document.Document, so that everything lands
where it sits in the text:

- headings (Title, Heading 1-6), list paragraphs and tables are blocks of
  their kind (a heading's text is not marked with what its style already
  makes it, a bold heading's text is not also bold), footnotes and endnotes
  numbered blocks of their own, referenced where they are; each run keeps
  its styles, each link (a w:hyperlink or a HYPERLINK field, read run by
  run across the tracked changes it spans) its target;
- each comment is kept where it starts, for the rest of prosediff to fold
  into a marker and list in the comments panel;
- tracked changes are settled as asked: accepting keeps the inserted runs
  (w:ins, w:moveTo) and drops the deleted ones (w:del, w:moveFrom),
  rejecting does the reverse, and "show" keeps both, marked as insertions
  and deletions with their author and date. The spaces at the edges of a
  change stay with it, and a comment anchored in dropped text is kept. A
  paragraph mark that goes (deleted and accepted, inserted and rejected)
  joins its paragraph to the next, as Word does: one paragraph, of the
  next one's kind.

No Markdown is involved in the comparison: it is only written, from the
Document, for git's own commands (docx_to_markdown). Headers, footers, text
boxes' layout and page breaks are not text of the body and are left out; an
image is written [image], with its description when it has one, and an
equation as its text.
"""

import re
from dataclasses import dataclass, field
from functools import partial
from io import BytesIO

import docx
from docx.enum.text import WD_UNDERLINE
from docx.opc.exceptions import PackageNotFoundError
from docx.oxml import parse_xml
from docx.oxml.ns import qn
from docx.text.hyperlink import Hyperlink
from docx.text.paragraph import Paragraph
from docx.text.run import Run
from docx_plus.styles.inspect import resolve_effective_formatting

# shortcut: private API of docx-plus 0.6.2, whose public resolve_effective_formatting
# builds a new cache (the theme parsed again) at every call; move to a public
# cache when docx-plus offers one. Without these names, formatting is resolved
# uncached, slowly but the same.
try:
    from docx_plus.styles.inspect import _resolve_with_cache, _ResolverCache
except ImportError:
    _ResolverCache = None

from prosediff.document import (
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
    DocumentReader,
    Image,
    NoteRef,
    Source,
    Span,
    Text,
    check_changes,
    comment_runs,
    lineage,
    spaced,
    strip,
)
from prosediff.language import WordLanguages, most_letters

M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
HEADING_STYLES = {"title": 1, **{f"heading {n}": n for n in range(1, 7)}}
LIST_STYLES = ("list", "bullet", "number")
INSERTED = {qn("w:ins"), qn("w:moveTo")}
DELETED = {qn("w:del"), qn("w:moveFrom")}
# Wrappers whose content is part of the paragraph's text.
TRANSPARENT = {
    qn("w:smartTag"),
    qn("w:customXml"),
    qn("w:fldSimple"),
    qn("w:sdtContent"),
    qn("w:dir"),
    qn("w:bdo"),
}
# What a run holds besides text that is read as a space, or as a hyphen (the
# redline finds the run's characters by the same reading).
SPACES = {qn(t) for t in ("w:tab", "w:ptab", "w:br", "w:cr")}
HYPHEN = qn("w:noBreakHyphen")
# A HYPERLINK field's instruction: its switches (\l "anchor", \o "tooltip",
# \t "frame" take an argument; \m, \n, \h none), and its address.
HYPERLINK = re.compile(r"\s*HYPERLINK\b(.*)", re.I | re.S)
SWITCH = re.compile(r'\\[lot]\s*(?:"[^"]*"|\S+)|\\\w')
ADDRESS = re.compile(r'"([^"]*)"|(\S+)')


class WordError(RuntimeError):
    """The file is not a Word document python-docx can read."""


class _Story:
    """What a python-docx paragraph needs of its container: the part it
    belongs to, to resolve styles and link targets."""

    def __init__(self, part) -> None:
        self.part = part


class _NotesPart:
    """The footnotes (or endnotes) part as a paragraph of it sees it: its own
    relationships (the targets of its links), the document's styles, which
    python-docx gives only the document part."""

    def __init__(self, notes_part, document_part) -> None:
        self._notes = notes_part
        self._document = document_part

    @property
    def rels(self):
        return self._notes.rels

    def __getattr__(self, name):
        return getattr(self._document, name)


@dataclass
class Reader(DocumentReader):
    document: Document
    comments: dict = field(default_factory=dict)  # id -> python-docx Comment
    notes: dict = field(default_factory=dict)  # ("footnote"/"endnote", id) -> element
    note_order: list = field(default_factory=list)  # [(kind, id)] as referenced
    shown_comments: set = field(default_factory=set)
    ended_comments: set = field(default_factory=set)
    resolved_comments: set = field(default_factory=set)  # ids
    # The styles of the paragraph being read that its runs do not restate:
    # a heading's own (its text is bold as a heading, not as bold text).
    plain: frozenset = frozenset()
    # the paragraphs whose mark goes, waiting to join the next (mark_goes)
    joining: list = field(default_factory=list)
    # (Paragraph or Run, style id) -> style name, lowercase: python-docx finds a
    # style, and the default one, by walking all the document's styles
    style_names: dict = field(default_factory=dict)
    # docx-plus's cache of the document's styles and theme, built once
    resolver: object = None
    # the complex fields open in the paragraph being read, innermost last:
    # [instruction, whether its result is being read]
    fields: list = field(default_factory=list)

    # Styles ---------------------------------------------------------------------

    def style_name(self, x) -> str:
        """_style_name of a paragraph or a run of this document, remembered."""
        key = (type(x), x._element.style)
        name = self.style_names.get(key)
        if name is None:
            name = self.style_names[key] = _style_name(x)
        return name

    def formatting(self, target):
        """resolve_effective_formatting, through one cache for the document."""
        if _ResolverCache is None:
            return resolve_effective_formatting(target)
        if self.resolver is None:
            self.resolver = _ResolverCache.for_document(self.document)
        return _resolve_with_cache(self.resolver, target)

    # Paragraph content ----------------------------------------------------------

    def comment(self, cid: str) -> list:
        """Where a comment starts, once."""
        c = self.comments.get(cid)
        if c is None or cid in self.shown_comments:
            return []
        self.shown_comments.add(cid)
        # as written, like a tracked change's: python-docx's timestamp makes
        # a date without a time midnight
        date = c._comment_elm.get(qn("w:date")) or ""
        rich = comment_runs(comment_inlines(p) for p in c.paragraphs)
        return [
            CommentMark(
                cid, c.author or "", spaced(c.text), date, rich, cid in self.resolved_comments
            )
        ]

    def comment_end(self, cid: str) -> list:
        """Where the text of a comment ends, once, after where it starts."""
        if cid not in self.shown_comments or cid in self.ended_comments:
            return []
        self.ended_comments.add(cid)
        return [CommentEnd(cid)]

    def note_ref(self, kind: str, nid: str) -> list:
        key = (kind, nid)
        if key not in self.note_order:
            self.note_order.append(key)
        return [NoteRef(self.note_order.index(key) + 1)]

    def run(self, el, paragraph, deleted: bool, dropping: bool = False) -> list:
        """The inlines of a w:r: its text, in the run's styles.

        dropping: the run is in text that goes (a change settled away); only
        its comments are kept, so its footnote references are not counted.
        """
        r = Run(el, paragraph)
        styles = styles_of(self.formatting(r)) | _character_style(r, self.style_name(r))
        styles = frozenset(styles - self.plain)
        out: list = []
        for child in el:
            tag = child.tag
            if tag == qn("w:fldChar"):
                self.field_char(child.get(qn("w:fldCharType")))
            elif tag in (qn("w:instrText"), qn("w:delInstrText")) and self.fields:
                self.fields[-1][0] += child.text or ""
            elif tag == qn("w:t") or (tag == qn("w:delText") and deleted):
                out.append(Text(child.text or "", styles))
            elif tag in SPACES:
                out.append(Text(" ", styles))
            elif tag == HYPHEN:
                out.append(Text("-", styles))
            elif tag == qn("w:footnoteReference") and not dropping:
                out += self.note_ref("footnote", child.get(qn("w:id")))
            elif tag == qn("w:endnoteReference") and not dropping:
                out += self.note_ref("endnote", child.get(qn("w:id")))
            elif tag == qn("w:commentReference"):
                out += self.comment(child.get(qn("w:id")))
            elif tag in (qn("w:drawing"), qn("w:pict"), qn("w:object")):
                descr = next((d.get("descr") for d in child.iter() if d.get("descr")), "")
                out.append(Image.described(descr))
        target = self.field_link()
        return [Span("link", out, target=target)] if out and target is not None else out

    def field_char(self, kind: str | None) -> None:
        """A complex field begins, its result starts, or it ends."""
        if kind == "begin":
            self.fields.append(["", False])
        elif kind == "separate" and self.fields:
            self.fields[-1][1] = True
        elif kind == "end" and self.fields:
            self.fields.pop()

    def field_link(self) -> str | None:
        """The address of the HYPERLINK field whose result is being read, ""
        without one; None outside such a field."""
        for instr, result in reversed(self.fields):
            target = hyperlink_target(instr) if result else None
            if target is not None:
                return target
        return None

    def children(self, el, paragraph, deleted: bool = False, dropping: bool = False) -> list:
        """The inlines of an element's children, tracked changes settled."""
        out: list = []
        for child in el:
            tag = child.tag
            if tag == qn("w:r"):
                out += self.run(child, paragraph, deleted, dropping)
            elif tag == qn("w:commentRangeStart"):
                out += self.comment(child.get(qn("w:id")))
            elif tag == qn("w:commentRangeEnd"):
                out += self.comment_end(child.get(qn("w:id")))
            elif tag in INSERTED or tag in DELETED:
                is_deletion = tag in DELETED
                kind = "deletion" if is_deletion else "insertion"
                inner = self.children(
                    child, paragraph, deleted=is_deletion, dropping=dropping or not self.keeps(kind)
                )
                out += self.settle_change(
                    kind, inner, child.get(qn("w:author")) or "", child.get(qn("w:date")) or ""
                )
            elif tag == qn("w:hyperlink"):
                inner = self.children(child, paragraph, deleted, dropping)
                rid = child.get(qn("r:id"))
                target = ""
                if rid and rid in paragraph.part.rels:
                    target = paragraph.part.rels[rid].target_ref
                out.append(Span("link", inner, target=target))
            elif (
                tag == qn("w:fldSimple")
                and (target := hyperlink_target(child.get(qn("w:instr")) or "")) is not None
            ):
                inner = self.children(child, paragraph, deleted, dropping)
                out.append(Span("link", inner, target=target))
            elif tag == qn("w:sdt"):
                content = child.find(qn("w:sdtContent"))
                if content is not None:
                    out += self.children(content, paragraph, deleted, dropping)
            elif tag in TRANSPARENT:
                out += self.children(child, paragraph, deleted, dropping)
            elif tag in (f"{{{M_NS}}}oMath", f"{{{M_NS}}}oMathPara"):
                out.append(Text(omml_text(child)))
        return _joined_links(out)

    # Blocks -----------------------------------------------------------------------

    def paragraph_inlines(self, el, part=None) -> list:
        """A paragraph's inlines, its edges stripped; part is the one it
        belongs to (a footnote's links are looked up among the footnotes'
        relationships)."""
        return strip(self.unstripped(el, part))

    def unstripped(self, el, part=None) -> list:
        """A paragraph's inlines, its edges as they are."""
        doc = self.document.part
        p = Paragraph(el, _Story(doc if part is None else _NotesPart(part, doc)))
        style = self.style_name(p)
        self.plain = styles_of(self.formatting(p)) if style in HEADING_STYLES else frozenset()
        self.fields = []
        return self.children(el, p)

    def source(self, el, part=None) -> Source:
        """Where a paragraph is: its part's name and its XPath there."""
        part = self.document.part if part is None else part
        return (str(part.partname), el.getroottree().getpath(el))

    def mark_goes(self, el) -> bool:
        """Whether a paragraph's mark goes as the tracked changes are settled:
        deleted, the deletion accepted, or inserted, the insertion rejected
        (w:pPr/w:rPr holding the change). Shown, it stays."""
        rpr = el.find(f"{qn('w:pPr')}/{qn('w:rPr')}")
        if rpr is None or self.changes == "show":
            return False
        tags = {c.tag for c in rpr}
        return bool(
            (tags & DELETED and not self.keeps("deletion"))
            or (tags & INSERTED and not self.keeps("insertion"))
        )

    def paragraph(self, el) -> Block | None:
        """A paragraph's block; None while its mark goes, the paragraph
        waiting to join the next (joined)."""
        self.joining.append(el)
        return None if self.mark_goes(el) else self.joined()

    def joined(self) -> Block | None:
        """The paragraphs waiting to join, as one block, of the last one's
        kind (Word keeps the properties of the mark that stays), their text
        run together as Word runs it; None when none waits."""
        paragraphs, self.joining = self.joining, []
        if not paragraphs:
            return None
        last = paragraphs[-1]
        style = self.style_name(Paragraph(last, _Story(self.document.part)))
        numbered = last.find(f"{qn('w:pPr')}/{qn('w:numPr')}") is not None
        if style in HEADING_STYLES:
            kind = ("heading", HEADING_STYLES[style])
        elif numbered or style.startswith(LIST_STYLES):
            kind = ("item",)
        else:
            kind = ("p",)
        inlines = strip([i for p in paragraphs for i in self.unstripped(p)])
        sources = tuple(self.source(p) for p in paragraphs)
        return self.block(inlines, kind, self.language_of(paragraphs), sources)

    def kept_row(self, tr) -> bool:
        """Whether a table row stays: not one deleted (inserted) as a tracked
        change whose deletion is accepted (insertion rejected)."""
        trpr = tr.find(qn("w:trPr"))
        if trpr is None:
            return True
        if trpr.find(qn("w:del")) is not None and not self.keeps("deletion"):
            return False
        return trpr.find(qn("w:ins")) is None or self.keeps("insertion")

    def table(self, el) -> Block:
        trs = [tr for tr in el.iter(qn("w:tr")) if self.kept_row(tr)]
        rows = [[self.cell(tc.iter(qn("w:p"))) for tc in tr.findall(qn("w:tc"))] for tr in trs]
        return Block(
            "table",
            rows=rows,
            language=self.language_of(el.iter(qn("w:p"))),
            row_sources=[
                tuple(self.source(p) for tc in tr.findall(qn("w:tc")) for p in tc.iter(qn("w:p")))
                for tr in trs
            ],
        )

    def body(self) -> list[Block]:
        """The paragraphs and tables of the document; comments carried past
        the last paragraph join it."""
        blocks = self.blocks(self.document.element.body)
        if block := self.joined():  # a mark gone with no paragraph after it
            blocks.append(block)
        return self.finish(blocks)

    def blocks(self, container) -> list[Block]:
        out: list[Block] = []
        for child in container:
            if child.tag == qn("w:p"):
                if block := self.paragraph(child):
                    out.append(block)
            elif child.tag == qn("w:tbl"):
                # a paragraph does not join a table: it stays before it
                if block := self.joined():
                    out.append(block)
                out.append(self.table(child))
            elif child.tag == qn("w:sdt"):
                content = child.find(qn("w:sdtContent"))
                if content is not None:
                    out += self.blocks(content)
            elif child.tag in INSERTED | DELETED or child.tag == qn("w:customXml"):
                out += self.blocks(child)
        return out

    def note_blocks(self) -> list[Block]:
        """The footnotes and endnotes, in the order they are referenced (a note
        may reference another, so the list can grow while it is written)."""
        out = []
        k = 0
        while k < len(self.note_order):
            found = self.notes.get(self.note_order[k])
            k += 1
            if found is None:
                continue
            el, part = found
            paragraphs = list(el.iter(qn("w:p")))
            out.append(
                self.note_block(
                    paragraphs, k, self.cell(paragraphs, part), partial(self.source, part=part)
                )
            )
        return out


def comment_inlines(p: Paragraph) -> list[Text]:
    """A paragraph of a comment as runs of text in their styles: those set
    on each run, and the Strong and Emphasis character styles. (docx-plus
    resolves the formatting of the body's runs only: a comment's are in a
    part of their own, docx_plus.styles.inspect finding no document for
    them.)"""
    out = []
    for item in p.iter_inner_content():
        for r in item.runs if isinstance(item, Hyperlink) else [item]:
            f, styles = r.font, _character_style(r)
            if f.bold:
                styles.add(STRONG)
            if f.italic:
                styles.add(EM)
            if f.underline not in (None, False, WD_UNDERLINE.NONE):
                styles.add(UNDERLINE)
            if f.strike or f.double_strike:
                styles.add(STRIKE)
            if f.superscript:
                styles.add(SUP)
            elif f.subscript:
                styles.add(SUB)
            out.append(Text(r.text, frozenset(styles)))
    return out


def hyperlink_target(instr: str) -> str | None:
    """The address of a HYPERLINK field's instruction ("" for one to a place
    in the document only, as a w:hyperlink with only an anchor); None for
    another field."""
    m = HYPERLINK.match(instr)
    if m is None:
        return None
    address = ADDRESS.search(SWITCH.sub(" ", m.group(1)))
    return next((g for g in address.groups() if g is not None), "") if address else ""


def _joined_links(inlines: list) -> list:
    """Adjacent links to one address as one: a field's result is read run by run."""
    out: list = []
    for i in inlines:
        prev = out[-1] if out else None
        if (
            isinstance(i, Span)
            and isinstance(prev, Span)
            and i.kind == prev.kind == "link"
            and i.target == prev.target
        ):
            out[-1] = Span("link", prev.children + i.children, target=i.target)
        else:
            out.append(i)
    return out


def _style_name(x) -> str:
    """The name of a paragraph's or a run's style, lowercase ("" for none)."""
    return (x.style.name or "").lower() if x.style is not None else ""


def _character_style(r, name: str | None = None) -> set[str]:
    """What a run's character style makes it: Strong bold, Emphasis italic;
    name its style's name, when already known."""
    style = {"strong": STRONG, "emphasis": EM}.get(_style_name(r) if name is None else name)
    return {style} if style else set()


def styles_of(fmt) -> frozenset[str]:
    """The styles a run (or a paragraph's own text) shows, from its formatting
    resolved through the styles: bold, italic, underline, struck through,
    superscript, subscript."""
    styles = set()
    if fmt.bold:
        styles.add(STRONG)
    if fmt.italic:
        styles.add(EM)
    if fmt.underline not in (None, "none"):
        styles.add(UNDERLINE)
    if fmt.strike or fmt.double_strike:
        styles.add(STRIKE)
    if fmt.vert_align == "superscript":
        styles.add(SUP)
    elif fmt.vert_align == "subscript":
        styles.add(SUB)
    return frozenset(styles)


def _m(name: str) -> str:
    return f"{{{M_NS}}}{name}"


def _group(text: str) -> str:
    return f"({text})"


def _prop(el, prop: str, name: str, default: str) -> str:
    """The m:val of a property of an equation element, e.g. a bracket."""
    found = el.find(f"{_m(prop)}/{_m(name)}")
    return default if found is None else found.get(_m("val"), default)


def omml_text(el) -> str:
    """An equation (Office Math) as linear text, as pandoc's plain output
    writes it: DV_(it) = α_(i) + β ⋅ X, (a)/(b), √(x), ∑_(i)^(n) x."""
    tag = el.tag.split("}")[-1]

    def part(name: str) -> str:
        found = el.find(_m(name))
        return "" if found is None else omml_text(found)

    if tag == "t":
        return el.text or ""
    if tag.endswith("Pr"):  # properties: not text
        return ""
    if tag == "sSub":
        return part("e") + "_" + _group(part("sub"))
    if tag == "sSup":
        return part("e") + "^" + _group(part("sup"))
    if tag == "sSubSup":
        return part("e") + "_" + _group(part("sub")) + "^" + _group(part("sup"))
    if tag == "f":
        return _group(part("num")) + "/" + _group(part("den"))
    if tag == "rad":
        return "√" + _group(part("e"))
    if tag == "d":
        begin = _prop(el, "dPr", "begChr", "(")
        end = _prop(el, "dPr", "endChr", ")")
        sep = _prop(el, "dPr", "sepChr", "|")
        return begin + sep.join(omml_text(e) for e in el.findall(_m("e"))) + end
    if tag == "nary":
        op = _prop(el, "naryPr", "chr", "∫")
        sub, sup = part("sub"), part("sup")
        return (
            op
            + (f"_{_group(sub)}" if sub else "")
            + (f"^{_group(sup)}" if sup else "")
            + " "
            + part("e")
        )
    text = "".join(omml_text(c) for c in el)
    if tag == "oMath":
        # spaces around relations and operators, which Word does not store
        for op in "=+×⋅<>≤≥≈−":
            text = text.replace(op, f" {op} ")
        text = spaced(text)
    return text


def _notes(document) -> dict:
    """The footnote and endnote elements with the part holding them, by
    (kind, id), separators left out."""
    notes = {}
    for part in document.part.package.iter_parts():
        name = str(part.partname)
        kind = {"/word/footnotes.xml": "footnote", "/word/endnotes.xml": "endnote"}.get(name)
        if kind is None:
            continue
        root = parse_xml(part.blob)
        for note in root.findall(qn(f"w:{kind}")):
            if note.get(qn("w:type")) in (None, "normal"):
                notes[(kind, note.get(qn("w:id")))] = (note, part)
    return notes


W14 = "{http://schemas.microsoft.com/office/word/2010/wordml}"
W15 = "{http://schemas.microsoft.com/office/word/2012/wordml}"
COMMENTS_EXTENDED = "http://schemas.microsoft.com/office/2011/relationships/commentsExtended"


def _resolved(document, comments: dict) -> set[str]:
    """The ids of the comments marked resolved, and of the replies to them.
    Word keeps the mark apart from the comment, in the commentsExtended part
    ([MS-DOCX] CT_CommentEx): w15:done on the entry whose w15:paraId is that
    of the comment's last paragraph (w14:paraId), w15:paraIdParent naming
    the comment it replies to. A document without that part has none."""
    part = next(
        (r.target_part for r in document.part.rels.values() if r.reltype == COMMENTS_EXTENDED),
        None,
    )
    if part is None:
        return set()
    done, parent = set(), {}
    for entry in parse_xml(part.blob).iter(f"{W15}commentEx"):
        pid = entry.get(f"{W15}paraId")
        if entry.get(f"{W15}done") in ("1", "true", "on"):
            done.add(pid)
        if entry.get(f"{W15}paraIdParent"):
            parent[pid] = entry.get(f"{W15}paraIdParent")
    resolved = set()
    for cid, c in comments.items():
        paragraphs = c._comment_elm.findall(qn("w:p"))
        pid = paragraphs[-1].get(f"{W14}paraId") if paragraphs else None
        # up the thread: a reply to a resolved comment is resolved with it
        if any(p in done for p in lineage(pid, parent.get)):
            resolved.add(cid)
    return resolved


def read_docx(data: bytes, changes: str = "accept-all") -> Document:
    """A Word document as prosediff reads it (prosediff.document), its
    tracked changes settled ("accept-all", "reject-all") or kept as markup ("show"),
    its comments kept, each paragraph with the language it is marked with."""
    check_changes(changes)
    try:
        document = docx.Document(BytesIO(data))
    except (PackageNotFoundError, KeyError, ValueError) as e:
        raise WordError(str(e) or type(e).__name__) from None
    except Exception as e:  # a zip that is not a Word package, broken XML
        raise WordError(f"{type(e).__name__}: {e}") from None
    reader = Reader(document, changes=changes, languages=WordLanguages(data))
    try:
        reader.comments = {str(c.comment_id): c for c in document.comments}
    except (KeyError, ValueError):
        reader.comments = {}
    reader.resolved_comments = _resolved(document, reader.comments)
    reader.notes = _notes(document)
    blocks = reader.body()
    notes = reader.note_blocks()
    return Document(blocks, notes, most_letters(reader.letters))
