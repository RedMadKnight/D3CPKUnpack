"""Particle files (``.prt``, group 27) as a render view (``70_particles.md``, PA1 to PA9).

The generic tree of stage 23 (``effects.decode``) names every leaf of a particle file; this module reads that
JSON once more and gives it meaning: seconds and per-second values beside the stored ticks and per-tick values
(PA1), each curve with its time axis and unit (PA2), colours as 0..1 RGBA (PA3), the system fields (PA4), the
emitter (PA5), the material with its blend tokens taken from the shader map's name (PA6), the textures with the
words of their 144-byte animation block and the flipbook frame range (PA7), and the PS3 forms (PA8: nodes read
from their words as min, max, time; the shader map from the unnamed word 0x30).

``read_particle`` gives the document the export writes as ``data/particle/<handle>.json`` (PA9). Nothing here
changes the generic reader or its output. What the description marks UNKNOWN is kept as stored under
``"unknown"``.
"""

from __future__ import annotations

import re
import struct

from . import effects
from .binary import FormatError
from .sno import group_by_id

__all__ = ["read_particle", "blend_tokens", "texture_block", "CURVES", "TICKS_PER_SECOND", "GROUP_SHADER_MAP"]

TICKS_PER_SECOND = 60
GROUP_SHADER_MAP = 36
GROUP_TEXTURE = 44
GROUP_ACTOR = 1
GROUP_PHYSICS = 28
PS3_SHADER_MAP_WORD = "0x0030"  # PA8: the PS3 shader map is the unnamed word at 0x30 of the top record
# PA8: PS3 material, words 0x34-0x54: per colour (ambient, diffuse, specular, emissive) one RGBA word (R in the
# high byte) and one float scale, then the power float. Colour = byte / 255 x scale (Switch equal in 11,875 of 11,881).
PS3_MATERIAL_WORDS = tuple(f"0x{o:04X}" for o in range(0x34, 0x58, 4))
PS3_MATERIAL_POWER = "0x0054"
NONE_WORD = 0xFFFFFFFF
# PA4: the unnamed word that equals the number of events (Switch 0x2B4; PS3 0x2CC, checked on all 12,681 files)
EVENT_COUNT_WORDS = {"switch": "0x02B4", "ps3": "0x02CC"}
INFINITE_BIT = 0  # PA4: dwFlags bit 0, infinite duration
MAX_KIND = 10
KIND_NAMES = {0: "cards", 1: "mesh"}  # PA4: eType 0 camera cards, 1 mesh particles; 2-10 have no names (PA10.6)

# Node value kinds: how a stored value is read (PS3 words, PA8) and converted (PA1).
# scale: the factor from the stored unit to the render view's unit; width: values per min/max.
_KINDS = {
    "float": ("f", 1, 1.0), "int": ("i", 1, 1.0), "time": ("i", 1, 1.0 / TICKS_PER_SECOND),
    "angle": ("f", 1, 1.0), "velocity": ("f", 1, float(TICKS_PER_SECOND)),
    "angular_velocity": ("f", 1, float(TICKS_PER_SECOND)), "vector": ("f", 3, 1.0),
    "velocity_vector": ("f", 3, float(TICKS_PER_SECOND)),
    "accel_vector": ("f", 3, float(TICKS_PER_SECOND * TICKS_PER_SECOND)), "colour": ("rgba", 1, 1.0 / 255),
}

