"""Command line: prosediff --git REPO BASE [TARGET], prosediff --files OLD NEW,
or prosediff --folders OLD NEW; prosediff --review FILE, for an AI to review
one file alone; prosediff --setup-git and --to-markdown for git's own
commands."""

import argparse
import sys
import time
from dataclasses import fields, replace
from datetime import datetime
from pathlib import Path

import git

from prosediff import debuglog
from prosediff.assess import (
    ASSESS_TIMEOUT,
    CONTEXTS,
    AssessError,
    Assessment,
    duration,
    login_codex,
    models_of,
    parse_backend,
)
from prosediff.diff import (
    AUTO_ENCODING,
    COMMENT_MODES,
    CONTEXT,
    MAX_HIDDEN,
    MOVE_ALGORITHM,
    MOVE_ALGORITHMS,
    MOVE_SIMILARITY,
    PROSE_CONTEXT,
    SENTENCE_MOVE_ALGORITHM,
    SENTENCE_MOVE_SIMILARITY,
    FilterError,
    MovedPassageSettings,
    MoveSettings,
    SettingError,
    check_encoding,
    check_move_similarity,
    setting_type,
)
from prosediff.document import CHANGES
from prosediff.gitsetup import SetupError, document_name, setup_git
from prosediff.language import DEFAULT, normalize_language
from prosediff.links import open_link, register_links, show_error
from prosediff.pipeline import OutputError, Run, execute, options_of, request_of
from prosediff.render import (
    ALIGNMENTS,
    FORMATS,
    SPLITS,
    check_split,
    counted,
    default_output,
    default_split,
    format_of,
    open_output,
    package_version,
)
from prosediff.sources import (
    FOLDER_FILES,
    SourceError,
    document_to_markdown,
    page_of,
    review_page,
)
from prosediff.tracked import TRACKED_FORMATS, check_paths

PROG = "prosediff"


def passage_option(name: str) -> str:
    """The command-line option of a field of MovedPassageSettings."""
    return "--passage-" + name.replace("_", "-")


