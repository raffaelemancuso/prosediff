# PyInstaller's recipe for the ready-made programs; build.py runs it.
#
# One folder with two programs, prosediff (the command line) and prosediff-gui
# (the window), on macOS an app holding both. A folder, not a single file: a
# single file unpacks everything at each start, and git starts prosediff once
# for every version of a document it shows.

import sys
import sysconfig
from pathlib import Path

from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_delvewheel_libs_directory,
    collect_submodules,
    copy_metadata,
)

sys.path.insert(0, SPECPATH)
from build import LEFT_OUT, MACOS, bundled, version

ROOT = Path(SPECPATH).parent
PACKAGE = ROOT / "src" / "prosediff"

datas = []
# the files packages read at run time: templates, languages, dictionaries
for package in (
    "prosediff",
    "docx",
    "docx_plus",
    "langcodes",
    "language_data",
    "odfdo",
    "py3langid",
    "pyphen",
    "yasbd",
):
    datas += collect_data_files(package)
# what each package says of itself: its version, its plug-ins, its licence
for distribution in bundled():
    datas += copy_metadata(distribution.metadata["Name"])
# on Windows, the libraries some packages (cchardet) keep in a folder beside
# their own, PACKAGE.libs
binaries = []
for libraries in Path(sysconfig.get_path("platlib")).glob("*.libs"):
    datas, binaries = collect_delvewheel_libs_directory(
        libraries.stem, datas=datas, binaries=binaries
    )

analysis = Analysis(
    [str(ROOT / "executables" / "launch.py")],
    datas=datas,
    binaries=binaries,
    # imported by name, which PyInstaller does not see: any-llm's providers,
    # the window's web view on Linux
    hiddenimports=collect_submodules("any_llm")
    + collect_submodules("yasbd")
    + (["webview.platforms.qt"] if sys.platform == "linux" else []),
    # yasbd finds its languages by listing its folder of modules
    module_collection_mode={"yasbd": "py"},
    # setuptools: PyInstaller's own, which cffi would use to compile
    excludes=["tkinter", "setuptools", "pkg_resources", *LEFT_OUT],
)
# the Claude Code program, which the Claude Agent SDK brings on some systems
for files in (analysis.datas, analysis.binaries):
    files[:] = [f for f in files if "claude_agent_sdk/_bundled" not in f[0].replace("\\", "/")]
# on Linux, what the system's graphics drivers need in the system's own version,
# newer than the one of the system that builds (AppImage leaves them out too)
SYSTEMS_OWN = {"libgbm.so.1", "libstdc++.so.6", "libgcc_s.so.1"}
analysis.binaries[:] = [f for f in analysis.binaries if f[0] not in SYSTEMS_OWN]
if sys.platform == "linux":
    process = "PyQt6/Qt6/libexec/QtWebEngineProcess"
    for files in (analysis.datas, analysis.binaries):
        files[:] = [(f"{process}.program", *f[1:]) if f[0] == process else f for f in files]
    if not any(f[0] == f"{process}.program" for f in analysis.datas + analysis.binaries):
        # PyInstaller only warns when Qt cannot start here, and leaves it out
        raise SystemExit("QtWebEngineProcess not found: does this system lack a library of Qt's?")
    analysis.datas.append((process, str(ROOT / "executables" / "qt_process.sh"), "DATA"))

pyz = PYZ(analysis.pure)
icon = str(PACKAGE / ("logo.ico" if sys.platform == "win32" else "logo.png"))
programs = [
    EXE(
        pyz,
        analysis.scripts,
        exclude_binaries=True,
        name=name,
        console=console,
        icon=None if sys.platform == "linux" else icon,
    )
    for name, console in (("prosediff", True), ("prosediff-gui", False))
]
folder = COLLECT(*programs, analysis.binaries, analysis.datas, name="prosediff")
if sys.platform == "darwin":
    BUNDLE(
        folder,
        name="prosediff.app",
        icon=icon,
        bundle_identifier="io.github.raffaelemancuso.prosediff",
        version=version(),
        info_plist={
            "CFBundleExecutable": "prosediff-gui",
            "LSMinimumSystemVersion": MACOS,
            "NSHighResolutionCapable": True,
            # a console program in the app would make it one without a window
            "LSBackgroundOnly": False,
        },
    )
