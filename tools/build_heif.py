"""Build the decoder-only pillow-heif wheel from hash-pinned upstream source."""
# SPDX-License-Identifier: MPL-2.0
import argparse
import base64
import hashlib
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
INPUTS = ROOT / "vendor" / "heif"
WHEEL = "pillow_heif-1.9.0-1-cp312-cp312-win_amd64.whl"
WHEEL_SHA = next(line.split(":")[-1] for line in (ROOT / "packaging/requirements-win-x64.txt").read_text("ascii").splitlines()
                 if line.startswith("pillow-heif=="))
PYPI = "https://files.pythonhosted.org/packages/"
GITHUB = "https://github.com/strukturag/"
SOURCES = {
    "libde265-1.1.3.tar.gz": ("554228bd17788c99a7e63b37ab5634722190e6e2bf60c1dcb01cef328e133905",
                              GITHUB + "libde265/releases/download/v1.1.3/"),
    "libheif-1.23.7.tar.gz": ("f7483e818503ea6224c8863e4a56ac02c7089021a98472c811c12aa19faf2475",
                              GITHUB + "libheif/releases/download/v1.23.7/"),
    "pillow_heif-1.9.0.tar.gz": ("8a13d15106c9dbbd66a65966edee2ee0de3950c18dc3ea42912442cda803ea4c",
                                 PYPI + "46/b8/bef426073bdb089d30e053bcc6b2800d2be756ff2cf93eea34fa68bc92f0/"),
}
# Build tools only. Nothing here is copied into the application.
TOOLS = {
    "ziglang-0.17.1-py3-none-win_amd64.whl": (
        "69c3dfc3aff6a297ec4017aa904782c0e450eb988982d7f675d83edce27526fb",
        PYPI + "c8/6c/2013114fa780f0cf490cdc98bdd5bf7dce706a5dbd86e50ec4132cf7d4b1/"),
    "cmake-4.5.1-py3-none-win_amd64.whl": (
        "0ed06e4d5cee956328663a33ad6b76f0ec36a8df611dba8b212c282776263fdb",
        PYPI + "fc/a1/d8c4cfbf1a484915cdc4019597754e69d2a7a7d0d2397a9f1543f279decc/"),
    "ninja-1.13.2-py3-none-win_amd64.whl": (
        "1293f4078278b70d0ee4b6cc8f3a9e030656c9b2f59909970343c4fe76070118",
        PYPI + "3f/dd/3766b5f4d32e8a9b97d195496b0b01fbbe2e1a41669dab0cd6492a6ce199/"),
}
INPUT_FILES = SOURCES | TOOLS
TARGET = ["-target", "x86_64-windows-gnu"]
OFF = ("X265 X264 OpenH264_DECODER AOM_DECODER AOM_ENCODER DAV1D SvtEnc RAV1E OpenJPEG_ENCODER "
       "OpenJPEG_DECODER OPENJPH_ENCODER LIBSHARPYUV EXAMPLES GDK_PIXBUF").split()


def run(*args, env):
    subprocess.run([str(a) for a in args], check=True, env=env)


