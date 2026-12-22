"""Identity shared by the desktop application and Windows release tools."""

from pathlib import Path
import sys

APP_NAME = "PhotoPrivacy"
VERSION = "1.0.0-rc10"
ICON_PATH = Path(__file__).resolve().parent / "native" / "PhotoPrivacy.ico"


def acknowledgments_path():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent / "LICENSES"
    return Path(__file__).resolve().parent / "PACKAGING.md"
# SPDX-License-Identifier: MPL-2.0
