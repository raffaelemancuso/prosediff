"""Try the ready-made programs as someone who downloads them would: the
archive unpacked in a new folder, each program run from there.

    uv run --no-project --with playwright python executables/smoke_test.py \\
        dist/executables/prosediff_VERSION_SYSTEM.zip [--shots FOLDER]

It compares Word, OpenDocument, PDF and Markdown files, sets git up in a new
repository, asks each AI's SDK for its models (none is asked anything that
costs), opens the window, compares two files in it and waits for the report.
--shots keeps a picture of each window. prosediff's settings, its log and
Windows' registration of its links are the test's own, not the user's.
"""

import argparse
import contextlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OLD, NEW = ROOT / "docs" / "free_fall_old.docx", ROOT / "docs" / "free_fall_new.docx"
RICH = ROOT / "tests" / "data" / "ai_rich"
LINK_KEY = r"Software\Classes\prosediff-smoke-test"
SUFFIX = ".exe" if sys.platform == "win32" else ""
MISSING_EXTRA = "install prosediff with its"


def unpack(archive: Path, into: Path) -> Path:
    """The folder of the programs, in the archive unpacked as the system does
    (or a folder unpacked already, copied)."""
    if archive.is_dir():
        shutil.copytree(archive, into / archive.name, symlinks=True)
    elif archive.name.endswith(".tar.gz"):
        with tarfile.open(archive) as t:
            t.extractall(into, filter="tar")
    elif sys.platform == "darwin":
        subprocess.run(["ditto", "-x", "-k", archive, into], check=True)
    else:
        with zipfile.ZipFile(archive) as z:
            z.extractall(into)
    (top,) = into.iterdir()
    for text in ("LICENSE.txt", "THIRD_PARTY_LICENSES.txt"):
        assert (top / text).stat().st_size > 500, text
    return top / "prosediff.app" / "Contents" / "MacOS" if sys.platform == "darwin" else top


class Programs:
    """The programs under test, and the folders and settings of the test."""

    def __init__(self, folder: Path, work: Path) -> None:
        self.folder, self.work = folder, work
        self.env = os.environ | {
            "APPDATA": str(work / "settings"),
            "XDG_CONFIG_HOME": str(work / "settings"),
            "PROSEDIFF_LINK_KEY": LINK_KEY,
            "GIT_CONFIG_GLOBAL": str(work / "gitconfig"),
            "GIT_CONFIG_NOSYSTEM": "1",
        }
        # git from PATH, not one a developer's environment names
        self.env.pop("GIT_PYTHON_GIT_EXECUTABLE", None)

    def path(self, name: str) -> str:
        return str(self.folder / f"{name}{SUFFIX}")

    def run(self, *args, name="prosediff", ok=0, env=None, cwd=None) -> str:
        """What the program prints, its exit status checked (ok None: any)."""
        done = subprocess.run(
            [self.path(name), *map(str, args)],
            capture_output=True,
            env=env or self.env,
            cwd=cwd or self.work,
            timeout=90,
        )
        said = (done.stdout + done.stderr).decode("utf-8", errors="replace")
        assert ok is None or done.returncode == ok, f"{args}: {done.returncode}\n{said}"
        assert "Traceback" not in said, said
        return said


def check_version(p: Programs) -> str:
    expected = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    said = p.run("--version").strip()
    assert said == f"prosediff {expected['project']['version']}", said
    return said


def check_report(p: Programs) -> str:
    report = p.work / "report.html"
    said = p.run("--files", OLD, NEW, "-o", report).strip()
    page = report.read_text(encoding="utf-8")
    assert "Galileo" in page and "fflate" in page, "the report lacks its text or its script"
    return said


def check_tracked(p: Programs) -> str:
    for suffix in ("docx", "odt"):
        out = p.work / f"tracked.{suffix}"
        p.run("--files", RICH / f"v1.{suffix}", RICH / f"v2.{suffix}", "-o", out)
        with zipfile.ZipFile(out) as z:
            part = z.read("word/document.xml" if suffix == "docx" else "content.xml")
        assert (b"<w:ins " if suffix == "docx" else b"tracked-changes") in part, suffix
    return "tracked changes in .docx and .odt"


