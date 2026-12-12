"""Music files (``.mus``, group 62) as a music view (stage 40).

A ``.mus`` file is one ``MusicDefinition``: a playlist of pieces cut from sound banks, played in order or
shuffled, with a pause between pieces and up to two random sounds laid over them. Worlds and scenes name their
music (``snoMusic``), and the ``TRIGGEREDEVENTTYPE_MUSIC`` event starts one.

The definition starts at 0x10; pair offsets count from there. Switch (version 22) and Xbox 360 have the same
offsets; PS3 (19) has no 8-byte slot after the playlist count and a 60-byte playlist entry.

====== ====== ===================================== =================================================
Switch PS3    field                                 meaning
====== ====== ===================================== =================================================
0x1C   0x1C   dwFlags                               bits ``MUSIC_LOOPS_BIT``, ``MUSIC_SHUFFLE_BIT``,
                                                    ``MUSIC_DONT_DUCK_BIT``
0x20   0x20   flGlobalVolumeDB                      decibels (0 is full volume)
0x24   0x24   dwDelayBetweenEntriesMin, +Delta      ticks between two pieces, and a random extra
0x2C   0x2C   playlist pair                         entries from 0x60 (PS3 0x5C)
0x34   0x34   playlist count
0x38   ..     8 bytes (``ptPlaylistEntries``)       0 in every file; kept under ``unknown``
0x40   0x3C   tRandomSounds[0], [1] (16 bytes each) sound (group 40), period min and random extra,
                                                    offset; all ticks
====== ====== ===================================== =================================================

A playlist entry (76 bytes; PS3 60, up to the fade-out shape):

====== ========================= =================================================================
0x00   snoSoundBank              the sound bank (group 41) that holds the piece
0x04   dwSampleHash              the piece's sample in that bank (``sound.SoundBank.find``)
0x08   flVolumeDB                decibels
0x0C   dwStartPosMin, +Delta     where play starts, and a random extra, in samples
0x14   dwEndPos                  where it ends, in samples
0x18   dwLoopCount, Start, End   loops and the looped span
0x24   dwFadeInOffset, Time      fade-in: offset and length, read as ticks (the tables say INT; the values
                                 are 0 to 360, most often 120)
0x2C   dwFadeOutOffset, Time     fade-out, the same
0x34   eFadeInShape, OutShape    ``FADE_SHAPE_LINEAR``, ``_LOGARITHMIC``, ``_S_CURVE``
0x3C   flFadeInAccel, OutAccel   (not PS3)
0x44   nSampleIndex              (not PS3) 0 in every file
0x48   snoValidatedSoundBank     (not PS3) 0 in every file (0 is no link here)
====== ========================= =================================================================

Positions are counted in samples: most start positions are multiples of 2,205 (0.05 s at 44.1 kHz), but the
rate is the sample's own, so they are not turned into seconds.

``read_music`` gives the document the export writes as ``data/music/<handle>.json``, beside the generic
``data/mus/<handle>.json``. ``write_music`` builds the file from that document alone. The helpers below
(links by path, ticks and seconds, decibels and gain, the file header) are shared by ``ambient`` and ``reverb``.
"""

from __future__ import annotations

import math
import struct

from .binary import ByteView, FormatError, build_order, fstruct
from .sno import SNO_SIGNATURE, group_by_id, parse_header, resolve_build

__all__ = ["read_music", "write_music", "FORMAT", "FORMAT_VERSION", "TICKS_PER_SECOND", "FLAG_BITS", "FADE_SHAPES",
           "LAYOUT", "sno_link", "link_handle", "ticks", "ticks_of", "decibels", "db_of", "flags_view",
           "flags_of"]

FORMAT = "d3sno-music"
FORMAT_VERSION = 1
TICKS_PER_SECOND = 60
FLAG_BITS = {0: "MUSIC_LOOPS_BIT", 1: "MUSIC_SHUFFLE_BIT", 2: "MUSIC_DONT_DUCK_BIT"}
FADE_SHAPES = {0: "FADE_SHAPE_LINEAR", 1: "FADE_SHAPE_LOGARITHMIC", 2: "FADE_SHAPE_S_CURVE"}
GROUP_SOUND, GROUP_SOUND_BANK = 40, 41
# File offsets per build: random sounds, first playlist entry, entry size, and the unnamed words.
LAYOUT = {
    "switch": dict(random=0x40, entries=0x60, entry=76, unknown=(0x38, 0x3C)),
    "ps3": dict(random=0x3C, entries=0x5C, entry=60, unknown=(0x38,)),
}
LAYOUT["x360"] = LAYOUT["switch"]
_FLAGS, _VOLUME, _DELAY, _PAIR, _COUNT = 0x1C, 0x20, 0x24, 0x2C, 0x34
_TOLERANCE = 1e-5  # a derived value (seconds, gain, decibels) further than this from the stored one was edited


