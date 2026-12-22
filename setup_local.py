"""Install the bundled distributions, used only by first-time setup."""

import hashlib
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WHEEL = "pillow-13.0.0-cp312-cp312-win_amd64.whl"
DECODER = "pillow_heif-1.9.0-1-cp312-cp312-win_amd64.whl"
ARCHIVE = "exiftool-13.68_64.zip"
# Match the portable package, which leaves out the optional GNU MP backend.
OMITTED = ("exiftool_files/lib/Math/BigInt/GMP.pm",
           "exiftool_files/lib/auto/Math/BigInt/GMP/GMP.xs.dll")


def checked(name, digest):
    path = ROOT / "vendor" / name
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise SystemExit(f"Integrity check failed for {name}. Restore the bundled file.")
    return path


def main():
    if Path(sys.prefix).resolve() != ROOT / ".venv":
        raise SystemExit("Run Setup-PhotoPrivacy.cmd to set up the local environment.")
    import tkinter
    wheel = checked(WHEEL, "ff3fe9eb621fbb9db4c4be33ab946f6bac5f98ab50ca8d3260503653656c961b")
    decoder = checked(DECODER, "bbeb861ccac4c5516c51069ea75819378c8e9f14a697d6189d4c45b6f7094f9f")
    archive = checked(ARCHIVE, "5a8826d52ecbf52147ad97326b00b35e00168b83fa068931f11be3984295b7bf")
    subprocess.run([sys.executable, "-m", "pip", "--isolated", "install", "--no-index",
                    "--disable-pip-version-check", "--no-deps", str(wheel), str(decoder)], check=True)
    with zipfile.ZipFile(archive) as bundle:
        bundle.extractall(sys.prefix)
    folder = Path(sys.prefix) / archive.stem
    (folder / "exiftool(-k).exe").replace(folder / "exiftool.exe")
    for name in OMITTED:
        (folder / name).unlink()
    subprocess.run([folder / "exiftool.exe", "-config", "", "-ver"], check=True)
    print("PhotoPrivacy is ready. Double-click Start-PhotoPrivacy.cmd.")


if __name__ == "__main__":
    main()
# SPDX-License-Identifier: MPL-2.0