# PA2: leaf -> (render view key, time axis, unit of the converted values, node kind). The keys are the snake case
# of the leaf without ``path`` (``tEmitterParams.`` becomes ``emitter_``; the extended curves ``ext_``).
CURVES = {
    "pathSystemScale": ("system_scale", "system", "fraction", "float"),
    "pathSystemCount": ("system_count", "system", "count", "int"),
    "pathSystemAlpha": ("system_alpha", "system", "fraction", "float"),
    "pathParticleDuration": ("particle_duration", "system", "seconds", "time"),
    "pathInitialScale": ("initial_scale", "system", "fraction", "float"),
    "pathInitialSourceRelativeSpread": ("initial_source_relative_spread", "system", "radians", "angle"),
    "pathSystemSpawnRate": ("system_spawn_rate", "system", "per_s", "velocity"),
    "pathSystemSpeedDurationFactor": ("system_speed_duration_factor", "system", "per_s", "velocity"),
    "tEmitterParams.pathRadius": ("emitter_radius", "system", "world", "float"),
    "tEmitterParams.pathHeight": ("emitter_height", "system", "world", "float"),
    "tEmitterParams.pathBoxExtents": ("emitter_box_extents", "system", "world", "vector"),
    "pathParticleAlpha": ("particle_alpha", "particle", "fraction", "float"),
    "pathParticleColor": ("particle_color", "particle", "rgba", "colour"),
    "pathParticleScale": ("particle_scale", "particle", "world", "float"),
    "pathParticleStretch": ("particle_stretch", "particle", "fraction", "float"),
    "pathAngularPosition": ("angular_position", "particle", "radians", "angle"),
    "pathAngularVelocity": ("angular_velocity", "particle", "radians_per_s", "angular_velocity"),
    "pathOrientationAxis": ("orientation_axis", "particle", "world", "vector"),
    "pathMotionCylinderRadialVel": ("motion_cylinder_radial_vel", "particle", "per_s", "velocity"),
    "pathMotionCylinderAngleVel": ("motion_cylinder_angle_vel", "particle", "radians_per_s", "angular_velocity"),
    "pathMotionCylinderAxis": ("motion_cylinder_axis", "particle", "world", "vector"),
    "pathMotionCartesianPos": ("motion_cartesian_pos", "particle", "world", "vector"),
    "pathMotionCartesianVel": ("motion_cartesian_vel", "particle", "per_s", "velocity_vector"),
    "pathMotionCartesianAcc": ("motion_cartesian_acc", "particle", "per_s2", "accel_vector"),
    "pathMotionRelativeCartesianPos": ("motion_relative_cartesian_pos", "particle", "world", "vector"),
    "pathMotionRelativeCartesianVel": ("motion_relative_cartesian_vel", "particle", "per_s", "velocity_vector"),
}
# PA2: ``ptExtendedPath_Console[0]`` (Switch and x360); meanings by name only, axes INFERRED from the names
EXTENDED = "ptExtendedPath_Console"
EXTENDED_CURVES = {
    "pathInitialSourceRelativeVelocity_Console": ("ext_initial_source_relative_velocity", "system", "per_s",
                                                  "velocity_vector"),
    "pathInitialWorldRelativeVelocity_Console": ("ext_initial_world_relative_velocity", "system", "per_s",
                                                 "velocity_vector"),
    "pathSystemSpeedSpawnRate_Console": ("ext_system_speed_spawn_rate", "system", "per_s", "velocity"),
    "pathParticleAlphaAux_Console": ("ext_particle_alpha_aux", "particle", "fraction", "float"),
    "pathOrientationVelocity_Console": ("ext_orientation_velocity", "particle", "radians_per_s", "angular_velocity"),
    "pathOrientationPosition_Console": ("ext_orientation_position", "particle", "radians", "angle"),
    "pathMotionCylinderRadialPos_Console": ("ext_motion_cylinder_radial_pos", "particle", "world", "float"),
    "pathMotionSphereRadialPos_Console": ("ext_motion_sphere_radial_pos", "particle", "world", "float"),
    "pathMotionSphereRadialVel_Console": ("ext_motion_sphere_radial_vel", "particle", "per_s", "velocity"),
    "pathMotionRelativeCartesianAcc_Console": ("ext_motion_relative_cartesian_acc", "particle", "per_s2",
                                               "accel_vector"),
    "pathMotionAttractorVel_Console": ("ext_motion_attractor_vel", "particle", "per_s", "velocity"),
    "pathMotionAttractorPos_Console": ("ext_motion_attractor_pos", "particle", "world", "float"),
}
# Checked on data (not in PA8): PS3 keeps the extended curves as curves of the top record. The generic decoder
# gives eight of them as unnamed slots (header words, node bytes) and names the one at 0x270
# ``pathMotionCylinderAxis`` (``VectorPath#2``, nodes of 12 bytes); ``ptExtendedPath_Console`` at 0x2A0 is the
# relative cartesian acceleration (the table names it so). Over the files present in both builds the node
# values of each equal those of the Switch curve named here (0x270: 324 of 324 non-zero curves; PS3 has no
# cylinder axis curve).
PS3_SLOTS = {"slot@1E0": "pathInitialSourceRelativeVelocity_Console",
             "slot@1E8": "pathInitialWorldRelativeVelocity_Console", "slot@1F8": "pathSystemSpeedSpawnRate_Console",
             "slot@238": "pathOrientationVelocity_Console", "slot@240": "pathOrientationPosition_Console",
             "slot@250": "pathMotionCylinderRadialPos_Console", "slot@268": "pathMotionSphereRadialPos_Console",
             "slot@2A8": "pathMotionAttractorVel_Console"}
