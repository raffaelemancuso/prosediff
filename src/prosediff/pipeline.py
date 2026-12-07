"""What a run of prosediff does, asked for by the command line
(prosediff.cli) or the window (prosediff.gui) alike: compare two versions,
or read one file alone; have an AI assess the changes, or review the file,
and, apart, say whether the new text reads as written by an AI; write the
output. Each front end turns its own input into a Run, and reports the
Result, and the errors, its own way."""

import contextlib
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path

from prosediff.assess import Assessment, AssessRequest
from prosediff.diff import (
    AUTO_ENCODING,
    CONTEXT,
    Comparison,
    Options,
    compare,
    compare_paths,
    review_diff,
    review_file,
)
from prosediff.history import estimate, record, usually
from prosediff.language import DEFAULT
from prosediff.render import assess_comparison, write_output
from prosediff.sources import FOLDER_FILES, SourceError


class OutputError(ValueError):
    """The output cannot be written as asked (a document of tracked changes
    of anything but two such documents), told apart from the comparison's
    errors."""


@dataclass
class Run:
    """One run of prosediff.

    mode: "git" (old: the repository, new: the base, target: a ref, None
    for the working tree; cached: the index instead; untracked: new files
    too), "files" or "folders" (old and new; include: the folders' files;
    common_only: only those in both),
    or "review" (old: the file request's AI reviews alone). paths limit what
    is compared. The output goes to output, as fmt (one of render.FORMATS),
    the prose compared as split says. request: the AI that assesses (None:
    none), and its checks, each a call of its own, asked together: general,
    its assessment of the changes (or review of the file); ai_writing,
    whether the new text reads as written by an AI; citations, a check of
    the citations the changes added (every citation, of a file reviewed);
    documents: the AI's Word or OpenDocument documents put in the HTML
    report.
    """

    mode: str
    old: str
    output: Path
    new: str = ""
    target: str | None = None
    cached: bool = False
    untracked: bool = False
    paths: list[str] | None = None
    include: str | None = FOLDER_FILES
    common_only: bool = False
    options: Options = field(default_factory=Options)
    fmt: str = "html"
    split: str = "paragraph"
    align: str = "left"
    request: AssessRequest | None = None
    ai_writing: bool = False
    documents: bool = True
    general: bool = True
    citations: bool = False

    @property
    def checks(self) -> list[str]:
        """The checks the AI is asked for (assess.CHECKS)."""
        on = {"assessment": self.general, "writing": self.ai_writing, "citations": self.citations}
        return [c for c, asked in on.items() if asked]


def request_of(src: object) -> AssessRequest | None:
    """The AI src.assess names (none: None), asked as src's assess_*
    fields say: the command line's arguments and the window's settings name
    them alike."""
    if not src.assess:
        return None
    return AssessRequest(
        src.assess,
        effort=src.assess_effort or "",
        context=src.assess_context,
        instructions=src.assess_instructions or "",
        timeout=src.assess_timeout,
        save_prompt=src.assess_save_prompt,
        annotate=src.assess_annotate,
        author=src.assess_author or "",
        system=src.assess_prompt or "",
        writing_system=src.assess_writing_prompt or "",
        citations_system=src.assess_citations_prompt or "",
        edits=src.assess_edits,
        files=files_of(src),
        # only with the question of AI writing asked
        mark_writing=src.assess_ai_writing and src.assess_mark_ai_writing,
    )


def files_of(src: object) -> tuple[str, ...]:
    """The other files src sends the AI as context: the command line's
    --assess-file, each given; the window's, separated by ";", only while
    its switch is on."""
    files = src.assess_files or ()
    if isinstance(files, str):
        files = files.split(";")
    if not getattr(src, "assess_send_files", True):
        return ()
    return tuple(f.strip() for f in files if f.strip())


def options_of(src: object, comparing: bool = True, **more) -> Options:
    """The Options src's fields say, the command line's arguments and the
    window's settings naming them alike: those that read the files and,
    comparing, those of a comparison named the same; more, the others (the
    context, the moved lines and passages), each front end's own way. A
    field left empty takes its default."""
    options = {
        "md_filter": src.md_filter or None,
        "comments": src.comments or "markers",
        "empty_comments": src.empty_comments,
        "skip_resolved": src.skip_resolved,
        "docx_changes": src.docx_changes,
        "language": src.language or DEFAULT,
        "encoding": src.encoding or AUTO_ENCODING,
    }
    if comparing:
        options |= {
            "ignore_whitespace": src.ignore_whitespace,
            "max_hidden": src.max_hidden,
            "move_passages": src.move_passages,
        }
    return Options(**options, **more)


