"""Ropes (``.rop``, group 32) as a rope view (stage 39).

A rope is a ribbon of knots hung between two points (a chain, a beam, a tether). The file gives its flags
(``ROPEDEF_*``: weight at the end, constrain to the hardpoint's orientation, delete at the animation's end ...),
width, knots per foot, mass (stored as the authored weight / 32.2) and its taper, texture repeat count, stiffness,
material (shader map, colours, power, sort priority and textures), physics, duration and outro in ticks, nineteen
curves (colour, alpha and width over time and over length, the motion of the source and destination points, jitter
amplitude and rate, separation, x and y amplitude over length, frequency and phase speed over time), and the
message-triggered events it fires (the trigger event of ``effect_group``).

A curve whose name ends in "over time" (and alpha, ``pathAlpha``) runs over the rope's life (node time 0..1 of
the duration), one ending in "over length" along the rope; the other curves name neither (axis ``unknown``).

The names are those of ``data/f62_layouts.tsv``. PS3 (an older revision) stores the material as the trail's PS3
material (``trail``): the table leaves its shader map, colours and power unnamed, and the view reads them from
those words (record 0x30: shader map; per colour four bytes R, G, B, A and a float intensity, given as ``stored``
beside the floats r, g, b = byte / 255 * intensity and a = byte / 255; 0x54: power) and a texture entry's texture
from its word 0x14. What the table does not place stays in ``raw``. ``read_rope`` gives the document the export writes as
``data/rope/<handle>.json`` beside the generic ``data/rop/<handle>.json``; ``write_rope`` builds the file from it
alone (``fx_view``).
"""

from __future__ import annotations

from . import fx_view as V
from .effect_group import event_spec, record_header_spec
from .fx_view import Curve, Field, Hook, Items

__all__ = ["read_rope", "write_rope", "FORMAT", "FORMAT_VERSION", "SPEC", "CURVES"]

FORMAT = "d3sno-rope"
FORMAT_VERSION = 1
# view path, leaf, axis, unit of a number node
CURVES = (
    (("colour", "over_time"), "pathColorOverTime", "life", "rgba"),
    (("colour", "over_length"), "pathColorOverLength", "length", "rgba"),
    (("alpha", "over_time"), "pathAlpha", "life", "fraction"),
    (("alpha", "over_length"), "pathAlphaOverLength", "length", "fraction"),
    (("width", "over_time"), "pathWidthOverTime", "life", "number"),
    (("width", "over_length"), "pathWidthOverLength", "length", "number"),
    (("source_motion", "world_up"), "pathSourcePointWorldUpMotion", "unknown", "number"),
    (("source_motion", "along_rope"), "pathSourcePointAlongRopeMotion", "unknown", "number"),
    (("source_motion", "perpendicular"), "pathSourcePointPerpendicularMotion", "unknown", "number"),
    (("dest_motion", "world_up"), "pathDestPointWorldUpMotion", "unknown", "number"),
    (("dest_motion", "along_rope"), "pathDestPointAlongRopeMotion", "unknown", "number"),
    (("dest_motion", "perpendicular"), "pathDestPointPerpendicularMotion", "unknown", "number"),
    (("jitter", "amplitude"), "pathJitterAmplitude", "unknown", "vector"),
    (("jitter", "rate"), "pathJitterRate", "unknown", "number"),
    (("separation",), "pathSeparation", "unknown", "number"),
    (("amplitude_over_length", "x"), "pathXAmpOverLength", "length", "number"),
    (("amplitude_over_length", "y"), "pathYAmpOverLength", "length", "number"),
    (("frequency_over_time",), "pathFreqOverTime", "life", "number"),
    (("phase_speed_over_time",), "pathPhaseSpeedOverTime", "life", "number"),
)
_COLOURS = (("ambient", "Ambient"), ("diffuse", "Diffuse"), ("specular", "Specular"), ("emissive", "Emissive"))
# PS3: the material's words the table leaves unnamed, laid out as the trail's PS3 material (``trail``): shader map,
# then per colour four bytes R, G, B, A and a float intensity, then the power; a texture entry's texture at +0x14
PS3_MATERIAL = 0x30
PS3_TEXTURE = 0x14


def _word_key(offset: int) -> str:
    return f"0x{offset:04X}"


def _take_words(rest: dict, offsets) -> list | None:
    """The unnamed words at ``offsets`` (absent: 0), taken out of ``rest``; None when an offset is not unnamed."""
    unnamed = dict(rest.get("unnamed") or {})
    words = [unnamed.pop(_word_key(o), 0) for o in offsets]
    if unnamed:
        rest["unnamed"] = unnamed
    else:
        rest.pop("unnamed", None)
    return words


def _put_words(record: dict, words: dict) -> None:
    record["unnamed"] = {**(record.get("unnamed") or {}), **{_word_key(o): w & 0xFFFFFFFF for o, w in words.items()}}


def _signed(word: int) -> int:
    return word - (1 << 32) if word >= 1 << 31 else word


def _float_of(word: int):
    from .export import plain
    from .binary import fstruct

    return plain(fstruct.unpack("<f", fstruct.pack("<I", word))[0])


def _bits_of(value) -> int:
    from .particle import _float_bits

    return _float_bits(value, "<")


