# SPDX-License-Identifier: MPL-2.0
"""Decode a still from memory with the image codecs installed in Windows (WIC).

Input and pixels stay in memory. Nothing is installed, downloaded or written to disk.
"""

from contextlib import contextmanager
import ctypes as c
import struct


def _guid(text):
    a, b, d, *rest = text.split("-")
    return struct.pack("<IHH", int(a, 16), int(b, 16), int(d, 16)) + bytes.fromhex("".join(rest))


BGRX = _guid("6fddc324-4e03-4bfe-b185-3d77768dc90e")
HDR10 = _guid("9c215c5d-1acc-4f0e-a4bc-70fb3ae8fd28")  # 10 bits each, red in the lowest bits
_FACTORY = _guid("cacaf262-9370-4615-a13b-9f5539da4c0a"), _guid("ec5ec8a9-c395-4314-9c77-54d7a935ff70")
_TRANSFORM = _guid("3b16811b-6a43-4ec9-b713-3d5a0c13b940")
_CHANGED_MODE = -2147417850


class DecodeError(OSError):
    pass


class NoContainerCodec(DecodeError):
    """Windows did not recognize the file, so no installed codec opened it."""


class _Guid(c.Structure):
    _fields_ = [("raw", c.c_ubyte*16)]

    @classmethod
    def of(cls, value):
        return cls.from_buffer_copy(value)


_OUT, _GUID, _UINT = c.POINTER(c.c_void_p), c.POINTER(_Guid), c.POINTER(c.c_uint)


def _check(result):
    if result < 0:
        raise DecodeError(f"Windows image decoder error 0x{result & 0xFFFFFFFF:08X}")


class _Session:
    """Own COM references and release them in reverse order."""
    def __init__(self):
        self.owned = []

    def call(self, obj, slot, types, *args):
        method = c.cast(obj, c.POINTER(_OUT))[0][slot]
        _check(c.WINFUNCTYPE(c.c_long, c.c_void_p, *types)(method)(obj, *args))

    def make(self, obj, slot, types, *args):
        result = c.c_void_p()
        self.call(obj, slot, (*types, _OUT), *args, c.byref(result))
        self.owned.append(result)
        return result

    def close(self):
        while self.owned:
            obj = self.owned.pop()
            method = c.cast(obj, c.POINTER(_OUT))[0][2]
            c.WINFUNCTYPE(c.c_ulong, c.c_void_p)(method)(obj)


@contextmanager
def _frame(data):
    ole = c.WinDLL("ole32")
    ole.CoCreateInstance.argtypes = [_GUID, c.c_void_p, c.c_uint, _GUID, _OUT]
    ole.CoCreateInstance.restype = c.c_long
    started = ole.CoInitializeEx(None, 0)
    if started != _CHANGED_MODE:
        _check(started)
    com = _Session()
    try:
        factory = c.c_void_p()
        _check(ole.CoCreateInstance(_Guid.of(_FACTORY[0]), None, 1, _Guid.of(_FACTORY[1]), c.byref(factory)))
        com.owned.append(factory)
        stream = com.make(factory, 14, ())
        com.call(stream, 16, (c.c_char_p, c.c_uint), data, len(data))
        try:
            decoder = com.make(factory, 4, (c.c_void_p, c.c_void_p, c.c_uint), stream, None, 0)
        except DecodeError as error:
            raise NoContainerCodec(str(error)) from error
        yield com, com.make(decoder, 13, (c.c_uint,), 0)
    finally:
        com.close()
        if started != _CHANGED_MODE:
            ole.CoUninitialize()


def decode(data, layout, bytes_each, size):
    """Decode the main picture to one exact pixel layout and return its bytes.

    The picture must have the expected size, which is checked before any pixels are decoded.
    """
    with _frame(data) as (com, frame):
        width, height = c.c_uint(), c.c_uint()
        com.call(frame, 3, (_UINT, _UINT), c.byref(width), c.byref(height))
        if (width.value, height.value) != tuple(size):
            raise DecodeError("Windows reported a different picture size")
        kind = _Guid()
        com.call(frame, 4, (_GUID,), c.byref(kind))
        stride = width.value*bytes_each
        pixels = bytearray(stride*height.value)
        target = (c.c_char*len(pixels)).from_buffer(pixels)
        if bytes(kind) == layout:
            com.call(frame, 7, (c.c_void_p, c.c_uint, c.c_uint, c.c_void_p), None, stride, len(pixels), target)
            return pixels
        transform = com.make(frame, 0, (_GUID,), _Guid.of(_TRANSFORM))
        kind = _Guid.of(layout)
        com.call(transform, 5, (_GUID,), c.byref(kind))
        if bytes(kind) != layout:
            raise DecodeError("Windows offered no supported pixel layout")
        com.call(transform, 3, (c.c_void_p, c.c_uint, c.c_uint, _GUID, c.c_int, c.c_uint, c.c_uint, c.c_void_p),
                 None, *size, c.byref(kind), 0, stride, len(pixels), target)
        return pixels
