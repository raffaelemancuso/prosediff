"""prosediff --setup-git: git's own commands made to show documents as prose.

Two things are set, for one repository or (global) for every one:

- a textconv driver, "prosediff", with the attributes that give it the Word
  and OpenDocument files and the PDFs: git diff, git log -p and git show then show the
  Markdown prosediff reads a document into, instead of "Binary files
  differ" (the attributes of one repository go in .git/info/attributes,
  which is not committed; the global ones in git's global attributes file);
- a difftool, "prosediff": git difftool -t prosediff opens a prosediff HTML report
  for each changed file, git difftool -d -t prosediff one HTML report for them all.

Both run this Python with -m prosediff, so they work wherever prosediff was
installed, uv tool or virtual environment, whether its scripts are on PATH
or not; a ready-made prosediff runs itself. prosediff --setup-git --undo
removes them.
"""

import os
import sys
import zipfile
from io import BytesIO
from pathlib import Path

from prosediff.diff import run_checked
from prosediff.frozen import program
from prosediff.sources import is_document

# git config answers at once (seconds).
GIT_TIMEOUT = 60

DRIVER = "prosediff"
ATTRIBUTES = ("*.docx diff=prosediff", "*.odt diff=prosediff", "*.pdf diff=prosediff")


class SetupError(RuntimeError):
    """git could not be configured."""


def command() -> str:
    """This Python running prosediff, or the ready-made prosediff, for git's
    shell: quoted, with forward slashes (git runs these commands with sh, on
    Windows too)."""
    if exe := program("prosediff"):
        return f'"{exe.as_posix()}"'
    return f'"{Path(sys.executable).as_posix()}" -m prosediff'


def git(*args: str, cwd: Path | None = None) -> str:
    try:
        done = run_checked(
            ["git", *args],
            what=f"git {' '.join(args)}",
            timeout=GIT_TIMEOUT,
            error=SetupError,
            ok=(0, 1),  # 1: git config --get found nothing
            cwd=cwd,
            text=True,
            encoding="utf-8",
        )
    except FileNotFoundError:
        raise SetupError("git is not on PATH") from None
    return done.stdout.strip()


def attributes_file(repo: Path | None) -> Path:
    """Where the attributes go: the repository's .git/info/attributes, or
    the global attributes file (core.attributesFile, else git's default)."""
    if repo is not None:
        path = git("rev-parse", "--path-format=absolute", "--git-path", "info/attributes", cwd=repo)
        return Path(path)
    configured = git("config", "--global", "--get", "core.attributesFile")
    if configured:
        return Path(configured).expanduser()
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "git" / "attributes"


def scope_of(repo: Path | None) -> tuple[Path | None, list[str]]:
    """The top of the repository repo belongs to (None: the user), and the
    git config command for it."""
    if repo is None:
        return None, ["config", "--global"]
    top = git("rev-parse", "--show-toplevel", cwd=repo)
    if not top:
        raise SetupError(f"not a git repository: {repo}")
    return Path(top), ["config", "--local"]


def setup_git(repo: Path | None) -> list[str]:
    """Set the textconv driver, its attributes and the difftool, for the
    repository repo belongs to, or for the user when repo is None. Returns
    what was set, one line each."""
    repo, scope = scope_of(repo)
    run = command()
    settings = {
        f"diff.{DRIVER}.textconv": f"{run} --to-markdown",
        # two files, or with git difftool -d two folders
        f"difftool.{DRIVER}.cmd": (
            'if [ -d "$LOCAL" ]; then mode=--folders; else mode=--files; fi; '
            f'{run} "$mode" "$LOCAL" "$REMOTE" --open'
        ),
    }
    done = []
    for key, value in settings.items():
        git(*scope, key, value, cwd=repo)
        done.append(f"git {' '.join(scope)} {key} '{value}'")
    path = attributes_file(repo)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    missing = [a for a in ATTRIBUTES if a not in lines]
    if missing:
        with open(path, "a", encoding="utf-8", newline="\n") as f:
            if lines and path.read_bytes()[-1:] != b"\n":
                f.write("\n")
            f.write("\n".join(missing) + "\n")
    done += [f"{path}: {a}" for a in ATTRIBUTES]
    return done


def undo_git(repo: Path | None) -> list[str]:
    """Remove what setup_git set, and only that: the two config sections, the
    attribute lines, and the attributes file if nothing else is left in it.
    Returns what was removed, one line each (none: nothing was set)."""
    repo, scope = scope_of(repo)
    done = []
    for section in (f"diff.{DRIVER}", f"difftool.{DRIVER}"):
        # --remove-section fails on a missing section: look first
        if git(*scope, "--get-regexp", "^" + section.replace(".", r"\.") + r"\.", cwd=repo):
            git(*scope, "--remove-section", section, cwd=repo)
            done.append(f"git {' '.join(scope)} --remove-section {section}")
    path = attributes_file(repo)
    if path.is_file():
        lines = path.read_bytes().decode("utf-8").splitlines(keepends=True)
        kept = [line for line in lines if line.rstrip("\r\n") not in ATTRIBUTES]
        removed = [line.rstrip("\r\n") for line in lines if line not in kept]
        if removed:
            done += [f"{path}: removed {a}" for a in removed]
            if "".join(kept).strip():
                path.write_bytes("".join(kept).encode("utf-8"))
            else:
                path.unlink()
                done.append(f"{path}: deleted, nothing else was in it")
    return done


def document_name(data: bytes, name: str) -> str:
    """The name to read a document under: its own when it says what it is,
    else .pdf, .odt or .docx by its content (git may hand textconv a file whose
    name has lost its extension)."""
    if is_document(name):
        return name
    if data.startswith(b"%PDF"):
        return name + ".pdf"
    try:
        with zipfile.ZipFile(BytesIO(data)) as z:
            if z.read("mimetype").startswith(b"application/vnd.oasis.opendocument.text"):
                return name + ".odt"
    except (zipfile.BadZipFile, KeyError):
        pass
    return name + ".docx"
