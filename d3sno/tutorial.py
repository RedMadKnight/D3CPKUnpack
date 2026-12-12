"""Tutorial files (``.tut``, group 63) as a tutorial view (stage 37).

A ``.tut`` file is one ``TutorialDefinition``: a tip the game shows once a trigger fires (by game code or by a
script's ``ShowTutorial("<name>")``). Switch and Xbox 360 files are 64 bytes; PS3 files are 60 bytes, with the same
offsets and no padding word at the end (file versions 21 PS3, 23 Xbox 360, 24 Switch).

File offsets (the names are those of ``data/f62_layouts.tsv``):

====== ==== ======================== =======================================================================
0x1C   u32  dwFlags                  display bits, ``FLAG_BITS`` (``<anon_enum:TUTORIAL_IS_FREESTANDING_BIT>``)
0x20   u32  hLabel                   -1 in every file: the text is found by name instead
0x24   i32  dwTimeBeforeFading       ticks before the tip fades by itself; 0 stays until closed
0x28   i32  dwRecurTime              ticks before a tip not yet learned may come back; 0 never
0x2C   i32  nOccurrencesUntilLearned showings that mark the tip learned; 0 never learned by showing
0x30   i32  eArrowPosition           side of the anchor the arrow sits on: 0 or 17 to 21 (no names known)
0x34   i32  vecOffset.x              pixel offset from the anchor
0x38   i32  vecOffset.y
0x3C   u32  dwPad                    0; not on PS3
====== ==== ======================== =======================================================================

The tip's text is the label ``hash33(<name>)`` of ``Tutorials.stl``, its title ``hash33(<name> + "_title")`` and a
console variant ``hash33(<name> + "_Console")``; ``read_tutorial`` lists those keys when the name is given. The
export writes the view as ``data/tutorial/<handle>.json`` beside the generic ``data/tut/<handle>.json``.
"""

from __future__ import annotations

from .binary import ByteView, FormatError, build_order
from .sno import hash33, parse_header, resolve_build

__all__ = ["read_tutorial", "import_tutorial", "FORMAT", "FORMAT_VERSION", "FILE_SIZE", "TICKS_PER_SECOND",
           "FLAG_BITS", "text_labels"]

FORMAT = "d3sno-tutorial"
FORMAT_VERSION = 1
FILE_SIZE = {"switch": 0x40, "x360": 0x40, "ps3": 0x3C}
TICKS_PER_SECOND = 60
FLAG_BITS = {  # f58_enums.tsv, <anon_enum:TUTORIAL_IS_FREESTANDING_BIT>
    0: "TUTORIAL_IS_FREESTANDING_BIT",
    1: "TUTORIAL_SHOW_ONCE_PER_ACCOUNT",
    2: "TUTORIAL_ADD_CLOSE_BUTTON",
    3: "TUTORIAL_RECURS_UNTIL_LEARNED",
    4: "TUTORIAL_CANNOT_BE_DISABLED",
    5: "TUTORIAL_CONSOLE_ADJUST_FOR_MP_HUD",
    6: "TUTORIAL_CENTER_ANCHOR_HORIZONTAL",
    7: "TUTORIAL_CENTER_ANCHOR_VERTICAL",
    8: "TUTORIAL_LEFT_JUSTIFY_BIT",
}
_PAD = 0x3C


def _ticks(value: int) -> dict:
    return {"ticks": value, "seconds": value / TICKS_PER_SECOND}


def text_labels(name: str) -> dict:
    """The ``Tutorials.stl`` labels of a tutorial's text, title and console text."""
    return {"string_list": "Tutorials", "text": hash33(name), "title": hash33(name + "_title"),
            "console": hash33(name + "_Console")}


