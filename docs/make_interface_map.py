"""Remake the README's map of the interface, "Interface: names of the
elements": the window and the HTML report photographed with every element
numbered, and the tables that name them, written into the README.

    uv run python docs/make_interface_map.py

The demo is make_screenshots.py's (the short text on free fall, its
revision, authors and comments), the AI's assessment the one kept in
screenshot_assessment.json: no AI is asked. Playwright's Chromium takes the
pictures headless (uv run playwright install chromium, once), so no window
opens. An element not found stops it: the template has changed, and the
marks below must follow it.
"""

import json
import re
import sys
import tempfile
from pathlib import Path
from typing import NamedTuple

from make_screenshots import CACHE, SHOWN_PATH, demo_key, demo_repo, shoot_window
from playwright.sync_api import Page, sync_playwright

from prosediff import Options, compare, render
from prosediff.assess import Annotation, Assessment

DOCS = Path(__file__).parent
README = DOCS.parent / "README.md"
RAW = "https://raw.githubusercontent.com/raffaelemancuso/prosediff/master/docs/"
BEGIN, END = "<!-- interface map: begin -->", "<!-- interface map: end -->"
COLOUR = "#d6336c"  # unlike any colour of the report's
GUTTER = "body { padding-left: 34px !important; }"  # room on the left for numbers
# room between the window's columns of checks for their numbers
CHECK_GAP = ".check-grid { column-gap: 44px !important; }"


class Mark(NamedTuple):
    """An element numbered in a picture: its name, what it does, how the
    code knows it. Where it is: the nth visible match of a CSS selector
    (among those holding text, when given); boxed around its contents
    (tight) or its whole box. Its number's place: t, b, l, r, tl, tr of the
    box, moved by dx, dy pixels, then joined to it by a line."""

    name: str
    what: str
    code: str
    sel: str
    at: str = "tl"
    nth: int = 0
    dx: int = 0
    dy: int = 0
    text: str = ""
    tight: bool = True


def switch(field: str) -> str:
    return f'label.switch:has(input[data-field="{field}"])'


def card(id_: str) -> str:
    return f'section[data-id="card:{id_}"] > h2'


