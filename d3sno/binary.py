"""Bounds-checked binary access shared by every reader."""

from __future__ import annotations

import re
import struct
import sys
from dataclasses import dataclass
from functools import lru_cache

BUILDS = ("ps3", "switch", "x360")
_ORDERS = {"ps3": ">", "switch": "<", "x360": ">"}


class FormatError(Exception):
    """Malformed input. ``offset`` is the byte position of the problem."""

    def __init__(self, message: str, offset: int = 0):
        super().__init__(f"{message} (offset 0x{offset:X})")
        self.message = message
        self.offset = offset


def build_order(build: str) -> str:
    """Return the struct byte-order prefix of a build name."""
    try:
        return _ORDERS[build]
    except KeyError:
        raise FormatError(f"unknown build {build!r}") from None


def order_build(order: str) -> str:
    """Return the build name of a struct byte-order prefix (big-endian alone gives ps3; x360 needs
    the file version, see ``sno.resolve_build``)."""
    return "ps3" if order == ">" else "switch"


def layout_build(build: str) -> str:
    """The build whose record layouts a build uses: x360 uses the Switch layouts (X1)."""
    return "ps3" if build == "ps3" else "switch"


class ByBuild(dict):
    """A per-build table keyed by ``ps3`` and ``switch``; x360 takes the Switch entry (X1)."""

    def __missing__(self, key):
        if key == "x360" and "switch" in self:
            return self["switch"]
        raise KeyError(key)


@dataclass(frozen=True)
class Pair:
    """``{u32 offset, u32 size}``. The data is at file position offset + 0x10."""

    offset: int
    size: int

    @property
    def file_offset(self) -> int:
        return self.offset + 0x10

    @property
    def is_empty(self) -> bool:
        return self.offset == 0 and self.size == 0


# --- ``65`` AM1, AM2: float32 NaNs by their stored bits ----------------------------------------------------

class F32NaN(float):
    """``65`` AM1: a NaN read from a float32, with its stored 32 bits (sign bit first) in ``bits``."""

    __slots__ = ("bits",)

    def __new__(cls, bits: int):
        bits &= 0xFFFFFFFF
        double = (bits >> 31) << 63 | 0x7FF << 52 | (bits & 0x7FFFFF) << 29
        value = super().__new__(cls, struct.unpack("<d", struct.pack("<Q", double))[0])
        value.bits = bits
        return value

    def __reduce__(self):
        return (F32NaN, (self.bits,))

    def __repr__(self) -> str:
        return f"F32NaN(0x{self.bits:08X})"


def f32_bits(value: float) -> int:
    """The float32 bits of a value: a read NaN's stored bits (AM1); any other NaN from the double's own bits."""
    bits = getattr(value, "bits", None)
    if isinstance(value, F32NaN) and bits is not None:
        return bits
    if value != value:
        double = struct.unpack("<Q", struct.pack("<d", value))[0]
        return (double >> 63) << 31 | 0x7F800000 | (double >> 29) & 0x7FFFFF
    return struct.unpack("<I", struct.pack("<f", value))[0]


_COUNT_CODE = re.compile(r"(\d*)([xcbB?hHiIlLqQnNefdspP])")


@lru_cache(maxsize=4096)
def _f32_places(fmt: str) -> tuple:
    """(value index, byte offset, byte order) of each ``f`` item of a struct format; () when it has none."""
    if "f" not in fmt:
        return ()
    order = fmt[0] if fmt and fmt[0] in "<>!=@" else "@"
    body = fmt[1:] if fmt and fmt[0] in "<>!=@" else fmt
    big = order in ">!" or (order in "=@" and sys.byteorder == "big")
    prefix = order if order != "@" else ""
    out, index = [], 0
    for count_text, code in _COUNT_CODE.findall(body.replace(" ", "")):
        count = int(count_text) if count_text else 1
        if code in "sp":
            index += 1
            prefix += f"{count_text}{code}"
            continue
        if code == "x":
            prefix += f"{count_text}{code}"
            continue
        for _ in range(count):
            if code == "f":
                out.append((index, struct.calcsize(prefix + "f") - 4, big))
            prefix += code
            index += 1
    return tuple(out)


def _keep_nans(fmt: str, values: tuple, data, pos: int) -> tuple:
    places = _f32_places(fmt)
    if not places:
        return values
    out = None
    for index, offset, big in places:
        value = values[index]
        if value == value:
            continue
        if out is None:
            out = list(values)
        at = pos + offset
        out[index] = F32NaN(int.from_bytes(bytes(data[at:at + 4]), "big" if big else "little"))
    return values if out is None else tuple(out)


def _nan_patch(fmt: str, values, packed: bytes) -> bytes:
    """AM2: every NaN of an ``f`` item written as its 32 bits through an integer."""
    places = _f32_places(fmt)
    if not places:
        return packed
    out = None
    for index, offset, big in places:
        value = values[index]
        if isinstance(value, float) and value != value:
            if out is None:
                out = bytearray(packed)
            out[offset:offset + 4] = f32_bits(value).to_bytes(4, "big" if big else "little")
    return packed if out is None else bytes(out)