PS3_RENAMED = {"pathMotionCylinderAxis": "pathMotionSphereRadialVel_Console"}
# PA11: render view key -> the game's own member name (``ParticleDefinition``, ``EmitterParams``,
# ``ExtendedPath_Console``; the extended ones without the ``_Console`` of d3sno's leaf names)
OFFICIAL_CURVE_NAMES = {spec[0]: leaf.removesuffix("_Console")
                        for leaf, spec in {**CURVES, **EXTENDED_CURVES}.items()}
EMITTER_SHAPES = (("tEmitterParams.pathRadius", "radius"), ("tEmitterParams.pathHeight", "height"),
                  ("tEmitterParams.pathBoxExtents", "box"))
MATERIAL = "tUberMaterial."
MAT_COLOURS = ("Ambient", "Diffuse", "Specular", "Emissive")
KEPT = ("flJitterApproachSpeed", "fAttachedToCameraDistanceFactor", "flClutterZOffset", "flFoliageFrequency",
        "flFoliageDampingRatio", "flFoliageMaxOffsetFactor", "flFoliageOscWindFactor",
        "flFoliagePrevailingWindFactor", "flFoliageExplosionFactor", "flMass")

# PA7: the 144-byte texture animation block, 36 words; these are integers, the rest floats
BLOCK_BYTES = 144
BLOCK_INT_WORDS = frozenset({0, 26, 27, 28, 29, 30, 33, 34, 35})
BLOCK_MODES = {1: "none", 2: "uv", 3: "flipbook", 5: "mesh_uv_anim", 6: "mesh_uv_anim2"}  # PA7 word 0

# PA11: official names (the game's own debug data; names only, the numbers are this file's PA5, PA7, PA10)
EMITTER_TYPE_NAMES = {0: "EMIT_UNDEFINED", 1: "EMIT_POINT", 2: "EMIT_LINESEGMENT_DEPRECATED",
                      3: "EMIT_TRIANGLE_DEPRECATED", 4: "EMIT_SPHERE_SHELL", 5: "EMIT_CYLINDER_SHELL",
                      6: "EMIT_ACTOR_SUBOBJECT_SHELL", 7: "EMIT_SCENE_SUBOBJECT_SHELL", 8: "EMIT_BOX_SHELL",
                      9: "EMIT_EVEN_CYLINDER_SHELL", 10: "EMIT_DOME_SHELL",
                      11: "EMIT_ACTOR_SUBOBJECT_SHELL_SEQUENTIAL"}
TEXANIM_TYPE_NAMES = {0: "TEXANIMTYPE_NONE", 1: "TEXANIMTYPE_FIXED", 2: "TEXANIMTYPE_TRANSLATION",
                      3: "TEXANIMTYPE_FRAMEBYFRAME", 4: "TEXANIMTYPE_WORLDREL_CUBEMAP",
                      5: "TEXANIMTYPE_MAYA_KEYFRAME0", 6: "TEXANIMTYPE_MAYA_KEYFRAME1"}
TEXANIM_FLAG_NAMES = {0: "TEXANIMFLAG_U_INIT_RAND", 1: "TEXANIMFLAG_V_INIT_RAND", 2: "TEXANIMFLAG_USE_GAME_TIME",
                      3: "TEXANIMFLAG_CENTER_ROTATION"}
PLAYBACK_MODE_NAMES = {0: "PLAYBACKMODE_NORMAL", 2: "PLAYBACKMODE_LOOP"}
# dwFlags ({"value", "names"}: PARTICLE_DEF_*), nFacing ({"value", "name"}: PARTICLE_FACING_*) and the curve
# distribution (DISTRIBUTION_FUNCTION_*) already carry their names from the generic decoder's enum tables.
# TexAnimParams, 144 bytes: (official name, first word, word count, "f" float / "i" integer)
TEXANIM_FIELDS = (("flUTransInitial", 17, "f"), ("flUTransVel", 18, "f"), ("flUTransVelDelta", 19, "f"),
                  ("flVTransInitial", 20, "f"), ("flVTransVel", 21, "f"), ("flVTransVelDelta", 22, "f"),
                  ("aRotInitial", 23, "f"), ("aRotVel", 24, "f"), ("aRotVelDelta", 25, "f"),
                  ("fPinTranslation", 26, "i"), ("fUseObjectValueForU", 27, "i"), ("fUseObjectValueForV", 28, "i"),
                  ("fScaleUVsToFrame", 29, "i"))
