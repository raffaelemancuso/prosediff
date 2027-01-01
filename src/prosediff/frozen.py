"""The ready-made programs, prosediff and prosediff-gui, built with
PyInstaller (executables/ in the repository): no Python runs them, so what
runs prosediff again later (git, a link clicked) runs the program itself."""

import sys
from pathlib import Path


def program(name: str) -> Path | None:
    """The ready-made program of this name ("prosediff", "prosediff-gui"), in
    the folder of the one running; None when a Python runs prosediff."""
    if not getattr(sys, "frozen", False):
        return None
    running = Path(sys.executable)
    return running.with_name(name + running.suffix)
