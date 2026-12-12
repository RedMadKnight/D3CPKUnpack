"""Reverb files (``.rev``, group 60) as a reverb view (stage 40).

A ``.rev`` file is one ``ReverbDefinition``: the echo of a place. Worlds and scenes name their reverb
(``snoReverb``). Its ``tParams`` are the reverb properties of the sound library: the field names are those of
the usual environmental reverb property set, and the d3sno DSP table names the same values for the game's
``sfx_reverb`` effect (``dsp_params.tsv``). Levels are stored as whole hundredths of a decibel (millibels:
-641 is -6.41 dB, 0 is no change, -10000 is silence); the view gives them in both units.

The definition starts at 0x10. Offsets are the same on every build; Switch (version 17) and Xbox 360 files are
120 bytes and end with a padding word, PS3 files (14) are 116 bytes and have none.

====== ========================= =================================================================
0x1C   dwEnvironment             environment preset number (0 or 17 in the files)
0x20   flEnvironmentSize         room size in metres
0x24   flEnvironmentDiffusion    0 to 1
0x28   nRoom, nRoomHF, nRoomLF   room level, and its high and low frequency part (millibels)
0x34   flDecayTime               seconds
0x38   flDecayHFRatio, LFRatio   decay time ratios of high and low frequencies
0x40   nReflections              early reflections level (millibels)
0x44   flReflectionsDelay        seconds
0x48   nReverb                   late reverb level (millibels)
0x4C   flReverbDelay             seconds
0x50   flEchoTime, flEchoDepth   seconds, 0 to 1
0x58   flModulationTime, Depth   seconds, 0 to 1
0x60   flAirAbsorptionHF         millibels per metre
0x64   flHFReference, LF         hertz
0x6C   flRoomRolloffFactor
0x70   dwFlags                   ``REVERB_FLAGS_*``: which values scale with the environment size
0x74   dwPad                     (not PS3) 0 in every file
====== ========================= =================================================================

``read_reverb`` gives the document the export writes as ``data/reverb/<handle>.json``, beside the generic
``data/rev/<handle>.json``; ``write_reverb`` builds the file from that document alone.
"""

from __future__ import annotations

import math

from .binary import ByteView, FormatError, build_order
from .music import Out, check_build, flags_of, flags_view, header_view, put_header
from .sno import parse_header, resolve_build

__all__ = ["read_reverb", "write_reverb", "FORMAT", "FORMAT_VERSION", "FILE_SIZE", "FLAG_BITS", "FIELDS"]

FORMAT = "d3sno-reverb"
FORMAT_VERSION = 1
FILE_SIZE = {"switch": 0x78, "x360": 0x78, "ps3": 0x74}
FLAG_BITS = {0: "REVERB_FLAGS_DECAYTIMESCALE", 1: "REVERB_FLAGS_REFLECTIONSSCALE",
             2: "REVERB_FLAGS_REFLECTIONSDELAYSCALE", 3: "REVERB_FLAGS_REVERBSCALE",
             4: "REVERB_FLAGS_REVERBDELAYSCALE", 5: "REVERB_FLAGS_DECAYHFLIMIT", 6: "REVERB_FLAGS_ECHOTIMESCALE",
             7: "REVERB_FLAGS_MODULATIONTIMESCALE"}
# view key -> (file offset, kind): "int" a plain number, "mb" a level in millibels, "f" a float, "s" seconds,
# "mbf" a float in millibels, "hz" a frequency
FIELDS = {
    "environment": (0x1C, "int"),
    "environment_size": (0x20, "f"),
    "environment_diffusion": (0x24, "f"),
    "room": (0x28, "mb"),
    "room_hf": (0x2C, "mb"),
    "room_lf": (0x30, "mb"),
    "decay_time": (0x34, "s"),
    "decay_hf_ratio": (0x38, "f"),
    "decay_lf_ratio": (0x3C, "f"),
    "reflections": (0x40, "mb"),
    "reflections_delay": (0x44, "s"),
    "reverb": (0x48, "mb"),
    "reverb_delay": (0x4C, "s"),
    "echo_time": (0x50, "s"),
    "echo_depth": (0x54, "f"),
    "modulation_time": (0x58, "s"),
    "modulation_depth": (0x5C, "f"),
    "air_absorption_hf": (0x60, "mbf"),
    "hf_reference": (0x64, "hz"),
    "lf_reference": (0x68, "hz"),
    "room_rolloff_factor": (0x6C, "f"),
}
_FLAGS, _PAD = 0x70, 0x74
_UNIT = {"s": "seconds", "hz": "hz"}


def _plain(value):
    from .export import plain

    return plain(value)


def _level(value) -> dict:
    db = value / 100 if isinstance(value, (int, float)) and math.isfinite(value) else None
    return {"mb": _plain(value), "db": None if db is None else _plain(db)}


def _level_of(value, what: str):
    """The millibels of a level view; ``db`` wins when only it was changed."""
    if not isinstance(value, dict):
        return value
    mb, db = value["mb"], value.get("db")
    if isinstance(mb, (int, float)) and isinstance(db, (int, float)) and not isinstance(db, bool) \
            and abs(db - mb / 100) > 1e-6:
        return db * 100
    return mb


def read_reverb(data: bytes, build: str | None = None) -> dict:
    """The reverb view of one ``.rev`` file."""
    header = parse_header(data, build)
    resolved = resolve_build("rev", header, build)
    if len(data) != FILE_SIZE[resolved]:
        raise FormatError(f".rev of {len(data)} bytes, expected {FILE_SIZE[resolved]}", 0)
    view = ByteView(data, build_order(resolved))
    params = {}
    for key, (offset, kind) in FIELDS.items():
        if kind in ("int", "mb"):
            value = view.i32(offset, key)
            params[key] = _level(value) if kind == "mb" else value
        else:
            value = view.f32(offset, key)
            params[key] = _level(value) if kind == "mbf" else {_UNIT[kind]: _plain(value)} if kind in _UNIT \
                else _plain(value)
    document = {"format": FORMAT, "version": FORMAT_VERSION, "build": resolved, "handle": header.handle,
                "header": header_view(header), **params, "flags": flags_view(view.u32(_FLAGS), FLAG_BITS)}
    if resolved != "ps3":
        document["pad"] = view.u32(_PAD)
    return document


def write_reverb(document: dict) -> bytes:
    """The ``.rev`` file of a reverb view; decibels changed on their own are taken."""
    build = check_build(document)
    out = Out(FILE_SIZE[build], build_order(build))
    put_header(out.data, document, out.order)
    for key, (offset, kind) in FIELDS.items():
        value = document[key]
        if kind == "int":
            out.i32(offset, value)
        elif kind == "mb":
            out.i32(offset, round(_level_of(value, key)))
        elif kind == "mbf":
            out.f32(offset, _level_of(value, key))
        elif kind in _UNIT:
            out.f32(offset, value[_UNIT[kind]] if isinstance(value, dict) else value)
        else:
            out.f32(offset, value)
    out.put("I", _FLAGS, flags_of(document["flags"], FLAG_BITS))
    if build != "ps3":
        out.put("I", _PAD, document.get("pad", 0))
    return bytes(out.data)
