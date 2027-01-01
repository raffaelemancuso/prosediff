import os
import sys
import tempfile

import git
import pytest


class RepoBuilder:
    """A throwaway repository, committed to file by file."""

    def __init__(self, path):
        self.path = path
        self.repo = git.Repo.init(path)
        with self.repo.config_writer() as cw:
            cw.set_value("user", "name", "Tester")
            cw.set_value("user", "email", "tester@example.org")
            cw.set_value("core", "autocrlf", "false")
            # its own hooks (none), not those of a global core.hooksPath:
            # GitPython has Git Bash run a hook outside the repository by a
            # relative path, which misses it from under %TEMP% (Git Bash's /tmp)
            cw.set_value("core", "hooksPath", ".git/hooks")

    def write(self, rel, content):
        self.write_all({rel: content})

    def write_all(self, files):
        """Several files written and staged at once, as {path: content}."""
        for rel, content in files.items():
            p = self.path / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, bytes):
                p.write_bytes(content)
            else:
                p.write_bytes(content.encode("utf-8"))
        self.repo.git.add("--", *files)

    def remove(self, rel):
        self.repo.index.remove([rel], working_tree=True)

    def move(self, old, new):
        self.repo.index.move([old, new])

    def commit(self, message) -> str:
        return self.repo.index.commit(message).hexsha


@pytest.fixture
def builder(tmp_path):
    return RepoBuilder(tmp_path / "repo")


@pytest.fixture(autouse=True)
def own_temp_folder(tmp_path, monkeypatch):
    """The temporary folder is the test's own for the whole test:
    render.default_output asks tempfile for it at call time, so the HTML
    reports made by default go with tmp_path instead of piling up in the
    system's temporary folder. The environment says the same to the
    processes a test starts (git difftool running prosediff)."""
    folder = tmp_path / "tmp"
    folder.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(folder))
    for name in ("TMPDIR", "TEMP", "TMP"):
        monkeypatch.setenv(name, str(folder))


@pytest.fixture
def ready_made(tmp_path, monkeypatch):
    """prosediff as the ready-made program PyInstaller builds (executables/):
    sys.frozen set, and sys.executable the program itself, in the folder
    this returns; no Python to run with -m."""
    folder = tmp_path / "ready made"
    suffix = ".exe" if sys.platform == "win32" else ""
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(folder / f"prosediff{suffix}"))
    return folder


def two_versions(builder):
    """doc.md committed twice: a subject and a new version with markup to
    escape."""
    builder.write("doc.md", "Hello world.\nSecond line.\n")
    base = builder.commit("first <draft>")
    builder.write("doc.md", "Hello there.\nSecond line.\n<script>x</script>\n")
    target = builder.commit("second")
    return builder, base, target


@pytest.fixture(scope="module")
def two_commits(tmp_path_factory):
    """two_versions, built once for the module: its tests must not change it."""
    b, base, target = two_versions(RepoBuilder(tmp_path_factory.mktemp("two_commits") / "repo"))
    yield b, base, target
    b.repo.close()


@pytest.fixture(scope="session")
def history(tmp_path_factory):
    """A repository with five commits of doc.md, an uncommitted change and an
    empty folder; built once, as no test changes it."""
    builder = RepoBuilder(tmp_path_factory.mktemp("history") / "repo")
    shas = []
    for k in range(5):
        builder.write("doc.md", f"Version {k} of the text.\n")
        shas.append(builder.commit(f"commit {k}"))
    (builder.path / "doc.md").write_text("Uncommitted version of the text.\n")
    (builder.path / "sub").mkdir()
    yield builder, shas
    builder.repo.close()


@pytest.fixture(autouse=True)
def history_apart(tmp_path_factory, monkeypatch):
    """How long the AI took, noted in a folder of the test's own, not in the
    user's settings."""
    import prosediff.history

    folder = tmp_path_factory.mktemp("settings")
    monkeypatch.setattr(prosediff.history, "config_dir", lambda: folder)
    # the log too, also in the processes a test starts (the window's job)
    monkeypatch.setenv("PROSEDIFF_LOG_DIR", str(folder / "logs"))


# one key per pytest-xdist worker: each deletes its own when its session ends
TEST_LINK_KEY = "Software/Classes/prosediff-tests".replace("/", chr(92)) + os.environ.get(
    "PYTEST_XDIST_WORKER", ""
)


def delete_key(key: str) -> None:
    """A key of HKEY_CURRENT_USER and all below it, if there."""
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            subkeys = []
            while True:
                try:
                    subkeys.append(winreg.EnumKey(k, len(subkeys)))
                except OSError:
                    break
        for sub in subkeys:
            delete_key(key + chr(92) + sub)
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
    except FileNotFoundError:
        pass


@pytest.fixture(scope="session", autouse=True)
def link_key_apart():
    """The prosediff: scheme registered under a key of the tests' own, never
    the user's, also by the processes a test starts; gone at the end."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("PROSEDIFF_LINK_KEY", TEST_LINK_KEY)
        yield TEST_LINK_KEY
    if sys.platform == "win32":
        delete_key(TEST_LINK_KEY)


@pytest.fixture(scope="module")
def browser():
    """Headless Chromium for the browser tests of a module; they are skipped
    when Playwright's Chromium is not installed."""
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as e:  # browser not downloaded
            pytest.skip(f"Chromium not available: {e}")
        yield b
        b.close()