QUAD_FIELDS = (("min_x", "flShrinkMinX"), ("max_x", "flShrinkMaxX"), ("min_y", "flShrinkMinY"),
               ("max_y", "flShrinkMaxY"))


def _bit_names(value: int, names: dict) -> list:
    return [names.get(bit, f"bit{bit}") for bit in range(32) if value >> bit & 1]


def official_fields(words: list, order: str) -> dict:
    """PA11: the 36 words of a 144-byte texture block under the game's own field names, as stored (velocities
    per tick, angles in radians)."""
    def f(k):
        return _bits_float(words[k], order)

    def i(k):
        return _bits_int(words[k], order)

    out = {"eTexAnimType": {"value": i(0), "name": TEXANIM_TYPE_NAMES.get(i(0))},
           "mTex": [f(k) for k in range(1, 17)]}
    for name, k, kind in TEXANIM_FIELDS:
        out[name] = f(k) if kind == "f" else i(k)
    out["tFrameAnim"] = {"ePlaybackMode": {"value": i(30), "name": PLAYBACK_MODE_NAMES.get(i(30))},
                         "flFrameRateMin": f(31), "flFrameRateDelta": f(32),
                         "dwStartFrameMin": i(33), "dwStartFrameDelta": i(34)}
    out["dwAnimFlags"] = {"value": i(35), "names": _bit_names(i(35), TEXANIM_FLAG_NAMES)}
    return out


# --- small helpers ---------------------------------------------------------------------------------------

def _plain(value):
    from .export import plain

    return plain(value)


def _value(item):
    """The value of a generic enum or flags leaf (``{"value", ...}``), else the item."""
    return item["value"] if isinstance(item, dict) and "value" in item else item


def _float(value) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None  # a non-finite float in its text form


def _bits_float(word: int, order: str) -> float:
    return struct.unpack(order + "f", struct.pack(order + "I", word & 0xFFFFFFFF))[0]


def _bits_int(word: int, order: str) -> int:
    return struct.unpack(order + "i", struct.pack(order + "I", word & 0xFFFFFFFF))[0]


def _float_bits(value, order: str) -> int:
    """The stored bits of a float as the generic JSON gives it (a number, or ``"nan:XXXXXXXX"``)."""
    if isinstance(value, str):
        if value.startswith("nan:"):
            return int(value[4:], 16)
        value = {"nan": float("nan"), "inf": float("inf"), "-inf": float("-inf")}[value]
    return struct.unpack(order + "I", struct.pack(order + "f", float(value or 0.0)))[0]


def _link(group: int, handle) -> dict | None:
    if not isinstance(handle, int) or isinstance(handle, bool) or handle in (0, -1, NONE_WORD):
        return None
    found = group_by_id(group)
    return {"group": found.extension if found else str(group), "handle": handle}


def _kept_link(link):
    """A generic link leaf, or None for no link (a stored 0 is no link, W24-3)."""
    return link if isinstance(link, dict) and link.get("handle") not in (None, 0, -1) else None


def _scaled(value, scale: float):
    if isinstance(value, list):
        return [_scaled(v, scale) for v in value]
    number = _float(value)
    if number is None:
        return value
    return number * scale if scale != 1.0 else value


# --- blend tokens (PA6) ----------------------------------------------------------------------------------

_MULT = re.compile(r"^(am|alphamult|cm|colormult|colourmult)(\d+)x$")


def blend_tokens(name: str | None) -> dict:
    """PA6: the blend tokens of a shader map's name. ``blend`` is one of additive, alpha, premultiplied,
    subtractive, distortion or unknown (no name, or no token the table knows); ``alpha_multiplier`` and
    ``colour_multiplier`` are 1 when the name has none; ``fog`` is False for ``noFog``."""
    out = {"blend": "unknown", "soft": False, "lit": False, "alpha_test": False, "fog": True,
           "alpha_multiplier": 1, "colour_multiplier": 1}
    if not name:
        out["fog"] = None
        return out
    tokens = [t for t in re.split(r"[^0-9a-z]+", name.lower()) if t]
    found = set(tokens)
    if "distortion" in found or any(t.startswith("distortion") for t in tokens):
        out["blend"] = "distortion"
    elif found & {"subtractive", "subtract"}:
        out["blend"] = "subtractive"
    elif "pma" in found:
        out["blend"] = "premultiplied"
    elif found & {"additive", "add", "blendadd"} or any(re.fullmatch(r"add(itive)?\d+x", t) for t in tokens):
        out["blend"] = "additive"
    elif found & {"transparent", "trans"}:
        out["blend"] = "alpha"
    out["soft"] = bool(found & {"soft", "softparticle"})
    out["lit"] = "lit" in found
    out["alpha_test"] = "alphatest" in found
    out["fog"] = "nofog" not in found
    for token in tokens:
        match = _MULT.match(token)
        if match:
            key = "alpha_multiplier" if match.group(1) in ("am", "alphamult") else "colour_multiplier"
            out[key] = int(match.group(2))
    return out