def build_parser() -> argparse.ArgumentParser:
    """The command line's options."""
    ap = argparse.ArgumentParser(
        prog=PROG,
        description="Write an HTML report showing the differences between two "
        "commits of a git repository (or a commit and the working tree or the "
        "index), or between two files or two folders, side by side; or a "
        "unified diff of them (--format diff).",
        epilog="Examples: prosediff --git . HEAD~1 HEAD; prosediff --git . HEAD --untracked; "
        "prosediff --files draft_v1.docx draft_v2.docx --open; "
        "prosediff --folders submitted revised; prosediff --review paper.docx --assess claude; "
        "prosediff --setup-git",
    )
    ap.add_argument(
        "repo",
        nargs="?",
        metavar="REPO|OLD",
        help="with --git, the repository (or any folder inside it); with --files or "
        "--folders, the old file or folder; with --review, the file",
    )
    ap.add_argument(
        "base",
        nargs="?",
        metavar="BASE|NEW",
        help="with --git, the older commit: hash, branch, tag, HEAD~2, ...; with "
        "--files or --folders, the new file or folder",
    )
    ap.add_argument(
        "target",
        nargs="?",
        metavar="TARGET",
        help="with --git, the newer commit; without it, BASE is compared with the "
        "working tree (tracked files only), as git diff BASE does",
    )
    what = ap.add_argument_group("what to compare: one of")
    modes = what.add_mutually_exclusive_group()
    modes.add_argument(
        "--git",
        action="store_true",
        help="commits of the git repository REPO: BASE with TARGET, or with the "
        "working tree (the index with --cached)",
    )
    modes.add_argument(
        "--files",
        action="store_true",
        help="two files, OLD and NEW, whatever their names, outside git",
    )
    modes.add_argument(
        "--folders",
        action="store_true",
        help="two folders, OLD and NEW, file by file, outside git",
    )
    modes.add_argument(
        "--rebuild",
        action="store_true",
        help="no AI asked: the HTML report made again from the AI's answers kept beside an "
        "earlier one (FILE, its NAME.ai.json, written with every report the AI assessed, or "
        "a project NAME.prosediff that holds them), the files compared again as then; "
        "refused when a file the AI read (context files included) changed since; -o to "
        "write it elsewhere than over that report",
    )
    modes.add_argument(
        "--rerun",
        action="store_true",
        help="the comparison of an HTML report (FILE) run again as the report keeps it, "
        "with the files as they are now and no AI asked, over that report (the old one "
        "moved to old/ beside it, its name dated); -o to write it elsewhere",
    )
    ap.add_argument(
        "--error-window",
        action="store_true",
        help="with --rerun, show an error in a window too, not only on stderr (for a "
        "context menu, whose console closes)",
    )
    modes.add_argument(
        "--review",
        action="store_true",
        help="no comparison: one FILE alone, reviewed whole by the AI --assess names, in "
        "an HTML report of its assessment, the problems it marked in the text and, for a "
        "Word or OpenDocument file, the file with its comments and fixes to download",
    )
    ap.add_argument(
        "--include",
        metavar="PATTERNS",
        help="with --folders, compare only the files matching these glob "
        'patterns, separated by | (quote them), e.g. "*.docx|*.md", matched against '
        "each file's name (its path within the folder for a pattern with a /), ignoring "
        f'case; "" for every file (default: "{FOLDER_FILES}")',
    )
    ap.add_argument(
        "--common-only",
        action="store_true",
        help="with --folders, compare only the files found at the same path in both "
        "folders: those only in one, added, deleted or renamed, are left out",
    )
    ap.add_argument(
        "-p",
        "--path",
        action="append",
        dest="paths",
        default=[],
        metavar="PATH",
        help="with --git or --folders, restrict the diff to this path (repeatable)",
    )
    ap.add_argument(
        "-o",
        "--output",
        type=Path,
        help="output file (default: with --open, a new HTML report in the temporary folder; "
        "otherwise, for two folders, prosediff.html in the new one; for two files, "
        "OLD_vs_NEW.html next to the new one; else diff.html; "
        ".diff, .wdiff, .docx or .odt for --format diff, wdiff, docx or odt)",
    )
    ap.add_argument(
        "--format",
        choices=tuple(FORMATS),
        default=None,
        help="html: the HTML report; diff: a unified diff, its lines paired as the HTML "
        "report pairs them (prose one line per paragraph, formatting in Markdown, comments "
        "added or "
        "removed in CriticMarkup); wdiff: the same as git diff --word-diff writes it, "
        "[-removed-]{+added+} within each line. With -U lines of context (default: 3) "
        "or --full. docx: two Word documents compared into a copy of the new one, "
        "everything in it kept, each change since the old one a tracked change to "
        "accept or reject; odt: the same for two OpenDocument texts; paragraph by "
        "paragraph (default: diff when OUTPUT ends in .diff or .patch, wdiff for "
        ".wdiff, docx for .docx, odt for .odt, else html)",
    )
    ap.add_argument(
        "--open",
        action="store_true",
        help="open the output once written: the HTML report and the diffs in the browser, "
        "a .docx or .odt in the program that opens it",
    )
    lines = ap.add_mutually_exclusive_group()
    lines.add_argument(
        "-U",
        "--context",
        type=int,
        default=None,
        metavar="N",
        help="unchanged lines shown around each change, in every file (default: "
        f"{PROSE_CONTEXT} in Markdown files and Word documents, whose lines are "
        f"paragraphs, {CONTEXT} in the others); the HTML report can reveal the rest",
    )
    lines.add_argument("--full", action="store_true", help="show every line of the changed files")
    ap.add_argument(
        "--max-hidden",
        type=int,
        default=MAX_HIDDEN,
        metavar="N",
        help="unchanged lines embedded per gap, for the HTML report to reveal; "
        f"longer gaps are left out (default: {MAX_HIDDEN:,})",
    )
    ap.add_argument(
        "--align",
        choices=ALIGNMENTS,
        default="left",
        help="alignment of wrapped lines (default: left)",
    )
    ap.add_argument(
        "--md-filter",
        metavar="COMMAND",
        help="shell command both versions of every Markdown file are "
        "piped through before comparing (not Word or OpenDocument files)",
    )
    ap.add_argument(
        "--cached",
        action="store_true",
        help="compare BASE with the index (the staged changes) instead of the working tree",
    )
    ap.add_argument(
        "--untracked",
        action="store_true",
        help="include untracked files not excluded by .gitignore (working tree only)",
    )
    ap.add_argument(
        "-w",
        "--ignore-whitespace",
        action="store_true",
        help="ignore whitespace when comparing lines",
    )
    ap.add_argument(
        "--comments",
        choices=COMMENT_MODES,
        default=None,
        help="the comments of Markdown files and Word and OpenDocument documents, in every "
        "format: markers (default), set apart from the text, only those added or removed "
        "shown (in the HTML report a marker with the comment on hover, and a panel; in "
        "the diffs, CriticMarkup); text, compared as part of the text, as pandoc writes "
        "them; none, left out altogether",
    )
    ap.add_argument(
        "--empty-comments",
        action="store_true",
        help="show the comments that have no text too (left out by default)",
    )
    ap.add_argument(
        "--skip-resolved",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="leave out the comments of Word and OpenDocument files marked resolved, and "
        "the replies to them: not shown, and not sent to the AI (default: on)",
    )
    ap.add_argument(
        "--docx-changes",
        choices=CHANGES,
        default="accept-all",
        help="the tracked changes of Word and OpenDocument documents: accept-all, "
        "reject-all, or show them as markup (default: accept-all)",
    )
    ap.add_argument(
        "--move-similarity",
        type=float,
        default=None,
        metavar="X",
        help="how alike, above 0 and at most 1, an edited paragraph (a line of other "
        "files) must be to where it reappears to count as moved, by --move-algorithm "
        f"(default: {MOVE_SIMILARITY}; 1: only lines moved unchanged)",
    )
    ap.add_argument(
        "--move-algorithm",
        choices=tuple(MOVE_ALGORITHMS),
        default=None,
        help="how --move-similarity measures two lines: token-sort, the share of their "
        "words and punctuation in common whatever their order; token-set, the words both "
        f"share against the rest of each (default: {MOVE_ALGORITHM})",
    )
    ap.add_argument(
        "--sentence-move-similarity",
        type=float,
        default=None,
        metavar="X",
        help="the same for sentences, when prose is compared sentence by sentence "
        f"(--split sentence or both; default: {SENTENCE_MOVE_SIMILARITY})",
    )
    ap.add_argument(
        "--sentence-move-algorithm",
        choices=tuple(MOVE_ALGORITHMS),
        default=None,
        help="how --sentence-move-similarity measures two sentences "
        f"(default: {SENTENCE_MOVE_ALGORITHM})",
    )
    ap.add_argument(
        "--move-passages",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="also follow the passages moved within a paragraph (a line) or between two: "
        "a run of words removed in one place and added in another, holes of a word or "
        "two allowed, as alike as the --move-similarity (--sentence-move-similarity) "
        "of the lines says, is shown as moved rather than as a deletion and an unrelated "
        "insertion (default: on; --no-move-passages turns it off)",
    )
    # How moved passages are told from chance likeness: one option for each
    # field of MovedPassageSettings, the same the GUI's advanced settings show.
    passage_group = ap.add_argument_group(
        "moved passages (advanced)",
        "how --move-passages tells a moved passage from chance likeness; the defaults "
        "were chosen on simulated revisions of books (docs/passage_benchmark.py)",
    )
    for f in fields(MovedPassageSettings):
        passage_group.add_argument(
            passage_option(f.name),
            dest=f"passage_{f.name}",
            type=setting_type(f),
            default=None,
            metavar="X" if f.metadata["share"] else "N",
            help=f"{f.metadata['help']} (default: {f.default:,})",
        )
    ap.add_argument(
        "--split",
        choices=SPLITS,
        default=None,
        help="how the prose of Markdown files and Word and OpenDocument documents is "
        "compared: paragraph by paragraph, sentence by sentence (moved sentences are "
        "recognised, lines are labelled 12.1, 12.2, ...), or both, in one HTML report "
        "whose toolbar switches between the two (default: both for the HTML report, "
        "paragraph for a diff)",
    )
    ap.add_argument(
        "--language",
        default=DEFAULT,
        metavar="CODE",
        help="the language of the documents' prose: its rules split sentences with "
        "--split sentence and hyphenate wrapped lines. A code (e.g. en, it, de, fr); "
        "document: the language Word and OpenDocument files mark their text with "
        "(an error for Markdown and text files); guess: guessed from each file's text. "
        "Default: document for Word and OpenDocument files (guess when they mark "
        "none), guess for the others",
    )
    ap.add_argument(
        "--encoding",
        default=AUTO_ENCODING,
        metavar="NAME",
        help="the encoding of text and Markdown files, e.g. utf-8, cp1252, latin-1 "
        "(default: auto, UTF-8 unless a file cannot be read in it or reads with "
        "control characters, then guessed with cchardet, or charset-normalizer)",
    )
    ai_group = ap.add_argument_group("AI assessment")
    ai_group.add_argument(
        "--assess",
        metavar="AI",
        help="have an AI assess the value of the changes as a whole (a verdict, what "
        "changed, what improved, the problems to fix), at the top of the HTML report "
        "(not in a .diff or .wdiff): claude (Claude Code, on its login; "
        "prosediff[claude]), codex (ChatGPT through Codex, on its login; "
        "prosediff[codex]), or PROVIDER/MODEL through any-llm (prosediff[models]), "
        "e.g. ollama/qwen3 for a local model or openai/gpt-5 with OPENAI_API_KEY set; "
        "claude/MODEL and codex/MODEL choose their model among those they report "
        "(--list-models), else the login's default",
    )
    ai_group.add_argument(
        "--assess-effort",
        metavar="LEVEL",
        help="how hard the model thinks, one of the levels it reports it supports "
        "(--list-models: e.g. low, medium, high, xhigh, max); default: the model's own",
    )
    ai_group.add_argument(
        "--assess-context",
        choices=CONTEXTS,
        default="document",
        help="what the model reads: document, the changes and the whole new version, to "
        "check them against the rest of it (default; the old version is in them); changes, "
        "the changes only",
    )
    ai_group.add_argument(
        "--assess-instructions",
        metavar="TEXT",
        help="your own instructions, added to the prompt (e.g. 'the journal is Research "
        "Policy; Laura asked to cut the introduction by a fifth'), or a file holding them",
    )
    ai_group.add_argument(
        "--assess-file",
        dest="assess_files",
        metavar="FILE",
        action="append",
        help="another file sent to the AI as context, to draw on, not to assess (a journal's "
        "guidelines, a reviewer's report, a cited paper): PDF, Word, OpenDocument, Markdown "
        "or text; repeat it for several",
    )
    ai_group.add_argument(
        "--assess-prompt",
        metavar="TEXT",
        help="a prompt in place of prosediff's own, or a file holding it; prosediff still "
        "adds the rules for Word documents and for marking problems in the text. Keep its "
        "## Verdict section, which the report reads (--assess-save-prompt shows the default)",
    )
    ai_group.add_argument(
        "--assess-writing-prompt",
        metavar="TEXT",
        help="the same for --assess-ai-writing: a prompt in place of prosediff's own for "
        "whether the new text (with --review, the file) reads as written by an AI, or a "
        "file holding it",
    )
    ai_group.add_argument(
        "--assess-citations-prompt",
        metavar="TEXT",
        help="the same for --assess-citations: a prompt in place of prosediff's own for the "
        "check of the citations, or a file holding it",
    )
    ai_group.add_argument(
        "--assess-author",
        metavar="NAME",
        help="who the AI's comments and fixes in the Word and OpenDocument documents are "
        "by (default: the AI and its model, e.g. 'Claude Code (claude-opus-5-5)')",
    )
    ai_group.add_argument(
        "--assess-edits",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="let the AI edit the text: propose each fix as a rewording of the passage, "
        "applied as a tracked change in the documents and, reviewing one file, shown as a "
        "diff (default: on); --no-assess-edits: it only marks the problems and says what "
        "to do",
    )
    ai_group.add_argument(
        "--assess-annotate",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="have the AI mark each problem in the text, from its first words to its "
        "last, with the problem and the change it proposes: a badge before each in "
        "the HTML report, its passage highlighted when clicked, and a card in the "
        "margin beside it (default: on)",
    )
    ai_group.add_argument(
        "--assess-documents",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="when the AI marked problems in a Word document (or an OpenDocument text) "
        "compared with another, put in the HTML report the documents to download: the new "
        "version with the AI's fixes as its tracked changes, its own (the co-authors') kept, "
        "and, when it has none, the tracked changes with the AI's comments; review mode "
        "chooses which problems they hold. They make "
        "the report as large again as the document, and more (default: on)",
    )
    ai_group.add_argument(
        "--assess-ai-writing",
        action="store_true",
        help="also ask the AI, apart, whether the text the changes added reads as written "
        "by an AI: a second assessment, its verdict (likely, possibly or unlikely) in the "
        "HTML report's top bar; an indication, not a proof",
    )
    ai_group.add_argument(
        "--assess-citations",
        action="store_true",
        help="also have the AI check, apart, the citations the changes added (with --review, "
        "every citation of the file): whether the reference list holds each, whether it fits "
        "what it is cited for as far as the AI knows the source, whether it looks mistaken or "
        "invented; each marked in the text. From what the AI knows of the sources, not their "
        "text: check them against the sources",
    )
    ai_group.add_argument(
        "--assess-general",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="the AI's general assessment of the changes (with --review, of the file) "
        "(default: on); --no-assess-general leaves only the other checks asked for "
        "(--assess-ai-writing, --assess-citations)",
    )
    ai_group.add_argument(
        "--assess-mark-ai-writing",
        action="store_true",
        help="with --assess-ai-writing, have that same assessment also mark each passage "
        "that reads as written by an AI, as the problems are marked: comparing, only text "
        "the changes added; reviewing one file, any passage of it",
    )
    ai_group.add_argument(
        "--assess-save-prompt",
        action="store_true",
        help="also put the exact text sent to the model (its system prompt and its "
        "message) in the HTML report, in a closed panel at its end",
    )
    ai_group.add_argument(
        "--assess-timeout",
        type=float,
        default=ASSESS_TIMEOUT,
        metavar="SECONDS",
        help=f"give up on the assessment after this long (default: {ASSESS_TIMEOUT:,})",
    )
    ai_group.add_argument(
        "--list-models",
        metavar="AI",
        help="list the models an AI reports it offers (claude, codex, ollama, or any "
        "provider any-llm reaches), its default first, and the efforts each supports",
    )
    ai_group.add_argument(
        "--login-codex",
        action="store_true",
        help="log in to ChatGPT for --assess codex, in the browser, once",
    )
    git_group = ap.add_argument_group("git's own commands")
    git_group.add_argument(
        "--setup-git",
        action="store_true",
        help="make git diff, git log -p and git show show Word and OpenDocument files as "
        "text, and add a difftool: git difftool -t prosediff (-d: one HTML report for all files); "
        "for the repository REPO (default: the current folder) or, with --global, for all",
    )
    git_group.add_argument(
        "--global",
        dest="global_",
        action="store_true",
        help="with --setup-git, set git up for every repository of the user",
    )
    git_group.add_argument(
        "--to-markdown",
        type=Path,
        metavar="FILE",
        help="print a Word document or OpenDocument text as Markdown (pandoc's), "
        "tracked changes as --docx-changes says (git's textconv command)",
    )
    links_group = ap.add_argument_group("the HTML report's links to Word files")
    links_group.add_argument(
        "--register-links",
        action="store_true",
        help="make the prosediff: links of HTML reports open Word documents at their "
        "headings, for this user (Windows; done by itself when a report has such links)",
    )
    links_group.add_argument(
        "--open-link",
        metavar="URL",
        help="open what a prosediff: link names: a Word document in Word, at its heading "
        "(what a link clicked in a report runs)",
    )
    links_group.add_argument(
        "--dry-run",
        action="store_true",
        help="with --open-link, say what it would open, and open nothing",
    )
    ap.add_argument("--version", action="version", version=f"%(prog)s {package_version('unknown')}")
    return ap


