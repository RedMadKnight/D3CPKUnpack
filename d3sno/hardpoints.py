"""Hardpoints of an appearance in the export, and bone names (``68_export_hardpoints.md``).

AH1: ``hardpoints_json`` lists every hardpoint in stored order: index, hash (unsigned), the name from
``data/f68_hardpoint_names.txt`` (or null), the bone (-1 kept), the flag, and the stored model-space bind-pose
transform (rotation [x, y, z, w] as stored, position) in the export's float form and stored axes. It is the mesh
glb's top-level ``extras.d3sno_hardpoints`` and the ``hardpoints`` of ``data/app/<h>.json``.

An attached appearance's root goes to ``animated bone x inverse(bone's model-space rest) x hardpoint``; for bone -1
to ``actor root x hardpoint``. The export writes the stored values only.

AH2: ``bone_extras`` is a joint node's ``extras.d3sno_bone`` when the bone's name hash is ``name_hash`` of a name in
``data/f68_bone_names.txt``.
"""

from __future__ import annotations

from functools import lru_cache

from .datafiles import DATA

EXTRAS_KEY = "d3sno_hardpoints"
BONE_KEY = "d3sno_bone"
HARDPOINT_NAMES = "f68_hardpoint_names.txt"
BONE_NAMES = "f68_bone_names.txt"


@lru_cache(maxsize=None)
def _names(table: str) -> dict[int, str]:
    """{``name_hash``: name} of a shipped list (one name per line; the first name of a hash wins)."""
    from .app_parts import name_hash

    out: dict[int, str] = {}
    for line in (DATA / table).read_text(encoding="utf-8").splitlines():
        name = line.strip()
        if name and not name.startswith("#"):
            out.setdefault(name_hash(name), name)
    return out


def hardpoint_name(hash_value: int) -> str | None:
    return _names(HARDPOINT_NAMES).get(hash_value & 0xFFFFFFFF)


def bone_name(hash_value: int) -> str | None:
    return _names(BONE_NAMES).get(hash_value & 0xFFFFFFFF)


def hardpoints_json(app) -> list[dict]:
    """AH1: every hardpoint of the appearance, in stored order (``[]`` for none)."""
    from .export import plain

    return [{"index": i, "hash": point.hash & 0xFFFFFFFF, "name": hardpoint_name(point.hash), "bone": point.bone,
             "flag": point.flag, "rotation": plain(list(point.rotation)), "position": plain(list(point.position))}
            for i, point in enumerate(app.hardpoints)]


def bone_extras(bone) -> dict | None:
    """AH2: ``extras.d3sno_bone`` of a joint node, or None when the bone's hash names no listed bone."""
    name = bone_name(bone.name_hash)
    if name is None:
        return None
    return {"index": bone.index, "hash": bone.name_hash & 0xFFFFFFFF, "name": name}


__all__ = ["BONE_KEY", "EXTRAS_KEY", "bone_extras", "bone_name", "hardpoint_name", "hardpoints_json"]
