# SPDX-License-Identifier: MPL-2.0
"""Read the structure of a HEIC or HEIF still. Pixels are never decoded here."""

import struct


def _boxes(data, start, end):
    while start < end:
        size, kind = struct.unpack_from(">I4s", data, start)
        head = 8
        if size == 1:
            size, head = struct.unpack_from(">Q", data, start+8)[0], 16
        elif not size:
            size = end-start
        if size < head or start+size > end:
            raise ValueError("Damaged HEIF structure")
        yield kind, start+head, start+size
        start += size


def _box(kind, body):
    return struct.pack(">I4s", len(body)+8, kind) + body


class HeifFile:
    """The items, their properties and their links, as recorded by the file."""

    def __init__(self, data):
        self.data = data
        self.items, self.refs, self.links, self.properties = {}, [], {}, []
        self.meta = self.head = self.open = None
        self.brands, self.end = b"", 0
        # Some phones append private data after the last box, so stop at the first thing that is not one.
        while self.end+8 <= len(data):
            size, kind = struct.unpack_from(">I4s", data, self.end)
            head = 16 if size == 1 else 8
            if not size:  # The last box may run to the end of the file.
                self.open, size = self.end, len(data)-self.end
            elif size == 1:
                size = struct.unpack_from(">Q", data, self.end+8)[0]
            if size < head or self.end+size > len(data):
                if self.meta is None or kind == b"mdat":
                    raise ValueError("Damaged HEIF structure")
                break
            if kind == b"ftyp":
                self.brands = bytes(data[self.end+head:self.end+size])
            elif kind == b"meta":
                if self.meta:
                    raise ValueError("More than one picture index")
                self.head, self.meta = self.end, (self.end+head, self.end+size)
            self.end += size
        if self.meta is None:
            raise ValueError("No still picture")
        self.boxes = {k: (a, b) for k, a, b in _boxes(data, self.meta[0]+4, self.meta[1])}
        self._items()
        self._references()
        self._properties()
        if self.primary not in self.items:
            raise ValueError("No main picture")

    def _number(self, start, size):
        return int.from_bytes(self.data[start:start+size], "big")

    def _items(self):
        start, _ = self.boxes[b"pitm"]
        self.primary = self._number(start+4, 4 if self.data[start] else 2)
        start, end = self.boxes[b"iinf"]
        for kind, a, b in _boxes(self.data, start+(8 if self.data[start] else 6), end):
            if kind == b"infe" and self.data[a] >= 2:
                at = a+4+(4 if self.data[a] > 2 else 2)
                self.items[self._number(a+4, at-a-4)] = bytes(self.data[at+2:at+6])

    def _references(self):
        if b"iref" not in self.boxes:
            return
        start, end = self.boxes[b"iref"]
        size, code = (4, "I") if self.data[start] else (2, "H")
        for kind, a, b in _boxes(self.data, start+4, end):
            source, count = struct.unpack_from(f">{code}H", self.data, a)
            if a+size+2+count*size > b:
                raise ValueError("Damaged HEIF links")
            self.refs.append((kind, source, struct.unpack_from(f">{count}{code}", self.data, a+size+2)))

    def _properties(self):
        parts = list(_boxes(self.data, *self.boxes[b"iprp"]))
        start, end = next(((a, b) for k, a, b in parts if k == b"ipco"), (0, 0))
        self.properties = [(k, bytes(self.data[a:b])) for k, a, b in _boxes(self.data, start, end)]
        for kind, at, end in parts:
            if kind != b"ipma":
                continue
            wide, long = 4 if self.data[at] else 2, 2 if self.data[at+3] & 1 else 1
            count, top = self._number(at+4, 4), 8*long-1
            at += 8
            for _ in range(count):
                item, number = self._number(at, wide), self.data[at+wide]
                at += wide+1
                if at+number*long > end:
                    raise ValueError("Damaged HEIF properties")
                links = self.links.setdefault(item, [])
                for _ in range(number):
                    value = self._number(at, long)
                    at += long
                    if not (value & (1 << top)-1) <= len(self.properties):
                        raise ValueError("Damaged HEIF properties")
                    if value & (1 << top)-1:
                        links.append((value & (1 << top)-1, value >> top))

    def described(self, item):
        """Return an item's properties in the order they apply."""
        return [self.properties[i-1] for i, _ in self.links.get(item, ())]

    def values(self, item, kind):
        return [value for name, value in self.described(item) if name == kind]

    def size(self, item):
        return struct.unpack_from(">II", self.values(item, b"ispe")[0], 4)

    def linked(self, kind, *, source=None, target=None):
        """List the other ends of one kind of link."""
        if source is not None:
            return [t for k, s, targets in self.refs if k == kind and s == source for t in targets]
        return [s for k, s, targets in self.refs if k == kind and target in targets]

    def tiles(self, item):
        return self.linked(b"dimg", source=item) if self.items[item] == b"grid" else [item]

    def _locations(self):
        start, _ = self.boxes[b"iloc"]
        version, at = self.data[start], start+6
        sizes = self.data[start+4] >> 4, self.data[start+4] & 15, self.data[start+5] >> 4
        index, wide = self.data[start+5] & 15 if version else 0, 4 if version == 2 else 2
        count, at = self._number(at, wide), at+wide
        result = []
        for _ in range(count):
            item, at = self._number(at, wide), at+wide
            method = self._number(at, 2) & 15 if version else 0
            at += (2 if version else 0)
            source, base = self._number(at, 2), self._number(at+2, sizes[2])
            at += 2+sizes[2]
            extents, at = self._number(at, 2), at+2
            spans = []
            for _ in range(extents):
                at += index
                spans.append((base+self._number(at, sizes[0]), self._number(at+sizes[0], sizes[1])))
                at += sizes[0]+sizes[1]
            result.append((item, method, source, spans))
        return result

    def view(self, item, color, *, tiled=False):
        """Copy the file in memory with one upright main picture and a plain color label.

        The old index becomes unused space and the new one follows the picture data, so stored
        offsets stay valid and the coded pictures are not touched. Rotation, mirroring and crop are
        left out for the caller to apply. With tiled=True the picture is presented as the first of two
        identical tiles, with two spare rows below it: Windows reads the color matrix only for tiles.
        """
        plain = b"colr", b"irot", b"imir", b"clap"
        label, members = len(self.properties)+1, {item, *self.tiles(item)}
        links = {number: [link for link in own if number not in members or self.properties[link[0]-1][0] not in plain]
                 + [(label, 0)]*(number in members) for number, own in self.links.items()}
        properties = [*self.properties, (b"colr", b"nclx" + struct.pack(">HHHB", *color[:3], color[3] << 7))]
        replaced = {}
        if tiled:
            (width, height), grid = self.size(item), max(self.items)+1
            properties.append((b"ispe", bytes(4) + struct.pack(">II", width, height+2)))
            links[grid] = [(label+1, 0), (label, 0)]
            store = bytes(self.data[slice(*self.boxes[b"idat"])]) if b"idat" in self.boxes else b""
            layout = b"\0\1\1\0" + struct.pack(">II", width, height+2)
            places = [*self._locations(), (grid, 1, 0, [(len(store), len(layout))])]
            replaced[b"idat"] = store + layout
            replaced[b"iloc"] = b"\2\0\0\0\x88\0" + struct.pack(">I", len(places)) + b"".join(
                struct.pack(">IHHH", number, method, source, len(spans)) + b"".join(struct.pack(">QQ", *s) for s in spans)
                for number, method, source, spans in places)
            start, end = self.boxes[b"iinf"]
            head = 8 if self.data[start] else 6
            replaced[b"iinf"] = (b"\1\0\0\0" + struct.pack(">I", self._number(start+4, head-4)+1)
                                 + bytes(self.data[start+head:end])
                                 + _box(b"infe", b"\3\0\0\0" + struct.pack(">IH", grid, 0) + b"grid\0"))
            replaced[b"iref"] = b"\1\0\0\0" + b"".join(
                _box(kind, struct.pack(f">IH{len(targets)}I", source, len(targets), *targets))
                for kind, source, targets in [*self.refs, (b"dimg", grid, (item, item))])
            item = grid
        replaced[b"pitm"] = b"\1\0\0\0" + struct.pack(">I", item)
        replaced[b"iprp"] = _box(b"ipco", b"".join(_box(*p) for p in properties)) + _box(
            b"ipma", b"\1\0\0\1" + struct.pack(">I", len(links)) + b"".join(
                struct.pack(">IB", number, len(own)) + b"".join(struct.pack(">H", i | flag << 15) for i, flag in own)
                for number, own in links.items()))
        kept = {kind: bytes(self.data[a:b]) for kind, (a, b) in self.boxes.items()}
        meta = bytes(4) + b"".join(_box(kind, body) for kind, body in {**kept, **replaced}.items())
        result = bytearray(self.data[:self.end])
        if self.open is not None:
            struct.pack_into(">I", result, self.open, self.end-self.open)
        result[self.head+4:self.head+8] = b"free"
        return bytes(result + _box(b"meta", meta))
