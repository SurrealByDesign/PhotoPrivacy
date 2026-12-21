"""A unique, immutable in-memory source per paste. Never written to a temp file."""
from dataclasses import dataclass
from io import BytesIO
from itertools import count
from types import SimpleNamespace

from PIL import Image, ImageGrab
from fields import PhotoError
from photos import check_size

_numbers = count(1)


@dataclass(frozen=True, eq=False)
class ClipboardPhoto:
    data: bytes
    name: str
    suffix = ".png"
    memory = True

    def open(self, mode):
        if mode != "rb":
            raise OSError("Clipboard input is read-only.")
        return BytesIO(self.data)

    def __str__(self):
        return self.name

    def stat(self):
        return SimpleNamespace(st_size=len(self.data), st_mtime_ns=0)


def paste_photo():
    source = ImageGrab.grabclipboard()
    if not isinstance(source, Image.Image):
        raise PhotoError("Copy image pixels first. For a file, use Open or drop it here.")
    with source:
        check_size(source.size)
        rgba = source.convert("RGBA")
        rgb = Image.new("RGB", source.size, "white")
        rgb.paste(rgba, mask=rgba.getchannel("A"))
        stream = BytesIO()
        rgb.save(stream, "PNG", compress_level=1)
        return ClipboardPhoto(stream.getvalue(), f"Clipboard image {next(_numbers)}")
# SPDX-License-Identifier: MPL-2.0