def compile_libraries(work):
    for name, (expected, _url) in INPUT_FILES.items():
        path = INPUTS / name
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise SystemExit(f"Integrity check failed for {name}. Run tools/get_inputs.py.")
        if name in TOOLS:
            with zipfile.ZipFile(path) as wheel:
                wheel.extractall(work / "tools")
        else:
            with tarfile.open(path) as source:
                source.extractall(work, filter="data")
    tools = work / "tools"
    zig = (tools / "ziglang/zig.exe").as_posix()
    # CMake runs these three as single programs, without a subcommand.
    for name in ("ar", "ranlib", "rc"):
        (tools / f"{name}.cmd").write_text(f'@"%~dp0ziglang\\zig.exe" {name} %*\n', encoding="ascii")
    cmake = tools / "cmake/data/bin/cmake.exe"
    ninja = (tools / "ninja-1.13.2.data/scripts/ninja.exe").as_posix()
    env = {k: v for k, v in os.environ.items()
           if k.upper() not in {"CC", "CXX", "CFLAGS", "CXXFLAGS", "LDFLAGS", "INCLUDE", "LIB", "CPATH"}}
    env.update(ZIG_GLOBAL_CACHE_DIR=str(work / "zig"), ZIG_LOCAL_CACHE_DIR=str(work / "zig"))
    prefix = work / "prefix"
    flags = " ".join(TARGET + [f"-ffile-prefix-map={work.as_posix()}=.", "-g0"])
    common = ["-G", "Ninja", f"-DCMAKE_MAKE_PROGRAM={ninja}", "-DCMAKE_BUILD_TYPE=Release",
              "-DCMAKE_SYSTEM_NAME=Windows", "-DCMAKE_SYSTEM_PROCESSOR=AMD64",
              f"-DCMAKE_C_COMPILER={zig};cc", f"-DCMAKE_CXX_COMPILER={zig};c++",
              *(f"-DCMAKE_{key}={(tools / name).as_posix()}.cmd" for key, name in
                (("RC_COMPILER", "rc"), ("AR", "ar"), ("RANLIB", "ranlib"))),
              f"-DCMAKE_C_FLAGS={flags}", f"-DCMAKE_CXX_FLAGS={flags}", "-DCMAKE_SHARED_LINKER_FLAGS=-s",
              "-DBUILD_SHARED_LIBS=ON", f"-DCMAKE_INSTALL_PREFIX={prefix.as_posix()}",
              f"-DCMAKE_FIND_ROOT_PATH={prefix.as_posix()}", "-DCMAKE_FIND_ROOT_PATH_MODE_LIBRARY=ONLY",
              "-DCMAKE_FIND_ROOT_PATH_MODE_INCLUDE=ONLY", "-DCMAKE_FIND_ROOT_PATH_MODE_PACKAGE=ONLY",
              "-DCMAKE_DISABLE_FIND_PACKAGE_PkgConfig=ON"]
    for name, options in (
        ("libde265-1.1.3", ["-DENABLE_SDL=OFF", "-DENABLE_ENCODER=OFF", "-DENABLE_DECODER=OFF"]),
        ("libheif-1.23.7", ["-DWITH_LIBDE265=ON", "-DENABLE_PLUGIN_LOADING=OFF", "-DBUILD_TESTING=OFF",
                            "-DBUILD_DOCUMENTATION=OFF", *(f"-DWITH_{x}=OFF" for x in OFF),
                            "-DCMAKE_DISABLE_FIND_PACKAGE_ZLIB=ON", "-DCMAKE_DISABLE_FIND_PACKAGE_Brotli=ON"]),
    ):
        build = work / ("build-" + name)
        run(cmake, "-S", work / name, "-B", build, *common, *options, env=env)
        run(cmake, "--build", build, env=env)
        run(cmake, "--install", build, env=env)
    source = work / "pillow_heif-1.9.0"
    run(zig, "cc", *TARGET, f"-ffile-prefix-map={work.as_posix()}=.", "-g0", "-O3", "-shared", "-s",
        "-I", Path(sys.base_prefix) / "include", "-I", prefix / "include",
        source / "pillow_heif/_pillow_heif.c", prefix / "lib/libheif.dll.a",
        Path(sys.base_prefix) / "libs/python312.lib",
        "-o", prefix / "_pillow_heif.cp312-win_amd64.pyd", env=env)
    return source, prefix


def make_wheel(work, source, prefix, target):
    info = "pillow_heif-1.9.0.dist-info"
    members = {f"pillow_heif/{p.name}": p.read_bytes()
               for p in source.glob("pillow_heif/*") if p.suffix in {".py", ".typed"}}
    for path in (prefix / "_pillow_heif.cp312-win_amd64.pyd", *sorted((prefix / "bin").glob("*.dll"))):
        members[path.name] = path.read_bytes()
    members[f"{info}/METADATA"] = (source / "PKG-INFO").read_bytes()
    members[f"{info}/WHEEL"] = (b"Wheel-Version: 1.0\nGenerator: PhotoPrivacy\nRoot-Is-Purelib: false\n"
                                b"Build: 1\nTag: cp312-cp312-win_amd64\n")
    members[f"{info}/licenses/LICENSE.txt"] = (source / "LICENSE.txt").read_bytes()
    members[f"{info}/licenses/libheif-COPYING"] = (work / "libheif-1.23.7/COPYING").read_bytes()
    members[f"{info}/licenses/libde265-COPYING"] = (work / "libde265-1.1.3/COPYING").read_bytes()
    record = "".join(f"{name},sha256={base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b'=').decode()},"
                     f"{len(data)}\n" for name, data in sorted(members.items()))
    members[f"{info}/RECORD"] = (record + f"{info}/RECORD,,\n").encode()
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as wheel:
        for name, data in sorted(members.items()):
            entry = zipfile.ZipInfo(name, (2026, 12, 22, 0, 0, 0))
            entry.create_system = 0
            entry.compress_type = zipfile.ZIP_DEFLATED
            wheel.writestr(entry, data)
            if name.endswith((".dll", ".pyd")):
                print(hashlib.sha256(data).hexdigest(), len(data), name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "vendor")
    output = parser.parse_args().output.resolve()
    if sys.version_info[:3] != (3, 12, 10) or struct.calcsize("P") != 8:
        raise SystemExit("The pinned build requires 64-bit CPython 3.12.10.")
    output.mkdir(parents=True, exist_ok=True)
    target = output / WHEEL
    if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == WHEEL_SHA:
        print("Already built", WHEEL)
        return
    with tempfile.TemporaryDirectory(prefix="PhotoPrivacy-heif-", ignore_cleanup_errors=True) as name:
        work = Path(name).resolve()
        source, prefix = compile_libraries(work)
        make_wheel(work, source, prefix, work / WHEEL)
        built = hashlib.sha256((work / WHEEL).read_bytes()).hexdigest()
        print(built, WHEEL)
        if built != WHEEL_SHA:
            raise SystemExit("The decoder build differs from its pinned hash. Check the Python version and inputs.")
        shutil.copyfile(work / WHEEL, target)


if __name__ == "__main__":
    main()
