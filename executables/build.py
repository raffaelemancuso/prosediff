"""Build the ready-made programs of prosediff for the system this runs on,
with PyInstaller (prosediff.spec), and pack them:

    dist/executables/prosediff_VERSION_SYSTEM.zip    (.tar.gz on Linux)

They need no Python: the archive holds it, with every package prosediff uses,
the AI assessment's included. git stays a program to install, and so do Claude
Code and Codex, whose SDKs bring them in 400 MB.

.github/workflows/executables.yml runs this on each system. By hand, in an
environment of its own, which leaves out those two programs:

    export UV_PROJECT_ENVIRONMENT=.venv_executables
    uv sync --locked --no-dev --group executables --all-extras \\
        --no-install-package openai-codex-cli-bin
    uv run --no-sync python executables/build.py
"""

import platform
import re
import shutil
import subprocess
import sys
import sysconfig
import tarfile
import tomllib
import zipfile
from importlib.metadata import Distribution, distributions
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "dist" / "executables"
# The oldest macOS the programs run on: that of numpy's wheel.
MACOS = "14.0"
# The Codex program; without it, prosediff runs the one installed.
LEFT_OUT = ("codex_cli_bin",)
# What builds the programs and is not in them.
TOOLS = {
    "altgraph",
    "macholib",
    "openai-codex-cli-bin",
    "pefile",
    "pillow",
    "pyinstaller",
    "pyinstaller-hooks-contrib",
    "pywin32-ctypes",
    "setuptools",
}
LICENCE_FILE = re.compile(r"(licen[cs]e|copying|notice|copyright)", re.IGNORECASE)


def version() -> str:
    with open(ROOT / "pyproject.toml", "rb") as f:
        return tomllib.load(f)["project"]["version"]


def system() -> str:
    arm = platform.machine().lower() in ("arm64", "aarch64")
    if sys.platform == "darwin":
        return "macos_apple_silicon" if arm else "macos_intel"
    return f"{'windows' if sys.platform == 'win32' else 'linux'}_{'arm64' if arm else 'x64'}"


def bundled() -> list[Distribution]:
    """The packages of this environment that go in the programs."""
    found = {d.metadata["Name"].lower(): d for d in distributions()}
    return [d for name, d in sorted(found.items()) if name not in TOOLS]


def licence_of(distribution: Distribution) -> str:
    """The licence a package declares, in a line."""
    about = distribution.metadata
    declared = about.get("License-Expression") or about.get("License") or ""
    if declared and "\n" not in declared.strip():
        return declared.strip()
    classifiers = [c for c in about.get_all("Classifier") or [] if c.startswith("License ::")]
    return ", ".join(c.rsplit(" :: ", 1)[1] for c in classifiers) or "see its licence below"


def licences() -> str:
    """What the archive holds and under which licences, with their texts."""
    packages = bundled()
    gpl = "patiencediff (GNU GPL, version 2 or later)"
    if sys.platform == "linux":
        gpl += " and PyQt6 (GNU GPL, version 3)"
    rule = "=" * 78
    parts = [
        f"prosediff {version()} is under the MIT licence (LICENSE.txt).\n\n"
        "This archive also holds Python and the packages listed here, each under its\n"
        f"own licence. Among them: {gpl}.\n"
        "So the archive as a whole may be passed on under the terms of the GNU General\n"
        "Public License, version 3; prosediff's own code stays under the MIT licence.\n\n"
        "Source code:\n"
        f"- prosediff: https://github.com/raffaelemancuso/prosediff/tree/v{version()}\n"
        "- each package: https://pypi.org/project/NAME/VERSION/#files\n"
        f"- Python {platform.python_version()}: https://www.python.org/downloads/source/\n",
        "\n".join(f"{d.metadata['Name']} {d.version}: {licence_of(d)}" for d in packages) + "\n",
    ]
    python = [
        Path(sysconfig.get_path("stdlib")) / "LICENSE.txt",
        Path(sys.base_prefix, "LICENSE.txt"),
    ]
    texts = [("Python", next((p for p in python if p.is_file()), None))]
    for d in packages:
        for f in d.files or []:
            if ".dist-info" in f.parts[0] and LICENCE_FILE.search(f.name):
                texts.append((f"{d.metadata['Name']} {d.version}: {f.name}", Path(f.locate())))
    for title, path in texts:
        if path is not None and path.is_file():
            text = path.read_text(encoding="utf-8", errors="replace")
            parts.append(f"{rule}\n{title}\n{rule}\n\n{text.strip()}\n")
    return "\n".join(parts)


def pack(folder: Path) -> Path:
    """The folder as an archive beside it, in the format each system opens
    with no other program, the programs still executable."""
    if sys.platform == "linux":
        archive = folder.with_name(folder.name + ".tar.gz")
        with tarfile.open(archive, "w:gz") as t:
            t.add(folder, folder.name)
        return archive
    archive = folder.with_name(folder.name + ".zip")
    archive.unlink(missing_ok=True)
    if sys.platform == "darwin":  # the links and the signature of an app
        subprocess.run(["ditto", "-c", "-k", "--keepParent", folder, archive], check=True)
        return archive
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for path in sorted(folder.rglob("*")):
            z.write(path, Path(folder.name) / path.relative_to(folder))
    return archive


def main() -> None:
    work = ROOT / "build" / "executables"
    subprocess.run(
        [
            *(sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean"),
            *("--distpath", work / "dist", "--workpath", work / "work"),
            ROOT / "executables" / "prosediff.spec",
        ],
        check=True,
    )
    folder = OUT / f"prosediff_{version()}_{system()}"
    shutil.rmtree(folder, ignore_errors=True)
    if sys.platform == "darwin":
        folder.mkdir(parents=True)
        (work / "dist" / "prosediff.app").rename(folder / "prosediff.app")
    else:
        folder.parent.mkdir(parents=True, exist_ok=True)
        (work / "dist" / "prosediff").rename(folder)
    shutil.copyfile(ROOT / "LICENSE", folder / "LICENSE.txt")
    (folder / "THIRD_PARTY_LICENSES.txt").write_text(licences(), encoding="utf-8", newline="\n")
    print(f"packing {folder.name}", flush=True)
    archive = pack(folder)
    print(f"{archive}: {archive.stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
