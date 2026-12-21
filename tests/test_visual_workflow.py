"""Fresh-process GUI acceptance and full pixel inspection for the employee screenshot."""

import ctypes
import hashlib
import io
import struct
import subprocess
import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageGrab

from app import App
from photos import inspect_png
from tests.fixtures import exiftool, tags
from tests.gui_session import add_field, until
from tests.privacy_fixture import (
    SIZE, KEEP, NAME_BOX, PORTRAIT, PORTRAIT_DIAMETER, EMAIL_STROKE, BRUSH_DIAMETER,
    PHONE_BOX, REFERENCE_BOX, make_employee_screenshot,
)
from tests.test_photos import embedded


CAPTION = "Team directory · révision privée · 東京"
PROJECT = Path(__file__).resolve().parents[1]


def capture_window(root, folder, name):
    if folder is None:
        return
    root.update()
    user = ctypes.WinDLL("user32")
    user.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    user.GetAncestor.restype = ctypes.c_void_p
    hwnd = user.GetAncestor(root.winfo_id(), 2)
    capture = ImageGrab.grab(window=hwnd).convert("RGB")
    if capture.width < 790 or capture.height < 550 or capture.getextrema() == ((0, 0),)*3:
        raise AssertionError("The desktop did not return the PhotoPrivacy window.")
    folder.mkdir(exist_ok=True, parents=True)
    capture.save(folder / name)


def expected_stages(source):
    # Independent geometry. These fixtures deliberately use simple integer shapes so
    # the expected result can be drawn without any tool, viewport or app code.
    with Image.open(source) as im:
        base = im.convert("RGB").crop(KEEP)
    draw = ImageDraw.Draw(base)
    def rect(box):
        l, t, r, b = box
        draw.rectangle((l, t, r-1, b-1), fill="black")
    rect(NAME_BOX)
    cx, cy = PORTRAIT
    r = PORTRAIT_DIAMETER // 2
    draw.ellipse((cx-r, cy-r, cx+r, cy+r), fill="black")
    (x0, y), (x1, _) = EMAIL_STROKE
    r = BRUSH_DIAMETER // 2
    draw.rectangle((x0, y-r, x1, y+r), fill="black")
    for x in (x0, x1):
        draw.ellipse((x-r, y-r, x+r, y+r), fill="black")
    rect(PHONE_BOX)
    rect(REFERENCE_BOX)
    return base


def png_chunks(path):
    """Walk raw length fields independently and require IEND to be the file's end."""
    raw = path.read_bytes()
    assert raw[:8] == b"\x89PNG\r\n\x1a\n"
    offset, chunks = 8, []
    while offset < len(raw):
        size, chunk_name = struct.unpack_from(">I4s", raw, offset)
        chunks.append(chunk_name)
        offset += 12 + size
        if chunk_name == b"IEND":
            break
    assert offset == len(raw) and chunks[0] == b"IHDR" and chunks[-1] == b"IEND"
    return chunks


def location(view, point):
    l, t, r, b = view.view_bounds()
    width, height = view.image.size
    return round(l + point[0]*(r-l)/width), round(t + point[1]*(b-t)/height)


