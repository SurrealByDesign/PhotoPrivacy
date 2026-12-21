"""On-demand local ExifTool inspection. Output lives only in process memory."""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

from fields import PhotoError

def exiftool_path():
    root = Path(__file__).resolve().parent
    if getattr(sys, "frozen", False):
        return root / "exiftool" / "exiftool.exe"
    return root / ".venv" / "exiftool-13.68_64" / "exiftool.exe"


TOOL = exiftool_path()
READER = Path(__file__).resolve().parent / "native" / "metadata_reader.exe"
DERIVED_FILE_TAGS = {"FileType", "FileTypeExtension", "MIMEType", "CurrentIPTCDigest",
                     "JPEGQualityEstimate", "JPEGDigest", "JPEGImageLength", "ImageDataHash"}
MAX_RESPONSE = 16 * 1024 * 1024
READ_TIMEOUT = 12


def _read_bounded(args, data, env):
    with subprocess.Popen(args, cwd=READER.parent, env=env, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
        # The Windows pipe can block while reading or writing. A timer bounds
        # the entire exchange even if the child never closes a pipe.
        expired = threading.Event()

        def timeout():
            expired.set()
            proc.kill()

        timer = threading.Timer(READ_TIMEOUT, timeout)
        timer.start()
        try:
            try:
                with proc.stdin:
                    proc.stdin.write(data)
            except BrokenPipeError:
                pass
            response = proc.stdout.read(MAX_RESPONSE + 1)
            if len(response) > MAX_RESPONSE:
                raise PhotoError("Inspection incomplete. Embedded data exceeds the reader limit.")
            code = proc.wait()
            if expired.is_set():
                raise PhotoError("Inspection incomplete. The metadata reader timed out.")
            return response, code
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()


def all_metadata(path, *, include_binary=True):
    # A read-only host loads the bundled Perl DLL. Only the UTF-8 photo path
    # crosses stdin, so Unicode paths work independently of the ANSI code page.
    if getattr(path, "memory", False):
        return [], ["Clipboard pixels only. Original file metadata is unavailable."]
    args = [str(READER)]
    if include_binary:
        args.append("--binary")
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("PERL")}
    env["LC_ALL"] = "C"
    try:
        data = (Path(path).resolve().as_posix() + "\n").encode()
        response, code = _read_bounded(args, data, env)
    except OSError as exc:
        raise PhotoError("The bundled metadata reader could not start. Restore the complete "
                         "PhotoPrivacy folder and try again.") from exc
    try:
        record = json.loads(response.decode("utf-8"))[0]
    except (ValueError, IndexError) as exc:
        raise PhotoError("ExifTool could not inspect this file. If the problem affects every photo, "
                         "restore the bundled metadata reader.") from exc
    rows = []
    notices = []
    for full, value in record.items():
        group, _, name = full.rpartition(":")
        family = group.partition(":")[0]
        if family == "ExifTool" and name in {"Warning", "Error"}:
            notices.append(str(value))
        elif family and family not in {"ExifTool", "System", "Composite"}:
            if family == "File" and name in DERIVED_FILE_TAGS:
                continue
            value = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
            rows.append((group, name, value))
    if code:
        notices.append("ExifTool could read only part of this file.")
    return rows, notices
# SPDX-License-Identifier: MPL-2.0
