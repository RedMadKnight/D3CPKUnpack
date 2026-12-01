"""Fat-vertex sub-objects skinned from their compact influences, and their cloth records in the export
(``66_export_cloth_skin.md``).

AN1: a sub-object whose exported draw is its fat draw (G1-2, G1-3) and whose appearance has bones is exported
skinned from its compact influence list (``serCompInfluenceList``, G1-4: three (bone, weight byte) pairs per render
vertex, 6 bytes). ``JOINTS_0`` holds the three bones and a fourth joint 0; ``WEIGHTS_0`` the bytes / 255 scaled to sum
1 (the bytes over their sum). A vertex whose bytes are all 0 gets joint 0 with weight 1 (``cloth_unweighted``).

AN2: ``cloth_json`` is the node's ``extras.d3sno_cloth``.

AN3: ``influence_bytes`` gives the compact influence list an imported ``JOINTS_0`` / ``WEIGHTS_0`` stands for, and
``patch_influences`` writes it over the stored list of the same length; every other byte is kept.

The reader, the writer and the stored bytes do not change: the influence lists are read here from the structure
tree (``sno_layout``), which also gives their place in the file.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field

from . import sno_layout
from .binary import FormatError, fstruct
from .cloth import ClothRecord, model_position

INFLUENCE_PAIR = {"switch": 0xC8, "x360": 0xC8, "ps3": 0x10C}  # in the sub-object record
INFLUENCE_RECORD = 6  # three (bone, weight byte) pairs
GEOSET_SUBOBJECTS = 0x64  # the geo set's sub-object pair in the top record (file 0x74, 0x8C)
GEOSET_SIZE = 24
UNWEIGHTED = "cloth_unweighted"  # AN1: a render vertex whose influence bytes are all 0
RECORD_EDIT = "cloth_record_edit"  # AN3: an edited ``extras.d3sno_cloth``
EXTRAS_KEY = "d3sno_cloth"


def _f32(value: float) -> float:
    return fstruct.unpack("<f", fstruct.pack("<f", value))[0]


# --- the stored influence lists ------------------------------------------------------------------

def _block_bytes(value) -> bytes:
    if value is None or value.block is None:
        return b""
    block = value.block
    if block.elements is None:
        return bytes(block.data or b"")
    return b"".join(bytes(e.raw) for e in block.elements) + bytes(block.extra)


def _influence_value(tree, build: str, geo_set: int, index: int):
    geo = tree.top.pairs.get(GEOSET_SUBOBJECTS + geo_set * GEOSET_SIZE)
    if geo is None or geo.block is None or geo.block.elements is None or not 0 <= index < len(geo.block.elements):
        raise FormatError(f"no sub-object {index} in geo set {geo_set}")
    return geo.block.elements[index].pairs.get(INFLUENCE_PAIR[build])


def influence_lists(data: bytes, build: str) -> dict[tuple[int, int], bytes]:
    """The stored compact influence list of every sub-object, by (geo set, index)."""
    tree = sno_layout.parse_tree(bytes(data), "app", build)
    out = {}
    for geo_set in (0, 1):
        geo = tree.top.pairs.get(GEOSET_SUBOBJECTS + geo_set * GEOSET_SIZE)
        if geo is None or geo.block is None or geo.block.elements is None:
            continue
        for index, record in enumerate(geo.block.elements):
            out[(geo_set, index)] = _block_bytes(record.pairs.get(INFLUENCE_PAIR[build]))
    return out


def triples(raw: bytes) -> list[tuple[tuple[int, int], ...]]:
    """The (bone, weight byte) triples of a compact influence list (whole 6-byte entries)."""
    return [tuple((raw[at + n], raw[at + n + 1]) for n in (0, 2, 4))
            for at in range(0, len(raw) - len(raw) % INFLUENCE_RECORD, INFLUENCE_RECORD)]


def _raw_influences(app, sub, cache: dict | None) -> list | None:
    """The sub-object's compact influences as triples: switch and x360 from the reader, ps3 from the tree."""
    if app.build != "ps3":
        return list(sub.influences)
    if cache is None:
        cache = {}
    if "lists" not in cache:
        try:
            cache["lists"] = influence_lists(bytes(app.source), app.build)
        except (FormatError, KeyError):
            cache["lists"] = {}
    raw = cache["lists"].get(sub.origin) if sub.origin is not None else None
    if raw is None or len(raw) % INFLUENCE_RECORD:
        return None
    return triples(raw)


# --- AN1: the skin -------------------------------------------------------------------------------

@dataclass
class ClothSkin:
    """The skin of one fat draw (AN1): four joints and four float32 weights per render vertex."""
    influences: list  # the stored triples
    joints: list = field(default_factory=list)
    weights: list = field(default_factory=list)
    unweighted: list = field(default_factory=list)  # render vertices whose bytes are all 0


