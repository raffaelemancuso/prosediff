# The HTML report

[Back to the README](../README.md).

## What it shows

- **Header**: the title and repository path, a line for each side (hash or
  file name, subject, author, date, or the path outside git) and, for
  commits, the 50 newest commits in between.
- **AI checks** (with `--assess`): one chip in the top bar with each check's
  verdict, opening a drawer with a tab per check: the assessment (what
  changed, the improvements, the problems to fix), AI writing, the new
  citations. Each check's marks are in the text, their cards naming the
  check; **Problems > Show > Check** shows one check's only. See
  [AI assessment](ai_assessment.md).
- **Summary line**: the counts of changes (in paragraphs or sentences for
  prose, lines for other text, "lines and paragraphs" when both are
  compared) and, for prose, the view as an
  icon: a block of lines for the paragraph view, a line ending in a full
  stop for the sentence view (the icons of the View menu). With
  `--split both` the other view's icon is a button that switches to it
  (`s`); hovering either names the view.
- **Settings line**, under it: the options of the run that change what
  the report shows, e.g. "tracked changes accepted · resolved comments
  left out · 0 unchanged paragraphs around each change · moved passages
  looked for". Tracked changes are named only when a Word or OpenDocument
  file is compared, resolved comments also for a PDF; "whitespace
  ignored" only with `--ignore-whitespace`.
- **File list** (several files): each file's counts, linked to its table.
- **Switches**, icons at the end of the line of counts, each
  pressed while what it says holds, named by its help on hover: **All
  files open** (several files) opens or closes every file's table;
  **Unchanged lines** opens or closes every fold of unchanged lines at
  once; **Link changes** brings out, or folds back, the unchanged
  paragraphs whose only change is links added or taken off (e.g.
  citations linked to Zotero). Those paragraphs stay folded by default,
  even with **Formatting changes** on, which brings out the paragraphs
  with any other formatting change.
- **File tables**: old beside new, collapsible, the header sticking under
  the top bar (▾ open, ▸ closed). Long lines wrap. Unchanged lines beyond
  the context fold into a "▸ show N unchanged lines" bar, which opens and
  closes them again. Before each change a bar names the headings it is
  under, "3. Methods › 3.1. Data": a document's Heading styles, Markdown's
  `#`s, Typst's `=`s, LaTeX's `\section` and the like, of the new version,
  or of the old one for text removed; numbered when the headings are
  (**Heading numbers**). While the unchanged lines just above a change
  are open, its heading bar is hidden: those lines show where it is.
  A click on a line's number folds that line to one line, cut short with
  "…"; another click, on either side's number, opens it again.
- **Links to the files**: a file's name, in its header and over each
  side, opens the file, and each heading of a change's heading bar opens
  it at that heading, the old side's read-only (a backup, not to edit by
  mistake). A Word document opens in Word, the one running or a new one,
  scrolled to the heading and with it selected; an OpenDocument text in
  the program that opens it, at its start; any other text file in VS Code,
  at the heading's line in the file as it is on disk. Word and
  OpenDocument files open through a `prosediff:` link, which prosediff
  registers for the user on Windows the first time it writes a report
  with one (`--register-links` does it by hand); in git, the file opened
  is the working tree's.
- **Changed words** are highlighted; a word changed into a similar one
  ("repeat" to "repeated") only in its changed letters.
- **Images** (PNG, JPEG, GIF, WebP, BMP, up to 5 MB) are shown side by
  side. Other binary files are only listed.
- **Columns** resize by dragging the line between them or the margin's
  edge; a double-click restores the default.

## Comments and problems

The margin holds a card for each comment and each problem the AI marked,
beside its paragraph; a file with no card has no margin, its two versions
taking the width. A comment's card gives its status (new or removed),
author, date and formatted text; a problem's card, what is wrong and the
fix proposed. A paragraph with a card is never folded away. Comments
marked resolved in Word or LibreOffice, and their replies, have no card
and no marker: by default they are left out of the report, and the AI is
never sent them
(`--no-skip-resolved` keeps them; see [How it works](how_it_works.md)).

In the text, a comment is a 💬 balloon, green with + when added, red with −
when removed; a problem is a numbered ⚠ badge. Clicking a card or its mark
pins it, highlighting its words until it is clicked again or Esc is pressed.
On a narrow window, and in one column, the cards sit under their paragraph.

## Moved text

A removed line that reappears elsewhere (at least 20 non-space characters)
is shown in its own colour, with "moved to line N" or "moved from line N".
It may be edited on the way: at least 70% alike by default, 55% sentence by
sentence, its words compared in any order, its edits highlighted. Hovering
its number says where it went and whether it was edited.

A passage of at least four words moved within or between paragraphs is
tinted the same way and counted as moved, not as words removed and added.
Moved passages are always found but shown only with the "Moved passages"
switch (`v`), off by default; then each is removed in one place and added
in the other. See [Moved text](moves.md).

**Hide moved** (`o`, the crossed-out arrows in the top bar), off by
default, leaves out the paragraphs and lines only moved: their words and
formatting unchanged, no comment or problem on them. Moves with edits stay,
and the ◀ ▶ of the changes step over what is hidden. What stood around
those moves only goes too: the unchanged lines and heading bars between
two folds, the second fold joined to the first, which then counts and
opens the unchanged lines of both. The switch shows only when the report
has such a move.

## Top bar and keys

