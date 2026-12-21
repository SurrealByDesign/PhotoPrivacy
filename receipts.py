"""Artifact identity for session-only export receipts."""

import hashlib
import os
from pathlib import Path


def artifact_status(path: Path, sha256: str) -> str:
    """Read the recorded path again, including a check for replacement during the read."""
    try:
        if path.resolve(strict=True) != path:
            return "changed"
        with path.open("rb") as stream:
            first = os.fstat(stream.fileno())
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
            last = path.stat()
        if (digest != sha256 or not os.path.samestat(first, last)
                or first.st_mtime_ns != last.st_mtime_ns or first.st_size != last.st_size):
            return "changed"
        return "verified"
    except FileNotFoundError:
        return "missing"
    except (OSError, RuntimeError):
        return "inaccessible"
# SPDX-License-Identifier: MPL-2.0