# --- shared helpers -----------------------------------------------------------------------------------------

def _plain(value):
    from .export import plain

    return plain(value)


def sno_link(group: int, handle: int, names=None, none: int = -1) -> dict | None:
    """``{"group", "handle", "path"}`` of a link (``path`` is ``Group\\Name.ext`` when ``names`` holds the
    handle, else null); None for the value that means no link (``none``: -1, or 0 for a few fields)."""
    if handle == none:
        return None
    kind = group_by_id(group)
    name = names.get((group, handle & 0xFFFFFFFF)) if names else None
    return {"group": kind.extension, "handle": handle,
            "path": f"{kind.name}\\{name}.{kind.extension}" if name else None}


def link_handle(link, what: str = "link", none: int = -1) -> int:
    """The handle a link stands for: ``none`` for null; a link may also be a bare number."""
    if link is None:
        return none
    if isinstance(link, dict):
        link = link.get("handle")
    if isinstance(link, bool) or not isinstance(link, int):
        raise FormatError(f"{what}: {link!r} is not a link")
    return link


def ticks(value: int) -> dict:
    return {"ticks": value, "seconds": _plain(value / TICKS_PER_SECOND)}


def ticks_of(value, what: str = "time") -> int:
    """The ticks of a ``ticks`` view; ``seconds`` wins when only it was changed."""
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    count = value["ticks"]
    seconds = value.get("seconds")
    if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) \
            and abs(seconds - count / TICKS_PER_SECOND) > _TOLERANCE:
        return round(seconds * TICKS_PER_SECOND)
    return count


def decibels(db) -> dict:
    """A stored decibel value with the gain (0 to 1 below 0 dB) it gives."""
    try:
        gain = _plain(10 ** (db / 20)) if math.isfinite(db) else None
    except OverflowError:
        gain = None
    return {"db": _plain(db), "gain": gain}


def db_of(value):
    """The decibels of a ``decibels`` view; ``gain`` wins when only it was changed."""
    if not isinstance(value, dict):
        return value
    db, gain = value["db"], value.get("gain")
    if isinstance(db, (int, float)) and isinstance(gain, (int, float)) and gain > 0 \
            and abs(gain - 10 ** (db / 20)) > _TOLERANCE * max(gain, 1e-12):
        return 20 * math.log10(gain)
    return db


def flags_view(value: int, names: dict) -> dict:
    bits = [b for b in range(32) if value >> b & 1]
    out = {"value": value, "names": [names[b] for b in bits if b in names]}
    unknown = [b for b in bits if b not in names]
    if unknown:
        out["unknown_bits"] = unknown
    return out


def flags_of(value, names: dict) -> int:
    """The word of a flags view: its ``names`` and ``unknown_bits`` when given (they win over ``value``), else
    ``value``."""
    if isinstance(value, int):
        return value
    if "names" not in value:
        return value["value"]
    by_name = {n: b for b, n in names.items()}
    word = 0
    for name in value["names"]:
        if name not in by_name:
            raise FormatError(f"unknown flag name {name!r}")
        word |= 1 << by_name[name]
    for bit in value.get("unknown_bits", ()):
        word |= 1 << bit
    return word


def header_view(header) -> dict:
    return {"version": header.version, "revision": header.revision, "source_hash": header.source_hash,
            "lock_count": header.runtime_1, "flags": header.runtime_2}


def put_header(out: bytearray, view: dict, order: str) -> None:
    """The file header (0x00) and the definition's own header (0x10) of a view."""
    head = view["header"]
    struct.pack_into(order + "4I3I", out, 0, SNO_SIGNATURE, head["version"], head["revision"], head["source_hash"],
                     view["handle"] & 0xFFFFFFFF, head.get("lock_count", 0), head.get("flags", 0))


