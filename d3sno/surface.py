"""Materials (``.mat``, group 57) and surfaces (``.srf``, group 43) as play views (stage 38).

A material view says what a ``.mat`` means in play, beside the unchanged generic ``data/mat/<handle>.json``:
the shader map, the four colours as floats (PS3 stores four bytes and an intensity per colour), the texture
slots by name with the texture-animation block in its known form, the five ground layers (each a diffuse
texture slot with the surface and clutter particles its tags give), whether the material may be walked on, and
the other appearance tags by name.

A surface view gives a ``.srf`` file's surface type, its four particle systems (splash, splash ripple, footstep,
residual footstep) and the actor footstep sound tags the type selects.

``.srf`` file offsets (the same on all three builds; the definition starts at 0x10):

====== ==== ================== ===========================================================================
0x1C   u32  dwFlags            0 in every file
0x20   SNO  snoParticleSystem  -1 in every file (the particles are in the tag map)
0x24   i32  eType              ``SurfaceType``: 0 GRASS ... 15 BLOOD (``f55_enums.tsv``)
0x28   pair serTagMap          tags of table ``surface``: 0x50000, 0x50001, 0x50004, 0x50005 (group 27)
====== ==== ================== ===========================================================================

``write_surface`` and ``write_material_view`` are the importers: each builds the file from its view alone (the
header words, the tag order and every stored value are in the view), so an unedited view gives the stored bytes.

The tag map follows at 0x38 (Switch, Xbox 360) or 0x34 (PS3: its pointer slot is 4 bytes) and ends the file.

The surface type does not hold sounds: it picks the actor's footstep sound tag, run 0x10200 + type, walk
0x11000 + type, slide 0x11100 + type (table ``actor``, group 40 sounds). It is not linked to the collision shape
material (``Shape::Material``) of the ragdoll view; only some names agree.

Ground layer *n* of a material is diffuse slot 1, 11, 13, 15 or 17 with surface tag 0x30400 + *n* and clutter tag
0x30200 + *n*: read from the data (on five-layer floors the surface name and the texture name of the same layer
agree far more often than across layers), not named in the tables.
"""

from __future__ import annotations

import struct

from .binary import ByteView, FormatError, build_order, fstruct
from .effects import enum_names
from .enums import geometry_value, signed32
from .material import parse_material
from .power import read_tag_map
from .sno import SNO_SIGNATURE, parse_header, resolve_build
from .tags import tag_name

__all__ = ["read_material_view", "read_surface", "write_material_view", "write_surface", "MATERIAL_FORMAT", "SURFACE_FORMAT", "FORMAT_VERSION",
           "LAYER_SLOTS", "SURFACE_TAGS", "FOOTSTEP_TAG_BASES", "FORCE_NON_WALKABLE", "surface_type_name"]

MATERIAL_FORMAT = "d3sno-material"
SURFACE_FORMAT = "d3sno-surface"
FORMAT_VERSION = 1

# Material (appearance table) tags.
FORCE_NON_WALKABLE = 0x30104
CLUTTER_LAYER0 = 0x30200
SURFACE_LAYER0 = 0x30400
LAYER_SLOTS = (1, 11, 13, 15, 17)  # the diffuse slot of ground layers 0 to 4
# Surface tags: view key -> tag.
SURFACE_TAGS = {"splash": 0x50000, "splash_ripple": 0x50001, "footstep": 0x50004, "residual_footstep": 0x50005}
# Actor footstep sound tags: the tag is base + surface type.
FOOTSTEP_TAG_BASES = {"run": 0x10200, "walk": 0x11000, "slide": 0x11100}

_SRF_FLAGS, _SRF_PARTICLE, _SRF_TYPE, _SRF_TAGS = 0x1C, 0x20, 0x24, 0x28
_MAT_TAGS = 0x20
# Texture-animation block sizes: 0 none; 12 two floats (overlay slots, Switch and Xbox 360 only); 20 a mode word
# then tiling u, v and scroll u, v per tick; 144 the 36-word block of particles, tiling in words 1 and 6.
_ANIMATION_FORMS = {0: "none", 12: "overlay", 20: "short", 144: "full"}
_SURFACE_GROUP, _PARTICLE_GROUP = 43, 27


def _link(group: int, handle):
    from .export import _link as link

    return link(group, handle)


def surface_type_name(value: int) -> str | None:
    name = enum_names("SurfaceType").get(value)
    return name[len("SURFACETYPE_"):] if name and name.startswith("SURFACETYPE_") else name


def _tag(table: str, record) -> dict:
    from .export import plain

    return {"tag": record.tag, "type": record.type, "name": tag_name(table, record.tag), "value": plain(record.value)}


def _header(header) -> dict:
    return {"version": header.version, "revision": header.revision, "source_hash": header.source_hash}


