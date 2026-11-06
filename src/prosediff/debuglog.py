"""prosediff's own log, to find out afterwards what a run did and why it failed.

Each run, from the command line or the window, is noted in prosediff.log:
how it was called (the arguments, the window's settings), each stage, the
files compared, and its end: the result, or the error with its traceback.
last_run.json holds the last run alone, with every option it was given, to
run it again. Both are in the logs folder of prosediff's settings folder
(prosediff.history.config_dir), or in the folder PROSEDIFF_LOG_DIR names;
the log is moved to prosediff.log.1 once past LOG_LIMIT bytes, so it never
grows past about twice that.

Nothing here may stop prosediff: a log that cannot be written is left out.
"""

from __future__ import annotations

import dataclasses
import json
import os
import platform
import sys
import time
import traceback
from pathlib import Path

from prosediff import history

LOG_NAME = "prosediff.log"
LAST_RUN = "last_run.json"
LOG_LIMIT = 2_000_000  # bytes, before the log is moved aside
ENV_DIR = "PROSEDIFF_LOG_DIR"


def log_dir() -> Path:
    """Where the log and the last run are kept."""
    return Path(os.environ.get(ENV_DIR) or history.config_dir() / "logs")


def plain(value: object) -> object:
    """value as JSON can hold it: a dataclass as its fields, a path as text,
    anything else unknown as its repr."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: plain(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [plain(v) for v in value]
    if isinstance(value, str | int | float | bool) or value is None:
        return value
    if isinstance(value, Path):
        return str(value)
    return repr(value)


def write(line: str) -> None:
    """A line at the end of the log, with the time and the process."""
    try:
        folder = log_dir()
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / LOG_NAME
        if path.exists() and path.stat().st_size > LOG_LIMIT:
            path.replace(path.with_name(LOG_NAME + ".1"))
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with path.open("a", encoding="utf-8") as f:
            for part in line.splitlines() or [""]:
                f.write(f"{stamp} [{os.getpid()}] {part}\n")
    except OSError:
        pass


def _version() -> str:
    from prosediff.render import package_version

    return package_version("unknown")


def started(source: str, argv: list[str], settings: object = None) -> None:
    """A run begins: source is "cli" or "gui", argv its arguments, settings
    what it was given besides (the window's Settings). Kept in the log, and
    in last_run.json in place of the run before."""
    record = {
        "started": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source": source,
        "prosediff": _version(),
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "cwd": os.getcwd(),
        "argv": list(argv),
        "settings": plain(settings),
    }
    write(f"--- {source} run, prosediff {record['prosediff']}, argv {json.dumps(list(argv))}")
    if settings is not None:
        write("settings " + json.dumps(record["settings"], ensure_ascii=False))
    try:
        folder = log_dir()
        folder.mkdir(parents=True, exist_ok=True)
        (folder / LAST_RUN).write_text(
            json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except OSError:
        pass


def stage(text: str) -> None:
    """A stage of the run ("Comparing…", "File 2 of 4: paper.docx")."""
    write(f"stage {text}")


def finished(outcome: str) -> None:
    """The run's end, as said: its result or exit status."""
    write(f"end {outcome}")
    _note_last({"ended": time.strftime("%Y-%m-%d %H:%M:%S"), "outcome": outcome})


def failed(error: BaseException) -> None:
    """The run stopped on error: its traceback, in the log and in last_run.json."""
    text = "".join(traceback.format_exception(error))
    write(f"error {type(error).__name__}: {error}\n{text}")
    _note_last(
        {
            "ended": time.strftime("%Y-%m-%d %H:%M:%S"),
            "outcome": f"error {type(error).__name__}: {error}",
            "traceback": text,
        }
    )


def _note_last(fields: dict) -> None:
    """fields added to last_run.json, when it is there to add them to."""
    try:
        path = log_dir() / LAST_RUN
        record = json.loads(path.read_text(encoding="utf-8"))
        record.update(fields)
        path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    except (OSError, ValueError):
        pass
