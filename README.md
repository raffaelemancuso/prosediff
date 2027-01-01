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
revision is better: Word documents (.docx) first, OpenDocument (.odt), PDF
and Markdown too.**

- **An AI reviews the revision**: Claude Code, ChatGPT through Codex, a
  local Ollama model (nothing leaves your computer) or any API model gives a
  verdict (*Improves*, *Mixed* or *Worsens*), what changed, what improved
  and what to fix.
- **It marks each problem in the text**: a numbered badge on the passage,
  and a card in the margin with the problem and the fix it proposes.
- **It hands you back the document**: the Word or LibreOffice file with the
  AI's comments, and its fixes as tracked changes to accept or reject one by
  one.
- **It can check whether the new text reads as AI-written**, and the
  citations the changes added.
- **It finds moved paragraphs, even edited ones**: a paragraph, sentence or
  passage moved elsewhere shows at both ends as a move, with the words
  changed on the way highlighted, where code diffs see an unrelated deletion
  and insertion ([how](https://github.com/raffaelemancuso/prosediff/blob/master/docs/moves.md)).
- **It is a git diff tool for Word files**: `git diff` prints .docx, .odt
  and .pdf files as text instead of "Binary files differ"
  ([below](#git-diff-for-word-files)).

Underneath is a diff made for prose, not code: one self-contained HTML
report, with the two versions side by side, each paragraph facing the one it
came from, and the changed words highlighted inside it. It compares:

- two Word or OpenDocument documents;
- two PDFs, or a PDF and the document it was made from (a publisher's proof
  and your Word file);
- two Markdown or text files;
- two folders;
- two commits of a git repository.

![An HTML report made by prosediff: the AI's verdict in the top bar; below, two versions of a short text on free fall side by side, the second a revision with errors in it, changed words highlighted, and beside them a margin of cards for the comments and the problems the AI marked, one of them pinned, its passage highlighted in the text](https://raw.githubusercontent.com/raffaelemancuso/prosediff/master/docs/screenshot_page.png)

<details>
<summary><b>What the AI reads</b></summary>

<br>

The AI is sent:

- **the changes**: prosediff's own word diff of the two versions
  (`[-removed-]`, `{+added+}`), computed from the two texts, not from the
  files' Track Changes;
- **the whole new version**, by default;
- **other files, if you add them**, as context to draw on, not to assess: a
  journal's guidelines, a reviewer's report, a cited paper, as PDF, Word,
  OpenDocument, Markdown or text (`--assess-file`, or the window's **Other
  files** switch).

The tracked changes of a Word or OpenDocument file (in the window,
**Tracked changes**):

| Option                      | The AI reads                                                   |
| --------------------------- | -------------------------------------------------------------- |
| default                     | the final text, with the tracked changes accepted              |
| `--docx-changes reject-all` | the text before the tracked changes                            |
| `--docx-changes show`       | the text with the changes marked, each with its author and date |

Comments marked resolved are never sent, unless `--no-skip-resolved`.

Running again:

- the AI's answers are saved beside the report (`NAME.ai.json`);
  `--rebuild` (the window's **Rebuild** tab) remakes the report from them,
  without asking the AI again;
- every HTML report keeps the run that made it; `--rerun REPORT.html`
  compares the files again as they are now, and replaces the report.

</details>

## Why prosediff

Other tools:

- **Code diff tools** (`git diff`, GitHub, diff2html, Meld) show a Word
  document as a binary file, and a paragraph as one long changed line.
- **Word's Compare Documents** gives a third Word file full of revision
  marks, and cannot compare folders, git history or Markdown.

prosediff:

- **reads Word and OpenDocument files directly**, whether or not Track
  Changes was on;
- **reads PDFs as paragraphs, not lines**: the same text on other pages is no
  change, and the notes written on a PDF are comments
  ([how](https://github.com/raffaelemancuso/prosediff/blob/master/docs/how_it_works.md#pdfs));
- **shows only the comments added or removed**, and skips by default the
  comments marked resolved and their replies: hidden from the report and
  never sent to the AI (`--no-skip-resolved`, or the window's **Skip
  resolved comments** switch, keeps them);
- **lines the versions up correctly**: an edited paragraph faces the one it
  came from, however rewritten; an inserted or split paragraph does not
  shift the ones below;
- **can put tracked changes back**: from a draft and a version returned
  without them, it writes the returned document with each change a tracked
  change, to accept or reject in Word or LibreOffice;
- **gives one HTML file**: no server, no network, no Word needed to read it;
  attach it to an e-mail, or print it.

## Install

prosediff is two programs: `prosediff-gui`, the window, and `prosediff`, the
command line. Both need [git](https://git-scm.com/downloads) installed, for
every comparison, files and folders included.

### Ready-made programs

They need no Python. Download the archive for your system from the
**[latest release](https://github.com/raffaelemancuso/prosediff/releases/latest)**:

| System                                       | Archive                                   |
| -------------------------------------------- | ----------------------------------------- |
| Windows 10 and 11                            | `prosediff_VERSION_windows_x64.zip`       |
| Linux (x64, glibc 2.35 or later: Ubuntu 22.04, Debian 12, Fedora 36 or newer) | `prosediff_VERSION_linux_x64.tar.gz` |
| macOS 14 or later, Apple silicon (M1 and on) | `prosediff_VERSION_macos_apple_silicon.zip` |
| macOS 14 or later, Intel                     | `prosediff_VERSION_macos_intel.zip`       |

1. Unpack the archive, and keep its folder whole: the programs need the
   files beside them.
2. Start the window: `prosediff-gui.exe` on Windows, the `prosediff` app on
   macOS, `./prosediff-gui` on Linux.
3. The first time, Windows and macOS ask for a confirmation, as the programs
   are not signed (see the panel below).

The AI assessment is included. Claude Code and Codex run the
[Claude Code](https://claude.com/claude-code) or
[Codex](https://github.com/openai/codex) installed on your computer; Ollama
and API models need nothing more.

<details>
<summary><b>The first start on Windows and macOS, and the command line</b></summary>

<br>

**Windows**: "Windows protected your PC" may appear. Click **More info**,
then **Run anyway**.

**macOS**: a message says that the app cannot be checked for malware.

1. Close it, and open **System Settings > Privacy & Security**.
2. Beside the message about prosediff, click **Open Anyway**, and confirm.

Or, in a terminal, in the folder unpacked:
`xattr -dr com.apple.quarantine prosediff.app`.

**The command line** is the program `prosediff` in the same folder; on macOS
it is inside the app, `prosediff.app/Contents/MacOS/prosediff`. Add that
folder to `PATH` to run it from anywhere. After moving the folder, run
`prosediff --setup-git` again, if you use it: git's settings hold the place of
the program.

The archives hold other projects' packages, some under the GNU GPL:
`THIRD_PARTY_LICENSES.txt`, in each, lists them with their licences.

</details>

### With uv

```
uv tool install prosediff
```

It needs Python 3.12 or later, which [uv](https://docs.astral.sh/uv/) downloads
by itself when there is none. The AI assessment is an optional extra:

| Install                               | For                   |
| ------------------------------------- | --------------------- |
| `uv tool install "prosediff[claude]"` | Claude Code           |
| `uv tool install "prosediff[codex]"`  | ChatGPT through Codex |
| `uv tool install "prosediff[models]"` | Ollama and API models |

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

- `prosediff-gui OLD.docx NEW.docx` opens the window with the two files
  filled in.
- Every option has a tooltip;
  [The window](https://github.com/raffaelemancuso/prosediff/blob/master/docs/window.md)
  describes them all.
- Everything the window does is also on the [command line](#command-line),
  for scripts and git.

## Command line

`prosediff` does on the command line what the window does:

```
prosediff --files draft_v1.docx draft_v2.docx --open    # two files: the HTML report, opened
prosediff --folders submitted/ revised/                 # two folders, file by file
prosediff --git . HEAD~1 HEAD -o review.html            # the last commit of a git repository
prosediff --files draft_v1.docx draft_v2.docx -o redline.docx   # the new version, each change tracked
prosediff --files draft_v1.docx draft_v2.docx -o redline.docx --author "Anna Rossi"   # ... by Anna Rossi
prosediff --files draft_v1.docx draft_v2.docx --assess claude --open   # with Claude Code's assessment
```

Other AIs and outputs:

- `--assess ollama/qwen3`: a local model assesses the changes; nothing
  leaves the computer.
- `--format diff`: a unified diff in place of the HTML report.
- `--format wdiff`: a word diff in place of the HTML report.

[Command line](https://github.com/raffaelemancuso/prosediff/blob/master/docs/cli.md)
lists every option.

### git diff for Word files

git compares a Word file as bytes, so `git diff` says only "Binary files
differ". Run once in a repository:

```
prosediff --setup-git
```

Or, once for every repository of yours:

```
prosediff --setup-git --global
```

It changes only git's settings, never your documents or your commits. Then:

- **`git diff`, `git log -p` and `git show`** print the changes of a Word or
  OpenDocument file as they print those of code: a line diff, each changed
  paragraph removed (`-`, red) and added again (`+`, green).

  ![A terminal running git diff HEAD~1 in a repository holding a Word document, free_fall.docx: the header of the diff, then the document as Markdown, unchanged lines plain, each changed paragraph twice, the old one in red after a minus sign, the new one in green after a plus sign](https://raw.githubusercontent.com/raffaelemancuso/prosediff/master/docs/screenshot_git_diff.png)

- **`git diff --word-diff=color`** marks the words changed inside each
  paragraph, removed in red and added in green. Use it when a change of one
  word would show the whole paragraph twice (a paragraph is one long line).

  ![The same comparison with git diff --word-diff=color HEAD~1: each paragraph printed once, its removed words in red and its added words in green](https://raw.githubusercontent.com/raffaelemancuso/prosediff/master/docs/screenshot_git_word_diff.png)

- **`git difftool -t prosediff`** opens the HTML report of each changed
  file; `git difftool -d -t prosediff` opens one report for them all.

<details>
<summary><b>What <code>--setup-git</code> changes</b></summary>

<br>

It prints each setting it makes. Running it again changes nothing.

- **`diff.prosediff.textconv`**, in `.git/config`: a diff driver that runs
  `prosediff --to-markdown`. Before comparing two versions of a document,
  git turns each into Markdown text: a paragraph a line, headings as `#`,
  comments in brackets.
- **`*.docx diff=prosediff`**, **`*.odt diff=prosediff`** and
  **`*.pdf diff=prosediff`**, in `.git/info/attributes`: they give that
  driver the Word and OpenDocument files and the PDFs. This file is not
  committed, so nobody else's git is changed.
- **`difftool.prosediff.cmd`**, in `.git/config`: a difftool that opens
  prosediff's HTML report of two versions.

With `--global`, the two settings go in git's global settings
(`~/.gitconfig`), and the three lines in git's global attributes file (where
it is: see the next panel).

</details>

<details>
<summary><b>How to undo <code>--setup-git --global</code></b></summary>

<br>

```
prosediff --setup-git --global --undo
```

It removes the two git settings and the three attribute lines, and only
those, deletes the attributes file if nothing else is left in it, and
prints each thing it removes. `git diff` then says "Binary files differ"
again. Your documents and commits are untouched.

**To undo it in one repository**, run in it `prosediff --setup-git --undo`.

**Without prosediff** (uninstalled already, or 0.7.0 and earlier, which
have no `--undo`):

1. Remove the two git settings:

   ```
   git config --global --remove-section diff.prosediff
   git config --global --remove-section difftool.prosediff
   ```

2. Open git's global attributes file in a text editor, and delete the lines
   `*.docx diff=prosediff`, `*.odt diff=prosediff` and, after 0.7.0,
   `*.pdf diff=prosediff`. If the file holds nothing else, delete the file.
   To find it:
   - it is the path `prosediff --setup-git --global` printed;
   - or the path printed by `git config --global core.attributesFile`;
   - if that prints nothing, it is `~/.config/git/attributes`: on Windows
     `%USERPROFILE%\.config\git\attributes`, and
     `$XDG_CONFIG_HOME/git/attributes` if that variable is set.

3. Check: `git config --global --get-regexp prosediff` prints nothing.

For one repository: in it, run the two commands of step 1 with `--local`
in place of `--global`, and delete the same lines from
`.git/info/attributes`.

</details>

## Documentation

- [The window](https://github.com/raffaelemancuso/prosediff/blob/master/docs/window.md): every field and option of `prosediff-gui`.
- [Command line](https://github.com/raffaelemancuso/prosediff/blob/master/docs/cli.md): every option of `prosediff`, examples, and git integration.
- [The HTML report](https://github.com/raffaelemancuso/prosediff/blob/master/docs/report.md): what it shows, and its keys.
- [AI assessment](https://github.com/raffaelemancuso/prosediff/blob/master/docs/ai_assessment.md): the AIs supported, what they are
  sent, the documents with the AI's comments and fixes.
- [How it works](https://github.com/raffaelemancuso/prosediff/blob/master/docs/how_it_works.md): tracked-changes output, alignment,
  reading Word and OpenDocument files and PDFs, and the Python API.
- [Moved text](https://github.com/raffaelemancuso/prosediff/blob/master/docs/moves.md): how moves are found, and the benchmark behind
  the default algorithms and thresholds.

## Development

```
uv run pytest                            # the tests, in parallel (-n0: serially)
uv run playwright install chromium       # once, for the browser tests
uv run ruff check && uv run ruff format --check
uv run python docs/make_screenshots.py --assess claude   # the README screenshots
uv run --with pillow python docs/make_icon.py          # the window icons, from docs/logo.svg
```

The ready-made programs are built by `executables/build.py`, with
PyInstaller, and tried by `executables/smoke_test.py`;
`.github/workflows/executables.yml` runs both on Windows, Linux and macOS.
Pushing a tag `vX.Y.Z` publishes that version to PyPI and adds its programs
to the GitHub release.

<details>
<summary><b>The tests and the benchmarks</b></summary>

<br>

The tests:

- build throwaway repositories with GitPython, and need `git` on `PATH`;
  they keep git's global and system settings out of the way;
- need Playwright's Chromium for the browser tests, which are skipped
  without it;
- test the AI assessment with a stand-in for the models, and once with a
  real local one, the smallest there is (`ollama pull gemma3:270m`,
  292 MB), skipped when Ollama or that model is missing; no test calls
  Claude, Codex or a paid API;
- write their Word documents with python-docx, or as raw XML for what it
  cannot write (tracked changes, footnotes, equations), and their
  OpenDocument files as raw XML;
- run in `.github/workflows/tests.yml`, with the linter, on Windows, Linux
  and macOS with Python 3.12 and 3.14.

Two benchmarks guide the defaults:

- `docs/passage_benchmark.py`: moved passages; report in
  `docs/passage_benchmark.txt`;
- `docs/word_matcher_benchmark.py`: the word matchers; report and
  recommendation in `docs/word_matcher_benchmark.md`.

Their test set is kept in `docs/benchmark_data/` (the Project Gutenberg
books, as served, and the simulated revisions made from them), so no run
downloads or rebuilds them.

</details>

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