def _ps3_only(read, write):
    def guarded_read(ctx, rest, table):
        return read(ctx, rest, table) if ctx.build == "ps3" else V.MISSING

    def guarded_write(ctx, value, record, table):
        if ctx.build == "ps3":
            write(ctx, value, record, table)

    return guarded_read, guarded_write


def _read_shader(ctx, rest, table):
    return V.link_json(36, _signed(_take_words(rest, [PS3_MATERIAL])[0]), ctx.names)


def _write_shader(ctx, value, record, table):
    _put_words(record, {PS3_MATERIAL: -1 if value is None else value["handle"]})


def _read_colours(ctx, rest, table):
    from .export import plain

    out = {}
    for k, (key, _) in enumerate(_COLOURS):
        at = PS3_MATERIAL + 4 + 8 * k
        packed, bits = _take_words(rest, [at, at + 4])
        rgba = list(packed.to_bytes(4, "big"))  # the four bytes in file order
        intensity = _float_of(bits)
        scale = intensity if isinstance(intensity, (int, float)) else 0.0
        out[key] = {"rgba": [plain(c / 255 * scale) for c in rgba[:3]] + [plain(rgba[3] / 255)],
                    "stored": {"bytes": rgba, "intensity": intensity}}
    return out


def _write_colours(ctx, value, record, table):
    words = {}
    for k, (key, _) in enumerate(_COLOURS):
        at = PS3_MATERIAL + 4 + 8 * k
        stored = value[key]["stored"]
        words[at] = int.from_bytes(bytes(stored["bytes"]), "big")
        words[at + 4] = _bits_of(stored["intensity"])
    _put_words(record, words)


def _read_power(ctx, rest, table):
    return _float_of(_take_words(rest, [PS3_MATERIAL + 36])[0])


def _write_power(ctx, value, record, table):
    _put_words(record, {PS3_MATERIAL + 36: _bits_of(value)})


def _read_texture(ctx, rest, table):
    return V.link_json(44, _signed(_take_words(rest, [PS3_TEXTURE])[0]), ctx.names)


def _write_texture(ctx, value, record, table):
    _put_words(record, {PS3_TEXTURE: -1 if value is None else value["handle"]})

TEXTURE_SPEC = (
    Field(("slot",), "eShaderTex", "shader_tex"),
    Field(("padding",), "dwPad"),
    Field(("texture",), "tMatTex.snoTex"),
    Field(("animation_bytes",), "tMatTex.pTexAnimCompParams"),
    Field(("texture_padding",), "tMatTex.dwPad"),
    Hook(("texture",), *_ps3_only(_read_texture, _write_texture)),
)

EVENT_SPEC = (
    Field(("msg_key",), "dwMsgKey"),
    *(Field(("event",) + f.path, f.leaf, f.kind) if isinstance(f, Field) else Hook(("event",) + f.path, f.read, f.write)
      for f in event_spec("tTriggerEvent.")),
)

SPEC = (
    *record_header_spec(),
    Field(("flags",), "dwRopeFlags"),
    Field(("width",), "nWidth"),
    Field(("knots_per_foot",), "flKnotsPerFoot"),
    Field(("mass", "start"), "flMass"),
    Field(("mass", "taper_factor"), "flMassTaperFactor"),
    Field(("mass", "end"), "flMassEnd"),
    Field(("texture_repeat_count",), "fTextureRepeatCount"),
    Field(("stiffness",), "flStiffness"),
    Field(("material", "shader_map"), "tUberMaterial.snoShaderMap"),
    *(Field(("material", "colours", key, "rgba", k), f"tUberMaterial.mat.rgbaval{leaf}.{c}")
      for key, leaf in _COLOURS for k, c in enumerate("rgba")),
    Field(("material", "power"), "tUberMaterial.mat.flPower"),
    Field(("material", "sort_priority"), "tUberMaterial.mat.nSortPri"),
    Items(("material", "textures"), "tUberMaterial.ptMatTexList", TEXTURE_SPEC),
    Field(("material", "texture_sort_hash"), "tUberMaterial.dwMatTexSortHash"),
    Hook(("material", "shader_map"), *_ps3_only(_read_shader, _write_shader)),
    Hook(("material", "colours"), *_ps3_only(_read_colours, _write_colours)),
    Hook(("material", "power"), *_ps3_only(_read_power, _write_power)),
    Field(("physics",), "snoPhysics"),
    Field(("duration", "min"), "tSystemDuration"),
    Field(("duration", "delta"), "tSystemDurationDelta"),
    Field(("outro", "min"), "tOutroDuration"),
    Field(("outro", "delta"), "tOutroDurationDelta"),
    *(Curve(("curves",) + path, leaf, axis, unit, "duration.min") for path, leaf, axis, unit in CURVES),
    Field(("jitter_approach_speed",), "flJitterApproachSpeed"),
    Field(("expected_length",), "flExpectedLength"),
    Items(("events",), "ptMsgTriggeredEvents", EVENT_SPEC),
)


def read_rope(data: bytes, build: str | None = None, names=None) -> dict:
    """The rope view of one ``.rop`` file (``names``: see ``effect_group.read_effect_group``)."""
    return V.read_view(data, "rop", build, SPEC, FORMAT, FORMAT_VERSION, names)


def write_rope(view: dict) -> bytes:
    """The ``.rop`` file of a rope view (edited or not), from the view alone."""
    return V.write_view(view, "rop", SPEC, FORMAT)
