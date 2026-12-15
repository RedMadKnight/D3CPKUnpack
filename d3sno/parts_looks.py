"""Parts and looks of an appearance in the export (``67_export_parts_looks.md``).

AP1: ``part_json`` is a sub-object node's ``extras.d3sno_part``: the stored ``tNameInfo.dwNameInfo`` (Switch and
x360 +0x5C) and its decoded fields, and the sub-object's material and sub-object hashes. A PS3 sub-object stores a
name instead (``szName``): it writes ``name`` and none of the bit fields.

AP2: ``app_json`` is ``data/app/<handle>.json``: the look table (``dwLookHash``) and, per material, one entry per look
with the per-look record's ``dwFlags``, its bit 0 as ``visible``, the block's shader map and every texture slot of
that look's block, with its animation block read (``73`` CH6, stage 49).

AP3: ``actor_looks`` is the actor JSON's ``looks``: ``arActorLooks`` as (hash, weight), in stored order.

What the codes mean, as far as known (documentation only; the export writes the numbers): ``slot`` 2, 5, 7, 9 are
chest, gloves, boots, legs; ``component`` 0, 1, 3, 4, 5 are naked, light A, medium A, medium B, heavy A;
``hair_style`` 0, 1, 2 are no helmet, helmet 1, helmet 2.
"""

from __future__ import annotations

EXTRAS_KEY = "d3sno_part"
PLAIN_PART = 8  # a part that is not hair and has no slot

BIT_HAIR, BIT_SLOT, BIT_COMPONENT, BIT_MISSED_HYDRA = 0, 1, 2, 3
VISIBLE_BIT = 0  # of the per-look ``dwFlags`` (SUPPORTED)
ACTOR_LOOKS = 8  # ``arActorLooks`` entries of an actor


def name_info_fields(value: int) -> dict:
    """AP1: the decoded fields of a ``dwNameInfo`` word."""
    value &= 0xFFFFFFFF
    return {"name_info": value, "hair": bool(value >> BIT_HAIR & 1), "is_slot": bool(value >> BIT_SLOT & 1),
            "is_component": bool(value >> BIT_COMPONENT & 1),
            "missed_hydra_combine": bool(value >> BIT_MISSED_HYDRA & 1),
            "hair_style": value >> 8 & 0xFF, "slot": value >> 16 & 0xFF, "component": value >> 24 & 0xFF}


def part_json(app, sub) -> dict:
    """AP1: ``extras.d3sno_part`` of a sub-object node."""
    out = name_info_fields(sub.name_info) if sub.name_info is not None else {"name": sub.name}
    if sub.material_hash is not None:
        out["material_hash"] = sub.material_hash & 0xFFFFFFFF
    if sub.sub_hash is not None:
        out["sub_hash"] = sub.sub_hash & 0xFFFFFFFF
    return out


def _texture_json(slot, order: str) -> dict:
    """AP2: a texture slot of a look; ``73`` CH6: with its animation block, when it has one, read as for particles
    (``70`` PA7: the 36 words, UV scale, UV start and speed per second, rotation, frames)."""
    from .export import _link
    from .particle import texture_block

    out = {"type": slot.type, "texture": _link(44, slot.handle)}
    if slot.animation_raw:
        out["animation"] = texture_block(slot.animation_raw, order)
    return out


def app_json(app) -> dict:
    """AP2: the looks and the materials' per-look flags, visibility and textures."""
    from .binary import build_order
    from .export import _header, _link

    order = build_order(app.build)
    data = app.material_data
    materials = []
    for material in data.materials:
        looks = []
        for index, (block, _) in enumerate(material.per_look):
            flags = material.flags[index] if index < len(material.flags) else 0
            looks.append({"index": index, "flags": flags, "visible": bool(flags >> VISIBLE_BIT & 1),
                          "shader_map": _link(36, block.shader_map),  # ``73`` CH6
                          "textures": [_texture_json(slot, order) for slot in block.textures]})
        materials.append({"hash": material.hash & 0xFFFFFFFF, "looks": looks})
    from .hardpoints import hardpoints_json

    return {"header": _header(app.header), "build": app.build,
            "looks": [{"index": i, "hash": h & 0xFFFFFFFF} for i, h in enumerate(data.looks)],
            "materials": materials, "hardpoints": hardpoints_json(app)}  # ``68`` AH1


def actor_looks(record) -> list[dict]:
    """AP3: ``arActorLooks`` as ``{"hash", "weight"}`` in stored order; the all-zero entries after the last used one
    (hash, padding and weight 0) are left out."""
    rows = []
    for k in range(1, ACTOR_LOOKS + 1):
        values = [record.get(f"{name}_{k}") for name in ("look_hash", "look_hash_padding", "look_weight")]
        if values[0] is None:
            break
        rows.append(values)
    while rows and not any(rows[-1]):
        rows.pop()
    return [{"hash": h, "weight": w} for h, _, w in rows]  # as ``fields`` holds them (same stored words)


__all__ = ["ACTOR_LOOKS", "EXTRAS_KEY", "PLAIN_PART", "actor_looks", "app_json", "name_info_fields", "part_json"]
