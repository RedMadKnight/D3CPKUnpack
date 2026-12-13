"""Achievement tables (``.achu``) as a view, and back (stage 44).

An ``.achu`` file (``d3.achievements.pb.bin.achu`` on PS3 and Xbox 360, ``d3.achievements_console.pb.bin.achu`` on
Switch, in the common archive) is protobuf wire format without an SNO header. ``cov_achu.tsv`` names its messages
and fields (``presentation.achu_schema``): the file holds categories, achievements, criteria and attributes; a
criterion has start, advance and fail events, an event has modifiers, and most messages carry key-value
attributes.

The view is one object per message, its fields by name, in a fixed form:

- a field the stored message holds is a key; a field it leaves out is no key (a stored 0 stays a key);
- the repeated fields (the four lists of the file, ``attributes`` and ``modifiers``) are lists;
- varints are whole numbers as stored (unsigned, up to 64 bits: achievement and criterion ids use all 64);
- ``fixed32`` fields (``evaluation_class``, ``target``) are whole numbers;
- ``bytes`` fields (attribute keys and values) are text (UTF-8), or ``{"hex": "..."}`` when not UTF-8;
- flag words are ``{"value": n, "names": [...]}`` (``achievement``, ``criteria``), event ids and modifier
  condition ids ``{"value": n, "name": ...}``; only ``value`` is written back.

``write_achievements`` writes every message's fields in field-number order, with the shortest varints. Every
stored file of the three builds is written that way (fields in ascending order, repeated fields together, no
field outside the table), so a view gives its stored bytes back. ``check_achievements`` lists the links of a view
that point at nothing: a criterion's achievement, an achievement's category, superseding achievement and the
achievement whose criteria it shares, a category's parent.
"""

from __future__ import annotations

from .binary import FormatError
from .presentation import achu_condition_name, achu_event_name, achu_flag_names, achu_schema

__all__ = ["read_achievements", "write_achievements", "check_achievements", "ACHIEVEMENTS_FORMAT", "FORMAT_VERSION",
           "GROUPS"]

ACHIEVEMENTS_FORMAT = "d3sno-achievements"
FORMAT_VERSION = 1
GROUPS = ("categories", "achievements", "criteria", "attributes")
# (message, field number) of the fields that repeat
REPEATED = frozenset({("file", 1), ("file", 2), ("file", 3), ("file", 4), ("category", 5), ("achievement", 9),
                      ("criteria", 10), ("event", 3)})
FLAGS = {("achievement", "flags"): "achievement", ("criteria", "flags"): "criteria"}
_WIRES = {"varint": 0, "fixed32": 5, "bytes": 2}
_MAX_DEPTH = 16
_U64 = 1 << 64


def _fields(message: str) -> list:
    """The table's fields of a message, in field-number order."""
    found = [spec for (name, _), spec in achu_schema()["fields"].items() if name == message]
    return sorted(found, key=lambda spec: spec.number)


def _wire(spec) -> int:
    return 2 if spec.wire.startswith("message ") else _WIRES[spec.wire]


# --- reading -------------------------------------------------------------------------------------------------

