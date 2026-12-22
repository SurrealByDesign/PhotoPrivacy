"""Synthetic PhotoPrivacy acceptance fixtures and checks."""
# SPDX-License-Identifier: MPL-2.0
import os
from pathlib import Path
import tempfile

# The application expands Windows short names such as RUNNER~1 when it opens a file.
# Give fixtures and child sessions the same full spelling, so path checks stay exact.
tempfile.tempdir = os.environ["TEMP"] = os.environ["TMP"] = str(Path(tempfile.gettempdir()).resolve())