def check_markdown(p: Programs) -> str:
    said = p.run("--files", RICH / "v1.md", RICH / "v2.md", "-o", p.work / "text.wdiff")
    assert "{+" in (p.work / "text.wdiff").read_text(encoding="utf-8")
    return said.strip()


def check_pdf(p: Programs) -> str:
    """A PDF with a line of text, written by hand: its text is read."""
    stream = b"BT /F1 12 Tf 72 720 Td (A body falls freely.) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    data, places = b"%PDF-1.4\n", []
    for n, body in enumerate(objects, 1):
        places.append(len(data))
        data += b"%d 0 obj\n%s\nendobj\n" % (n, body)
    table = b"".join(b"%010d 00000 n \n" % at for at in places)
    data += b"xref\n0 6\n0000000000 65535 f \n" + table
    data += b"trailer << /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % data.index(b"xref\n")
    pdf = p.work / "fall.pdf"
    pdf.write_bytes(data)
    said = p.run("--to-markdown", pdf)
    assert said.strip() == "A body falls freely.", said
    return "text read from a PDF"


def check_git(p: Programs) -> str:
    repo = p.work / "a repository"
    repo.mkdir()

    def git(*args) -> str:
        done = subprocess.run(
            ["git", "-c", "user.name=T", "-c", "user.email=t@example.org", *args],
            cwd=repo,
            env=p.env,
            capture_output=True,
            timeout=120,
        )
        said = (done.stdout + done.stderr).decode("utf-8", errors="replace")
        assert done.returncode == 0, said
        return said

    git("init", "-q")
    for version in (OLD, NEW):
        shutil.copyfile(version, repo / "fall.docx")
        git("add", ".")
        git("commit", "-q", "-m", version.stem)
    p.run("--setup-git", cwd=repo)
    shown = git("diff", "HEAD~1", "HEAD")
    assert "Binary files" not in shown and "\n+" in shown and "Galileo" in shown, shown
    p.run("--setup-git", "--undo", cwd=repo)
    return "git diff shows a Word file as text"


def check_ai(p: Programs) -> str:
    """Each AI's SDK is in the program: what stops it is the AI itself, not
    installed here or not running, never an extra to install."""
    said = {}
    for ai in ("claude", "codex", "ollama"):
        said[ai] = p.run("--list-models", ai, ok=None).strip()
        assert said[ai] and MISSING_EXTRA not in said[ai], said[ai]
        assert "No module named" not in said[ai], said[ai]
    return "; ".join(s.splitlines()[0][:90] for s in said.values())


def check_link(p: Programs) -> str:
    """A link opened by the program with no console, as Windows opens one."""
    url = "prosediff:open?file=" + urllib.parse.quote(str(OLD))
    p.run("--open-link", url, "--dry-run", name="prosediff-gui")
    return "prosediff-gui opens links"


def check_no_git(p: Programs) -> str:
    if sys.platform == "darwin":
        return "skipped: macOS always has a git"
    empty = {k: v for k, v in p.env.items() if k.upper() != "PATH"} | {"PATH": str(p.work)}
    said = p.run("--files", OLD, NEW, env=empty, ok=1)
    assert "git-scm.com" in said, said
    return "without git, it says to install it"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for(what: str, found, seconds: float, window: subprocess.Popen):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        assert window.poll() is None, f"the window closed: {window.returncode}"
        with contextlib.suppress(OSError):
            if value := found():
                return value
        time.sleep(0.5)
    raise AssertionError(f"no {what} within {seconds:.0f} seconds")


