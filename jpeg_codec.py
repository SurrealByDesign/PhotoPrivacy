"""The baseline, single-scan, 4:4:4 JPEG interchange format PhotoPrivacy writes.

The open path counts entropy-coded blocks as well as markers. Many display
decoders tolerate missing blocks or skip unconsumed bytes before the EOI.
See ITU-T T.81, Annexes B, C and F.
"""

import hashlib
import re
import struct
from dataclasses import dataclass

from camera_tags import read_exif
from fields import MAX_XMP, PhotoError, decode


SOI = b"\xff\xd8"
EOI = b"\xff\xd9"
JFIF = b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
EXIF = b"Exif\x00\x00"
XMP = b"http://ns.adobe.com/xap/1.0/\x00"
EXTENDED = b"http://ns.adobe.com/xmp/extension/\x00"
XMP_REFERENCE = (b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF '
                 b'xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description '
                 b'rdf:about="" xmlns:xmpNote="http://ns.adobe.com/xmp/note/" '
                 b'xmpNote:HasExtendedXMP="%s"/></rdf:RDF></x:xmpmeta>')
APP_LIMIT = 65533
EXTENT = APP_LIMIT - len(EXTENDED) - 40
SCAN = bytes.fromhex("03010002110311003f00")
LAYOUT = bytes.fromhex("03011100021101031101")
HUFF_IDS = (0, 16, 1, 17)
BLOCK = 65536


def invalid():
    return PhotoError("Unexpected JPEG structure or extra data. Use Clean photos first.")


def read_exact(stream, length):
    data = stream.read(length)
    if len(data) != length:
        raise PhotoError("Incomplete JPEG data.")
    return data


def metadata_segments(packets):
    exif, xmp = packets
    if len(exif) + len(EXIF) > APP_LIMIT:
        raise PhotoError("The camera fields do not fit in a JPEG segment. Shorten the fields or choose PNG.")
    parts = [EXIF + exif] if exif else []
    if len(xmp) + len(XMP) > APP_LIMIT:
        # Adobe XMP Part 3 requires this MD5 identifier to link the extension.
        guid = hashlib.md5(xmp, usedforsecurity=False).hexdigest().upper().encode("ascii")
        parts.append(XMP + XMP_REFERENCE % guid)
        for start in range(0, len(xmp), EXTENT):
            parts.append(EXTENDED + guid + struct.pack(">II", len(xmp), start) + xmp[start:start+EXTENT])
    elif xmp:
        parts.append(XMP + xmp)
    return b"".join(b"\xff\xe1" + struct.pack(">H", len(p)+2) + p for p in parts)


@dataclass
class Header:
    size: tuple
    fields: dict
    core: bytes
    huffman: dict


def read_header(stream, expected_packets):
    if read_exact(stream, 2) != SOI:
        raise invalid()
    core = bytearray(SOI)
    sequence = [0xe0, 0xdb, 0xdb, 0xc0, 0xc4, 0xc4, 0xc4, 0xc4, 0xda]
    huffman = {}
    exif = xmp = b""
    extension = bytearray()
    extended_size = 0
    position = 0
    while position < len(sequence):
        marker, tag, length = struct.unpack(">BBH", read_exact(stream, 4))
        if marker != 255 or length < 2:
            raise invalid()
        payload = read_exact(stream, length-2)
        if tag == 0xe1 and position == 1:
            if payload.startswith(EXIF) and not exif and len(payload) > len(EXIF):
                exif = payload[len(EXIF):]
            elif payload.startswith(XMP) and not xmp and len(payload) > len(XMP):
                xmp = payload[len(XMP):]
            elif payload.startswith(EXTENDED) and len(payload) > len(EXTENDED)+40:
                piece = payload[len(EXTENDED):]
                guid = piece[:32]
                total, offset = struct.unpack(">II", piece[32:40])
                if (xmp != XMP_REFERENCE % guid or not APP_LIMIT-len(XMP) < total <= MAX_XMP
                        or offset != len(extension) or (extended_size and total != extended_size)
                        or len(piece)-40 != min(EXTENT, total-offset)):
                    raise invalid()
                extension.extend(piece[40:])
                extended_size = total
            else:
                raise invalid()
            continue
        if tag != sequence[position]:
            raise invalid()
        if tag == 0xe0 and payload != JFIF:
            raise invalid()
        if tag == 0xdb and (len(payload) != 65 or payload[0] != position-1 or 0 in payload[1:]):
            raise invalid()
        if tag == 0xc0:
            if len(payload) != 15 or payload[0] != 8 or payload[5:] != LAYOUT:
                raise invalid()
            height, width = struct.unpack(">HH", payload[1:5])
        if tag == 0xc4:
            table_id = HUFF_IDS[position-4]
            if len(payload) < 18 or payload[0] != table_id:
                raise invalid()
            counts, symbols = payload[1:17], payload[17:]
            if sum(counts) != len(symbols) or len(set(symbols)) != len(symbols):
                raise invalid()
            if table_id < 16:
                if any(v > 11 for v in symbols):
                    raise invalid()
            elif any(v not in (0, 240) and not 1 <= v % 16 <= 10 for v in symbols):
                raise invalid()
            huffman[table_id] = (counts, symbols)
        if tag == 0xda and payload != SCAN:
            raise invalid()
        core.extend(struct.pack(">BBH", marker, tag, length) + payload)
        position += 1
    if extension:
        guid = hashlib.md5(extension, usedforsecurity=False).hexdigest().upper().encode("ascii")
        if len(extension) != extended_size or xmp != XMP_REFERENCE % guid:
            raise invalid()
        xmp = bytes(extension)
    if expected_packets is not None and (exif, xmp) != expected_packets:
        raise PhotoError("The saved JPEG metadata packets differ from the selected fields.")
    fields, camera = decode(xmp), read_exif(exif)
    if fields.keys() & camera.keys():
        raise invalid()
    return Header((width, height), fields | camera, bytes(core), huffman)