def read_tutorial(data: bytes, build: str | None = None, name: str | None = None) -> dict:
    """The tutorial view of one ``.tut`` file; ``name`` (the file's own name) adds its text labels."""
    header = parse_header(data, build)
    resolved = resolve_build("tut", header, build)
    size = FILE_SIZE[resolved]
    if len(data) < size:
        raise FormatError(f".tut of {len(data)} bytes, expected {size}", 0)
    view = ByteView(data, build_order(resolved))
    flags = view.u32(0x1C, "dwFlags")
    document = {
        "format": FORMAT, "version": FORMAT_VERSION, "build": resolved, "handle": header.handle,
        "flags": {"value": flags, "names": [FLAG_BITS[b] for b in sorted(FLAG_BITS) if flags >> b & 1],
                  "unknown_bits": [b for b in range(32) if flags >> b & 1 and b not in FLAG_BITS]},
        "label": view.u32(0x20, "hLabel"),
        "time_before_fading": _ticks(view.i32(0x24, "dwTimeBeforeFading")),
        "recur_time": _ticks(view.i32(0x28, "dwRecurTime")),
        "occurrences_until_learned": view.i32(0x2C, "nOccurrencesUntilLearned"),
        "arrow_position": view.i32(0x30, "eArrowPosition"),
        "offset": [view.i32(0x34, "vecOffset.x"), view.i32(0x38, "vecOffset.y")],
    }
    if size > _PAD:
        pad = view.u32(_PAD, "dwPad")
        if pad:
            document["unknown"] = {"0x003C": pad}
    if name:
        document["text"] = text_labels(name)
    return document


def import_tutorial(template: bytes, edited: dict, build: str | None = None) -> tuple[bytes, list[dict]]:
    """The ``.tut`` file of an edited tutorial view, written onto ``template`` (the stored file): only changed
    fields are written; seconds are used when only they changed, flag names when only they changed. ``text`` keys
    are derived and not written. Returns the bytes and the changed view keys."""
    from .view_import import Writer, ViewRefused, check_view, normal, number, pick, wrap_format_error

    old = normal(wrap_format_error(lambda: read_tutorial(template, build)))
    check_view(edited, old)
    out = Writer(template, build_order(old["build"]))
    if "flags" in edited and edited["flags"] != old["flags"]:
        new = edited["flags"]
        if not isinstance(new, dict):
            raise ViewRefused("flags: expected an object with 'value'")
        if new.get("value") != old["flags"]["value"]:
            value = number(new.get("value"), "flags.value", True)
        else:
            by_name = {name: bit for bit, name in FLAG_BITS.items()}
            unknown = [n for n in new.get("names", []) if n not in by_name]
            if unknown:
                raise ViewRefused(f"flags.names: unknown {unknown}")
            value = sum(1 << by_name[n] for n in new.get("names", [])) | sum(
                1 << number(b, "flags.unknown_bits", True) for b in new.get("unknown_bits", []))
        out.put("flags", 0x1C, "I", value, old["flags"], new)
    if "label" in edited and edited["label"] != old["label"]:
        out.put("label", 0x20, "I", number(edited["label"], "label", True), old["label"], edited["label"])
    for key, offset in (("time_before_fading", 0x24), ("recur_time", 0x28)):
        ticks = pick(edited, old, key, "ticks", "seconds", lambda s: round(s * TICKS_PER_SECOND))
        if ticks is not None:
            out.put(key, offset, "i", number(ticks, key, True), old[key], edited[key])
    for key, offset in (("occurrences_until_learned", 0x2C), ("arrow_position", 0x30)):
        if key in edited and edited[key] != old[key]:
            out.put(key, offset, "i", number(edited[key], key, True), old[key], edited[key])
    if "offset" in edited and edited["offset"] != old["offset"]:
        new = edited["offset"]
        if not isinstance(new, list) or len(new) != 2:
            raise ViewRefused("offset: expected [x, y]")
        out.put("offset", 0x34, "i", [number(v, "offset", True) for v in new], old["offset"], new)
    if FILE_SIZE[old["build"]] > _PAD:
        was = old.get("unknown", {}).get("0x003C", 0)
        pad = (edited.get("unknown") or {}).get("0x003C", 0)
        if pad != was:
            out.put("unknown.0x003C", _PAD, "I", number(pad, "unknown.0x003C", True), was, pad)
    return out.result()
