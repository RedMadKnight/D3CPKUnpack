"""Trail files (``.trl``, group 45) as a trail render view (stage 34).

A trail is a ribbon left behind a moving point (a weapon swing, a sprint, an arrow). The file gives its length,
how long it emits and fades, colour and opacity over its life and along its length, and its material. It has no
width: a trail is started by a ``TriggerEvent`` of type 4 (``TRIGGEREDEVENTTYPE_ADD_TRAIL``) in an actor,
animation or effect group, whose two hardpoint links (event +0x44 and +0x50) give the ribbon's two edges.

Switch (version 45) and Xbox 360 (44) share a 344-byte record from file 0x10; PS3 (38) has a 280-byte one. Then
the arrays follow (curve nodes, texture entries, texture blocks), reached through their pairs.

======================= ================ ================ ===========================================
field                   Switch/x360      PS3              meaning
======================= ================ ================ ===========================================
dwTrailDefFlags         0x1C             0x1C             four bits, no names
nLength, nLengthDelta   0x20, 0x24       0x20, 0x24       samples along the ribbon, random extra
tSystemDuration (+d)    0x28, 0x2C       0x28, 0x2C       ticks of emission (0: while its event lives)
tOutroDuration (+d)     0x30, 0x34       0x30, 0x34       ticks of fade-out after emission
4 curves                0x38 + 48 k      0x38 + 40 k      colour over time, colour over length,
                                                          alpha over time, alpha over length
curve node pair         curve + 0x28     curve + 0x20     12-byte nodes: min, max, time
nTrailType              0xF8             0xD8             0, 1 or 2
nCircleSegments         0xFC             0xDC
tUberMaterial           0x100 (104 B)    0xE0 (72 B)      shader map, colours, power, sort, textures
texture-list pair       0x14C            0x10C            entries of 32 bytes (PS3 24)
======================= ================ ================ ===========================================

Colour nodes are four bytes R, G, B, A in every build. A texture entry is slot, pair to its animation block
(144 bytes: the particle block of ``particle.texture_block``; 20 bytes: a short form; or empty) and texture.
PS3 material colours are four bytes R, G, B, A and an intensity (Switch float = byte / 255 * intensity for
r, g, b; byte / 255 for a).

``read_trail`` gives the document the export writes as ``data/trail/<handle>.json``, beside the unchanged
generic ``data/trl/<handle>.json`` (which ``apply`` imports, stage 23). ``write_trail`` builds the file back from
that document; its ``layout`` keeps where each array sits (arrays may be shared), so the round trip gives the
stored bytes on every file of the three builds.
"""

from __future__ import annotations

import struct

from .binary import ByteView, FormatError, build_order
from .sno import parse_header, resolve_build

__all__ = ["read_trail", "write_trail", "FORMAT", "FORMAT_VERSION", "RECORD_SIZE", "TICKS_PER_SECOND", "LAYOUT", "CURVES",
           "shader_tex_name"]

FORMAT = "d3sno-trail"
FORMAT_VERSION = 1
TICKS_PER_SECOND = 60
RECORD_SIZE = {"switch": 344, "x360": 344, "ps3": 280}  # from file 0x10
GROUP_SHADER_MAP, GROUP_TEXTURE = 36, 44
# File offsets per layout: first curve, curve stride, node pair in a curve, type, material, texture-list pair,
# texture entry size and, in an entry, its block pair and texture.
LAYOUT = {
    "switch": dict(curve=0x38, stride=48, node_pair=0x28, type=0xF8, material=0x100, textures=0x14C,
                   entry=32, entry_block=8, entry_texture=24),
    "ps3": dict(curve=0x38, stride=40, node_pair=0x20, type=0xD8, material=0xE0, textures=0x10C,
                entry=24, entry_block=4, entry_texture=20),
}
LAYOUT["x360"] = LAYOUT["switch"]
# view key, kind, time axis (life: the trail's emission time; length: head 0 to tail 1)
CURVES = (("colour_over_time", "colour", "life"), ("colour_over_length", "colour", "length"),
          ("alpha_over_time", "alpha", "life"), ("alpha_over_length", "alpha", "length"))
_MAT_COLOURS = ("ambient", "diffuse", "specular", "emissive")
SIGNATURE = 0xDEADBEEF


# Value names the table gives to a range marker that shares its value with a real slot.
_SHADER_TEX_ALIASES = {1: "SHADERTEX_DIFFUSE", 26: "SHADERTEX_OVERLAY_ARCANE_DEATH"}


def shader_tex_name(slot: int) -> str | None:
    """The ``ShaderTex`` name of a texture slot (the real slot, not a range marker with the same value)."""
    from .effects import enum_names

    return _SHADER_TEX_ALIASES.get(slot) or enum_names("ShaderTex").get(slot)


