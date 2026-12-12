"""Physics files (``.phy``, group 28) as a physics view (stage 33).

A ``.phy`` file is one 84-byte ``PhysicsDefinition``: the profile an actor (``physics_ref``), a particle system
(``snoPhysics``) or a rope links to. The record is the same in all three builds, at the same offsets; only the
byte order differs (the file versions are 36 PS3, 37 Xbox 360, 38 Switch).

File offsets (the definition starts at 0x10; the names are those of ``data/f62_layouts.tsv``):

====== ==== ==================== =====================================================================
0x1C   u32  dwFlags              behaviour bits, the actor ``physics_flags`` bit list (gravity, wind, ...)
0x20   i32  nMaxIterations       3 in every file but one (2)
0x24   f32  flFriction
0x28   f32  flRollingResistance
0x2C   f32  flRestitution
0x30   f32  flLinearDamping
0x34   f32  flAngularDamping
0x38   u16  wCollisionMask       a 16-bit word: read as 32 bits, PS3 and Switch would disagree
0x3A   u16  (padding)            0 in every file
0x3C   f32  flDragCoeff
0x40   f32  flAirBuoyancy        per tick squared; positive lifts
0x44   f32  flAccelerationMax    per tick squared; used with flag bit 8
0x48   f32  flSpeedMax           per tick; used with flag bit 9
0x4C   f32  flRandomAccelMin     per tick squared; used with flag bit 14
0x50   f32  flRandomAccelDelta   per tick squared: a sample is min + random(0..1) * delta
====== ==== ==================== =====================================================================

``read_physics`` gives the document the export writes as ``data/physics/<handle>.json``, beside the unchanged
generic ``data/phy/<handle>.json``. Values per tick are given per second as well (60 ticks a second). Mask bit 0
is "collides with the static scene": a reading of the data (``RagdollBreakable_Slow_Sceneless`` clears only that
bit of ``RagdollBreakable_Slow``), not a name from the tables; the other mask bits have no meaning yet.
"""

from __future__ import annotations

from .binary import ByteView, FormatError, build_order
from .enums import record_flags
from .sno import parse_header, resolve_build

__all__ = ["read_physics", "FORMAT", "FORMAT_VERSION", "RECORD_SIZE", "TICKS_PER_SECOND", "FIELDS",
           "GATING_BITS", "SCENE_BIT"]

FORMAT = "d3sno-physics"
FORMAT_VERSION = 1
RECORD_SIZE = 0x44  # the definition, file 0x10 to 0x54
TICKS_PER_SECOND = 60
SCENE_BIT = 0  # mask bit 0: collides with the static scene (read from the data)
# The flag bit that switches a capped or random value on (``cov_enums_records.tsv``).
GATING_BITS = {"acceleration_max": 8, "speed_max": 9, "random_accel": 14}
# view key -> (file offset, struct code, unit). Units: "" plain, "accel" per tick squared, "speed" per tick.
FIELDS = {
    "max_iterations": (0x20, "i", ""),
    "friction": (0x24, "f", ""),
    "rolling_resistance": (0x28, "f", ""),
    "restitution": (0x2C, "f", ""),
    "linear_damping": (0x30, "f", ""),
    "angular_damping": (0x34, "f", ""),
    "drag": (0x3C, "f", ""),
    "air_buoyancy": (0x40, "f", "accel"),
    "acceleration_max": (0x44, "f", "accel"),
    "speed_max": (0x48, "f", "speed"),
    "random_accel_min": (0x4C, "f", "accel"),
    "random_accel_delta": (0x50, "f", "accel"),
}
_FLAGS, _MASK, _PADDING = 0x1C, 0x38, 0x3A
_SCALE = {"accel": TICKS_PER_SECOND * TICKS_PER_SECOND, "speed": TICKS_PER_SECOND}
_PER_SECOND = {"accel": ("per_tick2", "per_s2"), "speed": ("per_tick", "per_s")}


def _value(view: ByteView, offset: int, code: str, unit: str):
    from .export import plain

    stored = view.unpack(code, offset, "physics field")[0]
    if not unit:
        return plain(stored)
    stored_key, second_key = _PER_SECOND[unit]
    return {stored_key: plain(stored), second_key: plain(stored * _SCALE[unit])}


def read_physics(data: bytes, build: str | None = None) -> dict:
    """The physics view of one ``.phy`` file."""
    header = parse_header(data, build)
    resolved = resolve_build("phy", header, build)
    if len(data) < 0x10 + RECORD_SIZE:
        raise FormatError(f".phy of {len(data)} bytes, expected {0x10 + RECORD_SIZE}", 0)
    view = ByteView(data, build_order(resolved))
    flags = view.u32(_FLAGS, "dwFlags")
    found = record_flags("actor", "physics_flags", flags, resolved)
    mask = view.u16(_MASK, "wCollisionMask")
    values = {key: _value(view, offset, code, unit) for key, (offset, code, unit) in FIELDS.items()}
    gates = {key: bool(flags >> bit & 1) for key, bit in GATING_BITS.items()}
    document = {
        "format": FORMAT, "version": FORMAT_VERSION, "build": resolved, "handle": header.handle,
        "flags": {"value": flags, "names": found.names, "unknown_bits": found.unknown_bits + found.open_bits},
        "max_iterations": values["max_iterations"],
        "friction": values["friction"],
        "rolling_resistance": values["rolling_resistance"],
        "restitution": values["restitution"],
        "linear_damping": values["linear_damping"],
        "angular_damping": values["angular_damping"],
        "collision_mask": {"value": mask, "cleared_bits": [b for b in range(16) if not mask >> b & 1],
                           "collides_with_scene": bool(mask >> SCENE_BIT & 1)},
        "drag": values["drag"],
        "air_buoyancy": values["air_buoyancy"],
        "acceleration_max": {**values["acceleration_max"], "active": gates["acceleration_max"]},
        "speed_max": {**values["speed_max"], "active": gates["speed_max"]},
        "random_accel": {"min": values["random_accel_min"], "delta": values["random_accel_delta"],
                         "active": gates["random_accel"]},
    }
    padding = view.u16(_PADDING, "padding")
    if padding:
        document["unknown"] = {"0x003A": padding}
    return document