# --- the texture block (PA7) -----------------------------------------------------------------------------

def texture_block(data: bytes, order: str) -> dict:
    """PA7: the words of a texture's animation block. A 144-byte block gives its 36 words (unsigned, as stored)
    and their reading: mode, UV scale, UV start and scroll, rotation, the flipbook frames. Another length
    gives only its words (or none)."""
    data = bytes(data)
    count = len(data) // 4
    words = list(struct.unpack(f"{order}{count}I", data[:4 * count])) if count else []
    out = {"bytes": len(data), "words": words}
    if len(data) != BLOCK_BYTES:
        return out

    def f(i):
        return _bits_float(words[i], order)

    def i(k):
        return _bits_int(words[k], order)

    per_s = float(TICKS_PER_SECOND)
    flags = i(35)
    out.update({
        "mode": i(0),
        "mode_name": BLOCK_MODES.get(i(0)),
        "uv_scale": [f(1), f(6)],
        "uv": {"start": [f(17), f(20)], "random_start": [bool(flags & 1), bool(flags & 2)],
               "speed_per_s": [f(18) * per_s, f(21) * per_s],
               "speed_random_per_s": [f(19) * per_s, f(22) * per_s],
               "clamp": bool(i(26))},
        "rotation": {"start": f(23), "speed_per_s": f(24) * per_s, "speed_random_per_s": f(25) * per_s},
        "frames": {"start": i(33), "start_random": i(34), "rate_per_s": f(31) * per_s,
                   "rate_random_per_s": f(32) * per_s, "loop": i(30) == 2, "frame_scale": bool(i(29))},
        "game_clock": bool(flags & 4),
        "rotate_about_centre": bool(flags & 8),
        "fields": official_fields(words, order),
    })
    return out


# --- curves (PA2, PA3, PA8) ------------------------------------------------------------------------------

def _ps3_node(words: list, kind: str, order: str) -> dict:
    """PA8: a PS3 node from its words: min, then max, then time (a vector: min xyz, max xyz, time)."""
    code, width, _ = _KINDS[kind]
    if len(words) < 2 * width + 1:
        raise FormatError(f"a PS3 {kind} node has {len(words)} words, not {2 * width + 1}")

    def one(word):
        if code == "rgba":
            return list(struct.pack(">I", word & 0xFFFFFFFF))  # PA3: R, G, B, A in the word's byte order
        return _bits_int(word, order) if code == "i" else _bits_float(word, order)

    def value(start):
        items = [one(w) for w in words[start:start + width]]
        return items[0] if width == 1 else items

    return {"min": value(0), "max": value(width), "time": _bits_float(words[2 * width], order)}


def _node_words(node: dict) -> list:
    return [w for _, w in sorted((node.get(effects.UNNAMED) or {}).items(), key=lambda kv: int(kv[0], 16))]


def _words_header(words: dict, order: str) -> dict:
    """A curve header from its words, by the header's form: count (0), loop start (4) and end (8), distribution
    (12), scalar function (16), at zero (20), at one (24)."""
    distribution = _bits_int(words.get(12, 0), order)
    return {"loop": [_bits_float(words.get(4, 0), order), _bits_float(words.get(8, 0), order)],
            "distribution": {"value": distribution,
                             "name": effects.enum_names("DistributionFunction").get(distribution)},
            "scalar": {"function": _bits_int(words.get(16, 0), order),
                       "at_zero": _bits_float(words.get(20, 0), order),
                       "at_one": _bits_float(words.get(24, 0), order)}}