The top bar stays in view; hovering an item shows its key. The browser
remembers the views, the spacing and the column widths. On it: the title,
the AI's verdicts, the ◀ ▶ of the changes (± and their count), the
comments (💬 and their
count) and the problems (⚠), then, as icons named by their help,
**Problems** (a funnel: which are shown, and the fixes all at once),
**Hide moved**, **Margin**, **Review**, **View** (an eye: how the
comparison is shown) and **Save** (a download arrow: the documents to
download and the report itself).

**Save > Report as HTML** saves a copy of the report, an HTML file of its
own to keep or send: downloaded from a browser, saved where a dialog says
in prosediff's window. The choices made in the report
(in the download, resolved, fixes undone) are written into the copy, which
opens with them wherever no choices of its own were kept.

| Key | Action | Default |
|---|---|---|
| `n`, `p` | Next, previous change | |
| `c`, Shift+`c` | Next, previous comment | |
| `a`, Shift+`a` | Next, previous AI problem | |
| `r` | Review mode | off |
| `j`, `k` | Next, previous item in review mode | |
| `s` | Paragraph or sentence view (`--split both`; View menu) | |
| `l` | Lines joining each move's two places (View menu) | off |
| `v` | Moved passages (View menu) | off |
| `o` | Hide moved: paragraphs and lines only moved left out | off |
| `u` | One column, old above new (View menu) | off |
| `g` | Margin | shown |
| `h` | Change highlights (View menu) | on |
| `f` | Formatted text (View menu) | on |
| `#` | Heading numbers, 1., 1.1., 2., counted over the whole file; none where most headings write their own (View menu) | on |
| `m` | Formatting changes (View menu) | on |
| `[`, `]` | Less, more space between paragraphs | |
| Ctrl+`+`, Ctrl+`−`, Ctrl+`0`, Ctrl+wheel | Zoom in, out, back to 100% (View menu, in prosediff's window; a browser zooms with its own keys) | 100% |
| Esc | Unpin a comment or problem | |

- **Review mode** lists the assessment, changes, comments and problems on
  the left, and shows only the chosen item's paragraph, with **Previous**
  and **Next**. **Problems ↓** at the top of the list jumps to the
  problems; dragging the list's right edge widens or narrows it
  (remembered; a double-click puts it back).
- **The documents to download:** each an item of the **Save** menu
  (**⤓ Tracked changes**, **⤓ With AI fixes**), saved at once; its
  tooltip says how many of the problems it holds.
- **Which problems go into them:** each problem's card has two boxes:
  **In the download**, unticked, leaves the problem's comment out of the
  Word or OpenDocument file and rejects its fix; **Resolved** marks its
  comment resolved in the file (Word's Resolve, LibreOffice's Resolved),
  greyed out while the problem is left out. **In the download** is also
  on the problem's line in Review mode's list.
  **✓ Resolve fixes applied**, in the **Problems** menu, marks resolved the comments
  of the problems whose fix the version with the AI's fixes holds.
  **↶ Undo all fixes**, there too, undoes every fix at once, as each card's **Undo
  fix** does; with none left made, it becomes **↷ Redo all fixes**.
- **Problems > Show** shows only the problems that come with a fix
  (the passage rewritten) or without, and, when there are documents to
  download, those in the download or left out of it, resolved or not: the
  others lose their card and their
  badge and leave Review's list, and the problems' ◀ ▶ skip them. A
  problem that stops matching, a box clicked, goes at once.
- **A problem that comes with a fix** (the AI rewrote the passage) has a
  **Fix** tag on its card and the words it puts in (**Fix:** "…").
  **↶ Undo fix** undoes it: the documents to download leave the fix out, its comment kept and saying it was undone;
  **↷ Redo fix** makes it again.
- **These choices are kept** (In the download, Resolved, a fix undone):
  in prosediff's window, in the project open (see
  [Projects](window.md#projects)); in a browser, by the browser, for
  that report, shown again when it is opened again. A problem is known by
  its words and what is wrong, so a report made again from the same
  answers finds its choices.
- **Highlights off** removes the colour of changed words and lines; the
  gutters stay tinted and signed.
- **Formatted** hides Markdown syntax and shows emphasis, headings, links
  and a document's bold, italic and the like, in a proportional font.
- **Formatting changes** marks in amber the words of a Word or OpenDocument
  file whose formatting alone changed, with what changed on hover. Each
  unchanged line with such a change comes out of its fold alone; the rest
  of the fold stays closed.
- **Spacing** (− and +, an ARIA spinbutton) applies to Markdown and Word
  documents.

## Language and hyphenation

Prose in Markdown and Word documents is hyphenated for its language: the
one given with `--language`, else the one the document marks, else one
guessed from the text. [pyphen](https://pypi.org/project/Pyphen/) places
soft hyphens, so every browser breaks words alike. A flag shows the
language, in the file header or before a paragraph in another language; its
tooltip says how the language was found. The flags are inline SVGs from
[flag-icons](https://github.com/lipis/flag-icons) (MIT), since Windows has
no flag emoji.

## Printing

Printing, or saving as PDF, opens every file, drops the toolbar and keeps
the light colours, even in dark mode. Paragraphs break across pages without
leaving a lone line, and the gutters narrow to fit a portrait page. The
assessment comes first, each card is printed whole, and where moved text
went is written out. Column headings repeat on every page, folded lines
print as "⋯ N unchanged lines", and the view's icon prints as its name,
"Paragraph view" or "Sentence view".

## Accessibility

Changes are also marked without colour, by a sign in the gutter (`−`
removed, `+` added, `~` changed, `→` `←` moved), and each changed row tells
screen readers what it is. The report follows the browser's light or dark
mode and needs no network: CSS, JavaScript and images are inline.
