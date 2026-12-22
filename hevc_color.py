# SPDX-License-Identifier: MPL-2.0
"""Read the sample format and color label from an HEVC sequence header (ITU-T H.265, 7.3.2.2)."""

from typing import NamedTuple


class Coding(NamedTuple):
    chroma: int  # 0 gray, 1 4:2:0, 2 4:2:2, 3 4:4:4
    bits: int
    color: tuple | None  # primaries, transfer, matrix, full range, or None if the picture does not say


class _Bits:
    def __init__(self, data):
        data = data.replace(b"\0\0\3", b"\0\0")
        self.value, self.left = int.from_bytes(data, "big"), len(data)*8

    def take(self, count):
        self.left -= count
        if self.left < 0:
            raise ValueError("Damaged HEVC header")
        return self.value >> self.left & (1 << count)-1

    def number(self):
        """Read an unsigned Exp-Golomb number."""
        zeros = 0
        while not self.take(1):
            zeros += 1
            if zeros > 32:
                raise ValueError("Damaged HEVC header")
        return (1 << zeros)-1 + self.take(zeros)

    def numbers(self, count):
        return [self.number() for _ in range(count)]


def _profile(bits, layers):
    bits.take(96)
    present = [(bits.take(1), bits.take(1)) for _ in range(layers)]
    if layers:
        bits.take(2*(8-layers))
    for profile, level in present:
        bits.take(88*profile + 8*level)


def _scaling_lists(bits):
    for size in range(4):
        for _ in range(0, 6, 3 if size == 3 else 1):
            if not bits.take(1):
                bits.number()
            else:
                bits.numbers((size > 1) + min(64, 1 << 4+2*size))


def _reference_sets(bits):
    deltas = 0
    for index in range(bits.number()):
        if index and bits.take(1):
            bits.take(1)
            bits.number()
            kept = 0
            for _ in range(deltas+1):
                kept += 1 if bits.take(1) else bits.take(1)
            deltas = kept
        else:
            deltas = sum(bits.numbers(2))
            for _ in range(deltas):
                bits.number()
                bits.take(1)


def _color(unit):
    bits = _Bits(unit[2:])
    bits.take(4)
    layers = bits.take(3)
    bits.take(1)
    _profile(bits, layers)
    bits.number()
    if bits.number() == 3:
        bits.take(1)
    bits.numbers(2)
    if bits.take(1):
        bits.numbers(4)
    bits.numbers(2)
    order = bits.number()
    bits.numbers(3 if not bits.take(1) else 3*(layers+1))
    bits.numbers(6)
    if bits.take(1) and bits.take(1):
        _scaling_lists(bits)
    bits.take(2)
    if bits.take(1):
        bits.take(8)
        bits.numbers(2)
        bits.take(1)
    _reference_sets(bits)
    if bits.take(1):
        for _ in range(bits.number()):
            bits.take(order+5)
    bits.take(2)
    if not bits.take(1):
        return None
    if bits.take(1) and bits.take(8) == 255:
        bits.take(32)
    if bits.take(1):
        bits.take(1)
    if not bits.take(1):
        return None
    bits.take(3)
    full = bits.take(1)
    named = (bits.take(8), bits.take(8), bits.take(8)) if bits.take(1) else (2, 2, 2)
    return (*named, full)


def coded_format(config):
    """Summarize the decoder configuration that a HEIF file stores with each coded picture."""
    chroma, bits = config[16] & 3, 8 + (config[17] & 7)
    if config[18] & 7 != config[17] & 7:
        raise ValueError("Mixed HEVC sample depth")
    color, at = None, 23
    for _ in range(config[22]):
        kind, count = config[at] & 63, int.from_bytes(config[at+1:at+3], "big")
        at += 3
        for _ in range(count):
            size = int.from_bytes(config[at:at+2], "big")
            if kind == 33:
                color = _color(config[at+2:at+2+size])
            at += 2+size
    return Coding(chroma, bits, color)
