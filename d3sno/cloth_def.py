"""Cloth files (``.clt``, group 11) as a cloth-settings view (stage 34).

A ``.clt`` file is one ``ClothDefinition``: the simulation settings of a kind of cloth (stiffness, density,
damping, wind, collision switches). The cloth mesh itself (particles, triangles, staples to bones, distance and
bending constraints) is in the appearance's ``ClothStructure`` (``cloth.py``); an appearance links a ``.clt``
from ``SubObjectAppearance.snoCloth``. Switch (version 52) and Xbox 360 (51) records are 100 bytes; the PS3
record (50) is 84 bytes and ends after ``snoAmbientSound`` (no wind type, no local wind).

File offsets (the definition starts at 0x10; the names are those of ``data/f62_layouts.tsv``):

====== ==== ============================= =========================================================
0x1C   u32  dwFlags                       bit 1 collide with spheres, bit 2 with the owner's spheres
0x20   i32  nPreStepCount                 steps run before the cloth is first shown (25 nearly always)
0x24   f32  flDensity
0x28   f32  flVelocityFromParentFraction  share of the owner's velocity given to free particles
0x2C   f32  flStretchingStiffness         distance constraints with flHorizontal 0
0x30   f32  flHorizontalStiffness         distance constraints with flHorizontal 1
0x34   f32  flBendingStiffness
0x38   f32  flExplosionFactor
0x3C   f32  flWindFactor
0x40   f32  flAirBuoyancy                 per tick squared, on top of gravity
0x44   f32  flStabilityFactor
0x48   f32  flDamping
0x4C   f32  flFriction
0x50   4i   anPlanes                      collision plane ids, 0 = none
0x60   i32  snoAmbientSound               sound (group 5); -1 in every file
0x64   i32  eWindType                     Switch and x360: 0 global, 1 local
0x68   3f   wvLocalWind                   Switch and x360: the wind used when eWindType is 1
====== ==== ============================= =========================================================

``read_cloth_definition`` gives the document the export writes as ``data/cloth_def/<handle>.json``, beside the
unchanged generic ``data/clt/<handle>.json`` (which ``apply`` imports, stage 23). ``write_cloth_definition`` builds
the file back from that document: the round trip gives the stored bytes on every file of the three builds.
"""

from __future__ import annotations

import struct

from .binary import ByteView, FormatError, build_order
from .sno import parse_header, resolve_build

SIGNATURE = 0xDEADBEEF

__all__ = ["read_cloth_definition", "write_cloth_definition", "FORMAT", "FORMAT_VERSION", "RECORD_SIZE", "TICKS_PER_SECOND", "FIELDS",
           "FLAG_NAMES", "WIND_TYPES"]

FORMAT = "d3sno-cloth-definition"
FORMAT_VERSION = 1
RECORD_SIZE = {"switch": 100, "x360": 100, "ps3": 84}  # from file 0x10
TICKS_PER_SECOND = 60
# ``cov_enums_core.tsv`` (<anon_enum:CLOTHDEF_UNUSED_BIT>); bit 3 is set in three files and has no name.
FLAG_NAMES = {0: "CLOTHDEF_UNUSED_BIT", 1: "CLOTHDEF_COLLIDE_WITH_SPHERES_BIT",
              2: "CLOTHDEF_COLLIDE_WITH_LOCAL_SPHERES_BIT"}
WIND_TYPES = {0: "CLOTH_WIND_TYPE_GLOBAL", 1: "CLOTH_WIND_TYPE_LOCAL"}
# view key -> file offset (floats)
FIELDS = {
    "density": 0x24,
    "velocity_from_parent": 0x28,
    "stretching_stiffness": 0x2C,
    "horizontal_stiffness": 0x30,
    "bending_stiffness": 0x34,
    "explosion_factor": 0x38,
    "wind_factor": 0x3C,
    "stability_factor": 0x44,
    "damping": 0x48,
    "friction": 0x4C,
}
_FLAGS, _PRESTEP, _BUOYANCY, _PLANES, _SOUND, _WIND_TYPE, _LOCAL_WIND = 0x1C, 0x20, 0x40, 0x50, 0x60, 0x64, 0x68