def export_row(triple, bone_count: int) -> tuple[tuple[int, ...], tuple[float, ...]]:
    """AN1: the joints and float32 weights of one render vertex. A weight-0 pair keeps its bone when it is a bone of
    the skeleton, else joint 0."""
    total = sum(w for _, w in triple)
    if not total:
        return (0, 0, 0, 0), (1.0, 0.0, 0.0, 0.0)
    joints = tuple(b if b < bone_count else 0 for b, _ in triple) + (0,)
    weights = tuple(_f32(w / total) for _, w in triple) + (0.0,)
    return joints, weights


def cloth_skin(app, sub, draw, cache: dict | None = None) -> ClothSkin | None:
    """AN1: the skin of ``draw`` when it is the sub-object's fat draw, the appearance has bones, and the compact
    influence list holds one entry per render vertex, each weighted bone being a bone of the skeleton; else None
    (the draw stays unskinned)."""
    if draw is None or draw.kind != "fat" or draw.joints is not None or not app.bones or not draw.positions:
        return None
    influences = _raw_influences(app, sub, cache)
    if not influences or len(influences) != len(draw.positions):
        return None
    bone_count = len(app.bones)
    if any(w and b >= bone_count for triple in influences for b, w in triple):
        return None
    skin = ClothSkin(influences)
    for i, triple in enumerate(influences):
        joints, weights = export_row(triple, bone_count)
        skin.joints.append(joints)
        skin.weights.append(weights)
        if not any(w for _, w in triple):
            skin.unweighted.append(i)
    return skin


def skinned_fat_draws(app, subs) -> dict[tuple[int, int, int], ClothSkin]:
    """AN1 for every exported sub-object: {(geo set, index, draw k): skin}."""
    cache: dict = {}
    out = {}
    for sub in subs:
        for k, draw in enumerate(sub.draws):
            skin = cloth_skin(app, sub, draw, cache)
            if skin is not None:
                out[(sub.geo_set, sub.index, k)] = skin
    return out


def unweighted_vertices(app, subs) -> list[dict]:
    """AN1: the ``cloth_unweighted`` vertices of the exported sub-objects, one entry per sub-object."""
    return [{"geo_set": g, "sub_object": i, "draw": k, "vertices": skin.unweighted}
            for (g, i, k), skin in skinned_fat_draws(app, subs).items() if skin.unweighted]


# --- AN2: the cloth record -----------------------------------------------------------------------

def cloth_json(cloth: ClothRecord) -> dict:
    """AN2: ``extras.d3sno_cloth``. Rest positions in model axes, the first ``nFaceCount`` faces, stored order;
    floats as the export writes floats (float32 text, non-finite values by ``62`` AJ1)."""
    from .export import plain

    def constraint(c) -> dict:
        return {"vertices": list(c.vertices), "rest_length_squared": c.rest_length_squared,
                "horizontal": c.horizontal}

    faces = cloth.faces[:max(0, min(cloth.face_count, len(cloth.faces)))]
    return plain({
        "vertices": [list(model_position(v.wp)) for v in cloth.vertices],
        "inv_mass": [v.inv_mass for v in cloth.vertices],
        "mapping": list(cloth.mapping),
        "faces": [list(f.vertices) for f in faces],
        "staples": [{"vertex": s.vertex, "bones": list(s.bones), "weights": list(s.weights)} for s in cloth.staples],
        "distance": [constraint(c) for c in cloth.distance],
        "bending": [constraint(c) for c in cloth.bending],
        "islands": cloth.island_count,
        "area": cloth.area,
    })


def cloth_record_edited(given, cloth: ClothRecord | None) -> bool:
    """AN3: ``extras.d3sno_cloth`` as given differs from the stored record's export form (a record given for a
    sub-object without one counts as edited). A missing array counts as empty: the export leaves empty arrays out
    (``42`` V27-1)."""
    from .export import prune_empty

    if cloth is None:
        return True
    want = json.loads(json.dumps(prune_empty(cloth_json(cloth))))  # ``42`` V27-1: the export holds no empty array
    return prune_empty(json.loads(json.dumps(given))) != want


# --- AN3: weights back to the compact influences -------------------------------------------------