def _ps3_header(curve: dict, order: str) -> dict:
    """A PS3 curve whose header the generic table does not name at its place (``VectorPath#2``: the table names
    the words at 0 and 4 ``at_zero`` and ``at_one``): the header from the curve's words."""
    scalar = curve.get("scalar") or {}
    words = {0: _float_bits(scalar.get("at_zero"), order), 4: _float_bits(scalar.get("at_one"), order)}
    for key, word in (curve.get(effects.UNNAMED) or {}).items():
        words[int(key, 16)] = word
    return _words_header(words, order)


def _ps3_slot_curve(entry: dict, kind: str, order: str) -> dict:
    """A PS3 extended curve that the generic decoder gives as an unnamed slot: its header words under
    ``unnamed`` and its node bytes as the list ``slot@20``, read as nodes of min, max, time (PA8)."""
    words = {int(k, 16): w for k, w in (entry.get(effects.UNNAMED) or {}).items()}
    raw = entry.get("slot@20") or []
    raw = bytes(raw) if isinstance(raw, list) else bytes.fromhex(raw.get("bytes", "")) if isinstance(raw, dict)         else b""
    _, width, _ = _KINDS[kind]
    size = 4 * (2 * width + 1)
    if len(raw) % size:
        raise FormatError(f"a PS3 {kind} curve has {len(raw)} node bytes, not a multiple of {size}")
    nodes = [_ps3_node(list(struct.unpack(f"{order}{size // 4}I", raw[k:k + size])), kind, order)
             for k in range(0, len(raw), size)]
    return {**_words_header(words, order), "nodes": nodes, "count": _bits_int(words.get(0, 0), order)}


def _curve(curve: dict, axis: str, unit: str, kind: str, build: str, order: str) -> dict:
    _, _, scale = _KINDS[kind]
    header = curve
    if build == "ps3" and None in (curve.get("loop") or [None]):
        header = _ps3_header(curve, order)
    scalar = header.get("scalar") or {}
    distribution = header.get("distribution")
    nodes = []
    for node in curve.get("nodes") or []:
        if build == "ps3" and "time" not in node:
            node = _ps3_node(_node_words(node), kind, order)
        low, high = node.get("min"), node.get("max")
        entry = {"t": node.get("time"), "min": _scaled(low, scale), "max": _scaled(high, scale)}
        if scale != 1.0:
            entry["stored"] = {"min": low, "max": high}
        nodes.append(entry)
    out = {"axis": axis, "unit": unit, "loop": header.get("loop"),
           "distribution": (distribution.get("name") or distribution.get("value"))
           if isinstance(distribution, dict) else distribution,
           "scalar": {"function": _value(scalar.get("function")), "at_zero": scalar.get("at_zero"),
                      "at_one": scalar.get("at_one")},
           "nodes": nodes}
    if "stored_count" in curve:
        out["stored_count"] = curve["stored_count"]
    elif "count" in curve and curve["count"] != len(nodes):
        out["stored_count"] = curve["count"]
    return out


def _curve_list(value, build: str) -> list:
    """A curve leaf as a list of 0 or 1 curves; PA8: a PS3 emitter curve is one record, a curve when it has
    nodes."""
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        return [value] if value.get("nodes") else []
    return []


def _curve_words(curve: dict, build: str) -> dict:
    """PA2: the words after the curve header (0 in every curve); kept under ``unknown`` when not 0."""
    if build == "ps3" and None in (curve.get("loop") or [None]):
        return {}
    return {k: v for k, v in (curve.get(effects.UNNAMED) or {}).items() if v}


# --- the reader (PA9) ------------------------------------------------------------------------------------

def _ps3_material(words: dict) -> dict:
    """PA8: the PS3 material words as the Switch ``mat`` colours (0..1 floats) and power."""
    def f32(value):
        return struct.unpack(">f", struct.pack(">I", value & 0xFFFFFFFF))[0]
    mat = {}
    for i, colour in enumerate(MAT_COLOURS):
        packed = words[PS3_MATERIAL_WORDS[2 * i]]
        scale = f32(words[PS3_MATERIAL_WORDS[2 * i + 1]])
        mat[colour.lower()] = [((packed >> shift) & 0xFF) / 255 * scale for shift in (24, 16, 8, 0)]
    mat["power"] = f32(words[PS3_MATERIAL_POWER])
    return mat