def _curve(view: ByteView, pos: int, node_pair: int, kind: str, axis: str) -> dict:
    from .effects import enum_names
    from .export import plain

    count, loop_start, loop_end, distribution, scalar, at_zero, at_one = view.unpack("IffIIff", pos, "curve")
    pair = view.pair(pos + node_pair, "curve nodes")
    raw = view.pair_data(pair, pos + node_pair, "curve nodes")
    if len(raw) % 12 or len(raw) // 12 != count:
        raise FormatError(f"curve of {count} nodes with {len(raw)} node bytes", pos)
    nodes = []
    for k in range(count):
        p = pair.file_offset + 12 * k
        time = plain(view.f32(p + 8, "node time"))
        if kind == "colour":
            low, high = view.take(p, 4), view.take(p + 4, 4)
            nodes.append({"t": time, "min": [b / 255 for b in low], "max": [b / 255 for b in high],
                          "bytes": [list(low), list(high)]})
        else:
            nodes.append({"t": time, "min": plain(view.f32(p)), "max": plain(view.f32(p + 4))})
    return {"axis": axis, "unit": "rgba" if kind == "colour" else "fraction", "pair": [pair.offset, pair.size],
            "loop": [plain(loop_start), plain(loop_end)],
            "distribution": {"value": distribution,
                             "name": enum_names("DistributionFunction").get(distribution)},
            "scalar": {"function": scalar, "name": enum_names("ScalarFunction").get(scalar),
                       "at_zero": plain(at_zero), "at_one": plain(at_one)},
            "nodes": nodes}


def _short_block(words: list, order: str) -> dict:
    """The 20-byte texture block: mode, then (GUESS) UV tiling u, v and UV scroll u, v per tick."""
    def f(i):
        return struct.unpack(order + "f", struct.pack(order + "I", words[i]))[0]

    return {"mode": words[0], "uv_scale": [f(1), f(2)],
            "scroll_per_s": [f(3) * TICKS_PER_SECOND, f(4) * TICKS_PER_SECOND], "reading": "guess"}


