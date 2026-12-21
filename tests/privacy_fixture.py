"""Generate a fictitious employee directory screenshot with intentionally identifying metadata."""

import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, PngImagePlugin

from tests.fixtures import exiftool


SIZE = (2048, 1280)
KEEP = (0, 160, 2048, 1280)
NAME = "Avery Rowan"
EMAIL = "avery.rowan@example.com"
PHONE = "+1 202 555 0147"
TRAILER = b"Private fixture trailer: employee directory"

# Intended redactions in the cropped (2048 x 1120) image.
NAME_BOX = (150, 569, 720, 663)
PORTRAIT = (443, 406)
PORTRAIT_DIAMETER = 225
EMAIL_STROKE = ((943, 421), (1630, 421))
BRUSH_DIAMETER = 65
PHONE_BOX = (915, 547, 1430, 613)
REFERENCE_BOX = (951, 673, 1301, 703)


def font(size, bold=False):
    for file in (("segoeuib.ttf" if bold else "segoeui.ttf"),
                 ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")):
        try:
            return ImageFont.truetype(file, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def draw_directory():
    image = Image.new("RGB", SIZE, "#eef2f4")
    draw = ImageDraw.Draw(image)
    navy, muted, teal = "#172f43", "#536777", "#166e6a"

    def words(x, y, text, size, fill=navy, bold=False):
        draw.text((x, y), text, font=font(size, bold), fill=fill, anchor="lt")

    draw.rectangle((0, 0, 2047, 159), fill="#f8d49b")
    draw.ellipse((89, 55, 137, 103), fill="#9e5426")
    words(105, 62, "!", 34, "white", True)
    words(173, 39, "New notification", 34, "#533823", True)
    words(173, 90, "Your meeting with Avery Rowan starts in 10 minutes.", 29, "#533823")
    draw.rectangle((0, 160, 2047, 307), fill=navy)
    draw.rounded_rectangle((93, 202, 157, 266), radius=15, fill="#77c9b1")
    draw.line(((108, 249), (124, 217), (141, 249)), fill=navy, width=7)
    words(183, 205, "Atlas", 48, "white", True)
    draw.line((354, 206, 354, 260), fill="#577082", width=2)
    words(389, 218, "People directory", 34, "#dce8ed")
    words(1681, 218, "Team workspace", 28, "#dce8ed")
    for box in [(86, 367, 799, 1130), (852, 367, 1963, 1130)]:
        draw.rounded_rectangle(box, radius=24, fill="white", outline="#d0dbe1", width=3)
    # Fictional portrait placeholder, constructed entirely from geometry.
    draw.ellipse((341, 464, 545, 668), fill="#bfe3d8")
    draw.ellipse((399, 495, 485, 581), fill="#437d75")
    draw.pieslice((357, 573, 529, 709), 180, 360, fill="#437d75")
    words(161, 749, NAME, 64, bold=True)
    words(162, 857, "Service designer", 40, muted)
    draw.rounded_rectangle((161, 956, 410, 1027), radius=36, fill="#def1e9")
    words(196, 975, "Design team", 29, teal, True)
    words(919, 422, "Contact details", 56, bold=True)
    words(922, 523, "WORK EMAIL", 24, muted, True)
    words(928, 564, EMAIL, 40)
    draw.line((920, 638, 1880, 638), fill="#dce5e9", width=2)
    words(922, 663, "DIRECT LINE", 24, muted, True)
    words(929, 718, PHONE, 40)
    draw.line((920, 803, 1880, 803), fill="#dce5e9", width=2)
    draw.rounded_rectangle((929, 820, 1340, 882), radius=10, fill="#edf2f6")
    words(963, 839, "Employee ID   AT-0719-44", 22, muted)
    words(921, 984, "Platform experience", 34, teal, True)
    words(93, 1197, "Atlas  /  People  /  Design", 28, muted)
    # Deterministic color patches and one-pixel edge witnesses outside the redacted areas.
    for y in range(64):
        for x in range(132):
            draw.point((1819+x, 1183+y), fill=(x*3 % 256, y*7 % 256, (x^y)*5 % 256))
    for xy, color in (((0, 160), "#ff1111"), ((2047, 160), "#11ff11"),
                      ((0, 1279), "#1111ff"), ((2047, 1279), "#ffff11"),
                      ((0, 159), "#ff11ff")):
        draw.point(xy, fill=color)
    return image


def make_employee_screenshot(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    source = folder / "employee-directory.png"
    if source.exists():
        raise FileExistsError(source)
    image = draw_directory()
    meta = PngImagePlugin.PngInfo()
    meta.add_text("Author", NAME)
    meta.add_itxt("Contact", EMAIL)
    image.save(source, pnginfo=meta)
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        thumb = Path(temp) / "full-preview.jpg"
        image.resize((512, 320), Image.Resampling.LANCZOS).save(thumb, quality=94)
        exiftool(folder, "-overwrite_original", f"-ThumbnailImage<={thumb.relative_to(folder).as_posix()}",
                 "-IFD0:Make=Atlas Instruments", "-IFD0:Model=DeskCam Test",
                 "-IFD0:Software=FixtureOS 1.0", f"-IFD0:Artist={NAME}",
                 "-GPSLatitude=12.5", "-GPSLatitudeRef=N", "-GPSLongitude=45.25",
                 "-GPSLongitudeRef=W", source.name)
    with source.open("ab") as stream:
        stream.write(TRAILER)
    return source


if __name__ == "__main__":
    print(make_employee_screenshot(sys.argv[1]).resolve())
# SPDX-License-Identifier: MPL-2.0