def main(argv: list[str] | None = None) -> int:
    """The command line, as run (_main), noted in prosediff's log
    (prosediff.debuglog): its arguments, its stages, and its exit status,
    or the error that stopped it, with its traceback."""
    args = sys.argv[1:] if argv is None else list(argv)
    debuglog.started("cli", args)
    try:
        code = _main(argv)
    except SystemExit as e:  # argparse: --help, --version, arguments refused
        debuglog.finished(f"exit status {e.code}")
        raise
    except BaseException as e:
        debuglog.failed(e)
        raise
    debuglog.finished(f"exit status {code}")
    return code


def _main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    args = ap.parse_intermixed_args(argv)

    mode = next(
        (m for m in ("git", "files", "folders", "review", "rebuild", "rerun") if getattr(args, m)),
        None,
    )
    for name, act in (
        ("list_models", lambda: _list_models(args.list_models)),
        ("login_codex", _login_codex),
        ("register_links", _register_links),
        ("open_link", lambda: _open_link(args.open_link, args.dry_run)),
    ):
        if getattr(args, name):
            if mode or args.repo:
                ap.error(f"--{name.replace('_', '-')} takes no other argument")
            return act()
    if args.dry_run:
        ap.error("--dry-run goes with --open-link")
    if args.global_ and not args.setup_git:
        ap.error("--global goes with --setup-git")
    if mode and (args.setup_git or args.to_markdown):
        ap.error(f"--{mode} compares; --setup-git and --to-markdown do not")
    if args.setup_git:
        if args.base or (args.global_ and args.repo):
            ap.error("--setup-git takes one REPO, or --global and none")
        return _setup_git(None if args.global_ else Path(args.repo or "."))
    if args.to_markdown:
        if args.repo:
            ap.error("--to-markdown takes one FILE and no other argument")
        return _to_markdown(args.to_markdown, args.docx_changes)
    if mode is None:
        ap.error(
            "say what to compare: --git REPO BASE [TARGET], --files OLD NEW or --folders OLD NEW "
            "(or --review FILE, to review one file)"
        )
    if mode == "review":
        return _review(ap, args)
    if mode == "rebuild":
        if not args.repo or args.base or args.target:
            ap.error("--rebuild takes one FILE, the NAME.ai.json saved beside a report")
        return _from_saved(args)
    if mode == "rerun":
        if not args.repo or args.base or args.target:
            ap.error("--rerun takes one FILE, an HTML report of prosediff")
        return _rerun(args)
    if args.error_window:
        ap.error("--error-window goes with --rerun")
    if not args.base:
        ap.error("--git takes REPO and BASE" if args.git else f"--{mode} takes OLD and NEW")

    _check_compare_args(ap, args, mode)
    if args.assess is not None:
        _check_assess(ap, args)
    elif (
        args.assess_effort
        or args.assess_instructions
        or args.assess_files
        or args.assess_prompt
        or args.assess_writing_prompt
        or args.assess_author
        or args.assess_save_prompt
        or args.assess_ai_writing
        or args.assess_mark_ai_writing
        or args.assess_citations
        or args.assess_citations_prompt
        or not args.assess_general
    ):
        ap.error(
            "--assess-effort, --assess-instructions, --assess-file, --assess-prompt, "
            "--assess-writing-prompt, --assess-citations-prompt, --assess-author, "
            "--assess-save-prompt, --assess-ai-writing, --assess-citations and "
            "--no-assess-general go with --assess"
        )
    if args.assess_mark_ai_writing and not args.assess_ai_writing:
        ap.error("--assess-mark-ai-writing goes with --assess-ai-writing")

    fmt = args.format or format_of(args.output)
    if args.assess is not None and fmt != "html":
        ap.error(f"--assess goes in the HTML report: a .{fmt} has no place for it")
    split = args.split or default_split(fmt)
    try:
        check_split(split, fmt)
    except ValueError as e:
        ap.error(f"--split: {e}")
    if fmt in TRACKED_FORMATS and args.files:
        try:
            check_paths(args.repo, args.base, fmt)
        except ValueError as e:
            ap.error(f"--format {fmt}: {e}")
    for name in ("move_similarity", "sentence_move_similarity"):
        try:
            check_move_similarity(getattr(args, name))
        except ValueError as e:
            ap.error(f"--{name.replace('_', '-')}: {e}")
    try:
        passage_settings = MovedPassageSettings.from_choices(
            {f.name: getattr(args, f"passage_{f.name}") for f in fields(MovedPassageSettings)}
        )
    except SettingError as e:
        ap.error(f"{passage_option(e.name)}: {e}")
    options = options_of(
        args,
        context=None if args.full else ("auto" if args.context is None else args.context),
        paragraph_moves=MoveSettings(args.move_similarity, args.move_algorithm),
        sentence_moves=MoveSettings(args.sentence_move_similarity, args.sentence_move_algorithm),
        moved_passage_settings=passage_settings,
    )
    run = Run(
        mode,
        args.repo,
        _output_path(args, mode, fmt),
        new=args.base,
        target=args.target,
        cached=args.cached,
        untracked=args.untracked,
        paths=args.paths,
        include=FOLDER_FILES if args.include is None else args.include,
        common_only=args.common_only,
        options=options,
        fmt=fmt,
        split=split,
        align=args.align,
        request=request_of(args),
        ai_writing=args.assess_ai_writing,
        documents=args.assess_documents,
        general=args.assess_general,
        citations=args.assess_citations,
    )
    try:
        done = execute(run, _say, live=_said_live)
    # OutputError: a .docx or .odt of anything but two such documents
    except (OutputError, FilterError, SourceError) as e:
        return _fail(str(e))
    except git.InvalidGitRepositoryError:
        return _fail(
            f"not a git repository: {args.repo} "
            "(--files or --folders compare files or folders outside git)"
        )
    except git.NoSuchPathError:
        return _fail(f"no such folder: {args.repo}")
    except (git.BadName, ValueError) as e:
        return _fail(f"not a commit: {e}")
    c = done.comparison
    print(
        f"{PROG}: {c.base.short}..{c.target.short}: {counted(len(c.files), 'file')}, "
        f"+{c.counts.additions:,} -{c.counts.deletions:,} -> {done.path}"
    )
    _say_checks(done)
    if args.open:
        open_output(done.path)
    return 0


