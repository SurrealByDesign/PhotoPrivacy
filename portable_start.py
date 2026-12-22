"""Entry point of the windowed Windows release."""

import ctypes
from pathlib import Path
import sys


def check_installation(runtime, installation):
    # Check essential files before loading Tk. Keep database pages on demand.
    components = {
        "Application artwork": ("native/PhotoPrivacy.ico",),
        "Explorer file drop": ("native/win_drop.dll",),
        "Metadata reader": (
            "native/metadata_reader.exe",
            "exiftool/exiftool.exe", "exiftool/exiftool_files/exiftool.pl",
            "exiftool/exiftool_files/perl532.dll", "exiftool/exiftool_files/perl.exe",
            "exiftool/exiftool_files/lib/Image/ExifTool.pm"),
        "HEIC decoder": ("libheif.dll", "libde265.dll"),
        "Device catalog": ("catalog/devices.json",),
        "Place catalog": ("catalog/places.sqlite3",),
    }
    for label, files in components.items():
        for name in files:
            path = runtime / name
            if not path.is_file() or not path.stat().st_size:
                raise ValueError(f"{label} is missing or incomplete ({name}).")
    with (runtime / "catalog/places.sqlite3").open("rb") as file:
        header = file.read(100)
        length = file.seek(0, 2)
    page_size = int.from_bytes(header[16:18], "big")
    pages = int.from_bytes(header[28:32], "big")
    if page_size == 1:
        page_size = 65536
    if header[:16] != b"SQLite format 3\0" or pages * page_size != length:
        raise ValueError("The bundled place catalog is damaged.")
    if not (installation / "LICENSES").is_dir():
        raise ValueError("The bundled LICENSES folder is missing.")


def launch():
    try:
        check_installation(Path(__file__).resolve().parent, Path(sys.executable).parent)
        from app import main
        main()
    except Exception as exc:
        # A native dialog works even when Tk or a Pillow extension cannot load.
        # Avoid writing a traceback, file history or diagnostic log to disk.
        ctypes.windll.user32.MessageBoxW(
            None, f"PhotoPrivacy could not start.\n\n{exc}\n\n"
            "Extract the entire PhotoPrivacy ZIP again to a new folder. "
            "Keep PhotoPrivacy.exe with its _internal and LICENSES folders.",
            "PhotoPrivacy · Startup problem", 0x10)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(launch())
# SPDX-License-Identifier: MPL-2.0
