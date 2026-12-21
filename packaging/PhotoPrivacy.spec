# -*- mode: python ; coding: utf-8 -*-
import os
from pathlib import Path

project = Path(SPECPATH).parent
packaging = project / "packaging"
exiftool = Path(os.environ["PHOTOPRIVACY_BUILD_EXIFTOOL"])
icon = project / "native" / "PhotoPrivacy.ico"

analysis = Analysis(
    [str(project / "portable_start.py")],
    pathex=[str(project)],
    binaries=[],
    datas=[
        (str(project / "catalog" / "places.sqlite3"), "catalog"),
        (str(project / "catalog" / "devices.json"), "catalog"),
        (str(project / "native" / "win_drop.dll"), "native"),
        (str(project / "native" / "metadata_reader.exe"), "native"),
        (str(icon), "native"),
    ],
    hiddenimports=[],
    hookspath=[str(packaging / "hooks")],
    excludes=["unittest", "pydoc", "doctest", "pytest", "setuptools", "pip",
              "numpy", "matplotlib", "PySide6", "PyQt6", "IPython"],
    noarchive=False,
)
# The vendor Windows distribution is a separate, sealed Perl runtime. Do
# not let Windows DLL search paths replace its libraries during analysis.
exif_files = [
    (str(Path("exiftool") / path.relative_to(exiftool)), str(path), "DATA")
    for path in sorted(exiftool.rglob("*")) if path.is_file()
]
pyz = PYZ(analysis.pure)
exe = EXE(
    pyz, analysis.scripts, [], exclude_binaries=True,
    name="PhotoPrivacy", debug=False, bootloader_ignore_signals=False,
    strip=False, upx=False, console=False, icon=str(icon),
    version=str(packaging / "version-resource.txt"), uac_admin=False,
    contents_directory="_internal",
)
dist = COLLECT(exe, analysis.binaries, analysis.datas, exif_files,
               strip=False, upx=False, name="PhotoPrivacy")
# SPDX-License-Identifier: MPL-2.0
