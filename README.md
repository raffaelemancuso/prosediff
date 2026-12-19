<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/raffaelemancuso/prosediff/master/docs/logo_wordmark_dark.svg">
  <img src="https://raw.githubusercontent.com/raffaelemancuso/prosediff/master/docs/logo_wordmark.svg" alt="prosediff logo: a pilcrow with a red stem and a green stem, the old and new versions of a paragraph side by side" width="292" height="64">
</picture>

# prosediff

[![PyPI](https://img.shields.io/pypi/v/prosediff)](https://pypi.org/project/prosediff/)
[![Python](https://img.shields.io/pypi/pyversions/prosediff)](https://pypi.org/project/prosediff/)
[![Tests](https://github.com/raffaelemancuso/prosediff/actions/workflows/tests.yml/badge.svg)](https://github.com/raffaelemancuso/prosediff/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/pypi/l/prosediff)](LICENSE)
[![Downloads](https://img.shields.io/pypi/dm/prosediff)](https://pypistats.org/packages/prosediff)
[![Stars](https://img.shields.io/github/stars/raffaelemancuso/prosediff)](https://github.com/raffaelemancuso/prosediff/stargazers)
[![Last commit](https://img.shields.io/github/last-commit/raffaelemancuso/prosediff)](https://github.com/raffaelemancuso/prosediff/commits/master)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![uv](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/uv/main/assets/badge/v0.json)](https://github.com/astral-sh/uv)

**See what changed between two drafts, and have an AI tell you whether the
revision is better: Word documents (.docx) first, OpenDocument (.odt) and
Markdown too.**

- **An AI reviews the revision**: Claude Code, ChatGPT through Codex, a
  local Ollama model (nothing leaves your computer) or any API model reads
  the changes and gives a verdict (*Improves*, *Mixed* or *Worsens*), what
  changed, what improved and what to fix.
- **It marks each problem in the text**: a numbered badge on the passage
  and a card in the margin saying what is wrong and the fix it proposes.
- **It hands you back the document**: the Word or LibreOffice file with the
  AI's comments, and its fixes as tracked changes to accept or reject one by
  one.
- **It can also check whether the new text reads as AI-written**, and the
  citations the changes added.
- **It finds moved paragraphs even when they were edited**: a paragraph,
  sentence or passage moved elsewhere is shown at both ends as a move, the
  words changed on the way highlighted, where code diffs see an unrelated
  deletion and insertion ([how](https://github.com/raffaelemancuso/prosediff/blob/master/docs/moves.md)).
- **It is a git diff tool for Word files**: after `prosediff --setup-git`,
  `git diff`, `git log -p` and `git show` print .docx and .odt files as
  text instead of "Binary files differ", and `git difftool -t prosediff`
  opens the side-by-side report ([git integration](https://github.com/raffaelemancuso/prosediff/blob/master/docs/cli.md#with-gits-own-commands)).

**What the AI reads.** Comparing two versions, the AI is sent prosediff's
own word diff between them (`[-removed-]`, `{+added+}`), computed from the
two texts and not from the files' Track Changes, and, by default, the whole
new version. Other files can go with it as
context, to draw on, not to assess (`--assess-file`, or the window's
**Other files** switch): a journal's guidelines, a reviewer's report, a
cited paper, as PDF, Word, OpenDocument, Markdown or text. Either way, a Word or
OpenDocument file is read with its tracked changes accepted, so the AI sees
the final text, not who changed what: `--docx-changes reject-all` reads the
text before them, and `--docx-changes show` keeps them in the text as
marked insertions and deletions, with author and date, for the AI to see
(in the window, **Tracked changes**). Comments marked resolved are never
sent unless `--no-skip-resolved`. The AI's answers are saved beside the
report (`NAME.ai.json`), and `--rebuild` (the window's **Rebuild** tab)
remakes the report from them without asking the AI again. Every HTML report
also keeps the run that made it, and `--rerun REPORT.html` compares the
files again as they are now, in its place.

Underneath is a diff made for prose, not code: a self-contained HTML report
of two versions side by side, each paragraph facing the one it came from,
changed words highlighted inside it. The versions are two Word or
OpenDocument documents, two Markdown or text files, two folders, or commits
of a git repository.

![An HTML report made by prosediff: the AI's verdict in the top bar; below, two versions of a short text on free fall side by side, the second a revision with errors in it, changed words highlighted, and beside them a margin of cards for the comments and the problems the AI marked, one of them pinned, its passage highlighted in the text](https://raw.githubusercontent.com/raffaelemancuso/prosediff/master/docs/screenshot_page.png)

## Why prosediff

- **Code diff tools** (`git diff`, GitHub, diff2html, Meld) show a Word
  document as a binary file and a paragraph as one long changed line.
  **Word's Compare Documents** gives a third Word file full of revision
  marks, and cannot compare folders, git history or Markdown.
- **prosediff reads Word and OpenDocument files directly**, whether or not
  Track Changes was on, and shows only the comments added or removed.
  Comments marked resolved in Word or LibreOffice, and their replies, are
  skipped by default: hidden from the report and never sent to the AI,
  (`--no-skip-resolved`, or the window's **Skip resolved comments**
  switch, keeps them).
- **It lines the versions up correctly**: an edited paragraph faces the one
  it came from, however rewritten; an inserted or split paragraph does not
  shift the ones below.
- **It can put tracked changes back**: from a draft and a version returned
  without them, it writes the returned document with each change a tracked
  change, to accept or reject in Word or LibreOffice.
- **The result is one HTML file**: no server, no network, no Word needed to
  read it; attach it to an e-mail, or print it.

## Install

```
uv tool install prosediff
```

This installs `prosediff-gui` (the window) and `prosediff` (the command line).
It needs Python 3.11 or later and [git](https://git-scm.com/) on `PATH` for
every comparison, files and folders included. The AI assessment is an
optional extra: `"prosediff[claude]"`, `"prosediff[codex]"` or
`"prosediff[models]"` (Ollama and API models).

## Usage

Run `prosediff-gui`, or double-click it (on Windows it opens no console).
In the window:

1. Choose what to compare: two **Files**, two **Folders**, two versions in a
   **Git repository**.
2. Optionally, pick an **AI** (Claude Code, Codex, Ollama or an API model),
   its model and effort.
3. Click **Compare** (Ctrl+Enter). The report opens in a window of its own,
   where the choices made of the AI's problems are kept in the project.

![The prosediff window: a git repository with base and target commits chosen from lists, the comparison options in one card, the output, and the AI assessment card with its AI, model and effort](https://raw.githubusercontent.com/raffaelemancuso/prosediff/master/docs/screenshot_window.png)

`prosediff-gui OLD.docx NEW.docx` opens the window with two files filled
in. Every option has a tooltip; [The window](https://github.com/raffaelemancuso/prosediff/blob/master/docs/window.md) describes them
all. Everything the window does is also on the command line, for scripts
and git: see [Command line](#command-line) below.

## Command line

`prosediff` does on the command line what the window does:

```
prosediff --files draft_v1.docx draft_v2.docx --open    # two files: the HTML report, opened
prosediff --folders submitted/ revised/                 # two folders, file by file
prosediff --git . HEAD~1 HEAD -o review.html            # the last commit of a git repository
prosediff --files draft_v1.docx draft_v2.docx -o redline.docx   # the new version, each change tracked
prosediff --files draft_v1.docx draft_v2.docx --assess claude --open   # with Claude Code's assessment
```

`--assess ollama/qwen3` has a local model assess the changes, nothing
leaving the computer; `--format diff` and `--format wdiff` write a unified
diff and a word diff in place of the HTML report.

### git diff for Word files

git compares a Word file as bytes, so `git diff` says only "Binary files
differ". Run once in a repository:

```
prosediff --setup-git
```

It changes only git's settings for that repository, never the files in it,
and prints each setting it makes:

- in `.git/config`, a diff driver, `diff.prosediff.textconv`, that runs
  `prosediff --to-markdown`: before comparing two versions of a document,
  git turns each into Markdown text, a paragraph a line, headings as `#`,
  comments in brackets;
- in `.git/info/attributes` (not committed, so nobody else's git is
  changed), the lines `*.docx diff=prosediff` and `*.odt diff=prosediff`,
  which give that driver the Word and OpenDocument files;
- in `.git/config`, a difftool, `difftool.prosediff.cmd`, that opens
  prosediff's HTML report of two versions.

The commits keep the documents as they are: only what git shows changes.
`prosediff --setup-git --global` does the same for every repository of the
user, in git's global settings and global attributes file. Running it again
changes nothing; `git config --unset diff.prosediff.textconv`, `git config
--unset difftool.prosediff.cmd` and deleting the two lines from the
attributes file undo it.

Then `git diff`, `git log -p` and `git show` print the changes of a Word or
OpenDocument file as they print those of code: a line diff, each changed
paragraph removed (`-`, red) and added again (`+`, green):

![A terminal running git diff HEAD~1 in a repository holding a Word document, free_fall.docx: the header of the diff, then the document as Markdown, unchanged lines plain, each changed paragraph twice, the old one in red after a minus sign, the new one in green after a plus sign](https://raw.githubusercontent.com/raffaelemancuso/prosediff/master/docs/screenshot_git_diff.png)

A paragraph is one long line, so a change of one word shows the whole
paragraph twice. `git diff --word-diff=color` marks the words changed
inside each paragraph instead, removed in red and added in green:

![The same comparison with git diff --word-diff=color HEAD~1: each paragraph printed once, its removed words in red and its added words in green](https://raw.githubusercontent.com/raffaelemancuso/prosediff/master/docs/screenshot_git_word_diff.png)

`git difftool -t prosediff` opens the HTML report of each changed file
instead, and `git difftool -d -t prosediff` one report for them all.
[Command line](https://github.com/raffaelemancuso/prosediff/blob/master/docs/cli.md)
lists every option.

<!-- interface map: begin -->
## Interface: names of the elements

The window and the HTML report, each element numbered, to name it when
asking for a change. The last column is how the code knows it, in
`src/prosediff/templates/window.html.j2` and `report.html.j2`: an id, a
class, a field (`data-field`) or a card (`data-id`). The pictures and
these tables are made by `docs/make_interface_map.py`.

### The window

![The window, its elements numbered](https://raw.githubusercontent.com/raffaelemancuso/prosediff/master/docs/interface_window.png)

| # | Name | What it does | In the code |
|---|---|---|---|
| 1 | Menu bar | File: open and save a project (`.prosediff`); Options: save the options for next time, or reset them. | `nav.menubar` |
| 2 | Mode tabs | What to compare: two versions in a git repository, two files, two folders, or a report rebuilt from the AI's saved answers. The Versions card shows the fields of the mode chosen. | `.modes` |
| 3 | Versions card | What is compared. | `card:source` |
| 4 | Repository | The git repository, or a folder in it. | `#f-repo` |
| 5 | Choose button | Chooses the repository in a dialog; in the Files and Folders modes each field has one, and a button swaps the two. | `data-act="pick"` |
| 6 | Base (older) | The older version: a commit from the list, or any ref git knows (HEAD~15, a tag). | `#f-base` |
| 7 | Target (newer) | The newer version: the working tree, the index, a commit or a ref. | `#f-target` |
| 8 | Only these paths | Files or folders of the repository to compare, separated by `;`. | `#f-paths` |
| 9 | Include untracked files | Compares the files git does not track yet too. | `untracked` |
| 10 | Comparison card | The options that change what is found. | `card:compared` |
| 11 | Tracked changes | Word and OpenDocument tracked changes: accepted, rejected or shown. | `#f-docx` |
| 12 | Language | The language that splits sentences and hyphenates lines. | `#f-language` |
| 13 | Compare by | Paragraphs, sentences, or both: a report that switches between the two views. | `row:split` |
| 14 | Comments | Comments shown as markers, as text, or left out. | `#f-comments` |
| 15 | Ignore whitespace | Lines that differ only in spacing count as the same. | `ignore_whitespace` |
| 16 | Skip resolved comments | Leaves out the comments marked resolved, and their replies. | `skip_resolved` |
| 17 | Output card | What is written, and where. | `card:output` |
| 18 | Format | HTML report, unified diff, word diff, or a copy of the new Word or OpenDocument file with the changes tracked. | `row:format` |
| 19 | Save to | Where the output is written; empty, next to the new file. | `#f-output` |
| 20 | Save button | Chooses where to save it. | `data-act="pick_output"` |
| 21 | Open when done | Opens the report once it is written. | `open_page` |
| 22 | AI assessment card | The AI that assesses the changes, and what it is asked. | `card:ai` |
| 23 | AI | None, or the AI that assesses: Claude Code, Codex, Ollama, an API model. | `#f-ai` |
| 24 | Model | The model, among those the AI reports. | `#f-model` |
| 25 | Effort | How hard the model thinks. | `#f-effort` |
| 26 | Reads | What the AI is sent: the changes and the whole new version, or the changes only. | `row:reads` |
| 27 | Instructions | Your own instructions, added to the prompt. | `#f-instructions` |
| 28 | Pencil button | Writes the instructions in a large box, beside prosediff's own prompt. | `write_instructions` |
| 29 | Folder button | Reads the instructions from a text file. | `pick_instructions` |
| 30 | Author | The author of the AI's comments and tracked changes in the documents to download. | `#f-author` |
| 31 | Other files | Also sends the AI other files to draw on: guidelines, a review, a cited paper. | `label.switch.label` |
| 32 | Files button | The list of those files, to add and remove them. | `edit_files` |
| 33 | General assessment | The AI's assessment of the changes as a whole: a verdict, what changed, the problems. | `assess_general` |
| 34 | AI writing | Also asks whether the text added reads as written by an AI. | `assess_ai_writing` |
| 35 | New citations | Also checks the citations the changes added. | `assess_citations` |
| 36 | Mark problems in the text | Each problem marked in the text, with the fix proposed. | `assess_annotate` |
| 37 | Mark AI-written passages | Each passage that reads as written by an AI marked in the text. | `assess_mark_ai_writing` |
| 38 | Preview before sending | Opens the report without the assessment first, then asks whether to send it. | `assess_preview` |
| 39 | Allow text edits | Lets the AI's fixes reword the text. | `assess_edits` |
| 40 | Documents to download | Puts in the report the Word or OpenDocument files with the AI's comments and fixes. | `assess_documents` |
| 41 | Save AI prompt | Puts in the report the exact text the AI was sent. | `assess_save_prompt` |
| 42 | Status line | What the window is doing; here, the commits listed. | `.status` |
| 43 | Advanced settings | Opens the settings few change: context lines, alignment, moved text, encoding, AI timeout. | `data-dialog="advanced"` |
| 44 | Compare button | Runs the comparison (Ctrl+Enter). | `#run` |

Not in the picture: the **Progress log** (`#progress`), under the cards while a comparison runs; the **preview bar** (`#preview`), which asks whether to send the changes to the AI; the dialogs **Advanced settings** (`#advanced`), **Files to send the AI** (`#files`) and **Instructions for the AI** (`#instructions`).

### The report

![The report, its elements numbered](https://raw.githubusercontent.com/raffaelemancuso/prosediff/master/docs/interface_report.png)

| # | Name | What it does | In the code |
|---|---|---|---|
| 1 | Title | The two versions compared, base → target. | `.bar-title` |
| 2 | Verdict chip | The AI's verdict on each check; opens the AI checks drawer (`#assessment`). | `.verdict-button` |
| 3 | Change navigation | ◀ ▶ the previous and next change (`p`, `n`), and how many there are. | `.group` |
| 4 | Comment navigation | The previous and next comment (Shift+`c`, `c`). | `.comment-nav` |
| 5 | Problem navigation | The previous and next problem the AI marked (Shift+`a`, `a`). | `.ai-nav` |
| 6 | Problems menu | Which problems are shown (see the menus below). | `.filter-button` |
| 7 | Margin button | Shows or hides the margin of cards (`g`). | `.margin-button` |
| 8 | Review button | Review mode (`r`), pictured below. | `.review-button` |
| 9 | View menu | How the comparison is shown (see the menus below). | `#view-menu` |
| 10 | Save menu | The report saved as an HTML file; the documents with the AI's fixes. | `.save-button` |
| 11 | Report title | The repository or folder compared, and its path. | `header h1` |
| 12 | Revision lines | Each side: hash or file name, subject, author and date. | `.revisions` |
| 13 | Commits in between | The commits between the two sides; click to fold or unfold. | `details.commits` |
| 14 | View icon | The view shown, paragraphs or sentences; the other icon switches to it (`s`). | `.view-switch` |
| 15 | Summary line | The counts of the changes. | `.summary .units` |
| 16 | Settings line | The options of the run that change what the report shows. | `.summary.settings` |
| 17 | File bar | The file, how it changed and its counts; click to fold or unfold its table. | `details.file > summary` |
| 18 | File link | The file's name: opens the file (Word, the OpenDocument program, VS Code). | `a.open` |
| 19 | Language flag | The language the file is read in; hover to see how it was found. | `.flag` |
| 20 | Fold, closed | Unchanged lines folded away: "⋯ show N unchanged lines" opens them. | `tbody.fold` |
| 21 | Fold, open | The unchanged lines shown; the bar closes them. The heading bar below hides while it is open. | `tbody.fold` |
| 22 | Heading bar | The headings the change below is under (also called the path bar). | `tr.hunk` |
| 23 | Heading link | A heading in the heading bar: opens the file at that heading. | `tr.hunk a.open` |
| 24 | Line number | The paragraph's number (the line's, in code), and the change's sign: `~` changed, `−` removed, `+` added, `→` `←` moved. | `td.no` |
| 25 | Old side | The base version. | `td.code.left` |
| 26 | New side | The target version. | `td.code.right` |
| 27 | Removed words | Words removed, in red. | `del` |
| 28 | Added words | Words added, in green. | `ins` |
| 29 | Changed letters | In a word changed into a similar one, only its changed letters marked. | `ins.partial mark` |
| 30 | Moved passage | Words moved within or between paragraphs, tinted; hover for where they went. Shown with Moved passages on (`v`). | `span.moved` |
| 31 | Comment balloon | A comment: green with + added, red with − removed; click to pin its card. | `span.comment` |
| 32 | Problem badge | ⚠ N: a problem the AI marked; click to pin it and its card. | `.ai-mark` |
| 33 | Problem card | What is wrong and the fix proposed; click to pin it. | `article.card.problem` |
| 34 | Comment card | A comment, new or removed: its author, date and text. | `article.comment-card` |
| 35 | Column edge | Drag to resize the columns; double-click for their usual width. | `.col-resizer` |

### The report's menus: Problems, View, Save

![The report's menus: Problems, View, Save, its elements numbered](https://raw.githubusercontent.com/raffaelemancuso/prosediff/master/docs/interface_menus.png)

| # | Name | What it does | In the code |
|---|---|---|---|
| 1 | Fix | The problems with a fix, those without, or both. | `.filter-fix` |
| 2 | Compared by | Paragraphs or Sentences: switches between the two views (`s`). | `data-split-switch` |
| 3 | Lines between moves | A line joining each move's two places (`l`). | `movelinks` |
| 4 | Moved passages | Words moved within or between paragraphs shown as moved (`v`). | `passages` |
| 5 | One column | Old line above new line (`u`). | `unified` |
| 6 | Formatted | Markdown shown formatted instead of raw (`f`). | `formatted` |
| 7 | Heading numbers | Headings numbered as an outline, 1., 1.1. (`#`). | `numbered` |
| 8 | Change highlights | The colours of changed words and lines (`h`). | `highlights` |
| 9 | Formatting changes | Text made bold, italic, ... marked (`m`). | `formats` |
| 10 | Paragraph spacing | Less or more space between paragraphs (`[`, `]`). | `.spacing` |
| 11 | Report as HTML | Saves a copy of the report, with the choices made in it. | `.export-button` |

Not in the picture, as the demo compares a Markdown file: the Problems menu's **Check** filter (`.filter-check`), there when several checks marked problems; its **In the download** and **Resolved** filters and its resolve button (`.resolve-applied`), and the Save menu's documents with the AI's comments and fixes (`.ai-download`), all for Word and OpenDocument files; **Undo all fixes** (`.fixes-all`), once a fix is applied; the **Zoom** (`.zoom`), in prosediff's own window only. The **AI checks drawer** (`#assessment`), opened by the verdict chip, is pictured in [AI assessment](https://github.com/raffaelemancuso/prosediff/blob/master/docs/ai_assessment.md).

### The sentence view

![The sentence view, its elements numbered](https://raw.githubusercontent.com/raffaelemancuso/prosediff/master/docs/interface_sentences.png)

| # | Name | What it does | In the code |
|---|---|---|---|
| 1 | View icon | Here the sentence view; the other icon switches back to paragraphs (`s`). | `.view-switch` |
| 2 | Sentence number | Paragraph.sentence: 7.2 is the second sentence of paragraph 7. | `td.no` |
| 3 | Moved from here | A sentence moved elsewhere (`→`); hover for where it went, and whether it was edited. | `tr.moved-out` |
| 4 | Moved to here | The same sentence in its new place (`←`). | `tr.moved-in` |
| 5 | Move line | Joins a move's two places, with Lines between moves on (`l`). | `svg.move-links` |

### Review mode

![Review mode, its elements numbered](https://raw.githubusercontent.com/raffaelemancuso/prosediff/master/docs/interface_review.png)

| # | Name | What it does | In the code |
|---|---|---|---|
| 1 | Review list | Everything to go through: the AI's assessment, the changes, comments and problems; click one to go to it. | `#review-list` |
| 2 | List edge | Drag to widen or narrow the list; double-click for its usual width. | `#review-resizer` |
| 3 | Review bar | The item shown and where it is; ‹ Previous (`k`), Next › (`j`). | `#review-head` |
| 4 | Item under review | Shown alone, the rest of the report hidden until review mode is left (`r`, Esc). | `tr.replace` |
<!-- interface map: end -->

## Documentation

- [The window](https://github.com/raffaelemancuso/prosediff/blob/master/docs/window.md): every field and option of `prosediff-gui`.
- [Command line](https://github.com/raffaelemancuso/prosediff/blob/master/docs/cli.md): every option of `prosediff`, examples, and git integration.
- [The HTML report](https://github.com/raffaelemancuso/prosediff/blob/master/docs/report.md): what it shows, and its keys.
- [AI assessment](https://github.com/raffaelemancuso/prosediff/blob/master/docs/ai_assessment.md): the AIs supported, what they are
  sent, the documents with the AI's comments and fixes.
- [How it works](https://github.com/raffaelemancuso/prosediff/blob/master/docs/how_it_works.md): tracked-changes output, alignment,
  reading Word and OpenDocument files, and the Python API.
- [Moved text](https://github.com/raffaelemancuso/prosediff/blob/master/docs/moves.md): how moves are found, and the benchmark behind
  the default algorithms and thresholds.

## Development

```
uv run pytest                            # the tests, in parallel (-n0: serially)
uv run playwright install chromium       # once, for the browser tests
uv run ruff check && uv run ruff format --check
uv run python docs/make_screenshots.py --assess claude   # the README screenshots
uv run python docs/make_interface_map.py                 # the map of the interface
uv run --with pillow python docs/make_icon.py          # the window icons, from docs/logo.svg
```

The tests build throwaway repositories with GitPython and need `git` on
`PATH`; the browser tests need Playwright's Chromium, and are skipped
without it. The AI assessment is tested with a stand-in for the models, and
once with a real local one, the smallest there is (`ollama pull
gemma3:270m`, 292 MB), skipped when Ollama or that model is missing; no
test calls Claude, Codex or a paid API. The Word tests write their documents with python-docx, or as raw
XML for what it cannot write (tracked changes, footnotes, equations), and
the OpenDocument tests as raw XML. The git tests keep git's global and
system settings out of the way. `.github/workflows/tests.yml` runs
the linter, and the tests on Windows, Linux and macOS with Python 3.11 and
3.14.

Two benchmarks guide the defaults: `docs/passage_benchmark.py` (moved
passages, report `docs/passage_benchmark.txt`) and
`docs/word_matcher_benchmark.py` (the word matchers, report and
recommendation in `docs/word_matcher_benchmark.md`). Their test set is kept
in `docs/benchmark_data/`: the Project Gutenberg books, as served, and the
simulated revisions made from them, so no run downloads or rebuilds them.

## Acknowledgements

prosediff was inspired by [diff2html](https://diff2html.xyz/)
([rtfpessoa/diff2html](https://github.com/rtfpessoa/diff2html)), whose
side-by-side HTML view of a diff it carries over from code to prose.

The HTML report reads and writes the zips of the Word and LibreOffice
documents it offers with [fflate](https://github.com/101arrowz/fflate)
(0.8.3, MIT licence), whose browser build ships with prosediff
(`src/prosediff/vendor/`, its licence beside it).

prosediff was written with the help of [Claude Code](https://claude.com/claude-code),
Anthropic's AI coding assistant.
