"""What the ready-made programs run: prosediff, the command line, and
prosediff-gui, the window, told apart by the name of the program.

prosediff-gui --open-link URL opens a link of a report as the command line
does: it is what a link clicked runs on Windows, with no console."""

import multiprocessing
import os
import shutil
import sys
from pathlib import Path

NO_GIT = (
    "prosediff needs git, and it is not installed, or not on PATH.\n\n"
    "Install it from https://git-scm.com/downloads, then start prosediff again."
)
# Where programs are installed that a Mac's Finder does not look in: an app it
# starts has the system's PATH, not the one of a terminal.
MAC_FOLDERS = ("/opt/homebrew/bin", "/usr/local/bin", "~/.local/bin")


def prepare_environment() -> None:
    """The environment of the programs prosediff runs (git, Claude Code,
    Codex, a browser)."""
    if sys.platform == "linux":
        # PyInstaller has this program find its own libraries first; another
        # program must find the system's.
        original = os.environ.pop("LD_LIBRARY_PATH_ORIG", None)
        os.environ.pop("LD_LIBRARY_PATH", None)
        if original:
            os.environ["LD_LIBRARY_PATH"] = original
    if sys.platform == "darwin":
        folders = os.environ.get("PATH", "").split(os.pathsep)
        more = [str(Path(f).expanduser()) for f in MAC_FOLDERS]
        os.environ["PATH"] = os.pathsep.join(folders + [f for f in more if f not in folders])


def main() -> int | None:
    multiprocessing.freeze_support()  # the window compares in a process of its own
    window = Path(sys.executable).stem == "prosediff-gui"
    prepare_environment()
    if not (os.environ.get("GIT_PYTHON_GIT_EXECUTABLE") or shutil.which("git")):
        if not window:
            print(f"prosediff: {NO_GIT}", file=sys.stderr)
            return 1
        os.environ["GIT_PYTHON_REFRESH"] = "quiet"  # else importing prosediff stops here
        from prosediff.gui import show_error

        show_error(NO_GIT)
        return 1
    if window and sys.argv[1:2] != ["--open-link"]:
        from prosediff.gui import main as open_window

        return open_window()
    from prosediff.cli import main as command_line

    return command_line()


if __name__ == "__main__":
    sys.exit(main())
