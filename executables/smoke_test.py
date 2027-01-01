# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow", "websocket-client"]
# ///
"""Try the ready-made programs as someone who downloads them would: the
archive unpacked in a new folder, each program run from there.

    uv run executables/smoke_test.py \\
        dist/executables/prosediff_VERSION_SYSTEM.zip [--shots FOLDER]

It compares Word, OpenDocument, PDF and Markdown files, sets git up in a new
repository, asks each AI's SDK for its models (none is asked anything that
costs), opens the window, compares two files in it and waits for the report.
--shots keeps a picture of each window. prosediff's settings, its log and
Windows' registration of its links are the test's own, not the user's.
"""

import argparse
import base64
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

import websocket
from PIL import ImageGrab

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


class Page:
    """A page of the window, driven through its web view's debugging port."""

    def __init__(self, target: dict) -> None:
        # no origin: a web view refuses those it does not know
        self.socket = websocket.create_connection(
            target["webSocketDebuggerUrl"], timeout=60, suppress_origin=True
        )
        self.asked = 0

    def ask(self, method: str, **params) -> dict:
        self.asked += 1
        self.socket.send(json.dumps({"id": self.asked, "method": method, "params": params}))
        while (answer := json.loads(self.socket.recv())).get("id") != self.asked:
            pass  # what the page says by itself
        assert "error" not in answer, answer
        return answer["result"]

    def value(self, script: str):
        done = self.ask("Runtime.evaluate", expression=script, returnByValue=True)
        assert "exceptionDetails" not in done, done
        return done["result"].get("value")

    def picture(self, path: Path) -> None:
        path.write_bytes(base64.b64decode(self.ask("Page.captureScreenshot")["data"]))


def pages(port: int) -> list[dict]:
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=5) as r:
        return [page for page in json.load(r) if page["type"] == "page"]


def compare_in_page(port: int, shots: Path, window: subprocess.Popen) -> None:
    """The fields filled in from the arguments, Compare clicked, the report
    shown."""
    page = Page(pages(port)[0])
    field = "document.querySelector('#f-old')?.value"
    old = wait_for("file in the window", lambda: page.value(field), 30, window)
    assert old.endswith("old.docx"), old
    page.picture(shots / "window.png")
    page.value("document.querySelector('#run').click()")

    def shown() -> dict | None:
        return next((p for p in pages(port) if "_vs_" in p["url"]), None)

    report = Page(wait_for("report", shown, 90, window))
    text = "document.readyState === 'complete' && document.body.innerText"
    assert "Galileo" in wait_for("text in the report", lambda: report.value(text), 30, window)
    report.picture(shots / "report.png")


def press_on_mac(window: subprocess.Popen) -> None:
    script = (
        'tell application "System Events"\n'
        f"set frontmost of (first process whose unix id is {window.pid}) to true\n"
        "delay 1\nkey code 36 using control down\nend tell"
    )
    subprocess.run(["osascript", "-e", script], check=True, timeout=60)


def press_on_windows(window: subprocess.Popen) -> None:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(handle, _) -> bool:
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(wintypes.HWND(handle), ctypes.byref(owner))
        if owner.value == window.pid and user32.IsWindowVisible(wintypes.HWND(handle)):
            found.append(wintypes.HWND(handle))
        return True

    user32.EnumWindows(visit, 0)
    assert found, "the program shows no window"
    top, keep_size = wintypes.HWND(-1), 1
    user32.SetWindowPos(found[0], top, 0, 0, 0, 0, keep_size)
    area, corner = wintypes.RECT(), wintypes.POINT()
    user32.GetClientRect(found[0], ctypes.byref(area))
    user32.ClientToScreen(found[0], ctypes.byref(corner))
    # the page's margin clicked, where nothing is, then the keys
    user32.SetCursorPos(corner.x + 5, corner.y + area.bottom // 2)
    for button in (0x0002, 0x0004):
        user32.mouse_event(button, 0, 0, 0, 0)
    time.sleep(1)
    control, enter, up = 0x11, 0x0D, 2
    for key, way in ((control, 0), (enter, 0), (enter, up), (control, up)):
        user32.keybd_event(key, 0, way, 0)


def compare_by_keys(new: Path, shots: Path, window: subprocess.Popen) -> None:
    """Without a debugging port: Ctrl+Enter, which runs the comparison, is
    typed, and the report waited for on disk."""
    time.sleep(10)
    ImageGrab.grab().save(shots / "window.png")
    (press_on_mac if sys.platform == "darwin" else press_on_windows)(window)
    wait_for("report", lambda: list(new.parent.glob("*.html")), 90, window)
    time.sleep(6)
    ImageGrab.grab().save(shots / "report.png")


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
        by_keys = sys.platform == "darwin"  # its web view has no debugging port
        if not by_keys:
            try:
                wait_for("web view", lambda: pages(port), 60, window)
            except AssertionError:
                # WebView2 opens none on GitHub's Windows Server 2025
                # (actions/runner-images#14738); never the keys of a computer in use
                by_keys = sys.platform == "win32" and "CI" in os.environ
                if not by_keys:
                    raise
        if by_keys:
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
    return f"two files compared in the window{' by keys' * by_keys}, the report shown"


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