# fmt: off
WINDOW = [
    Mark("Menu bar", "File: open and save a project (`.prosediff`); Options: save the options for next time, or reset them.", "nav.menubar", "nav.menubar", "r"),
    Mark("Mode tabs", "What to compare: two versions in a git repository, two files, two folders, one file reviewed by the AI, or a report rebuilt from the AI's saved answers. The Versions card shows the fields of the mode chosen.", ".modes", ".seg.modes", "r"),
    Mark("Versions card", "What is compared.", "card:source", card("source"), "l"),
    Mark("Repository", "The git repository, or a folder in it.", "#f-repo", "#f-repo"),
    Mark("Choose button", "Chooses the repository in a dialog; in the Files and Folders modes each field has one, and a button swaps the two.", 'data-act="pick"', '[data-act="pick"][data-arg="repo"]', "tr"),
    Mark("Base (older)", "The older version: a commit from the list, or any ref git knows (HEAD~15, a tag).", "#f-base", ".combo:has(#f-base)"),
    Mark("Target (newer)", "The newer version: the working tree, the index, a commit or a ref.", "#f-target", ".combo:has(#f-target)"),
    Mark("Only these paths", "Files or folders of the repository to compare, separated by `;`.", "#f-paths", "#f-paths"),
    Mark("Include untracked files", "Compares the files git does not track yet too.", "untracked", switch("untracked"), "l"),
    Mark("Comparison card", "The options that change what is found.", "card:compared", card("compared"), "l"),
    Mark("Tracked changes", "Word and OpenDocument tracked changes: accepted, rejected or shown.", "#f-docx", "#f-docx"),
    Mark("Language", "The language that splits sentences and hyphenates lines.", "#f-language", ".combo:has(#f-language)"),
    Mark("Compare by", "Paragraphs, sentences, or both: a report that switches between the two views.", "row:split", '.seg[data-id="row:split"]', "r"),
    Mark("Comments", "Comments shown as markers, as text, or left out.", "#f-comments", "#f-comments"),
    Mark("Ignore whitespace", "Lines that differ only in spacing count as the same.", "ignore_whitespace", switch("ignore_whitespace"), "l"),
    Mark("Skip resolved comments", "Leaves out the comments marked resolved, and their replies.", "skip_resolved", switch("skip_resolved"), "l"),
    Mark("Output card", "What is written, and where.", "card:output", card("output"), "l"),
    Mark("Format", "HTML report, unified diff, word diff, or a copy of the new Word or OpenDocument file with the changes tracked.", "row:format", '.seg[data-id="row:format"]', "r"),
    Mark("Save to", "Where the output is written; empty, next to the new file.", "#f-output", "#f-output"),
    Mark("Save button", "Chooses where to save it.", 'data-act="pick_output"', '[data-act="pick_output"]', "t"),
    Mark("Open when done", "Opens the report once it is written.", "open_page", switch("open_page"), "t"),
    Mark("AI assessment card", "The AI that assesses the changes, and what it is asked.", "card:ai", card("ai"), "l"),
    Mark("AI", "None, or the AI that assesses: Claude Code, Codex, Ollama, an API model.", "#f-ai", ".combo:has(#f-ai)"),
    Mark("Model", "The model, among those the AI reports.", "#f-model", ".combo:has(#f-model)"),
    Mark("Effort", "How hard the model thinks.", "#f-effort", ".combo:has(#f-effort)"),
    Mark("Reads", "What the AI is sent: the changes and the whole new version, or the changes only.", "row:reads", '.seg[data-id="row:reads"]', "r"),
    Mark("Instructions", "Your own instructions, added to the prompt.", "#f-instructions", "#f-instructions"),
    Mark("Pencil button", "Writes the instructions in a large box, beside prosediff's own prompt.", "write_instructions", '[data-id="write_instructions"]', "t"),
    Mark("Folder button", "Reads the instructions from a text file.", "pick_instructions", '[data-id="pick_instructions"]', "tr"),
    Mark("Author", "The author of the AI's comments and tracked changes in the documents to download.", "#f-author", "#f-author"),
    Mark("Other files", "Also sends the AI other files to draw on: guidelines, a review, a cited paper.", "label.switch.label", 'section[data-id="card:ai"] label.switch.label', "tl"),
    Mark("Files button", "The list of those files, to add and remove them.", "edit_files", '[data-id="edit_files"]', "tr"),
    Mark("General assessment", "The AI's assessment of the changes as a whole: a verdict, what changed, the problems.", "assess_general", switch("assess_general"), "l"),
    Mark("AI writing", "Also asks whether the text added reads as written by an AI.", "assess_ai_writing", switch("assess_ai_writing"), "l"),
    Mark("New citations", "Also checks the citations the changes added.", "assess_citations", switch("assess_citations"), "l"),
    Mark("Mark problems in the text", "Each problem marked in the text, with the fix proposed.", "assess_annotate", switch("assess_annotate"), "l"),
    Mark("Mark AI-written passages", "Each passage that reads as written by an AI marked in the text.", "assess_mark_ai_writing", switch("assess_mark_ai_writing"), "l"),
    Mark("Preview before sending", "Opens the report without the assessment first, then asks whether to send it.", "assess_preview", switch("assess_preview"), "l"),
    Mark("Allow text edits", "Lets the AI's fixes reword the text.", "assess_edits", switch("assess_edits"), "l"),
    Mark("Documents to download", "Puts in the report the Word or OpenDocument files with the AI's comments and fixes.", "assess_documents", switch("assess_documents"), "l"),
    Mark("Save AI prompt", "Puts in the report the exact text the AI was sent.", "assess_save_prompt", switch("assess_save_prompt"), "l"),
    Mark("Status line", "What the window is doing; here, the commits listed.", ".status", "footer .bar .status", "r"),
    Mark("Advanced settings", "Opens the settings few change: context lines, alignment, moved text, encoding, AI timeout.", 'data-dialog="advanced"', 'footer [data-dialog="advanced"]', "l"),
    Mark("Compare button", "Runs the comparison (Ctrl+Enter); Review in the One file mode.", "#run", "#run", "t"),
]
WINDOW_NOTE = (
    "Not in the picture: the **Progress log** (`#progress`), under the cards while a comparison "
    "runs; the **preview bar** (`#preview`), which asks whether to send the changes to the AI; "
    "the dialogs **Advanced settings** (`#advanced`), **Files to send the AI** (`#files`) and "
    "**Instructions for the AI** (`#instructions`)."
)