@dataclass
class Result:
    """What a run made: the output's path (another when it was locked),
    the comparison, and the AI's checks: its assessment, its AI-writing
    assessment and its check of the citations (None when not asked, or the
    preview not approved; a failed one holds its error)."""

    path: Path
    comparison: Comparison
    assessment: Assessment | None = None
    writing: Assessment | None = None
    citations: Assessment | None = None
    # where the AI's answers were kept (prosediff.saved); None when not
    saved: Path | None = None


def analysed(mode: str, old: str, new: str = "") -> Callable[[str | Path], bool]:
    """Whether a file is one of those analysed: the file reviewed or one of
    the two compared ("files", "review"), or a file inside either folder
    ("folders") or inside the repository ("git"). A context file may not be
    one: the AI would be sent it twice, as what to assess and as what to
    draw on."""
    # comparing git versions, new is a ref, not a path
    sides = [Path(p).resolve() for p in ((old,) if mode == "git" else (old, new)) if p]

    def within(path: str | Path) -> bool:
        p = Path(path).resolve()
        if mode in ("files", "review"):
            return p in sides
        return any(p == s or s in p.parents for s in sides)

    return within


def check_context(run: Run) -> None:
    """SourceError when a context file sent to the AI is one of the files
    analysed (analysed)."""
    if run.request is None or not run.request.files:
        return
    within = analysed(run.mode, run.old, run.new)
    clash = [f for f in run.request.files if within(f)]
    if clash:
        names = ", ".join(Path(f).name for f in clash)
        raise SourceError(
            f"{names}: analysed, so not sent to the AI as a context file too; "
            "take it out of the other files"
        )


def fixes_shown(run: Run, assessment: Assessment) -> tuple[Comparison, Assessment] | None:
    """A review's report as a diff of the file and the file as the AI's
    fixes leave it (review_diff), and the assessment to show with it: the
    problems fixed marked on the file's side, the others on the fixed one's.
    None when no fix applies."""
    from prosediff.aidocs import with_fixes

    fixed: set[int] = set()

    def edit(lines: list[str]) -> list[str]:
        out, done = with_fixes(lines, assessment.annotations)
        fixed.update(done)
        return out

    comparison = review_diff(run.old, edit, run.options)
    if not fixed:
        return None
    marked = [
        replace(n, side="old") if k in fixed else n for k, n in enumerate(assessment.annotations)
    ]
    return comparison, replace(assessment, annotations=marked)


# How long the other checks wait for the AI to read the first one's
# request, to find what they share in its cache; an AI that does not say
# when it has (Codex) makes them wait this long, or until the first is done.
STAGGER_S = 30


