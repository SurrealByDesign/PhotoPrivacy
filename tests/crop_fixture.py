"""Synthetic screenshot and real Tk mouse gestures shared by the crop acceptance tests."""

import tempfile
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont, PngImagePlugin

from tests.fixtures import exiftool


SIZE = (1024, 512)
KEEP = (128, 128, 896, 448)
IDENTITY = "Morgan Example"
TRAILER = b"hidden fixture trailer"


def make_screenshot(folder):
    folder = Path(folder)
    x = Image.frombytes("L", (SIZE[0], 1), bytes(range(256)) * 4).resize(SIZE)
    y = Image.frombytes("L", (1, SIZE[1]), bytes(range(256)) * 2).resize(SIZE)
    image = Image.merge("RGB", (x, y, ImageChops.difference(x, y)))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, SIZE[0]-1, 99), fill="#223442")
    draw.text((30, 12), IDENTITY, font=ImageFont.load_default(size=48), fill="white")
    left, top, right, bottom = KEEP
    for point, color in [((left, top), "#ff0000"), ((right-1, top), "#00ff00"),
                         ((left, bottom-1), "#0000ff"), ((right-1, bottom-1), "#ffff00"),
                         ((left-1, top), "#ff00ff"), ((right, bottom-1), "#00ffff")]:
        draw.point(point, fill=color)
    path = folder / "screenshot.png"
    info = PngImagePlugin.PngInfo()
    info.add_text("Author", IDENTITY)
    image.save(path, pnginfo=info)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        thumb = Path(tmp) / "thumb.jpg"
        image.resize((384, 192), Image.Resampling.LANCZOS).save(thumb, quality=95)
        exiftool(folder, "-overwrite_original", f"-ThumbnailImage<={thumb.relative_to(folder).as_posix()}",
                 f"-EXIF:Artist={IDENTITY}", path.name)
    with path.open("ab") as stream:
        stream.write(TRAILER)
    return path


def drag(canvas, start, end):
    canvas.event_generate("<ButtonPress-1>", x=start[0], y=start[1])
    canvas.event_generate("<B1-Motion>", x=end[0], y=end[1])
    canvas.event_generate("<ButtonRelease-1>", x=end[0], y=end[1])


def select_fixture_rectangle(root, clean_tab):
    preview = clean_tab.preview
    preview.crop.invoke()
    # Choose a real window size at which all four fixture boundaries are exactly
    # representable by integer mouse coordinates on the downscaled preview.
    for width in range(920, 985, 2):
        root.geometry(f"{width}x680")
        root.update()
        x0, y0, x1, y1 = preview.canvas.bbox("preview_image")
        w, h = x1-x0, y1-y0
        if 0 < w < SIZE[0] and w % 8 == 0 and h % 8 == 0:
            break
    else:
        raise AssertionError("Could not reach an exact scaled fixture size")
    # Bounds come from Tk's painted bitmap, independently of the crop geometry.
    drag(preview.canvas, (x0 + 7*w//8, y0 + 7*h//8), (x0 + w//8, y0 + h//4))
    root.update()


def apply_fixture_crop(root, clean_tab):
    select_fixture_rectangle(root, clean_tab)
    clean_tab.preview.apply.invoke()
    root.update()
# SPDX-License-Identifier: MPL-2.0
