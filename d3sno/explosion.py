"""Explosion files (``.xpl``, group 17) as an explosion view, and back.

An ``.xpl`` file is one fixed ``ExplosionDefinition``: the push an event gives the physics objects around it
(debris, ragdolls, cloth, foliage). Effect groups, animations (at a key frame), actors, particle systems and
ropes fire it through the shared 192-byte trigger event, attachment kind 6, by its SNO id.

File offsets (the definition starts at 0x10; the names are those of ``data/f55_layouts.tsv``). Switch (version
31) and Xbox 360 (version 30) files are 80 bytes; PS3 files (version 28) are 76 bytes, without ``dwPad``:

====== ==== ============== ===========================================================================
0x1C   i32  eType          ``ExplosionType``: 0 radial, 1 along the parent's direction, 2 along a world direction
0x20   u32  dwFlags        bit 0 ``EXPLOSION_MELEE_BIT``
0x24   3f32 wvDirection    the push direction for types 1 and 2; not normalised
0x30   f32  flMagnitude    per tick (x60 = per second); negative pulls inwards
0x34   f32  flMinRadius    world units; the ``g_radial_<N>foot_<M>lbs`` files have min radius N, magnitude x60 M
0x38   f32  flDeltaRadius  a radius is min + random(0..1) * delta
0x3C   f32  flMinScale
0x40   f32  flDeltaScale   a scale is min + random(0..1) * delta
0x44   i32  nDuration      ticks (60 a second); 0 is a single push
0x48   f32  flChance       percent
0x4C   u32  dwPad          0 in every file (not on PS3)
====== ==== ============== ===========================================================================

``read_explosion`` gives the document the export writes as ``data/explosion/<handle>.json``, beside the unchanged
generic ``data/xpl/<handle>.json``. ``write_explosion`` builds the file from such a document: it reads only the
stored values (``magnitude.per_tick``, ``radius.min`` and ``delta``, ``duration.ticks`` ...); the values the
view derives from them (per second, ``max``, seconds, ``melee``, type names) are for reading and are not used.
"""

from __future__ import annotations

import struct

from .binary import ByteView, FormatError, build_order
from .sno import SNO_SIGNATURE, parse_header, resolve_build

__all__ = ["read_explosion", "write_explosion", "FORMAT", "FORMAT_VERSION", "FILE_SIZES", "TICKS_PER_SECOND",
           "TYPES", "MELEE_BIT"]

FORMAT = "d3sno-explosion"
FORMAT_VERSION = 1
FILE_SIZES = {"switch": 0x50, "x360": 0x50, "ps3": 0x4C}
TICKS_PER_SECOND = 60
TYPES = {0: "EXPLOSION_TYPE_RADIAL", 1: "EXPLOSION_TYPE_PARENT_DIRECTION", 2: "EXPLOSION_TYPE_WORLD_DIRECTION"}
MELEE_BIT = 0
_PAD, _RUNTIME = 0x4C, 0x14


def header_view(header) -> dict:
    """The header words a view keeps so that its file can be written back."""
    return {"version": header.version, "revision": header.revision, "source_hash": header.source_hash}


def runtime_unknown(header) -> dict:
    """The two runtime words at 0x14 (0 in every shipped file), when they are not 0."""
    if header.runtime_1 or header.runtime_2:
        return {"0x0014": [header.runtime_1, header.runtime_2]}
    return {}


def pack_f32(order: str, value) -> bytes:
    """A float of a view as float32 bytes; a non-finite one as the export writes it (``"nan:XXXXXXXX"``)."""
    from .export import float_text_bits

    if isinstance(value, str):
        return struct.pack(order + "I", float_text_bits(value))
    return struct.pack(order + "f", float(value))


def write_header(order: str, document: dict, size: int) -> bytearray:
    head = document["header"]
    runtime = document.get("unknown", {}).get("0x0014", [0, 0])
    out = bytearray(size)
    struct.pack_into(order + "7I", out, 0, SNO_SIGNATURE, head["version"], head["revision"], head["source_hash"],
                     document["handle"] & 0xFFFFFFFF, *runtime)
    return out


def _spread(view: ByteView, at: int, what: str) -> dict:
    from .export import plain

    low, delta = view.unpack("2f", at, what)
    return {"min": plain(low), "delta": plain(delta), "max": plain(low + delta)}


def read_explosion(data: bytes, build: str | None = None) -> dict:
    """The explosion view of one ``.xpl`` file."""
    from .export import plain

    header = parse_header(data, build)
    resolved = resolve_build("xpl", header, build)
    size = FILE_SIZES[resolved]
    if len(data) != size:
        raise FormatError(f".xpl of {len(data)} bytes, expected {size}", 0)
    view = ByteView(data, build_order(resolved))
    kind = view.i32(0x1C, "eType")
    flags = view.u32(0x20, "dwFlags")
    magnitude = view.f32(0x30, "flMagnitude")
    duration = view.i32(0x44, "nDuration")
    document = {
        "format": FORMAT, "version": FORMAT_VERSION, "build": resolved, "handle": header.handle,
        "header": header_view(header),
        "type": {"value": kind, "name": TYPES.get(kind)},
        "flags": {"value": flags, "melee": bool(flags >> MELEE_BIT & 1),
                  "unknown_bits": [b for b in range(32) if b != MELEE_BIT and flags >> b & 1]},
        "direction": plain(view.f32s(0x24, 3, "wvDirection")),
        "magnitude": {"per_tick": plain(magnitude), "per_s": plain(magnitude * TICKS_PER_SECOND)},
        "radius": _spread(view, 0x34, "radius"),
        "scale": _spread(view, 0x3C, "scale"),
        "duration": {"ticks": duration, "seconds": plain(duration / TICKS_PER_SECOND)},
        "chance_percent": plain(view.f32(0x48, "flChance")),
    }
    unknown = runtime_unknown(header)
    if size > _PAD and view.u32(_PAD, "dwPad"):
        unknown["0x004C"] = view.u32(_PAD, "dwPad")
    if unknown:
        document["unknown"] = unknown
    return document


def write_explosion(document: dict) -> bytes:
    """The ``.xpl`` file of an explosion view (``read_explosion``'s document, edited or not)."""
    if document.get("format") != FORMAT:
        raise FormatError(f"not an explosion view (format {document.get('format')!r})", 0)
    build = document["build"]
    if build not in FILE_SIZES:
        raise FormatError(f"unknown build {build!r}", 0)
    order = build_order(build)
    out = write_header(order, document, FILE_SIZES[build])
    try:
        floats = [*document["direction"], document["magnitude"]["per_tick"], document["radius"]["min"],
                  document["radius"]["delta"], document["scale"]["min"], document["scale"]["delta"]]
        if len(document["direction"]) != 3:
            raise FormatError("direction needs 3 values", 0x24)
        struct.pack_into(order + "iI", out, 0x1C, document["type"]["value"], document["flags"]["value"])
        out[0x24:0x44] = b"".join(pack_f32(order, v) for v in floats)
        struct.pack_into(order + "i", out, 0x44, document["duration"]["ticks"])
        out[0x48:0x4C] = pack_f32(order, document["chance_percent"])
        if FILE_SIZES[build] > _PAD:
            struct.pack_into(order + "I", out, _PAD, document.get("unknown", {}).get("0x004C", 0))
    except (KeyError, TypeError, ValueError, struct.error) as exc:
        raise FormatError(f"explosion view: {exc!r}", 0) from None
    return bytes(out)