class EntropyReader:
    """Read stuffed entropy bytes without silently stepping over a marker."""

    def __init__(self, stream, core):
        self.stream = stream
        self.digest = hashlib.sha256(core)
        self.buffer = b""
        self.pos = self.bits = self.count = 0
        self.ended = False

    def byte(self):
        if self.pos == len(self.buffer):
            self.buffer = self.stream.read(BLOCK)
            self.digest.update(self.buffer)
            self.pos = 0
            if not self.buffer:
                raise invalid()
        value = self.buffer[self.pos]
        self.pos += 1
        return value

    def fill(self, count):
        while self.count < count and not self.ended:
            value = self.byte()
            if value == 255:
                following = self.byte()
                if following == 217:
                    self.ended = True
                    break
                if following != 0:
                    raise invalid()
            self.bits = (self.bits << 8) | value
            self.count += 8

    def take(self, count):
        if self.count < count:
            self.fill(count)
            if self.count < count:
                raise invalid()
        self.count -= count
        value = self.bits >> self.count
        self.bits &= (1 << self.count) - 1
        return value

    def finish(self):
        if self.count >= 8 or self.bits != (1 << self.count) - 1:
            raise invalid()
        if not self.ended and bytes((self.byte(), self.byte())) != EOI:
            raise invalid()
        if self.pos != len(self.buffer) or self.stream.read(1):
            raise PhotoError("Unexpected trailing data after the JPEG.")


class HuffmanTable:
    def __init__(self, counts, symbols):
        self.codes = {}
        self.fast = [None] * 512
        code = offset = 0
        for length, count in enumerate(counts, 1):
            # The all-ones code is reserved for termination padding.
            if code+count >= 1 << length:
                raise invalid()
            for symbol in symbols[offset:offset+count]:
                self.codes[length, code] = symbol
                if length <= 9:
                    span = 1 << (9-length)
                    self.fast[code*span:(code+1)*span] = [(length, symbol)] * span
                code += 1
            code <<= 1
            offset += count

    def read(self, reader):
        if reader.count < 9:
            reader.fill(9)
        if reader.count >= 9:
            prefix = reader.bits >> (reader.count-9)
        else:
            # Use one-padding for lookup only. Never consume bits beyond EOI.
            missing = 9-reader.count
            prefix = ((reader.bits+1) << missing) - 1
        pair = self.fast[prefix]
        if pair is not None:
            length, symbol = pair
            reader.take(length)
            return symbol
        code = 0
        for length in range(1, 17):
            code = (code << 1) | reader.take(1)
            symbol = self.codes.get((length, code))
            if symbol is not None:
                return symbol
        raise invalid()


def check_entropy(stream, header):
    reader = EntropyReader(stream, header.core)
    tables = {key: HuffmanTable(*parts) for key, parts in header.huffman.items()}
    width, height = header.size
    components = ((tables[0], tables[16]), (tables[1], tables[17]), (tables[1], tables[17]))
    for _ in range(((width+7)//8) * ((height+7)//8)):
        for dc, ac in components:
            reader.take(dc.read(reader))
            k = 1
            while k < 64:
                symbol = ac.read(reader)
                if symbol == 0:
                    break
                k += (symbol >> 4) + 1
                if k > 64:
                    raise invalid()
                reader.take(symbol & 15)
    reader.finish()
    return reader.digest.digest()


def codestream_hash(stream, header):
    """Hash coded data while checking scan marker stuffing, EOI and physical EOF."""
    digest = hashlib.sha256(header.core)
    pending = b""
    for block in iter(lambda: stream.read(BLOCK), b""):
        digest.update(block)
        data = pending + block
        marker = re.search(b"\xff[^\x00]", data)
        if marker:
            if data[marker.start():] != EOI or stream.read(1):
                raise invalid()
            return digest.digest()
        pending = b"\xff" if data.endswith(b"\xff") else b""
    raise invalid()


def write_header(stream, core, packets):
    # Emit an exact neutral JFIF marker before the optional APP1 packets.
    first = 2 + 4 + len(JFIF)
    stream.write(core[:first])
    stream.write(metadata_segments(packets))
    stream.write(core[first:])
# SPDX-License-Identifier: MPL-2.0