def read_surface(data: bytes, build: str | None = None) -> dict:
    """The surface view of one ``.srf`` file."""
    header = parse_header(data, build)
    resolved = resolve_build("srf", header, build)
    view = ByteView(data, build_order(resolved))
    view.need(0, _SRF_TAGS + 8, "surface record")
    tags = read_tag_map(view, view.pair(_SRF_TAGS), "serTagMap", _SRF_TAGS)
    kind = view.i32(_SRF_TYPE, "eType")
    by_tag = {r.tag: r for r in tags.records}
    particles = {key: _link(_PARTICLE_GROUP, by_tag[tag].value) if tag in by_tag else None
                 for key, tag in SURFACE_TAGS.items()}
    sounds = {key: {"tag": base + kind, "name": tag_name("actor", base + kind)}
              for key, base in FOOTSTEP_TAG_BASES.items()} if 0 <= kind < 16 else {}
    document = {
        "format": SURFACE_FORMAT, "version": FORMAT_VERSION, "build": resolved, "handle": header.handle,
        "header": _header(header), "tag_order": [r.tag for r in tags.records],
        "type": {"value": kind, "name": surface_type_name(kind)},
        "particles": particles,
        "footstep_sound_tags": sounds,
        "flags": view.u32(_SRF_FLAGS, "dwFlags"),
        "particle_system": _link(_PARTICLE_GROUP, view.i32(_SRF_PARTICLE, "snoParticleSystem")),
    }
    other = [_tag("surface", r) for r in tags.records if r.tag not in SURFACE_TAGS.values()]
    if other:
        document["other_tags"] = other
    return document


def _colour(colour, build: str) -> dict:
    """A colour as four floats; PS3 keeps its stored bytes and intensity beside them."""
    from .export import plain

    if build != "ps3":
        return {"rgba": plain(colour.rgba)}
    r, g, b, a = colour.rgba
    k = colour.scale
    return {"rgba": plain((r / 255 * k, g / 255 * k, b / 255 * k, a / 255)),
            "stored": {"bytes": list(colour.rgba), "intensity": plain(k)}}


def _animation(raw: bytes, order: str) -> dict:
    from .export import plain

    form = _ANIMATION_FORMS.get(len(raw), "unknown")
    out = {"form": form, "size": len(raw)}
    words = ByteView(raw, order)
    if form == "short":
        out.update(mode=words.i32(0), tiling=plain(words.f32s(4, 2)), scroll_per_tick=plain(words.f32s(12, 2)))
    elif form == "full":
        out.update(mode=words.i32(0), tiling=plain((words.f32(4), words.f32(24))),
                   words=plain(words.f32s(4, 35)))
    elif form == "overlay":
        out.update(mode=words.i32(0), values=plain(words.f32s(4, 2)))
    elif raw:
        out["bytes"] = raw.hex()
    return out


def _slot_name(slot: int) -> str | None:
    row = geometry_value("MaterialTextureEntry", "eShaderTex", slot)
    return None if row is None else row.name


def read_material_view(data: bytes, build: str | None = None) -> dict:
    """The material view of one ``.mat`` file."""
    from .export import plain

    mat = parse_material(data, build)
    resolved, order = mat.build, build_order(mat.build)
    view = ByteView(data, order)
    tags = read_tag_map(view, view.pair(_MAT_TAGS), "serTagMap", _MAT_TAGS)
    by_tag = {r.tag: r for r in tags.records}
    block = mat.block
    textures = []
    for slot in block.textures:
        textures.append({"slot": {"value": slot.type, "name": _slot_name(slot.type)},
                         "texture": _link(44, slot.handle), "animation": _animation(slot.animation_raw, order)})
    by_slot = {slot.type: slot.handle for slot in block.textures}
    layers = []
    for n, slot in enumerate(LAYER_SLOTS):
        surface = by_tag.get(SURFACE_LAYER0 + n)
        clutter = by_tag.get(CLUTTER_LAYER0 + n)
        if surface is None and clutter is None:
            continue
        layers.append({
            "layer": n, "diffuse_slot": slot, "texture": _link(44, by_slot.get(slot)),
            "surface": _link(_SURFACE_GROUP, surface.value) if surface else None,
            "clutter": _link(_PARTICLE_GROUP, clutter.value) if clutter else None,
        })
    layer_tags = {SURFACE_LAYER0 + n for n in range(5)} | {CLUTTER_LAYER0 + n for n in range(5)}
    walk = by_tag.get(FORCE_NON_WALKABLE)
    return {
        "format": MATERIAL_FORMAT, "version": FORMAT_VERSION, "build": resolved, "handle": mat.header.handle,
        "header": _header(mat.header), "tag_order": [r.tag for r in tags.records],
        "force_non_walkable": None if walk is None else walk.value,
        "shader_map": _link(36, block.shader_map),
        "colours": {name: _colour(c, resolved) for name, c in (
            ("ambient", block.ambient), ("diffuse", block.diffuse), ("specular", block.specular),
            ("emissive", block.emissive))},
        "power": plain(block.power),
        "sort_priority": signed32(block.sort_priority_raw),
        "textures": textures,
        "layers": layers,
        "walkable": not (walk is not None and walk.value),
        "tags": [_tag("appearance", r) for r in tags.records
                 if r.tag not in layer_tags and r.tag != FORCE_NON_WALKABLE],
        "flags": mat.flags,
    }