def _varint(data: bytes, pos: int, end: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        if pos >= end:
            raise FormatError("varint runs past the end", pos)
        byte = data[pos]
        value |= (byte & 0x7F) << shift
        pos += 1
        if not byte & 0x80:
            break
        shift += 7
        if shift > 63:
            raise FormatError("varint too long", pos)
    if value >= _U64:
        raise FormatError("varint over 64 bits", pos)
    return value, pos


def _varint_size(value: int) -> int:
    size = 1
    while value >= 0x80:
        value >>= 7
        size += 1
    return size


def _read_message(data: bytes, start: int, end: int, message: str, depth: int) -> dict:
    if depth > _MAX_DEPTH:
        raise FormatError("achievement messages nest too deep", start)
    schema = achu_schema()["fields"]
    out: dict = {}
    last = 0
    pos = start
    while pos < end:
        at = pos
        key, pos = _varint(data, pos, end)
        if pos - at != _varint_size(key):
            raise FormatError(f"{message}: a field key not in its shortest form", at)
        number, wire = key >> 3, key & 7
        spec = schema.get((message, number))
        if spec is None:
            raise FormatError(f"{message}: field {number} is not in the table", at)
        if wire != _wire(spec):
            raise FormatError(f"{message}.{spec.name}: wire type {wire}, the table says {spec.wire}", at)
        repeated = (message, number) in REPEATED
        if number < last or (number == last and not repeated):
            raise FormatError(f"{message}.{spec.name}: fields out of field-number order", at)
        last = number
        if wire == 0:
            value_at = pos
            value, pos = _varint(data, pos, end)
            if pos - value_at != _varint_size(value):
                raise FormatError(f"{message}.{spec.name}: a varint not in its shortest form", value_at)
            value = _named(message, spec.name, value)
        elif wire == 5:
            if pos + 4 > end:
                raise FormatError(f"{message}.{spec.name}: runs past the end", pos)
            value = int.from_bytes(data[pos:pos + 4], "little")
            pos += 4
        else:
            length_at = pos
            length, pos = _varint(data, pos, end)
            if pos - length_at != _varint_size(length):
                raise FormatError(f"{message}.{spec.name}: a length not in its shortest form", length_at)
            if pos + length > end:
                raise FormatError(f"{message}.{spec.name}: runs past the end", pos)
            if spec.wire.startswith("message "):
                value = _read_message(data, pos, pos + length, spec.wire[8:], depth + 1)
            else:
                value = _text(data[pos:pos + length])
            pos += length
        if repeated:
            out.setdefault(spec.name, []).append(value)
        else:
            out[spec.name] = value
    return out


def _named(message: str, name: str, value: int):
    if (message, name) in FLAGS:
        return {"value": value, "names": achu_flag_names(FLAGS[message, name], value)}
    if message == "event" and name == "id":
        return {"value": value, "name": achu_event_name(value)}
    if message == "modifier" and name == "condition_id":
        return {"value": value, "name": achu_condition_name(value)}
    return value


def _text(raw: bytes):
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return {"hex": raw.hex()}


def read_achievements(data: bytes, build: str | None = None) -> dict:
    """The view of an ``.achu`` file. ``build`` (optional) is kept in the view; the format is the same on all three."""
    body = _read_message(bytes(data), 0, len(data), "file", 0)
    view = {"format": ACHIEVEMENTS_FORMAT, "version": FORMAT_VERSION}
    if build is not None:
        view["build"] = build
    for group in GROUPS:
        view[group] = body.get(group, [])
    return view


# --- writing -------------------------------------------------------------------------------------------------

def _put_varint(out: bytearray, value: int) -> None:
    while value >= 0x80:
        out.append(value & 0x7F | 0x80)
        value >>= 7
    out.append(value)


def _whole(value, what: str, bits: int) -> int:
    if isinstance(value, dict):
        value = value.get("value")
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < (1 << bits):
        raise FormatError(f"{what}: expected a whole number from 0 to 2^{bits} - 1", 0)
    return value


def _bytes(value, what: str) -> bytes:
    if isinstance(value, str):
        return value.encode("utf-8")
    if isinstance(value, dict) and isinstance(value.get("hex"), str):
        try:
            return bytes.fromhex(value["hex"])
        except ValueError:
            pass
    raise FormatError(f"{what}: expected text or {{\"hex\": \"...\"}}", 0)


def _write_message(out: bytearray, view, message: str, what: str, depth: int) -> None:
    if depth > _MAX_DEPTH:
        raise FormatError(f"{what}: messages nest too deep", 0)
    if not isinstance(view, dict):
        raise FormatError(f"{what}: expected an object", 0)
    fields = _fields(message)
    known = {spec.name for spec in fields}
    extra = sorted(set(view) - known)
    if extra:
        raise FormatError(f"{what}{extra[0]}: not a field of {message} ({', '.join(sorted(known))})", 0)
    for spec in fields:
        if spec.name not in view:
            continue
        value = view[spec.name]
        here = f"{what}{spec.name}"
        values = value if (message, spec.number) in REPEATED else [value]
        if not isinstance(values, list):
            raise FormatError(f"{here}: expected a list", 0)
        wire = _wire(spec)
        for k, item in enumerate(values):
            place = f"{here}/{k}" if (message, spec.number) in REPEATED else here
            _put_varint(out, spec.number << 3 | wire)
            if wire == 0:
                _put_varint(out, _whole(item, place, 64))
            elif wire == 5:
                out += _whole(item, place, 32).to_bytes(4, "little")
            else:
                if spec.wire.startswith("message "):
                    inner = bytearray()
                    _write_message(inner, item, spec.wire[8:], f"{place}/", depth + 1)
                else:
                    inner = _bytes(item, place)
                _put_varint(out, len(inner))
                out += inner


def write_achievements(view: dict) -> bytes:
    """The ``.achu`` file of an achievements view."""
    if not isinstance(view, dict) or view.get("format") != ACHIEVEMENTS_FORMAT:
        raise FormatError(f"not a {ACHIEVEMENTS_FORMAT} view", 0)
    body = {group: view.get(group, []) for group in GROUPS}
    extra = sorted(set(view) - set(GROUPS) - {"format", "version", "build"})
    if extra:
        raise FormatError(f"{extra[0]}: not a key of an achievements view", 0)
    out = bytearray()
    _write_message(out, body, "file", "", 0)
    return bytes(out)


# --- links ---------------------------------------------------------------------------------------------------

def check_achievements(view: dict) -> list[str]:
    """The links of a view that point at nothing (0 links to nothing and is not listed)."""
    categories = {c.get("id") for c in view.get("categories", [])}
    achievements = {a.get("id") for a in view.get("achievements", [])}
    problems = []
    for k, category in enumerate(view.get("categories", [])):
        if category.get("parent_id", 0) not in categories | {0}:
            problems.append(f"categories/{k}: parent_id {category['parent_id']} is no category")
    for k, achievement in enumerate(view.get("achievements", [])):
        if achievement.get("category_id", 0) not in categories | {0}:
            problems.append(f"achievements/{k}: category_id {achievement['category_id']} is no category")
        for key in ("superseding_id", "shares_criteria_with"):
            if achievement.get(key, 0) not in achievements | {0}:
                problems.append(f"achievements/{k}: {key} {achievement[key]} is no achievement")
    for k, criterion in enumerate(view.get("criteria", [])):
        if criterion.get("parent_achievement_id", 0) not in achievements | {0}:
            problems.append(f"criteria/{k}: parent_achievement_id {criterion['parent_achievement_id']} "
                            f"is no achievement")
    return problems
