"""Keep rectangles use pixel boundaries in the full-resolution, oriented RGB image."""

import hashlib
from dataclasses import dataclass

from fields import PhotoError


def image_boundary(point, display_start, display_length, source_length):
    # Snap to the nearest pixel edge. Both endpoints of the image are reachable.
    distance = min(max(point - display_start, 0), display_length)
    return (2 * distance * source_length + display_length) // (2 * display_length)


def pixel_digest(image):
    digest = hashlib.sha256()
    max_pixels = 1_048_576
    rows = min(128, max(1, max_pixels // image.width))
    for top in range(0, image.height, rows):
        for left in range(0, image.width, max_pixels):
            box = left, top, min(left + max_pixels, image.width), min(top + rows, image.height)
            digest.update(image.crop(box).tobytes())
    return digest.digest()


@dataclass(frozen=True)
class CropSelection:
    size: tuple[int, int]
    box: tuple[int, int, int, int]
    digest: bytes

    @classmethod
    def capture(cls, image, box):
        left, top, right, bottom = box
        if not (0 <= left < right <= image.width and 0 <= top < bottom <= image.height):
            raise PhotoError("Drag a rectangle with a width and height.")
        pixels = image.crop(box)
        return cls(image.size, box, pixel_digest(pixels)), pixels

    def extract(self, image):
        # A batch may be reopened from disk after the user reviewed its preview.
        if image.size == self.size:
            pixels = image.crop(self.box)
            if pixel_digest(pixels) == self.digest:
                return pixels
        raise PhotoError("Source changed. Review the photo and apply its crop again.")
# SPDX-License-Identifier: MPL-2.0