# --- importers: the file from its view -----------------------------------------------------------------------

def _handle(link) -> int:
    return -1 if link is None else int(link["handle"])


def _f32(value, order: str) -> bytes:
    from .export import float_text_bits

    if isinstance(value, str):
        return fstruct.pack(order + "I", float_text_bits(value))
    return fstruct.pack(order + "f", value)


def _i32(value, order: str) -> bytes:
    return struct.pack(order + "i", int(value))


def _tag_map_bytes(records, order: str) -> bytes:
    """u32 count, then {u32 type, u32 tag, 4-byte value}; written even when empty (the game files do)."""
    out = bytearray(struct.pack(order + "I", len(records)))
    seen = set()
    for kind, tag, value in records:
        if tag in seen:
            raise FormatError(f"tag 0x{tag:X} repeats")
        seen.add(tag)
        out += struct.pack(order + "II", kind, tag)
        out += _f32(value, order) if kind == 1 else _i32(value, order)
    return bytes(out)


def _ordered(order_list, found: dict) -> list:
    """The records of ``found`` (tag -> record) in the view's tag order, then any new ones by tag."""
    keys = [t for t in order_list if t in found] + sorted(t for t in found if t not in order_list)
    return [found[t] for t in keys]


def _file_header(view: dict, ext: str) -> bytes:
    from .sno import expected_version

    build = view["build"]
    head = view.get("header") or {}
    version = head.get("version") or expected_version(ext, build) or 1
    return struct.pack(build_order(build) + "4I", SNO_SIGNATURE, version, head.get("revision", 1),
                       head.get("source_hash", 0))


def write_surface(view: dict) -> bytes:
    """A ``.srf`` file from its surface view."""
    build = view["build"]
    order = build_order(build)
    found = {}
    for key, tag in SURFACE_TAGS.items():
        if view["particles"].get(key) is not None:
            found[tag] = (2, tag, _handle(view["particles"][key]))
    for row in view.get("other_tags", ()):
        found[row["tag"]] = (row["type"], row["tag"], row["value"])
    tags = _tag_map_bytes(_ordered(view.get("tag_order", ()), found), order)
    fixed = 0x34 if build == "ps3" else 0x38
    out = bytearray(_file_header(view, "srf") + bytes(fixed - 0x10))
    struct.pack_into(order + "iIIIiiII", out, 0x10, view["handle"], 0, 0, view["flags"],
                     _handle(view["particle_system"]), view["type"]["value"], fixed - 0x10, len(tags))
    return bytes(out + tags)


def _animation_bytes(block: dict, order: str) -> bytes:
    form = block["form"]
    if form == "none":
        return b""
    if form == "unknown":
        return bytes.fromhex(block.get("bytes", ""))
    values = {"short": lambda: block["tiling"] + block["scroll_per_tick"], "full": lambda: block["words"],
              "overlay": lambda: block["values"]}[form]()
    return _i32(block["mode"], order) + b"".join(_f32(v, order) for v in values)


def _colour_value(colour: dict, build: str):
    if build == "ps3":
        stored = colour["stored"]
        return (tuple(stored["bytes"]), stored["intensity"])
    return tuple(colour["rgba"])


def write_material_view(view: dict) -> bytes:
    """A ``.mat`` file from its material view (laid out by ``material_write``, as the game files are)."""
    from . import material_write as MW
    from . import sno_layout

    build = view["build"]
    order = build_order(build)
    found = {}
    for layer in view.get("layers", ()):
        n = layer["layer"]
        if layer.get("surface") is not None:
            found[SURFACE_LAYER0 + n] = (2, SURFACE_LAYER0 + n, _handle(layer["surface"]))
        if layer.get("clutter") is not None:
            found[CLUTTER_LAYER0 + n] = (2, CLUTTER_LAYER0 + n, _handle(layer["clutter"]))
    walk = view.get("force_non_walkable")
    if walk is None and not view.get("walkable", True):
        walk = 1
    if walk is not None:
        found[FORCE_NON_WALKABLE] = (0, FORCE_NON_WALKABLE, walk)
    for row in view.get("tags", ()):
        found[row["tag"]] = (row["type"], row["tag"], row["value"])
    tags = _tag_map_bytes(_ordered(view.get("tag_order", ()), found), order)
    colours = [_colour_value(view["colours"][name], build) for name in ("ambient", "diffuse", "specular", "emissive")]
    entries = [(t["slot"]["value"], _handle(t["texture"]), _animation_bytes(t["animation"], order))
               for t in view["textures"]]
    power = struct.unpack(order + "f", _f32(view["power"], order))[0]
    head = view.get("header") or {}
    tree = MW.new_material(build, _handle(view["shader_map"]), colours, power, view["sort_priority"], entries, tags,
                           handle=view["handle"], version=head.get("version"), revision=head.get("revision", 1),
                           source_hash=head.get("source_hash", 0))
    out = bytearray(sno_layout.write_tree(tree))
    struct.pack_into(order + "I", out, 0x1C, view.get("flags", 0))
    return bytes(out)