class Out:
    """A file being written: values at file offsets, floats by their text when not finite."""

    def __init__(self, size: int, order: str) -> None:
        self.data = bytearray(size)
        self.order = order

    def put(self, fmt: str, offset: int, *values) -> None:
        if offset < 0 or offset + struct.calcsize(self.order + fmt) > len(self.data):
            raise FormatError(f"write of {fmt} at 0x{offset:X} past the end", offset)
        struct.pack_into(self.order + fmt, self.data, offset, *values)

    def f32(self, offset: int, value) -> None:
        from .export import float_text_bits

        if isinstance(value, str):
            self.put("I", offset, float_text_bits(value))
        else:
            self.put("4s", offset, fstruct.pack(self.order + "f", value))

    def i32(self, offset: int, value) -> None:
        self.put("I", offset, int(value) & 0xFFFFFFFF)


def unknown_view(view: ByteView, offsets) -> dict:
    found = {f"0x{o:04X}": view.u32(o) for o in offsets}
    return {k: v for k, v in found.items() if v}


def check_build(view: dict) -> str:
    build = view.get("build")
    if build not in ("switch", "x360", "ps3"):
        raise FormatError(f"unknown build {build!r}")
    return build


# --- music ----------------------------------------------------------------------------------------------------

def _entry(view: ByteView, at: int, build: str, names) -> dict:
    words = view.unpack("iIf8i", at)
    bank, sample, volume = words[0], words[1], words[2]
    start_min, start_delta, end, loops, loop_start, loop_end, fade_in_offset, fade_in_time = words[3:]
    fade_out_offset, fade_out_time, in_shape, out_shape = view.unpack("4i", at + 0x2C)
    entry = {
        "sound_bank": sno_link(GROUP_SOUND_BANK, bank, names),
        "sample_hash": sample,
        "volume": decibels(volume),
        "start": {"min_samples": start_min, "random_samples": start_delta},
        "end_samples": end,
        "loop": {"count": loops, "start_samples": loop_start, "end_samples": loop_end},
        "fade_in": {"offset": ticks(fade_in_offset), "time": ticks(fade_in_time),
                    "shape": {"value": in_shape, "name": FADE_SHAPES.get(in_shape)}},
        "fade_out": {"offset": ticks(fade_out_offset), "time": ticks(fade_out_time),
                     "shape": {"value": out_shape, "name": FADE_SHAPES.get(out_shape)}},
    }
    if build != "ps3":
        accel_in, accel_out = view.f32s(at + 0x3C, 2)
        entry["fade_in"]["accel"] = _plain(accel_in)
        entry["fade_out"]["accel"] = _plain(accel_out)
        entry["sample_index"] = view.i32(at + 0x44)
        entry["validated_sound_bank"] = sno_link(GROUP_SOUND_BANK, view.i32(at + 0x48), names, 0)
    return entry


def read_music(data: bytes, build: str | None = None, names=None) -> dict:
    """The music view of one ``.mus`` file. ``names`` (optional) maps ``(group, handle)`` to a name and gives each
    link its path."""
    header = parse_header(data, build)
    resolved = resolve_build("mus", header, build)
    lay = LAYOUT[resolved]
    view = ByteView(data, build_order(resolved))
    view.need(0, lay["entries"], "music definition")
    flags = view.u32(_FLAGS)
    delay_min, delay_delta = view.unpack("ii", _DELAY)
    pair = view.pair(_PAIR, "playlist")
    count = view.i32(_COUNT, "playlist count")
    if count < 0 or pair.size != count * lay["entry"]:
        raise FormatError(f"playlist of {pair.size} bytes for {count} entries of {lay['entry']}", _PAIR)
    view.need(pair.file_offset, pair.size, "playlist")
    random_sounds = []
    for k in range(2):
        sound, period_min, period_delta, offset = view.unpack("4i", lay["random"] + 16 * k)
        random_sounds.append({"sound": sno_link(GROUP_SOUND, sound, names),
                              "period": {"min": ticks(period_min), "random": ticks(period_delta)},
                              "offset": ticks(offset)})
    playlist = [_entry(view, pair.file_offset + lay["entry"] * k, resolved, names) for k in range(count)]
    links = [{"at": f"random_sounds[{k}].sound", **r["sound"]} for k, r in enumerate(random_sounds) if r["sound"]]
    for k, entry in enumerate(playlist):
        for key in ("sound_bank", "validated_sound_bank"):
            if entry.get(key):
                links.append({"at": f"playlist[{k}].{key}", **entry[key]})
    document = {
        "format": FORMAT, "version": FORMAT_VERSION, "build": resolved, "handle": header.handle,
        "header": header_view(header),
        "flags": flags_view(flags, FLAG_BITS),
        "volume": decibels(view.f32(_VOLUME)),
        "delay_between_entries": {"min": ticks(delay_min), "random": ticks(delay_delta)},
        "random_sounds": random_sounds,
        "playlist": playlist,
        "playlist_offset": pair.offset,
        "links": links,
    }
    unknown = unknown_view(view, lay["unknown"])
    if unknown:
        document["unknown"] = unknown
    trailing = len(data) - (pair.file_offset + pair.size if count else lay["entries"])
    if trailing:
        raise FormatError(f".mus of {len(data)} bytes: {trailing} bytes after the playlist", len(data))
    return document