REPORT = [
    Mark("Title", "The two versions compared, base → target.", ".bar-title", ".toolbar .bar-title", "b"),
    Mark("Verdict chip", "The AI's verdict on each check; opens the AI checks drawer (`#assessment`).", ".verdict-button", ".verdict-button", "b"),
    Mark("Change navigation", "◀ ▶ the previous and next change (`p`, `n`), and how many there are.", ".group", ".toolbar .group", "b"),
    Mark("Comment navigation", "The previous and next comment (Shift+`c`, `c`).", ".comment-nav", ".comment-nav", "b"),
    Mark("Problem navigation", "The previous and next problem the AI marked (Shift+`a`, `a`).", ".ai-nav", ".ai-nav", "b"),
    Mark("Problems menu", "Which problems are shown (see the menus below).", ".filter-button", ".filter-button", "b"),
    Mark("Margin button", "Shows or hides the margin of cards (`g`).", ".margin-button", ".margin-button", "b"),
    Mark("Review button", "Review mode (`r`), pictured below.", ".review-button", ".review-button", "b"),
    Mark("View menu", "How the comparison is shown (see the menus below).", "#view-menu", '[aria-controls="view-menu"]', "b"),
    Mark("Save menu", "The report saved as an HTML file; the documents with the AI's fixes.", ".save-button", ".save-button", "b"),
    Mark("Report title", "The repository or folder compared, and its path.", "header h1", "header h1", "l"),
    Mark("Revision lines", "Each side: hash or file name, subject, author and date.", ".revisions", ".revisions", "l"),
    Mark("Commits in between", "The commits between the two sides; click to fold or unfold.", "details.commits", "details.commits", "l"),
    Mark("View icon", "The view shown, paragraphs or sentences; the other icon switches to it (`s`).", ".view-switch", ".summary .view-switch", "l"),
    Mark("Summary line", "The counts of the changes.", ".summary .units", ".summary .units > span:not(.view-switch)", "r"),
    Mark("Settings line", "The options of the run that change what the report shows.", ".summary.settings", ".summary.settings", "l"),
    Mark("File bar", "The file, how it changed and its counts; click to fold or unfold its table.", "details.file > summary", "details.file > summary", "l", tight=False),
    Mark("File link", "The file's name: opens the file (Word, the OpenDocument program, VS Code).", "a.open", "details.file > summary a.open", "t"),
    Mark("Language flag", "The language the file is read in; hover to see how it was found.", ".flag", "details.file > summary .flag", "r"),
    Mark("Fold, closed", "Unchanged lines folded away: \"⋯ show N unchanged lines\" opens them.", "tbody.fold", "tbody.fold tr", "l", tight=False),
    Mark("Fold, open", "The unchanged lines shown; the bar closes them. The heading bar below hides while it is open.", "tbody.fold", "tbody.fold tr", "l", nth=1, tight=False),
    Mark("Heading bar", "The headings the change below is under (also called the path bar).", "tr.hunk", "tr.hunk", "l", tight=False),
    Mark("Heading link", "A heading in the heading bar: opens the file at that heading.", "tr.hunk a.open", "tr.hunk a.open", "r", nth=1),
    Mark("Line number", "The paragraph's number (the line's, in code), and the change's sign: `~` changed, `−` removed, `+` added, `→` `←` moved.", "td.no", "tr.replace td.no.l", "l"),
    Mark("Old side", "The base version.", "td.code.left", "tr.replace td.code.left", "l", tight=False),
    Mark("New side", "The target version.", "td.code.right", "tr.replace td.code.right", "l", tight=False),
    Mark("Removed words", "Words removed, in red.", "del", "td.code.left del", "l", text="grows"),
    Mark("Added words", "Words added, in green.", "ins", "td.code.right ins", "l", text="decreases", dx=-6),
    Mark("Changed letters", "In a word changed into a similar one, only its changed letters marked.", "ins.partial mark", "td.code.right ins.partial mark", "b", text="3"),
    Mark("Moved passage", "Words moved within or between paragraphs, tinted; hover for where they went. Shown with Moved passages on (`v`).", "span.moved", "td.code span.moved", "l"),
    Mark("Comment balloon", "A comment: green with + added, red with − removed; click to pin its card.", "span.comment", "td.code.right span.comment", "r"),
    Mark("Problem badge", "⚠ N: a problem the AI marked; click to pin it and its card.", ".ai-mark", "td.code .ai-mark", "t", text="3"),
    Mark("Problem card", "What is wrong and the fix proposed; click to pin it.", "article.card.problem", "article.card.problem", "tl", tight=False),
    Mark("Comment card", "A comment, new or removed: its author, date and text.", "article.comment-card", "article.comment-card", "tl", tight=False),
    Mark("Column edge", "Drag to resize the columns; double-click for their usual width.", ".col-resizer", ".col-resizer", "b"),
]

