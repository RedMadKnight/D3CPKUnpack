"""Ragdoll and breakable physics of appearances (``.app``) as a ragdoll view (stage 33).

An appearance's Structure block (file 0x20, the same layout on all three builds) holds the physics of its
skeleton: per bone, collision shapes (sphere, capsule or convex polytope) and at most one constraint that joins
the bone to another; and loop constraints that belong to no bone.

==================== ============ ============= ===========================================================
record               PS3 size     Switch / X360 notes
==================== ============ ============= ===========================================================
BoneStructure        176          256           shapes: count 0x90 / 0xD4, pair 0x94 / 0xD8;
                                                constraint pair 0xA0 / 0xE8; particle SNO 0xAC / 0xF8
CollisionShape       68           80            wp1, wp2, radius at 0x28, 0x34, 0x40 / 0x30, 0x3C, 0x48
PolytopeData         96           96            the four pointer slots are 8 bytes on PS3 too
ConstraintParameters 228          236           PS3 has two spring words (0x94, 0x98) where Switch has four
                                                (0x94 to 0xA0); motor, strength and particle name follow
==================== ============ ============= ===========================================================

Structure (file offsets): flags 0x20, bone count 0x24, bone pair 0x28, loop constraint count 0x150 and pair 0x154,
ragdoll degrade 0x168. Every array size is checked against its count and record size.

Spaces: shape points, the polytope centroid and its vertices are in the bone's space. A constraint's ``frame`` is
in model (bind) space, ``local_frame1`` in ``bone1``'s space and ``local_frame2`` in ``bone2``'s; ``bone2`` is the
bone that holds the constraint. The two PS3 spring words are 0 in every shipped file; which two of the four Switch
words they are is not knowable, so they are kept under ``"unnamed"``.

``read_ragdoll`` gives the document the export writes as ``data/ragdoll/<handle>.json`` for an appearance with
shapes or constraints.
"""

from __future__ import annotations

from .binary import ByBuild, ByteView, FormatError, Pair, build_order
from .enums import geometry_flags, geometry_value
from .sno import parse_header, resolve_build

__all__ = ["read_ragdoll", "has_ragdoll", "FORMAT", "FORMAT_VERSION", "BONE_SIZE", "SHAPE_SIZE",
           "CONSTRAINT_SIZE", "POLYTOPE_SIZE"]

FORMAT = "d3sno-ragdoll"
FORMAT_VERSION = 1
GROUP_PARTICLE = 27
STRUCTURE = 0x20
BONE_SIZE = ByBuild({"ps3": 0xB0, "switch": 0x100})
SHAPE_SIZE = ByBuild({"ps3": 0x44, "switch": 0x50})
CONSTRAINT_SIZE = ByBuild({"ps3": 0xE4, "switch": 0xEC})
POLYTOPE_SIZE = 0x60
_BONE = ByBuild({
    "ps3": {"parent": 0x04, "shape_count": 0x90, "shapes": 0x94, "constraints": 0xA0, "particle": 0xAC},
    "switch": {"parent": 0x08, "shape_count": 0xD4, "shapes": 0xD8, "constraints": 0xE8, "particle": 0xF8},
})
_SHAPE = ByBuild({"ps3": {"wp1": 0x28, "wp2": 0x34, "radius": 0x40},
                  "switch": {"wp1": 0x30, "wp2": 0x3C, "radius": 0x48}})
_SHAPE_POLYTOPE = 0x1C
# Constraint floats from 0x78: the angle limits, friction and compliance (the same on every build) ...
_LIMITS = ("revolute_angle_low", "revolute_angle_high", "cone_angle", "twist_low", "twist_high", "friction",
           "compliance")
_SPRINGS = ("angular_frequency_hz", "angular_damping_ratio", "linear_frequency_hz", "linear_damping_ratio")
# ... then the springs, motor, strength and the particle name.
_CONSTRAINT = ByBuild({"ps3": {"springs": 2, "motor": 0x9C, "strength": 0xA0, "particle": 0xA4},
                       "switch": {"springs": 4, "motor": 0xA4, "strength": 0xA8, "particle": 0xAC}})
