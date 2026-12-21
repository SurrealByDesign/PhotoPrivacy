"""Full-resolution editing of opaque RGB pixels. Operation coordinates are local to
the image as it existed when the operation was committed. Boxes are half-open.
"""

from dataclasses import dataclass
from math import ceil, floor, hypot
from weakref import ref

from PIL import Image, ImageColor, ImageDraw, ImageFilter, ImageStat

from cropping import pixel_digest
from fields import PhotoError
from photos import SOURCE_CHANGED, pixel_tiles, pixels_match


def _normalize_box(box):
    x0, y0, x1, y1 = box
    return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)


def _clip(box, size):
    left, top, right, bottom = box
    width, height = size
    bounds = max(0, left), max(0, top), min(width, right), min(height, bottom)
    if bounds[2] <= bounds[0] or bounds[3] <= bounds[1]:
        raise PhotoError("Choose an area inside the photo.")
    return bounds


def _brush_points(points):
    points = tuple(tuple(p) for p in points)
    if not points:
        raise PhotoError("Draw a stroke on the photo.")
    return points


def _rgb(value):
    color = ImageColor.getrgb(value) if isinstance(value, str) else tuple(value)
    if len(color) != 3 or any(type(channel) is not int or not 0 <= channel <= 255 for channel in color):
        raise PhotoError("Choose an opaque RGB color.")
    return color


def _positive(value):
    if not isinstance(value, int) or value < 1:
        raise PhotoError("Tool dimensions must be positive whole pixels.")


def _dab_box(point, width, height):
    left = point[0] - width // 2
    top = point[1] - height // 2
    return left, top, left + width, top + height


def _stroke_bounds(points, diameter, size):
    r = diameter // 2 + 1
    xs, ys = zip(*points)
    return _clip((min(xs)-r, min(ys)-r, max(xs)+r+1, max(ys)+r+1), size)


def _stroke_mask(points, diameter, bounds):
    left, top, right, bottom = bounds
    mask = Image.new("L", (right-left, bottom-top))
    local = tuple((x-left, y-top) for x, y in points)
    _stroke(ImageDraw.Draw(mask), local, diameter, 255)
    return mask


def _stroke(draw, points, diameter, fill):
    """Join sparse mouse samples with a continuous line and circular caps."""
    if diameter == 1:
        if len(points) > 1:
            draw.line(points, fill=fill, width=1)
        draw.point(points, fill=fill)
        return
    # Connecting the rasterized discs with their common tangent edges keeps
    # even-width strokes centered on the same half-pixel as a single dab.
    radius = (diameter-1) / 2
    center_shift = -0.5 if diameter % 2 == 0 else 0
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        length = hypot(x1-x0, y1-y0)
        if length == 0:
            continue
        dx, dy = (y0-y1)*radius/length, (x1-x0)*radius/length
        # Round the tangent offsets before adding integer coordinates so mask
        # tiles and the RGB surface rasterize identically at any translated origin.
        plus_x, plus_y = floor(dx+center_shift+0.5), floor(dy+center_shift+0.5)
        minus_x, minus_y = floor(-dx+center_shift+0.5), floor(-dy+center_shift+0.5)
        polygon = [(x0+plus_x, y0+plus_y), (x1+plus_x, y1+plus_y),
                   (x1+minus_x, y1+minus_y), (x0+minus_x, y0+minus_y)]
        draw.polygon(polygon, fill=fill)
    for point in points:
        left, top, right, bottom = _dab_box(point, diameter, diameter)
        draw.ellipse((left, top, right-1, bottom-1), fill=fill)


@dataclass(frozen=True, slots=True)
class Crop:
    box: tuple

    def __post_init__(self):
        object.__setattr__(self, "box", _normalize_box(self.box))

    def apply(self, image):
        return image.crop(_clip(self.box, image.size))


@dataclass(frozen=True, slots=True)
class Rotate:
    clockwise: bool

    def apply(self, image):
        return image.transpose(Image.Transpose.ROTATE_270 if self.clockwise else Image.Transpose.ROTATE_90)


@dataclass(frozen=True, slots=True)
class Rectangle:
    box: tuple
    color: str | tuple

    def __post_init__(self):
        object.__setattr__(self, "box", _normalize_box(self.box))
        object.__setattr__(self, "color", _rgb(self.color))

    def apply(self, image):
        box = _clip(self.box, image.size)
        image.paste(self.color, box)
        return image


@dataclass(frozen=True, slots=True)
class Brush:
    points: tuple
    diameter: int
    color: str | tuple

    def __post_init__(self):
        object.__setattr__(self, "points", _brush_points(self.points))
        object.__setattr__(self, "color", _rgb(self.color))
        _positive(self.diameter)

    def apply(self, image):
        _stroke(ImageDraw.Draw(image), self.points, self.diameter, self.color)
        return image