MENUS = [
    Mark("Fix", "The problems with a fix, those without, or both.", ".filter-fix", "#filter-menu .filter-fix", "l"),
    Mark("Compared by", "Paragraphs or Sentences: switches between the two views (`s`).", "data-split-switch", "#view-menu [data-split-switch]", "l", tight=False),
    Mark("Lines between moves", "A line joining each move's two places (`l`).", "movelinks", '#view-menu [data-toggle="movelinks"]', "l", tight=False),
    Mark("Moved passages", "Words moved within or between paragraphs shown as moved (`v`).", "passages", '#view-menu [data-toggle="passages"]', "l", tight=False),
    Mark("One column", "Old line above new line (`u`).", "unified", '#view-menu [data-toggle="unified"]', "l", tight=False),
    Mark("Formatted", "Markdown shown formatted instead of raw (`f`).", "formatted", '#view-menu [data-toggle="formatted"]', "l", tight=False),
    Mark("Heading numbers", "Headings numbered as an outline, 1., 1.1. (`#`).", "numbered", '#view-menu [data-toggle="numbered"]', "l", tight=False),
    Mark("Change highlights", "The colours of changed words and lines (`h`).", "highlights", '#view-menu [data-toggle="highlights"]', "l", tight=False),
    Mark("Formatting changes", "Text made bold, italic, ... marked (`m`).", "formats", '#view-menu [data-toggle="formats"]', "l", tight=False),
    Mark("Paragraph spacing", "Less or more space between paragraphs (`[`, `]`).", ".spacing", "#view-menu .spacing", "l", tight=False),
    Mark("Report as HTML", "Saves a copy of the report, with the choices made in it.", ".export-button", "#save-menu .export-button", "l", tight=False),
]
MENUS_NOTE = (
    "Not in the picture, as the demo compares a Markdown file: the Problems menu's **Check** "
    "filter (`.filter-check`), there when several checks marked problems; its **In the "
    "download** and **Resolved** filters and its resolve button (`.resolve-applied`), and the "
    "Save menu's documents with the AI's comments and fixes (`.ai-download`), all for Word and "
    "OpenDocument files; **Undo all fixes** (`.fixes-all`), once a fix is applied; the "
    "**Zoom** (`.zoom`), in prosediff's own window only. The **AI checks drawer** "
    "(`#assessment`), opened by the verdict chip, is pictured in [AI assessment](https://github.com/raffaelemancuso/prosediff/blob/master/docs/ai_assessment.md)."
)
# each menu: its panel, its button, how many of MENUS are in it
MENU_SPLIT = [("filter-menu", ".filter-button", 1), ("view-menu", '[aria-controls="view-menu"]', 9), ("save-menu", ".save-button", 1)]