def _entry(stored, pairs, what: str) -> tuple[tuple[int, int], ...]:
    """One render vertex: (bone, weight) pairs to three (bone, byte) pairs. Equal bones are added, zero weights
    dropped, the three largest kept (ties by first occurrence), scaled to sum 1, each byte the weight x 255 rounded
    half up; bytes that round to 0 are dropped. When the pairs left equal the stored non-zero pairs, the stored
    entry is kept as it is (its order and its weight-0 pairs); else they are written by descending byte (ties by
    first occurrence) and filled with (0, 0)."""
    merged: dict[int, float] = {}
    for bone, weight in pairs:
        if isinstance(weight, bool) or not isinstance(weight, (int, float)) or not math.isfinite(weight) or weight < 0:
            raise FormatError(f"{what}: weight {weight!r} is not a finite number >= 0")
        if weight:
            merged[bone] = merged.get(bone, 0.0) + float(weight)
    items = list(merged.items())
    kept = sorted(sorted(range(len(items)), key=lambda p: (-items[p][1], p))[:3])
    items = [items[p] for p in kept]
    total = sum(w for _, w in items)
    if not total:
        raise FormatError(f"{what}: no weight left (AN3)")
    found = [(bone, math.floor(w / total * 255 + 0.5)) for bone, w in items]
    found = [(bone, b) for bone, b in found if b]
    if not found:
        raise FormatError(f"{what}: every weight rounds to 0 (AN3)")
    for bone, _ in found:
        if not 0 <= bone <= 0xFF:
            raise FormatError(f"{what}: bone {bone} does not fit a byte")
    if sorted(found) == sorted((b, w) for b, w in stored if w):
        return tuple(stored)
    order = sorted(range(len(found)), key=lambda p: (-found[p][1], p))
    out = [found[p] for p in order] + [(0, 0)] * (3 - len(found))
    return tuple(out)


def influence_bytes(skin: ClothSkin, influences, joint_map, label: str) -> bytes | None:
    """AN3: the compact influence list that an imported primitive's joints and weights stand for, or None when it
    gives the stored list. ``influences``: per render vertex the (glTF joint, weight) pairs over every
    ``JOINTS_n`` set. A vertex whose pairs are the export form (AN1) keeps its stored entry."""
    if len(influences) != len(skin.influences):
        raise FormatError(f"{label}: {len(influences)} vertices with joints for {len(skin.influences)} influences")
    out = bytearray()
    changed = False
    for i, (pairs, stored) in enumerate(zip(influences, skin.influences)):
        want = list(zip(skin.joints[i], skin.weights[i]))
        given = list(pairs) + [(0, 0.0)] * max(0, len(want) - len(pairs))
        want += [(0, 0.0)] * (len(given) - len(want))
        if all(w == v and (joint_map.bone(j) == b or (not w and not v)) for (j, w), (b, v) in zip(given, want)):
            entry = tuple(stored)
        else:
            mapped = [(joint_map.need(j, f"{label}: vertex {i}"), w) for j, w in pairs if w]
            entry = _entry(stored, mapped, f"{label}: vertex {i}")
        changed |= entry != tuple(stored)
        out += bytes(x for pair in entry for x in pair)
    return bytes(out) if changed else None


def patch_influences(data: bytes, build: str, edits: dict[tuple[int, int], bytes]) -> bytes:
    """AN3: each sub-object's compact influence list (by (geo set, index)) replaced by bytes of the same length, in
    place; every other byte is kept."""
    if not edits:
        return bytes(data)
    tree = sno_layout.parse_tree(bytes(data), "app", build)
    sources: dict[int, int] = {}
    for _, record, slot, value in sno_layout.iter_pairs(tree):
        if slot.offset == INFLUENCE_PAIR[build] and value is not None and value.block is not None:
            if value.block.source is not None:
                sources[value.block.source] = sources.get(value.block.source, 0) + 1
    out = bytearray(data)
    for (geo_set, index), new in sorted(edits.items()):
        value = _influence_value(tree, build, geo_set, index)
        old = _block_bytes(value)
        if len(old) != len(new) or value.block.source is None:
            raise FormatError(f"geo set {geo_set}, sub-object {index}: compact influence list of {len(old)} bytes, "
                              f"{len(new)} given (AN3)")
        if sources.get(value.block.source, 0) > 1 or value.shared:
            raise FormatError(f"geo set {geo_set}, sub-object {index}: the compact influence list is shared with "
                              "another sub-object (AN3)")
        at = sno_layout.BODY + value.block.source
        if bytes(out[at:at + len(new)]) != old:
            raise FormatError(f"geo set {geo_set}, sub-object {index}: compact influence list not found in place")
        out[at:at + len(new)] = new
    return bytes(out)


__all__ = [
    "ClothSkin", "EXTRAS_KEY", "INFLUENCE_PAIR", "RECORD_EDIT", "UNWEIGHTED", "cloth_json", "cloth_record_edited",
    "cloth_skin", "export_row", "influence_bytes", "influence_lists", "patch_influences", "skinned_fat_draws",
    "triples", "unweighted_vertices",
]