@dataclass(frozen=True, slots=True)
class Stamp:
    center: tuple
    width: int
    height: int
    shape: str
    color: str | tuple

    def __post_init__(self):
        object.__setattr__(self, "center", tuple(self.center))
        object.__setattr__(self, "color", _rgb(self.color))
        _positive(self.width)
        _positive(self.height)

    def apply(self, image):
        box = _dab_box(self.center, self.width, self.height)
        bounds = _clip(box, image.size)
        if self.shape == "rectangle":
            image.paste(self.color, bounds)
        elif self.shape == "circle":
            left, top, right, bottom = box
            draw = ImageDraw.Draw(image)
            if self.width == 1 or self.height == 1:
                image.paste(self.color, bounds)
            else:
                draw.ellipse((left, top, right-1, bottom-1), fill=self.color)
        else:
            raise PhotoError("Choose a circle or rectangle stamp.")
        return image


def _blurred_region(image, bounds, strength):
    if not 0 < strength <= 256:
        raise PhotoError("Use a blur strength above zero and at most 256 pixels.")
    # Pillow's three-pass Gaussian approximation has finite support. Include its
    # neighbourhood on every side so a cropped calculation has no artificial seams.
    margin = ceil(4 * strength) + 4
    x0, y0, x1, y1 = bounds
    expanded = _clip((x0-margin, y0-margin, x1+margin, y1+margin), image.size)
    patch = image.crop(expanded).filter(ImageFilter.GaussianBlur(strength))
    return patch.crop((x0-expanded[0], y0-expanded[1], x1-expanded[0], y1-expanded[1]))


@dataclass(frozen=True, slots=True)
class BlurRect:
    box: tuple
    strength: float

    def __post_init__(self):
        object.__setattr__(self, "box", _normalize_box(self.box))

    def patch(self, image):
        bounds = _clip(self.box, image.size)
        return bounds[:2], _blurred_region(image, bounds, self.strength)

    def apply(self, image):
        origin, patch = self.patch(image)
        image.paste(patch, origin)
        return image


@dataclass(frozen=True, slots=True)
class BlurBrush:
    points: tuple
    diameter: int
    strength: float

    def __post_init__(self):
        object.__setattr__(self, "points", _brush_points(self.points))
        _positive(self.diameter)

    def patch(self, image):
        bounds = _stroke_bounds(self.points, self.diameter, image.size)
        mask = _stroke_mask(self.points, self.diameter, bounds)
        patch = image.crop(bounds)
        patch.paste(_blurred_region(image, bounds, self.strength), (0, 0), mask)
        return bounds[:2], patch

    def apply(self, image):
        origin, patch = self.patch(image)
        image.paste(patch, origin)
        return image


def _apply(source, current, operation):
    # The base is shared until the first paint. Subsequent paint operations mutate
    # the active composite in place. Crops/rotations inherently return new images.
    if current is source and not isinstance(operation, (Crop, Rotate)):
        current = source.copy()
    return operation.apply(current)


def _solid_footprint(op, size):
    """Rasterize the requested coverage independently of reading back the RGB fill."""
    if isinstance(op, Rectangle):
        return _clip(op.box, size), None
    if isinstance(op, Brush):
        bounds = _stroke_bounds(op.points, op.diameter, size)
        return bounds, _stroke_mask(op.points, op.diameter, bounds)
    left, top, right, bottom = _dab_box(op.center, op.width, op.height)
    bounds = _clip((left, top, right, bottom), size)
    if op.shape == "rectangle" or min(op.width, op.height) == 1:
        return bounds, None
    x0, y0, x1, y1 = bounds
    mask = Image.new("L", (x1-x0, y1-y0))
    ImageDraw.Draw(mask).ellipse((left-x0, top-y0, right-x0-1, bottom-y0-1), fill=255)
    return bounds, mask


def _verify_solid(op, image):
    if image.mode != "RGB":
        raise PhotoError("Solid coverage requires an opaque RGB result.")
    bounds, mask = _solid_footprint(op, image.size)
    expected = tuple((channel, channel) for channel in op.color)
    for x0, y0, x1, y1 in pixel_tiles(bounds):
        if mask is None:
            extrema = image.crop((x0, y0, x1, y1)).getextrema()
        else:
            left, top = bounds[:2]
            tile = mask.crop((x0-left, y0-top, x1-left, y1-top))
            if not tile.getbbox():
                continue
            extrema = ImageStat.Stat(image.crop((x0, y0, x1, y1)), tile).extrema
        if tuple(extrema) != expected:
            raise PhotoError("A solid redaction did not cover all requested pixels.")