SENTENCES = [
    Mark("View icon", "Here the sentence view; the other icon switches back to paragraphs (`s`).", ".view-switch", ".summary .view-switch", "l"),
    Mark("Sentence number", "Paragraph.sentence: 7.2 is the second sentence of paragraph 7.", "td.no", "tr.replace td.no.l", "l"),
    Mark("Moved from here", "A sentence moved elsewhere (`→`); hover for where it went, and whether it was edited.", "tr.moved-out", "tr.moved-out td.no.l", "l"),
    Mark("Moved to here", "The same sentence in its new place (`←`).", "tr.moved-in", "tr.moved-in td.no.r", "b"),
    Mark("Move line", "Joins a move's two places, with Lines between moves on (`l`).", "svg.move-links", "svg.move-links path", "l", tight=False),
]

REVIEW = [
    Mark("Review list", "Everything to go through: the AI's assessment, the changes, comments and problems; click one to go to it.", "#review-list", "#review-list", "tr", dx=-36, dy=36, tight=False),
    Mark("List edge", "Drag to widen or narrow the list; double-click for its usual width.", "#review-resizer", "#review-resizer", "r", tight=False),
    Mark("Review bar", "The item shown and where it is; ‹ Previous (`k`), Next › (`j`).", "#review-head", "#review-head", "b", tight=False),
    Mark("Item under review", "Shown alone, the rest of the report hidden until review mode is left (`r`, Esc).", "tr.replace", "tr.replace", "l", tight=False),
]
# fmt: on

PICTURES = [
    ("The window", "interface_window.png", WINDOW, WINDOW_NOTE),
    ("The report", "interface_report.png", REPORT, ""),
    ("The report's menus: Problems, View, Save", "interface_menus.png", MENUS, MENUS_NOTE),
    ("The sentence view", "interface_sentences.png", SENTENCES, ""),
    ("Review mode", "interface_review.png", REVIEW, ""),
]

# Draws each mark's box and number over the page, in a layer of its own;
# returns the marks it could not place.
OVERLAY = """([marks, colour]) => {
  const layer = document.createElement("div");
  layer.style.cssText = "position:absolute;left:0;top:0;z-index:2147483647;pointer-events:none";
  const lines = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  lines.style.cssText = "position:absolute;left:0;top:0;overflow:visible";
  lines.setAttribute("width", 1);
  lines.setAttribute("height", 1);
  layer.append(lines);
  document.body.append(layer);
  const missing = [];
  marks.forEach(([n, sel, at, nth, dx, dy, text, tight]) => {
    const el = [...document.querySelectorAll(sel)]
      .filter(e => e.checkVisibility() && e.textContent.replaceAll("\\u00ad", "").includes(text))[nth];
    let r = el && el.getBoundingClientRect();
    if (el && tight) {
      const range = document.createRange();
      range.selectNodeContents(el);
      const t = range.getBoundingClientRect();
      if (t.width && t.height) r = t;
    }
    if (!r || !r.width || !r.height) { missing.push(n + " " + sel + " " + text); return; }
    const x = r.left + scrollX, y = r.top + scrollY, w = r.width, h = r.height, s = 20, g = 3;
    const box = document.createElement("div");
    box.style.cssText = `position:absolute;left:${x - g}px;top:${y - g}px;`
      + `width:${w + 2 * g}px;height:${h + 2 * g}px;border:2px solid ${colour};`
      + "border-radius:4px;box-sizing:border-box";
    let [bx, by] = {
      tl: [x - s + 2, y - s + 2], tr: [x + w - 2, y - s + 2],
      t: [x + w / 2 - s / 2, y - s - g], b: [x + w / 2 - s / 2, y + h + g],
      l: [x - s - g - 2, y + h / 2 - s / 2], r: [x + w + g + 2, y + h / 2 - s / 2],
    }[at];
    bx += dx;
    by += dy;
    const cx = bx + s / 2, cy = by + s / 2;
    // moved away from the box: a line from the number to the box's nearest point
    const px = Math.min(Math.max(cx, x - g), x + w + g), py = Math.min(Math.max(cy, y - g), y + h + g);
    if ((dx || dy) && Math.hypot(cx - px, cy - py) > s / 2) {
      const line = document.createElementNS("http://www.w3.org/2000/svg", "line");
      [["x1", cx], ["y1", cy], ["x2", px], ["y2", py], ["stroke", colour], ["stroke-width", 2]]
        .forEach(([k, v]) => line.setAttribute(k, v));
      lines.append(line);
    }
    const badge = document.createElement("div");
    badge.textContent = n;
    badge.style.cssText = `position:absolute;left:${bx}px;top:${by}px;`
      + `min-width:${s}px;height:${s}px;padding:0 4px;box-sizing:border-box;`
      + `border-radius:${s / 2}px;background:${colour};color:#fff;text-align:center;`
      + `font:bold 12px/${s}px system-ui,sans-serif;box-shadow:0 0 0 2px #fff`;
    layer.append(box, badge);
  });
  return missing;
}"""


