# PyInstaller recipe for the single-file Windows build.
#
#   .venv\Scripts\pip install -e ".[build]"
#   .venv\Scripts\pyinstaller packaging\lonesome.spec --noconfirm
#
# The result is dist\Lonesome.exe.

import re
from pathlib import Path

from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)

ROOT = Path(SPECPATH).parent  # noqa: F821 (provided by PyInstaller)
PACKAGE = ROOT / "src" / "lonesome"
VERSION = re.search(r'__version__ = "([^"]+)"', (PACKAGE / "__init__.py").read_text(encoding="utf-8"))[1]
NUMBERS = tuple(int(part) for part in re.findall(r"\d+", VERSION)[:3]) + (0,)

version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=NUMBERS, prodvers=NUMBERS),
    kids=[
        StringFileInfo(
            [
                StringTable(
                    "040904B0",
                    [
                        StringStruct("CompanyName", "Lonesome contributors"),
                        StringStruct("FileDescription", "Lonesome"),
                        StringStruct("FileVersion", VERSION),
                        StringStruct("InternalName", "lonesome"),
                        StringStruct("LegalCopyright", "MIT License"),
                        StringStruct("OriginalFilename", "Lonesome.exe"),
                        StringStruct("ProductName", "Lonesome"),
                        StringStruct("ProductVersion", VERSION),
                    ],
                )
            ]
        ),
        VarFileInfo([VarStruct("Translation", [1033, 1200])]),
    ],
)

# Qt parts this app never loads. The software OpenGL fallback alone is about 20 MB.
UNUSED = re.compile(
    r"(opengl32sw|d3dcompiler|Qt6(OpenGL|Svg|Pdf|Qml|Quick|VirtualKeyboard)\w*)\.dll$"
    r"|PySide6[\\/]translations[\\/]"
    r"|plugins[\\/](imageformats[\\/]q(gif|icns|pdf|svg|tga|tiff|wbmp|webp)"
    r"|iconengines|platforminputcontexts|generic|tls|networkinformation)",
    re.IGNORECASE,
)


def keep(entries):
    return [entry for entry in entries if not UNUSED.search(entry[0])]


analysis = Analysis(  # noqa: F821
    [str(PACKAGE / "__main__.py")],
    pathex=[str(ROOT / "src")],
    datas=[
        (str(PACKAGE / "assets"), "lonesome/assets"),
        (str(ROOT / "LICENSE"), "."),
        (str(ROOT / "THIRD_PARTY_NOTICES.md"), "."),
    ],
    excludes=["tkinter", "unittest", "pydoc", "PIL", "numpy", "PySide6.QtOpenGL", "PySide6.QtSvg"],
)
analysis.binaries = keep(analysis.binaries)
analysis.datas = keep(analysis.datas)

EXE(  # noqa: F821
    PYZ(analysis.pure),  # noqa: F821
    analysis.scripts,
    analysis.binaries,
    analysis.datas,
    name="Lonesome",
    icon=str(PACKAGE / "assets" / "icon.ico"),
    version=version_info,
    console=False,
    upx=False,  # packed executables trip antivirus heuristics
)