def compare_in_page(port: int, shots: Path, window: subprocess.Popen) -> None:
    """The window driven through the debugging port of its web view: its
    fields filled in from the arguments, Compare clicked, the report shown."""
    from playwright.sync_api import sync_playwright

    address = f"http://127.0.0.1:{port}"

    def pages() -> list[dict]:
        with urllib.request.urlopen(f"{address}/json", timeout=5) as r:
            return [page for page in json.load(r) if page["type"] == "page"]

    wait_for("web view", pages, 60, window)
    with sync_playwright() as playwright:
        context = playwright.chromium.connect_over_cdp(address).contexts[0]
        page = context.pages[0]
        page.wait_for_function("document.querySelector('#f-old')?.value", timeout=30_000)
        assert page.input_value("#f-old").endswith("old.docx"), page.input_value("#f-old")
        page.screenshot(path=shots / "window.png")
        page.click("#run")
        wait_for("report", lambda: len(pages()) > 1, 90, window)
    with sync_playwright() as playwright:  # anew: the report's page is there from the start
        context = playwright.chromium.connect_over_cdp(address).contexts[0]
        report = next(page for page in context.pages if "_vs_" in page.url or "old" in page.url)
        report.wait_for_load_state()
        assert "Galileo" in report.inner_text("body")
        report.screenshot(path=shots / "report.png")


def compare_by_keys(new: Path, shots: Path, window: subprocess.Popen) -> None:
    """macOS's web view has no debugging port: Ctrl+Enter, which runs the
    comparison, is typed, and the report waited for on disk."""
    time.sleep(10)
    subprocess.run(["screencapture", "-x", shots / "window.png"], check=True)
    script = (
        'tell application "System Events"\n'
        f"set frontmost of (first process whose unix id is {window.pid}) to true\n"
        "delay 1\nkey code 36 using control down\nend tell"
    )
    subprocess.run(["osascript", "-e", script], check=True, timeout=60)
    wait_for("report", lambda: list(new.parent.glob("*.html")), 90, window)
    time.sleep(6)
    subprocess.run(["screencapture", "-x", shots / "report.png"], check=True)


def check_window(p: Programs, shots: Path) -> str:
    """Two files compared in the window, which compares in a process of its
    own, and shows the report in another window."""
    drafts = p.work / "drafts"
    drafts.mkdir()
    old, new = drafts / "old.docx", drafts / "new.docx"
    shutil.copyfile(OLD, old)
    shutil.copyfile(NEW, new)
    port = free_port()
    env = p.env | {
        "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS": f"--remote-debugging-port={port}",
        "QTWEBENGINE_REMOTE_DEBUGGING": str(port),
    }
    window = subprocess.Popen([p.path("prosediff-gui"), str(old), str(new)], env=env, cwd=p.work)
    try:
        if sys.platform == "darwin":
            compare_by_keys(new, shots, window)
        else:
            compare_in_page(port, shots, window)
        assert window.poll() is None, "the window closed"
    finally:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(window.pid), "/T", "/F"], capture_output=True)
        else:
            window.terminate()
        window.wait(30)
    return "two files compared in the window, the report shown"


def forget_links() -> None:
    """The test's registration of prosediff's links taken off Windows."""
    if sys.platform == "win32":
        import winreg

        for key in (r"\shell\open\command", r"\shell\open", r"\shell", ""):
            with contextlib.suppress(OSError):
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, LINK_KEY + key)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("archive", type=Path)
    parser.add_argument("--shots", type=Path, help="keep the pictures of the windows here")
    args = parser.parse_args()
    checks = [
        check_version,
        check_report,
        check_tracked,
        check_markdown,
        check_pdf,
        check_git,
        check_ai,
        check_link,
        check_no_git,
    ]
    failed = 0
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporary:
        place = Path(temporary).resolve()
        (place / "My programs").mkdir()
        (place / "work").mkdir()
        shots = (args.shots or place / "shots").resolve()
        shots.mkdir(parents=True, exist_ok=True)
        p = Programs(unpack(args.archive.resolve(), place / "My programs"), place / "work")

        def attempt(check, *more) -> int:
            started = time.monotonic()
            try:
                result, said = "ok", check(p, *more)
            except Exception as e:
                result, said = "FAILED", f"{type(e).__name__}: {str(e)[:300]} ... {str(e)[-900:]}"
            took = time.monotonic() - started
            print(f"{result:6} {check.__name__[6:]} ({took:.1f} s): {said}", flush=True)
            return result == "FAILED"

        try:
            failed += attempt(check_version)  # alone: the first start, the disk cold
            with ThreadPoolExecutor(3) as pool:
                failed += sum(pool.map(attempt, checks[1:]))
            failed += attempt(check_window, shots)
        finally:
            forget_links()
    print(f"{failed} failed" if failed else "all passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