@dataclass(frozen=True, slots=True)
class EditPlan:
    size: tuple | None
    digest: bytes | None
    operations: tuple

    def compose(self, source):
        if source.size != self.size or pixel_digest(source) != self.digest:
            raise PhotoError(SOURCE_CHANGED)
        return _replay(source, self.operations, verify=True)

    def redaction_mask(self):
        """Coverage in final image coordinates for measuring JPEG edge changes."""
        if not any(isinstance(op, (Rectangle, Brush, Stamp)) for op in self.operations):
            return None
        mask = Image.new("L", self.size)
        for op in self.operations:
            if isinstance(op, (Crop, Rotate)):
                mask = op.apply(mask)
            elif isinstance(op, (Brush, Rectangle, Stamp)):
                bounds, footprint = _solid_footprint(op, mask.size)
                mask.paste(255, bounds, footprint)
            elif isinstance(op, BlurRect):
                mask.paste(0, _clip(op.box, mask.size))
            elif isinstance(op, BlurBrush):
                bounds = _stroke_bounds(op.points, op.diameter, mask.size)
                mask.paste(0, bounds, _stroke_mask(op.points, op.diameter, bounds))
        return mask


def _replay(source, operations, *, verify=False):
    image = source
    for op in operations:
        previous = image
        image = _apply(source, previous, op)
        if verify:
            if isinstance(op, Crop) and not pixels_match(previous, image, _clip(op.box, previous.size)):
                raise PhotoError("The crop differs from the selected source pixels.")
            if isinstance(op, (Rectangle, Brush, Stamp)):
                _verify_solid(op, image)
    return image


@dataclass(frozen=True, slots=True, eq=False)
class _Step:
    """A crop revision shares its unchanged prefix with the preceding undo state."""
    previous: object
    operation: object


def _operations(step):
    reverse = []
    while step is not None:
        reverse.append(step.operation)
        step = step.previous
    return tuple(reversed(reverse))


class EditHistory:
    """Only the selected photo needs a source and a current composite. Inactive
    histories retain instructions, a SHA-256 and dimensions, never image buffers.
    """

    def __init__(self):
        self.reset()

    def reset(self):
        self._versions = [None]
        self._position = 0
        self._size = self._digest = self._verified_source = None

    @property
    def can_undo(self):
        return self._position > 0

    @property
    def can_redo(self):
        return self._position + 1 < len(self._versions)

    @property
    def operations(self):
        return _operations(self._versions[self._position])

    def snapshot(self):
        return EditPlan(self._size, self._digest, self.operations)

    def copy_for_reopen(self):
        """Capture the undo cursor and immutable steps for a background decode."""
        history = EditHistory()
        history._versions = self._versions.copy()
        history._position = self._position
        # A pending region lives outside the undo stack. Even an empty stack
        # belongs to the exact oriented frame that was originally displayed.
        history._size, history._digest = self._size, self._digest
        return history

    def prepare_source(self, source, *, before_crop=False):
        """Validate the new pixels and rebuild the selected history on its worker."""
        self._check(source)
        return self.before_last_crop(source) if before_crop else self.compose(source)

    def _check(self, source):
        if source.mode != "RGB":
            raise PhotoError("The editor requires an opaque RGB photo.")
        if self._verified_source is not None and self._verified_source() is source:
            return
        digest = pixel_digest(source)
        if self._digest is not None and (digest != self._digest or source.size != self._size):
            raise PhotoError(SOURCE_CHANGED)
        self._size, self._digest, self._verified_source = source.size, digest, ref(source)

    def compose(self, source):
        self._check(source)
        return _replay(source, self.operations)

    def _record(self, step):
        del self._versions[self._position+1:]
        self._versions.append(step)
        self._position += 1

    def commit(self, source, current, operation):
        self._check(source)
        result = _apply(source, current, operation)
        self._record(_Step(self._versions[self._position], operation))
        return result

    def before_last_crop(self, source):
        self._check(source)
        step = self._versions[self._position]
        if step is not None and isinstance(step.operation, Crop):
            step = step.previous
        return _replay(source, _operations(step))

    def replace_crop(self, source, box):
        self._check(source)
        parent = self._versions[self._position]
        if parent is not None and isinstance(parent.operation, Crop):
            parent = parent.previous
        result = _replay(source, _operations(parent))
        if box is not None and box != (0, 0, *result.size):
            crop = Crop(box)
            result = crop.apply(result)
            parent = _Step(parent, crop)
        if parent is not self._versions[self._position]:
            self._record(parent)
        return result

    def undo(self, source):
        self._check(source)
        previous = max(0, self._position - 1)
        result = _replay(source, _operations(self._versions[previous]))
        self._position = previous
        return result

    def redo(self, source, current):
        if not self.can_redo:
            return current
        self._check(source)
        target = self._versions[self._position+1]
        if target is not None and target.previous is self._versions[self._position]:
            result = _apply(source, current, target.operation)
        else:
            result = _replay(source, _operations(target))
        self._position += 1
        return result
# SPDX-License-Identifier: MPL-2.0