_NAME_SIZE = 64


def _array(view: ByteView, pair: Pair, count: int, size: int, pos: int, what: str) -> int:
    """The file offset of an array of ``count`` records of ``size`` bytes."""
    if pair.size != count * size:
        raise FormatError(f"{what}: {pair.size} bytes for {count} records of {size}", pos)
    if pair.size:
        view.need(pair.file_offset, pair.size, what)
    return pair.file_offset


def _enum(record: str, field: str, value: int) -> dict:
    row = geometry_value(record, field, value)
    return {"value": value, "name": row.name if row else None}


def _frame(view: ByteView, pos: int) -> dict:
    from .export import plain

    values = view.f32s(pos, 7, "frame")
    return {"rotation": plain(list(values[:4])), "position": plain(list(values[4:]))}


def _polytope(view: ByteView, pos: int) -> dict:
    from .export import plain

    vertex_count, face_count, edge_count = view.unpack("iii", pos + 0x2C, "polytope counts")
    volume, area = view.unpack("ff", pos + 0x38, "polytope volume")
    parts = [view.pair(pos + 0x40 + 8 * k, "polytope array") for k in range(4)]
    vertices = _array(view, parts[0], vertex_count, 12, pos + 0x40, "polytope vertices")
    planes = _array(view, parts[1], face_count, 16, pos + 0x48, "polytope planes")
    edges = _array(view, parts[2], edge_count, 4, pos + 0x50, "polytope sub-edges")
    faces = _array(view, parts[3], face_count, 1, pos + 0x58, "polytope face sub-edges")
    return {
        "centroid": plain(list(view.f32s(pos + 0x20, 3, "centroid"))), "volume": plain(volume), "area": plain(area),
        "vertices": [plain(list(view.f32s(vertices + 12 * k, 3))) for k in range(vertex_count)],
        "planes": [plain(list(view.f32s(planes + 16 * k, 4))) for k in range(face_count)],
        "sub_edges": [list(view.take(edges + 4 * k, 4)) for k in range(edge_count)],
        "face_sub_edges": list(view.take(faces, face_count)),
    }


def _shape(view: ByteView, pos: int, build: str) -> dict:
    from .export import plain

    flags, kind, material, degrade = view.unpack("Iiii", pos, "shape")
    density, explosion, velocity = view.unpack("fff", pos + 0x10, "shape factors")
    at = _SHAPE[build]
    pair = view.pair(pos + _SHAPE_POLYTOPE, "polytope pair")
    count = pair.size // POLYTOPE_SIZE
    start = _array(view, pair, count, POLYTOPE_SIZE, pos + _SHAPE_POLYTOPE, "polytopes")
    shape = {
        "flags": flags, "type": _enum("CollisionShape", "eType", kind),
        "material": _enum("CollisionShape", "eMaterial", material), "degrade": degrade,
        "density_factor": plain(density), "explosion_factor": plain(explosion), "velocity_factor": plain(velocity),
        "wp1": plain(list(view.f32s(pos + at["wp1"], 3))), "wp2": plain(list(view.f32s(pos + at["wp2"], 3))),
        "radius": plain(view.f32(pos + at["radius"])),
        "polytopes": [_polytope(view, start + POLYTOPE_SIZE * k) for k in range(count)],
    }
    return shape