def center_on(root, view, point):
    """Pan with bounded middle-button gestures until the target is on the canvas."""
    canvas = view.canvas
    for _ in range(14):
        cx, cy = canvas.winfo_width()//2, canvas.winfo_height()//2
        x, y = location(view, point)
        dx, dy = cx-x, cy-y
        if abs(dx) <= 1 and abs(dy) <= 1:
            return
        dx, dy = max(-cx//2, min(cx//2, dx)), max(-cy//2, min(cy//2, dy))
        before = view.view_bounds()
        canvas.event_generate("<ButtonPress-2>", x=cx, y=cy)
        canvas.event_generate("<B2-Motion>", x=cx+dx, y=cy+dy)
        canvas.event_generate("<ButtonRelease-2>", x=cx+dx, y=cy+dy)
        root.update()
        if view.view_bounds() == before:  # At an image edge.
            break


def mark(root, view, first, last):
    canvas = view.canvas
    x0, y0 = location(view, first)
    x1, y1 = location(view, last)
    for x, y in ((x0, y0), (x1, y1)):
        assert 0 <= x < canvas.winfo_width() and 0 <= y < canvas.winfo_height(), (x, y, view.view_bounds())
    canvas.event_generate("<ButtonPress-1>", x=x0, y=y0)
    if first != last:
        # A single event spanning the whole stroke exercises fast pointer movement.
        canvas.event_generate("<B1-Motion>", x=x1, y=y1)
    canvas.event_generate("<ButtonRelease-1>", x=x1, y=y1)
    root.update()


def apply_rectangle(root, tab, box):
    view = tab.preview
    tab.tool_buttons["rectangle"].invoke()
    l, t, r, b = box
    center_on(root, view, ((l+r)/2, (t+b)/2))
    mark(root, view, (r, b), (l, t))
    assert not view.apply.instate(["disabled"])
    view.apply.invoke()
    root.update()


def load_batch(root, tab, path):
    with patch("app.filedialog.askopenfilenames", return_value=[str(path)]):
        tab.choose.invoke()
    until(root, lambda: tab.preview.path == path and tab.preview.source is not None)


def clean_session(root, app, folder, captures):
    tab, source = app.clean, folder / "employee-directory.png"
    v = tab.preview
    load_batch(root, tab, source)
    with patch("app.filedialog.askdirectory", return_value=str(folder)):
        tab.destination.invoke()
    capture_window(root, captures, "01-workspace.png")
    tab.tool_buttons["crop"].invoke()
    # A scale with a multiple-of-eight painted height represents y=160 exactly.
    for i in range(60):
        root.geometry(f"{1200+i}x{740+i}+12+12")
        root.update()
        v.fit()
        root.update()
        l, t, r, b = v.view_bounds()
        if round(b-t) % 8 == 0 and all(abs(a-round(a)) < .001 for a in (l,t,r,b)):
            break
    else:
        raise AssertionError("Could not align the physical crop boundary with a scaled preview pixel.")
    mark(root, v, (0, KEEP[1]), (SIZE[0], SIZE[1]))
    v.apply.invoke()
    root.update()
    assert v.image.size == (2048, 1120), v.image.size

    v.native()
    root.update()
    apply_rectangle(root, tab, NAME_BOX)
    tab.tool_buttons["stamp"].invoke()
    v.stamp_shape.set("Circle")
    v.stamp_width.set(PORTRAIT_DIAMETER)
    v.stamp_height.set(PORTRAIT_DIAMETER)
    center_on(root, v, PORTRAIT)
    mark(root, v, PORTRAIT, PORTRAIT)
    tab.tool_buttons["brush"].invoke()
    v.diameter.set(BRUSH_DIAMETER)
    center_on(root, v, ((EMAIL_STROKE[0][0]+EMAIL_STROKE[1][0])/2, EMAIL_STROKE[0][1]))
    mark(root, v, *EMAIL_STROKE)
    apply_rectangle(root, tab, PHONE_BOX)

    # At 2:1 the tiny employee reference is easy to inspect, and its crop-relative
    # boundary still lands exactly on integer image pixel edges.
    center = ((REFERENCE_BOX[0]+REFERENCE_BOX[2])/2, (REFERENCE_BOX[1]+REFERENCE_BOX[3])/2)
    center_on(root, v, center)
    v.zoom_by(2, location(v, center))
    root.update()
    apply_rectangle(root, tab, REFERENCE_BOX)
    capture_window(root, captures, "02-precision-edit.png")
    expected = expected_stages(source)
    assert v.image.size == expected.size and v.image.tobytes() == expected.tobytes()
    for _ in range(3):
        tab.undo.invoke()
    root.update()
    assert v.image.tobytes() != expected.tobytes()
    for _ in range(3):
        tab.redo.invoke()
    root.update()
    assert v.image.tobytes() == expected.tobytes()
    with patch("clean_workspace.unsaved_choice", return_value="cancel") as confirmation:
        tab.reset_image.invoke()
    confirmation.assert_called_once()
    assert v.image.tobytes() == expected.tobytes()

    v.fit()
    root.update()
    capture_window(root, captures, "02b-redacted-workspace.png")
    tab.rotate_right.invoke()
    root.update()
    turned = expected.transpose(Image.Transpose.ROTATE_270)
    assert v.image.size == turned.size and v.image.tobytes() == turned.tobytes()
    tab.review.invoke()
    root.update()
    until(root, lambda: "gps" in tab.review_text.get().casefold() and "thumbnail" in tab.review_text.get().casefold())
    assert v.image.tobytes() == turned.tobytes()
    v.native()
    center_on(root, v, (520, 511))
    v.fit()
    root.update()
    capture_window(root, captures, "03-privacy-review.png")
    tab.save.invoke()
    until(root, lambda: not tab.busy and (folder / "photo-001.png").is_file())
    assert "Verified" in tab.list.set("0", "Result")
    if v.reviewing:
        tab.review.invoke()
    with patch("clean_workspace.confirm_discard", return_value=True):
        tab.reset_image.invoke()
        until(root, lambda: not tab.busy)
    root.update()
    assert v.image.size == SIZE and not v.can_undo and not v.can_redo
    with Image.open(source) as original:
        assert v.image.tobytes() == original.convert("RGB").tobytes()


def fresh_session(root, app, folder):
    path = folder / "renamed-export.png"
    load_batch(root, app.clean, path)
    assert app.clean.undo.instate(["disabled"]) and app.clean.redo.instate(["disabled"])
    with Image.open(path) as saved:
        assert app.clean.preview.image.tobytes() == saved.tobytes()
    app.tabs.select(app.edit)
    with patch("app.filedialog.askopenfilename", return_value=str(path)):
        app.edit.open_button.invoke()
    until(root, lambda: not app.edit.busy)
    assert app.edit.fields == {}
    add_field(app.edit, "Description", CAPTION)
    app.edit.save.invoke()
    until(root, lambda: not app.edit.busy)
    assert app.edit.status.get().startswith("Verified")


def run_stage(stage, folder, captures=None):
    def offline(event, _args):
        if event in {"socket.getaddrinfo", "socket.connect"}:
            raise AssertionError("Desktop workflow attempted network access")
    sys.addaudithook(offline)
    root = tk.Tk()
    app = App(root)
    app.tabs.select(app.clean)
    app.edit.show_view("Edit metadata")
    root.geometry("1232x788+12+12")
    root.update()
    try:
        if stage == "clean":
            clean_session(root, app, folder, captures)
        else:
            fresh_session(root, app, folder)
    finally:
        app.close()


def run_stages(folder, captures=None):
    source = make_employee_screenshot(folder)
    source_hash = hashlib.sha256(source.read_bytes()).digest()
    source_tags = tags(source)
    assert source_tags["GPS:GPSLatitude"] == 12.5 and source_tags["IFD0:Model"] == "DeskCam Test"
    thumbnail = exiftool(folder, "-b", "-ThumbnailImage", source.name, binary=True)
    with Image.open(io.BytesIO(thumbnail)) as im:
        assert im.size == (512, 320)
    def session(stage):
        command = [sys.executable, "-B", "-m", "tests.test_visual_workflow", "--session", stage, str(folder)]
        if captures:
            command.append(str(captures.resolve()))
        subprocess.run(command, cwd=PROJECT, check=True, timeout=120)
    session("clean")
    clean = folder / "renamed-export.png"
    (folder / "photo-001.png").rename(clean)
    clean_hash = hashlib.sha256(clean.read_bytes()).digest()
    session("fresh")
    edited = folder / "photo-edited-001.png"
    expected = expected_stages(source).transpose(Image.Transpose.ROTATE_270)
    for path in (clean, edited):
        with Image.open(path) as im:
            assert (im.mode, im.size) == ("RGB", (1120, 2048))
            assert im.tobytes() == expected.tobytes()
    assert embedded(clean) == {}
    assert embedded(edited) == {"XMP-dc:Description": CAPTION}
    assert exiftool(folder, "-b", "-ThumbnailImage", clean.name, binary=True) == b""
    assert set(png_chunks(clean)[1:-1]) == {b"IDAT"}
    assert set(png_chunks(edited)[1:-1]) == {b"iTXt", b"IDAT"}
    with clean.open("rb") as stream:
        assert inspect_png(stream) == {}
    assert hashlib.sha256(source.read_bytes()).digest() == source_hash
    assert hashlib.sha256(clean.read_bytes()).digest() == clean_hash
    return clean.stat().st_size, len(thumbnail)


class VisualWorkflowTests(unittest.TestCase):
    def test_crop_redact_review_save_then_reopen_without_history_and_add_caption(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_stages(Path(tmp))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--session"]:
        run_stage(sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4]) if len(sys.argv) > 4 else None)
    elif sys.argv[1:2] == ["--capture"]:
        with tempfile.TemporaryDirectory(dir=PROJECT, prefix="demo-") as tmp:
            sizes = run_stages(Path(tmp), PROJECT / "screenshots")
            print(f"Verified 2,293,760 output pixels; clean PNG {sizes[0]} bytes; removed thumbnail {sizes[1]} bytes.")
    else:
        unittest.main()
# SPDX-License-Identifier: MPL-2.0