class _FStruct:
    """``65`` AM1, AM2: ``struct`` with float32 NaNs read and written by their stored bits. Formats without ``f`` go
    straight to ``struct``."""

    error = struct.error
    calcsize = staticmethod(struct.calcsize)

    @staticmethod
    def unpack_from(fmt: str, buffer, offset: int = 0) -> tuple:
        values = struct.unpack_from(fmt, buffer, offset)
        if "f" not in fmt:
            return values
        return _keep_nans(fmt, values, buffer, offset)

    @staticmethod
    def unpack(fmt: str, buffer) -> tuple:
        values = struct.unpack(fmt, buffer)
        if "f" not in fmt:
            return values
        return _keep_nans(fmt, values, buffer, 0)

    @staticmethod
    def iter_unpack(fmt: str, buffer):
        if "f" not in fmt:
            return struct.iter_unpack(fmt, buffer)
        size = struct.calcsize(fmt)
        return (_FStruct.unpack_from(fmt, buffer, k * size) for k in range(len(buffer) // size))

    @staticmethod
    def pack(fmt: str, *values) -> bytes:
        if "f" not in fmt:
            return struct.pack(fmt, *values)
        return _nan_patch(fmt, values, struct.pack(fmt, *values))

    @staticmethod
    def pack_into(fmt: str, buffer, offset: int, *values) -> None:
        if "f" not in fmt:
            struct.pack_into(fmt, buffer, offset, *values)
            return
        data = _FStruct.pack(fmt, *values)
        buffer[offset:offset + len(data)] = data


fstruct = _FStruct()


class ByteView:
    """Reads values at explicit positions and never past the end of the data."""

    __slots__ = ("data", "order")

    def __init__(self, data: bytes, order: str):
        self.data = data
        self.order = order

    def need(self, pos: int, size: int, what: str = "read") -> None:
        if pos < 0 or size < 0 or pos + size > len(self.data):
            raise FormatError(f"{what}: {size} bytes run past the end", pos)

    def unpack(self, fmt: str, pos: int, what: str = "read") -> tuple:
        full = self.order + fmt
        self.need(pos, struct.calcsize(full), what)
        return fstruct.unpack_from(full, self.data, pos)  # ``65`` AM1

    def u8(self, pos: int, what: str = "read") -> int:
        self.need(pos, 1, what)
        return self.data[pos]

    def u16(self, pos: int, what: str = "read") -> int:
        return self.unpack("H", pos, what)[0]

    def u32(self, pos: int, what: str = "read") -> int:
        return self.unpack("I", pos, what)[0]

    def i32(self, pos: int, what: str = "read") -> int:
        return self.unpack("i", pos, what)[0]

    def u64(self, pos: int, what: str = "read") -> int:
        return self.unpack("Q", pos, what)[0]

    def f32(self, pos: int, what: str = "read") -> float:
        return self.unpack("f", pos, what)[0]

    def f32s(self, pos: int, count: int, what: str = "read") -> tuple[float, ...]:
        return self.unpack(f"{count}f", pos, what)

    def take(self, pos: int, size: int, what: str = "read") -> bytes:
        self.need(pos, size, what)
        return bytes(self.data[pos:pos + size])

    def cstring(self, pos: int, limit: int, what: str = "string") -> str:
        """Read latin-1 text up to a NUL or up to ``limit`` bytes, whichever is first."""
        raw = self.take(pos, limit, what)
        end = raw.find(0)
        return raw[: end if end >= 0 else limit].decode("latin-1")

    def pair(self, pos: int, what: str = "pair") -> Pair:
        return Pair(*self.unpack("II", pos, what))

    def pair_data(self, pair: Pair, pos: int = 0, what: str = "pair") -> bytes:
        """Return a pair's bytes. ``pos`` is where the pair itself sits, for the error."""
        if pair.size == 0:
            if pair.offset != 0 and pair.file_offset > len(self.data):
                raise FormatError(f"{what}: offset past the end", pos)
            return b""
        if pair.file_offset + pair.size > len(self.data):
            raise FormatError(
                f"{what}: data at 0x{pair.file_offset:X} size 0x{pair.size:X} "
                f"runs past the end of a 0x{len(self.data):X} byte file",
                pos,
            )
        return bytes(self.data[pair.file_offset:pair.file_offset + pair.size])


_F32 = struct.Struct("<f")


def to_f32(value: float) -> float:
    """Round to single precision. Overflow gives infinity, as a C float would."""
    try:
        return _F32.unpack(_F32.pack(value))[0]
    except OverflowError:
        return float("inf") if value > 0 else float("-inf")


def bit_length(value: int) -> int:
    return value.bit_length()


class BitReader:
    """Reads MSB-first bit fields. Earlier bits are more significant."""

    __slots__ = ("data", "bit", "base")

    def __init__(self, data: bytes, pos: int):
        self.data = data
        self.base = pos
        self.bit = pos * 8

    def read(self, width: int) -> int:
        if width == 0:
            return 0
        start = self.bit >> 3
        stop_bit = self.bit + width
        stop = (stop_bit + 7) >> 3
        if stop > len(self.data):
            raise FormatError("bit field runs past the end", start)
        value = int.from_bytes(self.data[start:stop], "big")
        value >>= stop * 8 - stop_bit
        self.bit = stop_bit
        return value & ((1 << width) - 1)

    def align(self) -> int:
        """Skip to the next byte boundary and return the byte position."""
        self.bit = (self.bit + 7) & ~7
        return self.bit >> 3


class BitWriter:
    """Writes MSB-first bit fields, the inverse of :class:`BitReader`."""

    __slots__ = ("out", "acc", "count")

    def __init__(self) -> None:
        self.out = bytearray()
        self.acc = 0
        self.count = 0

    def write(self, value: int, width: int) -> None:
        if value < 0 or value >> width:
            raise FormatError(f"value {value} does not fit in {width} bits")
        self.acc = (self.acc << width) | value
        self.count += width
        while self.count >= 8:
            self.count -= 8
            self.out.append((self.acc >> self.count) & 0xFF)
        self.acc &= (1 << self.count) - 1

    def finish(self) -> bytes:
        if self.count:
            self.out.append((self.acc << (8 - self.count)) & 0xFF)
            self.acc = 0
            self.count = 0
        return bytes(self.out)
