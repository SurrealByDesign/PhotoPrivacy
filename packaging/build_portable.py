"""Rebuild the local, versioned Windows ZIP from hash-locked offline inputs."""
import argparse
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import venv
import uuid
import zipfile

PROJECT = Path(__file__).resolve().parents[1]
CONFIG = PROJECT / "packaging"
ENV = PROJECT / ".packaging-venv"
VERSION = "1.0.0-rc9"
NAME = f"PhotoPrivacy-Windows-x64-{VERSION}"
EXIF_ARCHIVE = PROJECT / "vendor" / "exiftool-13.68_64.zip"
EXIF_SHA = "5a8826d52ecbf52147ad97326b00b35e00168b83fa068931f11be3984295b7bf"
# Optional GNU MP arithmetic backend. Math::BigInt uses its own Calc library and
# no reader module loads this one. setup_local.py leaves out the same two files.
EXIF_OMITTED = ("exiftool_files/lib/Math/BigInt/GMP.pm",
                "exiftool_files/lib/auto/Math/BigInt/GMP/GMP.xs.dll")
# Repeated builds use a fixed PE timestamp, PYZ hash seed, and ZIP timestamps.
EPOCH = "1797897600"
ZIP_DATE = (2026, 12, 22, 0, 0, 0)


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def bootstrap():
    if sys.platform != "win32" or struct.calcsize("P") != 8 or sys.version_info[:3] != (3, 12, 10):
        raise SystemExit("The pinned build requires Windows and 64-bit CPython 3.12.10.")
    if Path(sys.prefix).resolve() == ENV:
        return
    interpreter = ENV / "Scripts" / "python.exe"
    if not interpreter.exists():
        venv.EnvBuilder(with_pip=True).create(ENV)
    subprocess.run([interpreter, "-I", "-m", "pip", "--isolated", "install",
                    "--disable-pip-version-check", "--no-index", "--require-hashes",
                    "--find-links", CONFIG / "wheels", "--find-links", PROJECT / "vendor",
                    "-r", CONFIG / "requirements-win-x64.txt"], check=True)
    raise SystemExit(subprocess.call([interpreter, "-I", "-B", __file__, *sys.argv[1:]]))


def verify_build_inputs():
    from importlib.metadata import version

    # The application, folder name, Explorer details and printed instructions travel together.
    resource = (CONFIG / "version-resource.txt").read_text(encoding="utf-8")
    numeric = VERSION.replace("-rc", ".").replace(".", ",")
    if (f"filevers=({numeric}), prodvers=({numeric})" not in resource
            or "flags=0x2" not in resource):
        raise SystemExit("Align Windows numeric version and prerelease flag with VERSION.")
    # Pin the native helpers, geographic index and public device snapshot.
    for relative, expected in {
        "catalog/places.sqlite3": "170bfe812ec757ae458add6e200b9e2ea6033fc498747e18ef1b6e6d766affd6",
        "catalog/devices.json": "20f4e04362ed769c2d09a2da8495f634107c2b947353d6519ac18ae3877c4201",
        "native/win_drop.dll": "53ad9dc97f9d5cb1e740182d57047c6a67b5759bfcce3bbf574251919488d733",
        "native/metadata_reader.exe": "54b9fb6d8c9adea856b1ac8120ebae883ab124339e3bb30b7b29ab7c79cb4259",
        "native/PhotoPrivacy.ico": "eca7d97ed8f63a547a0bf6f0fc22c3686219d24a73a4eace84bae692ac9e7f48",
    }.items():
        if digest(PROJECT / relative) != expected:
            raise SystemExit(f"Review changed release input before updating its hash: {relative}")
    if (f'VERSION = "{VERSION}"' not in (PROJECT / "identity.py").read_text(encoding="utf-8").splitlines()
            or (CONFIG / "README.txt").read_text(encoding="utf-8").splitlines()[0] != f"PhotoPrivacy {VERSION}"
            or any(f"StringStruct('{key}', '{VERSION}')" not in resource for key in ("FileVersion", "ProductVersion"))):
        raise SystemExit("Align the version in identity.py, build_portable.py, version-resource.txt and README.txt.")

    for line in (CONFIG / "requirements-win-x64.txt").read_text("ascii").splitlines():
        if line and not line.startswith("#"):
            requirement, expected = line.split(" --hash=sha256:")
            package, pinned = requirement.split("==")
            wheels = [wheel for directory in (CONFIG / "wheels", PROJECT / "vendor")
                      for wheel in directory.glob(f"{package.replace('-', '_')}-{pinned}-*.whl")]
            if len(wheels) != 1 or digest(wheels[0]) != expected or version(package) != pinned:
                raise SystemExit(f"Build input failed its version or hash check: {package}")
    if digest(EXIF_ARCHIVE) != EXIF_SHA:
        raise SystemExit("Restore the original ExifTool archive from the checkpoint.")