# Each check as the command line names it, in what it prints.
CHECK_NAMES = (
    ("assessment", "assessment"),
    ("writing", "AI-writing assessment"),
    ("citations", "check of the citations"),
)


def _say_checks(done) -> None:
    """Each check the AI made: its verdict and how many passages it marked,
    or, on stderr, why it failed."""
    for attr, name in CHECK_NAMES:
        a = getattr(done, attr)
        if a is None:
            continue
        if a.error:
            print(f"{PROG}: the {name} failed: {a.error}", file=sys.stderr)
            continue
        marked = f", {counted(len(a.annotations), 'passage')} marked" if a.annotations else ""
        print(f"{PROG}: {name}{_verdict(a)}{marked}, in the HTML report")


def _fail(message: str) -> int:
    """An error on stderr, and in the log; the exit status of a run that failed."""
    debuglog.write(f"failed: {message}")
    _said_live.end()
    print(f"{PROG}: {message}", file=sys.stderr)
    return 1


def _verdict(a: Assessment) -> str:
    """The AI's verdict in brackets, after a space; "" for none."""
    return f" ({a.verdict})" if a.verdict else ""


def _say(stage: str) -> None:
    """A stage of the run, in the log; on stderr only asking the AI, which
    takes long."""
    debuglog.stage(stage)
    _said_live.end()
    if stage.startswith("Asking"):
        stage = stage.replace("…", "...")
        print(f"{PROG}: {stage[0].lower()}{stage[1:]}", file=sys.stderr)


