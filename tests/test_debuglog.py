"""prosediff's own log (prosediff.debuglog): how each run was called, its
stages and its end, and the last run's options in last_run.json."""

import json

from prosediff import debuglog
from prosediff.cli import main
from prosediff.gui import Settings


def last_run() -> dict:
    return json.loads((debuglog.log_dir() / debuglog.LAST_RUN).read_text(encoding="utf-8"))


def log_text() -> str:
    return (debuglog.log_dir() / debuglog.LOG_NAME).read_text(encoding="utf-8")


def test_a_run_is_kept_with_its_settings_and_its_error():
    """The settings given are kept whole in last_run.json, the run before
    replaced; an error adds its traceback, to the log too."""
    debuglog.started("gui", ["old"], Settings(mode="git"))
    debuglog.started("gui", [], Settings(mode="folders", old_folder="C:/a b", new_folder="C:/c"))
    debuglog.stage("File 1 of 2: paper.docx")
    try:
        [][1]
    except IndexError as e:
        debuglog.failed(e)
    record = last_run()
    assert record["source"] == "gui" and record["argv"] == []
    assert record["settings"]["mode"] == "folders" and record["settings"]["old_folder"] == "C:/a b"
    assert record["outcome"].startswith("error IndexError") and "Traceback" in record["traceback"]
    text = log_text()
    assert "stage File 1 of 2: paper.docx" in text and "IndexError" in text


def test_the_command_line_is_kept(tmp_path):
    """A command line's arguments and exit status, the files compared among
    its stages."""
    a, b = tmp_path / "v1.md", tmp_path / "v2.md"
    a.write_text("One.\n")
    b.write_text("Two.\n")
    args = ["--files", str(a), str(b), "-o", str(tmp_path / "out.html")]
    assert main(args) == 0
    record = last_run()
    assert record["source"] == "cli" and record["argv"] == args
    assert record["outcome"] == "exit status 0"


def test_the_log_is_moved_aside_when_long(monkeypatch):
    monkeypatch.setattr(debuglog, "LOG_LIMIT", 100)
    for k in range(10):
        debuglog.write(f"line {k} " + "x" * 20)
    folder = debuglog.log_dir()
    assert (folder / (debuglog.LOG_NAME + ".1")).is_file()
    assert (folder / debuglog.LOG_NAME).stat().st_size < 300


def test_a_log_that_cannot_be_written_stops_nothing(tmp_path, monkeypatch):
    blocker = tmp_path / "a file"
    blocker.write_text("")
    monkeypatch.setenv(debuglog.ENV_DIR, str(blocker / "logs"))  # inside a file: no folder
    debuglog.started("cli", ["x"])
    debuglog.stage("Comparing…")
    debuglog.finished("exit status 0")
