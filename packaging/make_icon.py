"""Rebuild the original camera-and-shield Windows icon using Pillow."""

from pathlib import Path
from PIL import Image, ImageDraw


def draw_icon():
    # Draw one clear silhouette with space around it for Explorer's smallest view.
    image = Image.new("RGBA", (512, 512))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((12, 12, 500, 500), 112, fill="#145A47")
    draw.rounded_rectangle((79, 171, 433, 366), 39, fill="#F1FAF6")
    draw.polygon(((145, 184), (183, 128), (286, 128), (321, 184)), fill="#F1FAF6")
    # The dark lens doubles as a shield, with a pin of reflected light.
    draw.polygon(((256, 181), (326, 209), (322, 263), (310, 292), (288, 319),
                  (256, 340), (224, 319), (202, 292), (190, 263), (186, 209)),
                 fill="#145A47")
    draw.ellipse((232, 225, 280, 273), fill="#C2E7D6")
    return image


if __name__ == "__main__":
    path = Path(__file__).resolve().parents[1] / "native" / "PhotoPrivacy.ico"
    draw_icon().save(path, sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])
# SPDX-License-Identifier: MPL-2.0