def write_music(document: dict) -> bytes:
    """The ``.mus`` file of a music view (``read_music``'s document, as JSON gives it back). ``links``, paths,
    seconds and gains are derived; seconds or gains changed on their own are taken."""
    build = check_build(document)
    lay = LAYOUT[build]
    order = build_order(build)
    playlist = document["playlist"]
    offset = document.get("playlist_offset", lay["entries"] - 0x10) if playlist else document.get("playlist_offset", 0)
    if playlist and offset != lay["entries"] - 0x10:
        raise FormatError(f"playlist_offset {offset}: the playlist follows the definition at "
                          f"{lay['entries'] - 0x10}")
    size = lay["entry"] * len(playlist)
    out = Out(lay["entries"] + size, order)
    put_header(out.data, document, order)
    out.put("I", _FLAGS, flags_of(document["flags"], FLAG_BITS))
    out.f32(_VOLUME, db_of(document["volume"]))
    delay = document["delay_between_entries"]
    out.i32(_DELAY, ticks_of(delay["min"]))
    out.i32(_DELAY + 4, ticks_of(delay["random"]))
    out.put("IIi", _PAIR, offset, size, len(playlist))
    for key, value in (document.get("unknown") or {}).items():
        out.i32(int(key, 16), value)
    sounds = document["random_sounds"]
    if len(sounds) != 2:
        raise FormatError(f"random_sounds: {len(sounds)} given, a music file has 2")
    for k, sound in enumerate(sounds):
        at = lay["random"] + 16 * k
        out.i32(at, link_handle(sound["sound"], f"random_sounds[{k}].sound"))
        out.i32(at + 4, ticks_of(sound["period"]["min"]))
        out.i32(at + 8, ticks_of(sound["period"]["random"]))
        out.i32(at + 12, ticks_of(sound["offset"]))
    for k, entry in enumerate(playlist):
        at = lay["entries"] + lay["entry"] * k
        out.i32(at, link_handle(entry["sound_bank"], f"playlist[{k}].sound_bank"))
        out.i32(at + 4, entry["sample_hash"])
        out.f32(at + 8, db_of(entry["volume"]))
        loop = entry["loop"]
        values = (entry["start"]["min_samples"], entry["start"]["random_samples"], entry["end_samples"],
                  loop["count"], loop["start_samples"], loop["end_samples"])
        for i, value in enumerate(values):
            out.i32(at + 12 + 4 * i, value)
        for i, key in enumerate(("fade_in", "fade_out")):
            fade = entry[key]
            out.i32(at + 0x24 + 8 * i, ticks_of(fade["offset"]))
            out.i32(at + 0x28 + 8 * i, ticks_of(fade["time"]))
            shape = fade["shape"]
            out.i32(at + 0x34 + 4 * i, shape["value"] if isinstance(shape, dict) else shape)
            if build != "ps3":
                out.f32(at + 0x3C + 4 * i, fade.get("accel", 0.0))
        if build != "ps3":
            out.i32(at + 0x44, entry.get("sample_index", 0))
            out.i32(at + 0x48, link_handle(entry.get("validated_sound_bank"), f"playlist[{k}].validated_sound_bank",
                                           0))
    return bytes(out.data)