def execute(
    run: Run,
    progress: Callable[[str], None] = lambda stage: None,
    approve: Callable[[Path], bool] | None = None,
    live: Callable[[str, list[str]], None] | None = None,
    saved: tuple[Assessment | None, Assessment | None, Assessment | None] | None = None,
) -> Result:
    """Do run, telling progress each stage as it starts ("Comparing…"):
    asking the AI, with how long it usually takes (prosediff.history), and
    telling live, given, what the model is doing meanwhile ("thinking, about
    3,481 tokens written") and what happened since it last told it (the
    lines of a progress log, Live.news). With approve, an HTML report with an AI to
    assess the changes is first written without the assessment, and
    approve, given its path, says whether the text goes to the AI; a file
    reviewed alone has no preview. The AI's answers are kept beside the HTML
    report (prosediff.saved); saved, answers kept so before, are used in
    place of asking the AI again."""
    reviewing = run.mode == "review"
    if saved is None:
        check_context(run)
    # the fingerprints of the files read, kept with the AI's answers, taken
    # now: a file edited while the AI thinks is not the one it read
    inputs = None
    if run.request is not None and run.fmt == "html" and saved is None:
        from prosediff.saved import fingerprints

        inputs = fingerprints(run)
    if reviewing:
        progress("Reading the file…")
        comparison, sentences, split = review_file(run.old, run.options), None, "paragraph"
    else:

        def compared(options: Options) -> Comparison:
            if run.split != "both":
                progress("Comparing…")
            else:
                unit = "sentence" if options.by_sentence else "paragraph"
                progress(f"Comparing {unit} by {unit}…")
            if run.mode == "git":
                return compare(
                    run.old,
                    run.new,
                    run.target,
                    options,
                    paths=run.paths,
                    cached=run.cached,
                    untracked=run.untracked,
                    progress=progress,
                )
            return compare_paths(
                run.old,
                run.new,
                options,
                paths=run.paths,
                include=run.include,
                common_only=run.common_only,
                progress=progress,
            )

        # paragraph by paragraph, sentence by sentence, or both (the paragraphs first)
        comparison = compared(replace(run.options, by_sentence=run.split == "sentence"))
        sentences = (
            compared(replace(run.options, by_sentence=True)) if run.split == "both" else None
        )
        split = run.split
    kept_run = None
    if run.fmt == "html":
        from prosediff.saved import run_record  # it reads Run from here

        kept_run = run_record(run, run.output, inputs)
    writer = partial(
        write_output,
        path=run.output,
        fmt=run.fmt,
        paths=run.paths,
        align=run.align,
        context=CONTEXT if reviewing else run.options.context,
        sentences=sentences,
        split=split,
        documents=run.documents,
        run=kept_run,
    )
    write = partial(writer, comparison)
    # no other format has a place for the assessment
    ask = run.request is not None and run.fmt == "html" and saved is None
    if ask and approve is not None and not reviewing:
        progress("Writing the preview…")
        write()
        if not approve(run.output):
            return Result(run.output, comparison)
    assessment, writing, citations = saved or (None, None, None)
    if ask and run.checks:
        ai = run.request.spec
        report = (
            (lambda tracked: live(tracked.describe(), tracked.news())) if live is not None else None
        )
        kinds = {"assessment": "value", "writing": "writing", "citations": "citations"}
        whats = {
            "assessment": "to review the file" if reviewing else "to assess the changes",
            "writing": "to say whether the "
            + ("file" if reviewing else "new text")
            + " reads as written by an AI",
            "citations": "to check the " + ("file's citations" if reviewing else "new citations"),
        }
        spans = [
            estimate(
                ai, run.request.effort, "review" if reviewing and c == "assessment" else kinds[c]
            )
            for c in run.checks
        ]
        known = [s for s in spans if s is not None]
        # the checks run together: as long as the longest
        span = usually((max(s[0] for s in known), max(s[1] for s in known))) if known else ""
        asking = [whats[c] for c in run.checks]
        asking = ", ".join(asking[:-1]) + (" and " if len(asking) > 1 else "") + asking[-1]
        progress(f"Asking {ai} {asking}{f' ({span})' if span else ''}…")

        # the first check's request read by the AI (it starts answering)
        read = threading.Event()

        def heard(tracked) -> None:
            if tracked.input_tokens or tracked.phase in ("thinking", "writing the answer"):
                read.set()
            if report is not None:
                report(tracked)

        def asked(check: str, first: bool = False) -> Assessment:
            try:
                made = assess_comparison(
                    comparison, run.request, kind=kinds[check], report=heard if first else report
                )
            finally:
                read.set()
            record(made, len(made.system) + len(made.prompt))
            return made

        # the others once the AI has read the first: the material they
        # share, read once, is in its cache for them (assess.SHARED)
        with ThreadPoolExecutor(max_workers=len(run.checks)) as pool:
            first, *others = run.checks
            futures = {first: pool.submit(asked, first, True)}
            if others:
                read.wait(STAGGER_S)
            futures |= {c: pool.submit(asked, c) for c in others}
            made = {c: f.result() for c, f in futures.items()}
        assessment, writing, citations = (
            made.get(c) for c in ("assessment", "writing", "citations")
        )
    assessment_shown = assessment
    if (
        reviewing
        and assessment is not None
        and assessment.annotations
        and (shown := fixes_shown(run, assessment))
    ):
        # the documents to download made of the file and the assessment as they are
        write = partial(writer, shown[0], documents_of=(comparison, assessment))
        assessment_shown = shown[1]
    progress(
        "Writing the report…"
        if run.fmt == "html"
        else "Writing the document…"
        if run.fmt in ("docx", "odt")
        else "Writing the diff…"
    )
    try:
        path = write(assessment=assessment_shown, writing=writing, citations=citations)
    except ValueError as e:  # a .docx or .odt of anything but two such documents
        raise OutputError(str(e)) from e
    kept = None
    if any((assessment, writing, citations)) and run.fmt == "html" and saved is None:
        from prosediff.saved import save  # it reads Run from here

        with contextlib.suppress(OSError):  # the report stands without it
            kept = save(run, path, assessment, writing, inputs, citations)
    return Result(path, comparison, assessment, writing, citations, kept)