def add_documentation(folder):
    from importlib.metadata import distribution

    notices = folder / "LICENSES"
    shutil.copytree(CONFIG / "notices", notices)
    shutil.copyfile(CONFIG / "README.txt", folder / "README.txt")
    base = Path(sys.base_prefix)
    documents = {
        "Python.txt": base / "LICENSE.txt",
        "Tk.txt": base / "tcl/tk8.6/license.terms",
        "Artwork.txt": PROJECT / "native/ICON-LICENSE.txt",
        "PhotoPrivacy-MPL-2.0.txt": PROJECT / "LICENSE",
        "Brotli.txt": PROJECT / "licenses/Brotli.txt",
        "CC0.txt": PROJECT / "licenses/CC0.txt",
        "GCC-Exception.txt": PROJECT / "licenses/GCC-Exception.txt",
        "GPL-3.0.txt": PROJECT / "licenses/GPL-3.0.txt",
        "LGPL-3.0.txt": PROJECT / "licenses/LGPL-3.0.txt",
        "GeoNames-source-manifest.json": PROJECT / "catalog/places-source/manifest.json",
    }
    for package, member, target in (("pillow", "LICENSE", "Pillow.txt"),
                                    ("pyinstaller", "COPYING.txt", "PyInstaller.txt")):
        dist = distribution(package)
        path, = [p for p in dist.files if p.name == member and "licenses" in p.parts]
        documents[target] = dist.locate_file(path)
    for name, source in documents.items():
        shutil.copyfile(source, notices / name)

    # Keep all credits and source links. The rebuild instructions and their inputs are
    # present only in the development checkout. The manifest is renamed in LICENSES.
    places = (PROJECT / "catalog/places-source/README.md").read_text(encoding="utf-8")
    devices = (PROJECT / "catalog/device-sources.md").read_text(encoding="utf-8")
    places = places.split("| Coverage |")[0] + "## Data and attribution" + places.split(
        "## Data and attribution", 1)[1].split("## Reproduce and verify", 1)[0]
    places = places.replace("](manifest.json)", "](GeoNames-source-manifest.json)")
    places = places.replace("The bundled areas.zip", "The source archive areas.zip")
    devices = devices.split("To audit the snapshot", 1)[0].replace(
        "## Read and reproduce the evidence", "## Catalog evidence")
    for name, text in (("GeoNames-and-Census.md", places), ("Device-sources.md", devices)):
        (notices / name).write_text(text.rstrip()+"\n", encoding="utf-8", newline="\n")


def make_zip(source, target):
    paths = sorted((p for p in source.rglob("*") if p.is_file()), key=lambda p: p.as_posix())
    with zipfile.ZipFile(target, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path in paths:
            member = zipfile.ZipInfo(path.relative_to(source.parent).as_posix(), ZIP_DATE)
            member.create_system = 0
            member.external_attr = 0x20
            member.compress_type = zipfile.ZIP_DEFLATED
            with path.open("rb") as stream, archive.open(member, "w") as entry:
                shutil.copyfileobj(stream, entry, length=1024 * 1024)
    with zipfile.ZipFile(target) as archive:
        if len(archive.infolist()) != len(paths):
            raise ValueError("ZIP inventory mismatch")
        for path in paths:
            with archive.open(path.relative_to(source.parent).as_posix()) as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != digest(path):
                    raise ValueError(f"ZIP verification failed: {path.name}")


@contextmanager
def publication_stage(releases):
    # On Windows tempfile.mkdtemp() applies a private DACL. An atomic rename
    # preserves it. Create the publication stage with ordinary parent ACLs so
    # the finished release is accessible wherever the developer built it.
    stage = releases / f".building-{uuid.uuid4().hex}"
    stage.mkdir()
    try:
        yield stage
    finally:
        shutil.rmtree(stage)


def build(releases):
    work_root = PROJECT / ".packaging-work"
    work_root.mkdir(exist_ok=True)
    releases.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=work_root) as work_name, publication_stage(releases) as stage:
        work = Path(work_name)
        with zipfile.ZipFile(EXIF_ARCHIVE) as upstream:
            upstream.extractall(work)
        exif = work / EXIF_ARCHIVE.stem
        (exif / "exiftool(-k).exe").rename(exif / "exiftool.exe")
        for name in EXIF_OMITTED:
            (exif / name).unlink()
        environment = {k: v for k, v in os.environ.items()
                       if not k.upper().startswith(("PYTHON", "TCL_LIBRARY", "TK_LIBRARY"))}
        environment.update(PYTHONHASHSEED="0", SOURCE_DATE_EPOCH=EPOCH,
                           PYINSTALLER_CONFIG_DIR=str(work / "cache"),
                           PHOTOPRIVACY_BUILD_EXIFTOOL=str(exif))
        subprocess.run([sys.executable, "-s", "-B", "-m", "PyInstaller",
                        "--workpath", work / "analysis", "--distpath", stage / "payload",
                        CONFIG / "PhotoPrivacy.spec"], check=True, env=environment, cwd=PROJECT)
        payload = stage / "payload"
        app = payload / "PhotoPrivacy"
        add_documentation(app)
        archive = payload / f"{NAME}.zip"
        make_zip(app, archive)
        sha = digest(archive)
        checksum = payload / f"{NAME}.sha256"
        checksum.write_text(f"{sha}  {archive.name}\n", encoding="ascii")
        final = releases / VERSION
        if final.exists():
            candidate = {p.relative_to(payload): p for p in payload.rglob("*") if p.is_file()}
            current = {p.relative_to(final): p for p in final.rglob("*") if p.is_file()}
            if candidate.keys() == current.keys() and all(
                    digest(candidate[name]) == digest(current[name]) for name in candidate):
                print(f"Identical verified release already present at {final}\nSHA-256 {sha}")
                return
            raise SystemExit(f"Existing release differs and was preserved at {final}. "
                             "Use --release-root to keep the new build separately.")
        payload.rename(final)
        print(f"{final / archive.name}\nSHA-256 {sha}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release-root", type=Path, default=PROJECT / "releases")
    options = parser.parse_args()
    bootstrap()
    verify_build_inputs()
    build(options.release_root.resolve())
# SPDX-License-Identifier: MPL-2.0