class _LiveLine:
    """What the model is doing, on one line of a terminal's stderr, written
    over as it changes, with the time so far; nothing when stderr is not a
    terminal (a log, a pipe)."""

    def __init__(self) -> None:
        self.started, self.width = 0.0, 0

    def __call__(self, detail: str, news: list[str] = ()) -> None:
        if not sys.stderr.isatty():
            return
        if not self.width:
            self.started = time.monotonic()
        # what happened, above the line, which is written again below it
        for said in news:
            sys.stderr.write("\r" + f"{PROG}: {said}".ljust(self.width) + "\n")
        line = f"{PROG}: {duration(time.monotonic() - self.started)}, {detail}"
        sys.stderr.write("\r" + line.ljust(self.width))
        sys.stderr.flush()
        self.width = max(self.width, len(line))

    def end(self) -> None:
        """The line left as it is, the next written below it."""
        if self.width:
            sys.stderr.write("\n")
            self.width = 0


_said_live = _LiveLine()


def _from_saved(args: argparse.Namespace) -> int:
    """--rebuild FILE: the HTML report made again from the AI's answers
    kept in FILE, the AI not asked again."""
    from prosediff.saved import SavedError, load

    try:
        run, *answers = load(args.repo)
    except SavedError as e:  # not saved answers, or the files changed since
        return _fail(str(e))
    if args.output:
        run = replace(run, output=Path(args.output))
    try:
        done = execute(run, _say, saved=tuple(answers))
    except (OutputError, FilterError, SourceError) as e:
        return _fail(str(e))
    print(f"{PROG}: report made again from {Path(args.repo).name} -> {done.path}")
    if args.open:
        open_output(done.path)
    return 0


