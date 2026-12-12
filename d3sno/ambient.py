"""Ambient sound files (``.ams``, group 5) as an ambient sound view (stage 40).

An ``.ams`` file is one ``AmbientSoundDefinition``: the sound of a place. It loops a background sound, plays two
random sounds at random times and distances around the listener, and may play one sound at a fixed interval.
Worlds and scenes name their ambience (``snoAmbient``), and ambient sound markers (``MARKERTYPE_AMBIENTSOUND``)
place one in a scene. Bit 0 of the flags makes volume and pitch follow the speed of a joint.

The file is 112 bytes on every build (versions 21 PS3, 22 Switch); the definition starts at 0x10.

====== ===================================== ======================================================
0x1C   dwFlags                               bit 0 ``AMBIENTSOUND_CONTROLLED_BY_JOINT_VELOCITY_BIT``
0x20   snoBackground                         looped sound (group 40)
0x24   tRandomSounds[0], [1] (20 bytes each) sound, radius min and random extra (world units), period
                                             min and random extra (ticks)
0x4C   snoFixedIntervalSound                 sound played every interval
0x50   dwIntervalOffset, dwIntervalLength    ticks: first play, then the interval
0x58   dwConstraintHash                      0 in most files; a hash of a name not known here
0x5C   flVolumeJointVelMin, +Delta           volume from the joint's speed (bit 0 only)
0x64   flPitchJointVelMin, +Delta            pitch from the joint's speed (bit 0 only)
0x6C   flPitchSemitones                      pitch shift in semitones
====== ===================================== ======================================================

``read_ambient`` gives the document the export writes as ``data/ambient/<handle>.json``, beside the generic
``data/ams/<handle>.json``; ``write_ambient`` builds the file from that document alone.
"""

from __future__ import annotations

from .binary import ByteView, FormatError, build_order
from .music import (GROUP_SOUND, Out, check_build, flags_of, flags_view, header_view, link_handle, put_header,
                    sno_link, ticks, ticks_of)
from .sno import parse_header, resolve_build

__all__ = ["read_ambient", "write_ambient", "FORMAT", "FORMAT_VERSION", "FILE_SIZE", "FLAG_BITS"]

FORMAT = "d3sno-ambient-sound"
FORMAT_VERSION = 1
FILE_SIZE = 0x70
FLAG_BITS = {0: "AMBIENTSOUND_CONTROLLED_BY_JOINT_VELOCITY_BIT"}
_FLAGS, _BACKGROUND, _RANDOM, _FIXED, _INTERVAL, _CONSTRAINT, _JOINT, _SEMITONES = (
    0x1C, 0x20, 0x24, 0x4C, 0x50, 0x58, 0x5C, 0x6C)


def _plain(value):
    from .export import plain

    return plain(value)


def read_ambient(data: bytes, build: str | None = None, names=None) -> dict:
    """The ambient sound view of one ``.ams`` file. ``names`` (optional) maps ``(group, handle)`` to a name and
    gives each link its path."""
    header = parse_header(data, build)
    resolved = resolve_build("ams", header, build)
    if len(data) != FILE_SIZE:
        raise FormatError(f".ams of {len(data)} bytes, expected {FILE_SIZE}", 0)
    view = ByteView(data, build_order(resolved))
    random_sounds = []
    for k in range(2):
        at = _RANDOM + 20 * k
        sound = view.i32(at)
        radius_min, radius_delta = view.f32s(at + 4, 2)
        period_min, period_delta = view.unpack("ii", at + 12)
        random_sounds.append({"sound": sno_link(GROUP_SOUND, sound, names),
                              "radius": {"min": _plain(radius_min), "random": _plain(radius_delta)},
                              "period": {"min": ticks(period_min), "random": ticks(period_delta)}})
    background = sno_link(GROUP_SOUND, view.i32(_BACKGROUND), names)
    fixed = sno_link(GROUP_SOUND, view.i32(_FIXED), names)
    offset, length = view.unpack("ii", _INTERVAL)
    volume_min, volume_delta, pitch_min, pitch_delta = view.f32s(_JOINT, 4)
    links = [{"at": "background", **background}] if background else []
    links += [{"at": f"random_sounds[{k}].sound", **r["sound"]} for k, r in enumerate(random_sounds) if r["sound"]]
    if fixed:
        links.append({"at": "fixed_interval.sound", **fixed})
    return {
        "format": FORMAT, "version": FORMAT_VERSION, "build": resolved, "handle": header.handle,
        "header": header_view(header),
        "flags": flags_view(view.u32(_FLAGS), FLAG_BITS),
        "background": background,
        "random_sounds": random_sounds,
        "fixed_interval": {"sound": fixed, "offset": ticks(offset), "length": ticks(length)},
        "constraint_hash": view.u32(_CONSTRAINT),
        "joint_velocity": {"volume": {"min": _plain(volume_min), "random": _plain(volume_delta)},
                           "pitch": {"min": _plain(pitch_min), "random": _plain(pitch_delta)}},
        "pitch_semitones": _plain(view.f32(_SEMITONES)),
        "links": links,
    }


def write_ambient(document: dict) -> bytes:
    """The ``.ams`` file of an ambient sound view. ``links``, paths and seconds are derived; seconds changed on
    their own are taken."""
    build = check_build(document)
    out = Out(FILE_SIZE, build_order(build))
    put_header(out.data, document, out.order)
    out.put("I", _FLAGS, flags_of(document["flags"], FLAG_BITS))
    out.i32(_BACKGROUND, link_handle(document["background"], "background"))
    sounds = document["random_sounds"]
    if len(sounds) != 2:
        raise FormatError(f"random_sounds: {len(sounds)} given, an ambient sound has 2")
    for k, sound in enumerate(sounds):
        at = _RANDOM + 20 * k
        out.i32(at, link_handle(sound["sound"], f"random_sounds[{k}].sound"))
        out.f32(at + 4, sound["radius"]["min"])
        out.f32(at + 8, sound["radius"]["random"])
        out.i32(at + 12, ticks_of(sound["period"]["min"]))
        out.i32(at + 16, ticks_of(sound["period"]["random"]))
    fixed = document["fixed_interval"]
    out.i32(_FIXED, link_handle(fixed["sound"], "fixed_interval.sound"))
    out.i32(_INTERVAL, ticks_of(fixed["offset"]))
    out.i32(_INTERVAL + 4, ticks_of(fixed["length"]))
    out.i32(_CONSTRAINT, document["constraint_hash"])
    joint = document["joint_velocity"]
    for i, value in enumerate((joint["volume"]["min"], joint["volume"]["random"], joint["pitch"]["min"],
                               joint["pitch"]["random"])):
        out.f32(_JOINT + 4 * i, value)
    out.f32(_SEMITONES, document["pitch_semitones"])
    return bytes(out.data)