def _material(view: ByteView, build: str, names) -> tuple[dict, list]:
    from .export import plain
    from .particle import blend_tokens, texture_block

    lay = LAYOUT[build]
    base = lay["material"]
    shader = view.i32(base, "snoShaderMap")
    shader_name = names.get((GROUP_SHADER_MAP, shader & 0xFFFFFFFF)) if names and shader not in (0, -1) else None
    colours = {}
    if build == "ps3":
        for k, key in enumerate(_MAT_COLOURS):
            rgba = view.take(base + 4 + 8 * k, 4)
            intensity = view.f32(base + 8 + 8 * k)
            colours[key] = {"bytes": list(rgba), "intensity": plain(intensity),
                            "rgba": [rgba[0] / 255 * intensity, rgba[1] / 255 * intensity,
                                     rgba[2] / 255 * intensity, rgba[3] / 255]}
        power, sort = view.f32(base + 36), view.i32(base + 40)
    else:
        for k, key in enumerate(_MAT_COLOURS):
            colours[key] = {"rgba": [plain(v) for v in view.f32s(base + 4 + 16 * k, 4)]}
        power, sort = view.f32(base + 68), view.i32(base + 72)
    pair = view.pair(lay["textures"], "texture list")
    raw = view.pair_data(pair, lay["textures"], "texture list")
    if len(raw) % lay["entry"]:
        raise FormatError(f"texture list of {len(raw)} bytes, entries of {lay['entry']}", lay["textures"])
    textures, links = [], []
    order = view.order
    for k in range(len(raw) // lay["entry"]):
        p = pair.file_offset + lay["entry"] * k
        slot = view.u32(p, "eShaderTex")
        texture = view.i32(p + lay["entry_texture"], "snoTex")
        block_pair = view.pair(p + lay["entry_block"], "texture block")
        block = texture_block(view.pair_data(block_pair, p + lay["entry_block"], "texture block"), order)
        if block["bytes"] == 20:
            block.update(_short_block(block["words"], order))
        entry = {"slot": slot, "slot_name": shader_tex_name(slot), "texture_word": texture,
                 "block_pair": [block_pair.offset, block_pair.size],
                 "texture": {"group": "tex", "handle": texture} if texture not in (0, -1) else None,
                 "block": block}
        if entry["texture"]:
            links.append({"path": f"textures[{k}].texture", "group": "tex", "handle": texture})
        textures.append(entry)
    material = {"shader_map": {"group": "shm", "handle": shader} if shader not in (0, -1) else None,
                "shader_map_word": shader, "texture_pair": [pair.offset, pair.size],
                "shader_map_name": shader_name, **blend_tokens(shader_name),
                "colours": colours, "power": plain(power), "sort_priority": sort}
    if material["shader_map"]:
        links.insert(0, {"path": "material.shader_map", "group": "shm", "handle": shader})
    return {"material": material, "textures": textures}, links


def read_trail(data: bytes, build: str | None = None, names=None) -> dict:
    """The render view of one ``.trl`` file. ``names`` (optional) maps ``(group, handle)`` to a name and gives
    the shader map's name, from which the blend tokens are read."""
    header = parse_header(data, build)
    resolved = resolve_build("trl", header, build)
    size = 0x10 + RECORD_SIZE[resolved]
    if len(data) < size:
        raise FormatError(f".trl of {len(data)} bytes, expected at least {size}", 0)
    view = ByteView(data, build_order(resolved))
    lay = LAYOUT[resolved]
    flags, length, length_delta, duration, duration_delta, outro, outro_delta = view.unpack("Iiiiiii", 0x1C, "trail")
    per_s = float(TICKS_PER_SECOND)
    curves = {}
    for k, (key, kind, axis) in enumerate(CURVES):
        curves[key] = _curve(view, lay["curve"] + lay["stride"] * k, lay["node_pair"], kind, axis)
    trail_type, segments = view.unpack("ii", lay["type"], "nTrailType")
    looks, links = _material(view, resolved, names)
    return {
        "format": FORMAT, "version": FORMAT_VERSION, "build": resolved, "handle": header.handle,
        "file": {"version": view.u32(4), "revision": view.u32(8), "source_hash": view.u32(12), "size": len(data)},
        "flags": {"value": flags, "bits": [b for b in range(32) if flags >> b & 1]},
        "length": {"samples": length, "random_extra": length_delta},
        "duration": {"ticks": duration, "random_ticks": duration_delta, "s": duration / per_s,
                     "random_s": duration_delta / per_s, "while_event_lives": duration == 0},
        "outro": {"ticks": outro, "random_ticks": outro_delta, "s": outro / per_s, "random_s": outro_delta / per_s},
        "trail_type": trail_type,
        "circle_segments": segments,
        "curves": curves,
        **looks,
        "links": links,
    }


def write_trail(document: dict) -> bytes:
    """The ``.trl`` file of a trail render view (``read_trail``'s document, as JSON gives it back)."""
    from .particle import _float_bits

    build = document["build"]
    if build not in LAYOUT:
        raise FormatError(f"unknown build {build!r}", 0)
    order = build_order(build)
    lay = LAYOUT[build]
    info = document["file"]
    out = bytearray(max(info["size"], 0x10 + RECORD_SIZE[build]))

    def put(fmt, offset, *values):
        if offset < 0 or offset + struct.calcsize(order + fmt) > len(out):
            raise FormatError(f"write of {fmt} at 0x{offset:X} past the end", offset)
        struct.pack_into(order + fmt, out, offset, *values)

    def put_f(offset, value):
        put("I", offset, _float_bits(value, order))

    put("5I", 0, SIGNATURE, info["version"], info["revision"], info["source_hash"], document["handle"])
    put("Iiiiiii", 0x1C, document["flags"]["value"], document["length"]["samples"],
        document["length"]["random_extra"], document["duration"]["ticks"], document["duration"]["random_ticks"],
        document["outro"]["ticks"], document["outro"]["random_ticks"])
    for k, (key, kind, _axis) in enumerate(CURVES):
        curve = document["curves"][key]
        at = lay["curve"] + lay["stride"] * k
        put("I", at, len(curve["nodes"]))
        put_f(at + 4, curve["loop"][0])
        put_f(at + 8, curve["loop"][1])
        put("II", at + 12, curve["distribution"]["value"], curve["scalar"]["function"])
        put_f(at + 20, curve["scalar"]["at_zero"])
        put_f(at + 24, curve["scalar"]["at_one"])
        offset, size = curve["pair"]
        put("II", at + lay["node_pair"], offset, size)
        for n, node in enumerate(curve["nodes"]):
            p = offset + 0x10 + 12 * n
            if kind == "colour":
                low, high = node["bytes"]
                put("4B", p, *low)
                put("4B", p + 4, *high)
            else:
                put_f(p, node["min"])
                put_f(p + 4, node["max"])
            put_f(p + 8, node["t"])
    put("ii", lay["type"], document["trail_type"], document["circle_segments"])
    material = document["material"]
    base = lay["material"]
    put("i", base, material["shader_map_word"])
    for k, key in enumerate(_MAT_COLOURS):
        colour = material["colours"][key]
        if build == "ps3":
            put("4B", base + 4 + 8 * k, *colour["bytes"])
            put_f(base + 8 + 8 * k, colour["intensity"])
        else:
            for c, value in enumerate(colour["rgba"]):
                put_f(base + 4 + 16 * k + 4 * c, value)
    power_at, sort_at = (base + 36, base + 40) if build == "ps3" else (base + 68, base + 72)
    put_f(power_at, material["power"])
    put("i", sort_at, material["sort_priority"])
    offset, size = material["texture_pair"]
    put("II", lay["textures"], offset, size)
    for k, entry in enumerate(document["textures"]):
        p = offset + 0x10 + lay["entry"] * k
        put("I", p, entry["slot"])
        block_offset, block_size = entry["block_pair"]
        put("II", p + lay["entry_block"], block_offset, block_size)
        put("i", p + lay["entry_texture"], entry["texture_word"])
        words = entry["block"]["words"]
        if words:
            put(f"{len(words)}I", block_offset + 0x10, *words)
    return bytes(out)