def mark(page: Page, marks: list[Mark], first: int = 1) -> None:
    """Numbers the marks on the page, from first; stops if one is not found."""
    args = [
        [first + i, m.sel, m.at, m.nth, m.dx, m.dy, m.text, m.tight] for i, m in enumerate(marks)
    ]
    missing = page.evaluate(OVERLAY, [args, COLOUR])
    if missing:
        sys.exit("not found, the template changed: " + "; ".join(missing))


def prepare_window(page: Page) -> None:
    page.add_style_tag(content=CHECK_GAP)
    mark(page, WINDOW)


def demo_report(repo: Path) -> str:
    """The demo's report, both views in it, with the AI's kept assessment and
    the demo's place shown as SHOWN_PATH (its links still to the demo's
    files, which they need to exist)."""
    kept = json.loads(CACHE.read_text(encoding="utf-8"))
    if kept.get("demo") != demo_key("claude"):
        sys.exit(f"{CACHE.name} is not of this demo: run make_screenshots.py --assess claude")
    a = kept["assessment"]
    a["annotations"] = [Annotation(**n) for n in a["annotations"]]
    c = compare(repo, "HEAD~1", "HEAD")
    alt = compare(repo, "HEAD~1", "HEAD", Options(by_sentence=True))
    html = render(c, align="justify", sentences=alt, assessment=Assessment(**a))
    return html.replace(c.location, SHOWN_PATH)


def open_report(browser, page_file: Path, scale: float = 1.25) -> Page:
    """The report, moved passages shown, a gutter on its left."""
    page = browser.new_page(viewport={"width": 1280, "height": 900}, device_scale_factor=scale)
    page.goto(page_file.as_uri())
    page.add_style_tag(content=GUTTER)
    page.keyboard.press("v")
    return page


def shoot_report(browser, page_file: Path, out: Path) -> None:
    """The report in the paragraph view, a fold closed and one open."""
    page = open_report(browser, page_file)
    page.locator("button.expand:visible").nth(1).click()
    height = page.evaluate("document.documentElement.scrollHeight")
    page.set_viewport_size({"width": 1280, "height": height})
    mark(page, REPORT)
    page.screenshot(path=str(out))
    page.close()