def read_particle(data: bytes, build: str | None = None, names=None) -> dict:
    """PA9: the render view of a particle file. ``names`` (optional) maps ``(group, handle)`` to a name (the
    index names) and gives the shader map's name, from which the blend tokens are read. Raises ``FormatError``
    as the generic decoder does."""
    found = effects.decode_full(data, "prt", build)
    doc = found.json
    build = doc["build"]
    order = ">" if doc["header"]["byte_order"] == "big" else "<"
    record = doc["record"]
    unnamed = dict(record.get(effects.UNNAMED) or {})
    unknown: dict = {}
    links: list = []

    def add_link(path: str, link) -> None:
        if isinstance(link, dict) and link.get("handle") not in (None, 0, -1):
            links.append({"path": path, "group": link["group"], "handle": link["handle"]})

    # --- system fields (PA4) ---
    kind = record.get("eType")
    flags = record.get("dwFlags")
    flag_value = _value(flags) if flags is not None else 0
    duration, outro, prepump = (record.get(k) for k in ("tSystemDuration", "tOutroDuration", "tPrepumpDuration"))

    def seconds(ticks):
        return ticks / TICKS_PER_SECOND if isinstance(ticks, int) and not isinstance(ticks, bool) else None

    curves_in = {leaf: _curve_list(record.get(leaf), build) for leaf in CURVES}
    shapes = [shape for leaf, shape in EMITTER_SHAPES if curves_in.get(leaf)]
    events = record.get("ptMsgTriggeredEvents") or []
    fields = {
        "duration_s": seconds(duration), "outro_s": seconds(outro), "prepump_s": seconds(prepump),
        "stored": {"duration": duration, "outro": outro, "prepump": prepump},
        "infinite": bool(isinstance(flag_value, int) and flag_value >> INFINITE_BIT & 1),
        "flags": flags, "facing": record.get("nFacing"), "bounding_radius": record.get("wdBoundingRadius"),
        "emitter": {"type": record.get("tEmitterParams.eType"),
                    "type_name": EMITTER_TYPE_NAMES.get(_value(record.get("tEmitterParams.eType"))),
                    "sub_object_hash": record.get("tEmitterParams.dwSubObjectHash"), "shapes": shapes},
        "events": len(events),
        "actor": _kept_link(record.get("snoActor")), "physics": _kept_link(record.get("snoPhysics")),
        "duration_scalar": {"function": _value(record.get("tSystemDurationScalar.nScalarFunction")),
                            "at_zero": record.get("tSystemDurationScalar.flScalarLerpZero"),
                            "at_one": record.get("tSystemDurationScalar.flScalarLerpOne")},
        "kept": {leaf: record[leaf] for leaf in KEPT if leaf in record},
    }
    if not (isinstance(kind, int) and 0 <= kind <= MAX_KIND):
        unknown["kind"] = kind  # PA10.6: 0-10 are handled by the engine (a plain integer, no names exist)
    if record.get("dwMaxSystems"):
        unknown["max_systems"] = record["dwMaxSystems"]

    # --- material (PA6, PA8) ---
    shader = _kept_link(record.get(MATERIAL + "snoShaderMap"))
    if build == "ps3" and shader is None and PS3_SHADER_MAP_WORD in unnamed:
        word = unnamed.pop(PS3_SHADER_MAP_WORD)
        shader = _link(GROUP_SHADER_MAP, word if word != NONE_WORD else None)
    shader_name = None
    if isinstance(shader, dict) and names:
        shader_name = names.get((GROUP_SHADER_MAP, shader["handle"] & 0xFFFFFFFF))
    material = {"shader_map": shader, "shader_map_name": shader_name, **blend_tokens(shader_name),
                "sort_priority": record.get(MATERIAL + "mat.nSortPri")}
    stored_mat = {}
    for colour in MAT_COLOURS:
        parts = [record.get(f"{MATERIAL}mat.rgbaval{colour}.{c}") for c in "rgba"]
        if any(p is not None for p in parts):
            stored_mat[colour.lower()] = parts
    if MATERIAL + "mat.flPower" in record:
        stored_mat["power"] = record[MATERIAL + "mat.flPower"]
    material["mat"] = stored_mat
    add_link("material.shader_map", shader)
    if build == "ps3":
        words = {k: unnamed.pop(k) for k in PS3_MATERIAL_WORDS if k in unnamed}
        if len(words) == len(PS3_MATERIAL_WORDS) and not stored_mat:
            material["mat"] = _ps3_material(words)
        elif words:
            unknown["ps3_material_words"] = words

    # --- textures and the flipbook (PA7) ---
    textures = []
    for i, entry in enumerate(record.get(MATERIAL + "ptMatTexList") or []):
        slot = entry.get("eShaderTex")
        block = entry.get("tMatTex.pTexAnimCompParams")
        raw = bytes(block) if isinstance(block, list) else bytes.fromhex(block["bytes"]) if isinstance(block, dict) \
            else b""
        words = texture_block(raw, order)
        texture = {"slot": _value(slot), "slot_name": slot.get("name") if isinstance(slot, dict) else None,
                   "texture": entry.get("tMatTex.snoTex"), **{k: v for k, v in words.items() if k != "bytes"}}
        texture["block_bytes"] = words["bytes"]
        textures.append(texture)
        add_link(f"textures[{i}].texture", entry.get("tMatTex.snoTex"))

    # --- quads (PA7) ---
    quads = [{**{short: q.get(name) for short, name in QUAD_FIELDS}, **{name: q.get(name) for _, name in QUAD_FIELDS}}
             for q in record.get("ptParticleQuadStructure") or [] if isinstance(q, dict)]

    # --- curves (PA2) ---
    curves = {}
    curve_words = {}

    def take(leaf_curves: list, spec) -> None:
        key, axis, unit, node_kind = spec
        if not leaf_curves:
            return
        curves[key] = _curve(leaf_curves[0], axis, unit, node_kind, build, order)
        curves[key]["official"] = OFFICIAL_CURVE_NAMES.get(key)
        odd = _curve_words(leaf_curves[0], build)
        if odd:
            curve_words[key] = odd
        if len(leaf_curves) > 1:
            unknown.setdefault("extra_curves", {})[key] = len(leaf_curves) - 1

    for leaf, spec in CURVES.items():
        if build == "ps3" and leaf in PS3_RENAMED:
            take(curves_in[leaf], EXTENDED_CURVES[PS3_RENAMED[leaf]])
            continue
        take(curves_in[leaf], spec)
    if build == "ps3":
        for slot, leaf in PS3_SLOTS.items():
            entries = record.get(slot)
            if isinstance(entries, list) and entries and isinstance(entries[0], dict):
                spec = EXTENDED_CURVES[leaf]
                curves[spec[0]] = _curve(_ps3_slot_curve(entries[0], spec[3], order), *spec[1:], build, order)
                curves[spec[0]]["official"] = OFFICIAL_CURVE_NAMES.get(spec[0])
                if len(entries) > 1:
                    unknown.setdefault("extra_curves", {})[spec[0]] = len(entries) - 1
    extended = record.get(EXTENDED)
    if isinstance(extended, list) and extended and isinstance(extended[0], dict):
        for leaf, spec in EXTENDED_CURVES.items():
            take(_curve_list(extended[0].get(leaf), build), spec)
        if len(extended) > 1:
            unknown["extended_entries"] = len(extended)
    if curve_words:
        unknown["curve_words"] = curve_words

    # --- links: every link the generic decoder lists (PA9) ---
    named_paths = {("record", "snoActor"): "fields.actor", ("record", "snoPhysics"): "fields.physics"}
    for path, group, handle in found.links:
        path = tuple(path)
        if path == ("record", MATERIAL + "snoShaderMap") or (
                len(path) == 4 and path[1] == MATERIAL + "ptMatTexList" and path[3] == "tMatTex.snoTex"):
            continue  # listed above with the material and its textures
        where = named_paths.get(path)
        if where is None:
            where = "".join(f"[{p}]" if isinstance(p, int) else (f".{p}" if k else p)
                            for k, p in enumerate(path[1:]))
            where = where.replace("ptMsgTriggeredEvents", "events", 1)
        add_link(where, _link(group, handle))

    # --- what is left UNKNOWN ---
    count_word = EVENT_COUNT_WORDS.get(build)
    if count_word in unnamed and unnamed[count_word] == len(events):
        del unnamed[count_word]  # PA4: always the number of events
    for key in [k for k in unnamed if not unnamed[k]]:
        del unnamed[key]
    if unnamed:
        unknown["unnamed"] = unnamed
    anon = {k: v for k, v in record.items() if k.startswith("slot@") and v and k not in PS3_SLOTS}
    if anon:
        unknown["ps3_slots"] = anon

    document = {"handle": doc["header"]["handle"], "build": build, "kind": kind, "kind_name": KIND_NAMES.get(kind),
                "fields": fields, "material": material, "textures": textures, "quads": quads, "curves": curves,
                "events": events, "links": links, "unknown": unknown}
    return _plain(document)