def _constraint(view: ByteView, pos: int, build: str) -> dict:
    from .export import plain

    name_hash, padding, flags, kind, bone1, bone2 = view.unpack("IIIiii", pos, "constraint")
    at = _CONSTRAINT[build]
    limits = view.f32s(pos + 0x78, len(_LIMITS), "constraint limits")
    out = {
        "hash": name_hash, "flags": flags, "type": _enum("ConstraintParameters", "eType", kind),
        "bone1": bone1, "bone2": bone2, "frame": _frame(view, pos + 0x18),
        "twist_axis": plain(list(view.f32s(pos + 0x34, 3, "twist axis"))),
        "local_frame1": _frame(view, pos + 0x40), "local_frame2": _frame(view, pos + 0x5C),
        **{key: plain(value) for key, value in zip(_LIMITS, limits)},
    }
    if at["springs"] == len(_SPRINGS):
        out.update({key: plain(value) for key, value in zip(_SPRINGS, view.f32s(pos + 0x94, 4, "springs"))})
    else:
        out["unnamed"] = {f"0x{0x94 + 4 * k:04X}": view.u32(pos + 0x94 + 4 * k) for k in range(at["springs"])}
    out["motor_strength"] = plain(view.f32(pos + at["motor"], "motor"))
    out["strength"] = plain(view.f32(pos + at["strength"], "strength"))
    out["particle_system"] = view.cstring(pos + at["particle"], _NAME_SIZE, "particle name")
    if padding:
        out["hash_padding"] = padding
    return out


def _particle(handle: int):
    from .export import _link

    return None if handle in (0, -1) else _link(GROUP_PARTICLE, handle)


def read_ragdoll(data: bytes, build: str | None = None) -> dict:
    """The ragdoll view of one ``.app`` file: bones with shapes or a constraint, and the loop constraints."""
    from .hardpoints import bone_name

    header = parse_header(data, build)
    resolved = resolve_build("app", header, build)
    view = ByteView(data, build_order(resolved))
    flags, bone_count = view.u32(STRUCTURE, "structure flags"), view.i32(STRUCTURE + 4, "bone count")
    bone_size, shape_size, constraint_size = BONE_SIZE[resolved], SHAPE_SIZE[resolved], CONSTRAINT_SIZE[resolved]
    bones_at = _array(view, view.pair(STRUCTURE + 8), bone_count, bone_size, STRUCTURE + 8, "bones")
    at = _BONE[resolved]
    bones = []
    for index in range(bone_count):
        base = bones_at + bone_size * index
        count = view.i32(base + at["shape_count"], "shape count")
        shapes_at = _array(view, view.pair(base + at["shapes"]), count, shape_size, base + at["shapes"], "shapes")
        pair = view.pair(base + at["constraints"])
        if pair.size % constraint_size:
            raise FormatError(f"constraints: {pair.size} bytes, records of {constraint_size}", base + at["constraints"])
        constraints_at = _array(view, pair, pair.size // constraint_size, constraint_size, base, "constraints")
        if not count and not pair.size:
            continue
        name_hash = view.u32(base, "bone hash")
        bones.append({
            "index": index, "hash": name_hash, "name": bone_name(name_hash), "parent": view.i32(base + at["parent"]),
            "particle": _particle(view.i32(base + at["particle"], "bone particle")),
            "shapes": [_shape(view, shapes_at + shape_size * k, resolved) for k in range(count)],
            "constraints": [_constraint(view, constraints_at + constraint_size * k, resolved)
                            for k in range(pair.size // constraint_size)],
        })
    loop_count = view.i32(STRUCTURE + 0x130, "loop constraint count")
    loops_at = _array(view, view.pair(STRUCTURE + 0x134), loop_count, constraint_size, STRUCTURE + 0x134,
                      "loop constraints")
    found = geometry_flags("Structure", "dwFlags", flags)
    return {
        "format": FORMAT, "version": FORMAT_VERSION, "build": resolved, "handle": header.handle,
        "structure_flags": {"value": flags, "names": found.names, "unknown_bits": found.unknown_bits + found.open_bits},
        "ragdoll_degrade": view.i32(STRUCTURE + 0x148, "ragdoll degrade"),
        "bone_count": bone_count,
        "bones": bones,
        "loop_constraints": [_constraint(view, loops_at + constraint_size * k, resolved) for k in range(loop_count)],
    }


def has_ragdoll(document: dict) -> bool:
    """Whether a ragdoll view holds anything (a shape, a constraint or a loop constraint)."""
    return bool(document["bones"] or document["loop_constraints"])