def shoot_menus(browser, page_file: Path, out: Path, tmp: Path) -> None:
    """The three menus open, a picture each, then side by side in one."""
    shots, first, scale = [], 1, 1.6
    for menu, button, count in MENU_SPLIT:
        page = open_report(browser, page_file, scale)
        page.locator(button).click()
        mark(page, MENUS[first - 1 : first - 1 + count], first)
        first += count
        panel = page.locator(f"#{menu}").bounding_box()
        left = min(panel["x"], page.locator(button).bounding_box()["x"]) - 36
        width = panel["x"] + panel["width"] + 14 - left
        shot = tmp / f"{menu}.png"
        page.screenshot(
            path=str(shot),
            clip={"x": left, "y": 0, "width": width, "height": panel["y"] + panel["height"] + 14},
        )
        shots.append((shot, width))
        page.close()
    sheet = tmp / "menus.html"
    images = "".join(f'<img src="{s.as_uri()}" width="{w}">' for s, w in shots)
    sheet.write_text(
        "<body style='margin:0;padding:16px;display:flex;gap:28px;align-items:flex-start'>"
        f"<style>img {{ border: 1px solid #ccc }}</style>{images}</body>",
        encoding="utf-8",
    )
    page = browser.new_page(viewport={"width": 400, "height": 300}, device_scale_factor=scale)
    page.goto(sheet.as_uri())
    width, height = page.evaluate("[document.body.scrollWidth, document.body.scrollHeight]")
    page.set_viewport_size({"width": width, "height": height})
    page.screenshot(path=str(out))
    page.close()


def shoot_sentences(browser, page_file: Path, out: Path) -> None:
    """The sentence view, lines between moves on, down to the moved sentence."""
    page = open_report(browser, page_file)
    page.keyboard.press("s")
    page.keyboard.press("l")
    height = page.evaluate("document.documentElement.scrollHeight")
    page.set_viewport_size({"width": 1280, "height": height})
    bottom = page.locator("tr.moved-in:visible").first.bounding_box()
    mark(page, SENTENCES)
    page.screenshot(
        path=str(out),
        clip={"x": 0, "y": 0, "width": 1280, "height": bottom["y"] + bottom["height"] + 30},
    )
    page.close()


def shoot_review(browser, page_file: Path, out: Path) -> None:
    """Review mode on, in the sentence view, at its first change."""
    page = open_report(browser, page_file)
    page.keyboard.press("s")
    page.keyboard.press("r")
    page.set_viewport_size({"width": 1280, "height": 620})
    mark(page, REVIEW)
    page.screenshot(path=str(out))
    page.close()


def readme_section() -> str:
    """The README's section: each picture and its table."""
    lines = [
        BEGIN,
        "## Interface: names of the elements",
        "",
        "The window and the HTML report, each element numbered, to name it when",
        "asking for a change. The last column is how the code knows it, in",
        "`src/prosediff/templates/window.html.j2` and `report.html.j2`: an id, a",
        "class, a field (`data-field`) or a card (`data-id`). The pictures and",
        "these tables are made by `docs/make_interface_map.py`.",
    ]
    for title, png, marks, note in PICTURES:
        lines += ["", f"### {title}", "", f"![{title}, its elements numbered]({RAW}{png})", ""]
        lines += ["| # | Name | What it does | In the code |", "|---|---|---|---|"]
        lines += [
            f"| {i} | {m.name} | {m.what} | `{m.code}` |" for i, m in enumerate(marks, start=1)
        ]
        if note:
            lines += ["", note]
    return "\n".join([*lines, END])


def write_readme() -> None:
    text = README.read_text(encoding="utf-8")
    section = readme_section()
    if BEGIN in text:
        text = re.sub(
            re.escape(BEGIN) + ".*?" + re.escape(END), lambda _: section, text, flags=re.S
        )
    else:
        text = text.replace("\n## Documentation\n", f"\n{section}\n\n## Documentation\n", 1)
    README.write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    written = [DOCS / png for _, png, _, _ in PICTURES]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        repo, _ = demo_repo(tmp / "physics")
        shoot_window(repo, written[0], scale=1.6, width=1100, prepare=prepare_window)
        page_file = tmp / "page.html"
        page_file.write_text(demo_report(repo), encoding="utf-8")
        with sync_playwright() as p:
            browser = p.chromium.launch()
            shoot_report(browser, page_file, written[1])
            shoot_menus(browser, page_file, written[2], tmp)
            shoot_sentences(browser, page_file, written[3])
            shoot_review(browser, page_file, written[4])
            browser.close()
    write_readme()
    print("written:", *written, README)