def _rerun(args: argparse.Namespace) -> int:
    """--rerun FILE: the comparison an HTML report keeps run again, the files
    as they are now, without the AI; written beside the report first, then
    put in its place, the old report moved to old/ (its name dated with
    when it was written), so that a run that fails leaves it as it was."""
    from prosediff.saved import SavedError, run_in_report

    report = Path(args.repo).resolve()
    try:
        run = run_in_report(report)
    except SavedError as e:
        return _rerun_failed(str(e), args.error_window)
    if run.mode == "review":
        return _rerun_failed(
            f"{report.name} is a review by the AI, which --rerun does not ask again: "
            "make it again with --rebuild and its NAME.ai.json",
            args.error_window,
        )
    target = Path(args.output).resolve() if args.output else report
    fresh = target.with_name(f"{target.stem}.rerun{target.suffix}")
    run = replace(run, output=fresh, fmt="html", request=None)
    print(f"{PROG}: running again {report.name}", file=sys.stderr)
    try:
        done = execute(run, _told)
    except (OutputError, FilterError, SourceError, OSError, ValueError, git.GitError) as e:
        fresh.unlink(missing_ok=True)
        return _rerun_failed(str(e), args.error_window)
    if target.exists():
        stamp = datetime.fromtimestamp(target.stat().st_mtime).strftime("%Y-%m-%d_%H-%M-%S")
        (target.parent / "old").mkdir(exist_ok=True)
        target.replace(target.parent / "old" / f"{stamp}_{target.name}")
    done.path.replace(target)
    c = done.comparison
    print(
        f"{PROG}: {c.base.short}..{c.target.short}: {counted(len(c.files), 'file')}, "
        f"+{c.counts.additions:,} -{c.counts.deletions:,} -> {target}"
    )
    if args.open:
        open_output(target)
    return 0