def read_cloth_definition(data: bytes, build: str | None = None) -> dict:
    """The cloth-settings view of one ``.clt`` file."""
    from .export import plain

    header = parse_header(data, build)
    resolved = resolve_build("clt", header, build)
    size = 0x10 + RECORD_SIZE[resolved]
    if len(data) < size:
        raise FormatError(f".clt of {len(data)} bytes, expected {size}", 0)
    view = ByteView(data, build_order(resolved))
    flags = view.u32(_FLAGS, "dwFlags")
    buoyancy = view.unpack("f", _BUOYANCY, "flAirBuoyancy")[0]
    sound = view.unpack("i", _SOUND, "snoAmbientSound")[0]
    document = {
        "format": FORMAT, "version": FORMAT_VERSION, "build": resolved, "handle": header.handle,
        "file": {"version": view.u32(4), "revision": view.u32(8), "source_hash": view.u32(12), "size": len(data)},
        "flags": {"value": flags, "names": [FLAG_NAMES[b] for b in sorted(FLAG_NAMES) if flags >> b & 1],
                  "unknown_bits": [b for b in range(32) if flags >> b & 1 and b not in FLAG_NAMES],
                  "collide_with_spheres": bool(flags >> 1 & 1),
                  "collide_with_local_spheres": bool(flags >> 2 & 1)},
        "pre_step_count": view.unpack("i", _PRESTEP, "nPreStepCount")[0],
    }
    for key, offset in FIELDS.items():
        document[key] = plain(view.unpack("f", offset, key)[0])
    document["air_buoyancy"] = {"per_tick2": plain(buoyancy),
                                "per_s2": plain(buoyancy * TICKS_PER_SECOND * TICKS_PER_SECOND)}
    document["planes"] = list(view.unpack("4i", _PLANES, "anPlanes"))
    document["ambient_sound"] = {"group": "snd", "handle": sound} if sound not in (0, -1) else None
    document["ambient_sound_word"] = sound
    if resolved == "ps3":
        document["wind"] = {"type": 0, "name": WIND_TYPES[0], "local": None}
    else:
        wind_type = view.unpack("i", _WIND_TYPE, "eWindType")[0]
        local = [plain(v) for v in view.unpack("3f", _LOCAL_WIND, "wvLocalWind")]
        document["wind"] = {"type": wind_type, "name": WIND_TYPES.get(wind_type), "local": local}
    return document


def write_cloth_definition(document: dict) -> bytes:
    """The ``.clt`` file of a cloth-settings view (``read_cloth_definition``'s document, as JSON gives it back)."""
    from .particle import _float_bits

    build = document["build"]
    if build not in RECORD_SIZE:
        raise FormatError(f"unknown build {build!r}", 0)
    order = build_order(build)
    info = document["file"]
    out = bytearray(max(info.get("size", 0), 0x10 + RECORD_SIZE[build]))

    def put_f(offset, value):
        struct.pack_into(order + "I", out, offset, _float_bits(value, order))

    struct.pack_into(order + "5I", out, 0, SIGNATURE, info["version"], info["revision"], info["source_hash"],
                     document["handle"])
    struct.pack_into(order + "Ii", out, _FLAGS, document["flags"]["value"], document["pre_step_count"])
    for key, offset in FIELDS.items():
        put_f(offset, document[key])
    put_f(_BUOYANCY, document["air_buoyancy"]["per_tick2"])
    planes = (list(document["planes"]) + [0, 0, 0, 0])[:4]
    struct.pack_into(order + "4ii", out, _PLANES, *planes, document["ambient_sound_word"])
    if build != "ps3":
        wind = document["wind"]
        struct.pack_into(order + "i", out, _WIND_TYPE, wind["type"])
        for k, value in enumerate(wind["local"] or [0.0, 0.0, 0.0]):
            put_f(_LOCAL_WIND + 4 * k, value)
    return bytes(out)