def _told(stage: str) -> None:
    """A stage of the run, in the log and on stderr: --rerun is run from a
    menu, in a console of its own, and says how far it is."""
    debuglog.stage(stage)
    print(f"{PROG}: {stage[0].lower()}{stage[1:]}", file=sys.stderr, flush=True)


def _rerun_failed(message: str, window: bool) -> int:
    """_fail, and, asked for, the error in a window as well."""
    status = _fail(message)
    if window:
        show_error(f"prosediff could not run the report again.\n\n{message}")
    return status


def _review(ap: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    """--review FILE: one file alone, reviewed whole by the AI --assess
    names, into an HTML report."""
    if not args.repo or args.base or args.target:
        ap.error("--review takes one FILE")
    if args.assess is None:
        ap.error("--review has an AI review the file: say which with --assess")
    _check_assess(ap, args)
    if (args.format or format_of(args.output)) != "html":
        ap.error("--review writes an HTML report: its output is a .html")
    if args.split not in (None, "paragraph"):
        ap.error("--review shows the file paragraph by paragraph: --split takes two versions")
    if args.comments == "text":
        ap.error("--review takes --comments markers (the AI is sent them) or none (it is not)")
    for option, given in (
        ("--path", args.paths),
        ("--include", args.include is not None),
        ("--common-only", args.common_only),
        ("--cached", args.cached),
        ("--untracked", args.untracked),
    ):
        if given:
            ap.error(f"{option} picks what to compare: --review takes one file")
    _check_reading(ap, args)
    path = Path(args.repo)
    options = options_of(args, comparing=False)
    output = args.output or (default_output() if args.open else review_page(path))
    run = Run(
        "review",
        str(path),
        Path(output),
        options=options,
        align=args.align,
        request=request_of(args),
        documents=args.assess_documents,
        ai_writing=args.assess_ai_writing,
        general=args.assess_general,
        citations=args.assess_citations,
    )
    try:
        done = execute(run, _say, live=_said_live)
    except (FilterError, SourceError) as e:
        return _fail(str(e))
    assessment = done.assessment
    if assessment is None:
        print(f"{PROG}: {path.name} checked -> {done.path}")
        _say_checks(done)
    elif assessment.error:
        print(f"{PROG}: the review failed: {assessment.error}", file=sys.stderr)
        _say_checks(replace(done, assessment=None))
    else:
        marked = counted(len(assessment.annotations), "problem")
        print(f"{PROG}: {path.name} reviewed{_verdict(assessment)}, {marked} marked -> {done.path}")
        _say_checks(replace(done, assessment=None))
    if args.open:
        open_output(done.path)
    return 0


def _list_models(ai: str) -> int:
    try:
        found = models_of(ai.strip().lower())
    except AssessError as e:
        return _fail(str(e))
    if not found:
        return _fail(f"{ai} reports no models")
    width = max(len(m.name) for m in found)
    for m in found:
        print(f"{m.name:<{width}}  {m.description}".rstrip())
        if m.efforts:
            levels = [f"{e}*" if e == m.default_effort else e for e, _ in m.efforts]
            print(f"{'':<{width}}  effort: {', '.join(levels)}")
    if any(m.default_effort for m in found):
        print("(*: the model's default effort)")
    return 0


def _register_links() -> int:
    if sys.platform != "win32":
        return _fail("--register-links registers a Windows handler: this is not Windows")
    try:
        command = register_links()
    except OSError as e:
        return _fail(f"the links could not be registered: {e}")
    print(f"{PROG}: the links of HTML reports to Word files now run {command}")
    return 0


def _open_link(url: str, dry_run: bool) -> int:
    """A prosediff: link opened (prosediff.links.open_link); its error said
    in a message box too, as a link clicked has no console to say it in."""
    try:
        done = open_link(url, dry_run)
    except Exception as e:  # COM's errors too: whatever stops it is said
        debuglog.failed(e)
        if not dry_run:
            show_error(f"prosediff could not open the link:\n{e}\n\n{url}")
        return _fail(str(e))
    print(("would " if dry_run else "") + done)
    return 0


def _login_codex() -> int:
    try:
        ok = login_codex()
    except AssessError as e:
        return _fail(str(e))
    print(f"{PROG}: {'logged in to ChatGPT' if ok else 'the login did not succeed'}")
    return 0 if ok else 1


def _check_assess(ap: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    """Refuse an AI --assess cannot name, a timeout of none, or no check
    asked for (ap.error)."""
    if not (args.assess_general or args.assess_ai_writing or args.assess_citations):
        ap.error(
            "--no-assess-general leaves no check: add --assess-ai-writing or --assess-citations"
        )
    try:
        parse_backend(args.assess)
    except AssessError as e:
        ap.error(f"--assess: {e}")
    if args.assess_timeout <= 0:
        ap.error("--assess-timeout must be above 0")


def _check_reading(ap: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    """Normalize the language and the encoding, refusing those not known
    (ap.error)."""
    try:
        args.language = normalize_language(args.language)
    except ValueError as e:
        ap.error(f"--language: {e}")
    try:
        args.encoding = check_encoding(args.encoding)
    except ValueError as e:
        ap.error(f"--encoding: {e}")


def _check_compare_args(ap: argparse.ArgumentParser, args: argparse.Namespace, mode: str) -> None:
    """Refuse the options of a comparison that make no sense (ap.error);
    normalize the language and the encoding."""
    if args.context is not None and args.context < 0:
        ap.error("--context must be 0 or more")
    if args.max_hidden < 0:
        ap.error("--max-hidden must be 0 or more")
    _check_reading(ap, args)
    if not args.git:
        if args.target:
            ap.error(f"--{mode} compares OLD with NEW: give no TARGET")
        if args.cached or args.untracked:
            ap.error("--cached and --untracked need a git repository: they go with --git")
        old, new = Path(args.repo), Path(args.base)
        if args.files and old.is_dir() and new.is_dir():
            ap.error(
                "OLD and NEW are folders: use --folders (from git difftool -d, set up by "
                "an earlier prosediff: run prosediff --setup-git again)"
            )
        if args.folders and old.is_file() and new.is_file():
            ap.error("OLD and NEW are files: use --files")
    if args.include is not None and not args.folders:
        ap.error("--include picks the files of two folders: it goes with --folders")
    if args.common_only and not args.folders:
        ap.error("--common-only picks the files of two folders: it goes with --folders")
    if args.paths and args.files:
        ap.error("--path picks files of a repository or of two folders, not of --files")
    if args.cached and args.target:
        ap.error("--cached compares BASE with the index: give no TARGET")
    if args.untracked and (args.target or args.cached):
        ap.error("--untracked needs the working tree: give no TARGET and no --cached")


def _output_path(args: argparse.Namespace, mode: str, fmt: str) -> Path:
    """Where the output goes: -o; with --open, a file in the temporary
    folder (git difftool -d gives two temporary folders, gone once prosediff
    returns); comparing two folders or two files, into the new folder or next
    to the new file (page_of); else diff.html (.diff, .wdiff) here."""
    output = args.output
    if output is None and args.open:
        output = default_output(fmt)
    if output is None:
        output = page_of(mode, args.repo, args.base, FORMATS[fmt])
    if output is None:
        output = Path("diff").with_suffix(FORMATS[fmt])
    return output


def _setup_git(repo: Path | None) -> int:
    try:
        done = setup_git(repo)
    except SetupError as e:
        return _fail(str(e))
    print("\n".join(done))
    print(
        "git diff now shows Word and OpenDocument files as text; "
        "git difftool -d -t prosediff opens a prosediff HTML report."
    )
    return 0


def _to_markdown(path: Path, changes: str) -> int:
    """The Markdown of a document on stdout, as bytes: UTF-8 whatever the
    console's encoding, for git to read."""
    try:
        data = path.read_bytes()
        text = document_to_markdown(data, document_name(data, path.name), changes)
    except (OSError, SourceError) as e:
        return _fail(str(e))
    sys.stdout.flush()
    sys.stdout.buffer.write(text)
    sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
