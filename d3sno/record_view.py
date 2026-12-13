"""Fixed records as view fields, and back (stage 41).

The views of stage 41 (``ai``, ``encounter``, ``act``) read small fixed records: a list of fields, each at an offset
of its record, of one kind. ``read_fields`` gives the view values of a record, ``put_fields`` writes them back.
Bytes of a record that no field and no pair covers are kept under ``"unknown"`` when they are not zero (whole
32-bit words where they are free), as
``{"0x<offset>": "<hex bytes>"}`` (offsets in the record), so that a view always gives its stored bytes back.

Field kinds:

========= ======================================================================================================
``int``   i32
``uint``  u32 (text-label hashes, flag words)
``float`` f32; a NaN or infinity as the export writes it (``"nan:XXXXXXXX"``)
``bool``  i32 0 or 1 as false or true; any other value stays a number
``sno``   i32 SNO handle of the group given: ``{"group", "handle", "path"}``, null for -1 (``link``)
``gbid``  i32 game-balance id; -1 is null
``ticks`` i32 ticks: ``{"ticks", "seconds"}`` (60 ticks a second)
``angle`` f32 radians: ``{"radians", "degrees"}``
``team``  i32 team: ``{"value", "name"}`` (``gTeamNames`` of ``cov_enums_core.tsv``)
========= ======================================================================================================

Derived values (``seconds``, ``degrees``, a team's ``name``, a link's ``path`` and ``group``) are for reading; the
writers use only the stored form (``ticks``, ``radians``, ``value``, ``handle``).

``build_file`` lays a file out through the generic tree of ``sno_layout`` (the same placement rules as every other
SNO file), from the top record's bytes and the element records of its arrays.
"""

from __future__ import annotations

import math
import struct
from functools import lru_cache

from .binary import ByteView, FormatError, build_order
from .sno import SNO_SIGNATURE, group_by_id

__all__ = ["Field", "TICKS_PER_SECOND", "link", "link_handle", "read_fields", "put_fields", "unknown_bytes",
           "put_unknown", "header_view", "header_bytes", "build_file", "team_name", "check_view", "read_tree", "covered",
           "VIEWS", "view_of"]

TICKS_PER_SECOND = 60
KINDS = ("int", "uint", "float", "bool", "sno", "gbid", "ticks", "angle", "team")


class Field(tuple):
    """``(key, offset, kind, group)``; ``group`` is the SNO group id of a ``sno`` field, else None."""

    def __new__(cls, key: str, offset: int, kind: str, group: int | None = None):
        if kind not in KINDS:
            raise ValueError(f"field kind {kind!r}")
        return super().__new__(cls, (key, offset, kind, group))

    key = property(lambda self: self[0])
    offset = property(lambda self: self[1])
    kind = property(lambda self: self[2])
    group = property(lambda self: self[3])

    @property
    def size(self) -> int:
        return 4


def link(group: int, handle: int, names=None) -> dict | None:
    """A link to an SNO file: ``{"group": "<ext>", "handle": n, "path": "Group\\\\Name.ext"}`` (the path when
    ``names``, a mapping of ``(group, handle)`` to the index name, knows the file); null for -1."""
    if handle == -1:
        return None
    info = group_by_id(group)
    out = {"group": info.extension if info else str(group), "handle": int(handle)}
    name = names.get((group & 0xFFFFFFFF, handle & 0xFFFFFFFF)) if names else None
    if name is not None and info is not None:
        out["path"] = f"{info.name}\\{name}.{info.extension}"
    return out


def link_handle(value, what: str) -> int:
    """The handle a link of a view stores: -1 for null."""
    if value is None:
        return -1
    if isinstance(value, dict) and isinstance(value.get("handle"), int) and not isinstance(value["handle"], bool):
        return value["handle"]
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    raise FormatError(f"{what}: a link is null or an object with a whole-number \"handle\"", 0)


@lru_cache(maxsize=None)
def _teams() -> dict[int, str]:
    import csv

    from .datafiles import DATA

    out = {}
    with open(DATA / "cov_enums_core.tsv", encoding="utf-8", newline="") as handle:
        for row in csv.reader(handle, delimiter="\t"):
            if len(row) >= 3 and row[0] == "tag_value:gTeamNames":
                out[int(row[1])] = row[2]
    return out


def team_name(value: int) -> str | None:
    return _teams().get(value)


def _plain(value):
    from .export import plain

    return plain(value)


def read_fields(raw: bytes, order: str, fields, names=None, base: int = 0) -> dict:
    """The view values of ``fields`` in ``raw`` (offsets from ``base``)."""
    view = ByteView(raw, order)
    out = {}
    for f in fields:
        at = base + f.offset
        if f.kind == "ticks":
            ticks = view.i32(at, f.key)
            value = {"ticks": ticks, "seconds": _plain(ticks / TICKS_PER_SECOND)}
        elif f.kind == "uint":
            value = view.u32(at, f.key)
        elif f.kind == "float":
            value = _plain(view.f32(at, f.key))
        elif f.kind == "angle":
            radians = view.f32(at, f.key)
            value = {"radians": _plain(radians),
                     "degrees": _plain(math.degrees(radians)) if math.isfinite(radians) else _plain(radians)}
        else:
            number = view.i32(at, f.key)
            if f.kind == "sno":
                value = link(f.group, number, names)
            elif f.kind == "gbid":
                value = None if number == -1 else number
            elif f.kind == "bool":
                value = bool(number) if number in (0, 1) else number
            elif f.kind == "team":
                value = {"value": number, "name": team_name(number)}
            else:
                value = number
        out[f.key] = value
    return out


def _float_bits(value, what: str) -> int:
    from .export import float_text_bits

    if isinstance(value, str):
        try:
            return float_text_bits(value)
        except ValueError as exc:
            raise FormatError(f"{what}: {exc}", 0) from None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise FormatError(f"{what}: {value!r} is not a number", 0)
    from .binary import fstruct

    return struct.unpack("<I", fstruct.pack("<f", float(value)))[0]


def _whole(value, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise FormatError(f"{what}: {value!r} is not a whole number", 0)
    return value


def _part(value, key: str, what: str):
    if not isinstance(value, dict) or key not in value:
        raise FormatError(f"{what}: expected an object with {key!r}", 0)
    return value[key]


def put_fields(out: bytearray, order: str, fields, values: dict, base: int = 0, what: str = "") -> None:
    """Write the view values of ``fields`` (a missing key writes the field's empty value: 0, or -1 for links)."""
    for f in fields:
        at = base + f.offset
        name = f"{what}{f.key}"
        value = values.get(f.key)
        try:
            if f.kind == "ticks":
                struct.pack_into(order + "i", out, at, 0 if value is None else _whole(_part(value, "ticks", name), name))
            elif f.kind in ("float", "angle"):
                stored = value if f.kind == "float" else (None if value is None else _part(value, "radians", name))
                struct.pack_into(order + "I", out, at, 0 if stored is None else _float_bits(stored, name))
            elif f.kind == "uint":
                struct.pack_into(order + "I", out, at, 0 if value is None else _whole(value, name))
            elif f.kind == "sno":
                struct.pack_into(order + "i", out, at, link_handle(value, name))
            elif f.kind == "gbid":
                struct.pack_into(order + "i", out, at, -1 if value is None else _whole(value, name))
            elif f.kind == "bool":
                struct.pack_into(order + "i", out, at, int(value) if isinstance(value, bool) else
                                 (0 if value is None else _whole(value, name)))
            elif f.kind == "team":
                struct.pack_into(order + "i", out, at, 0 if value is None else _whole(_part(value, "value", name), name))
            else:
                struct.pack_into(order + "i", out, at, 0 if value is None else _whole(value, name))
        except struct.error as exc:
            raise FormatError(f"{name}: {exc}", 0) from None


def unknown_bytes(raw: bytes, covered, start: int = 0, end: int | None = None) -> dict:
    """The runs of non-zero bytes of ``raw[start:end]`` outside ``covered`` (``(offset, size)`` ranges), keyed by
    their offset from ``start``."""
    end = len(raw) if end is None else end
    taken = bytearray(end - start)
    for offset, size in covered:
        for i in range(max(offset, 0), min(offset + size, end - start)):
            taken[i] = 1
    size = end - start

    def unit(i: int) -> int:
        """Whole 32-bit words where the free bytes allow, else single bytes."""
        return 4 if i % 4 == 0 and i + 4 <= size and not any(taken[i:i + 4]) else 1

    def kept(i: int, n: int) -> bool:
        return not any(taken[i:i + n]) and any(raw[start + i:start + i + n])

    out, i = {}, 0
    while i < size:
        n = unit(i)
        if not kept(i, n):
            i += n
            continue
        j = i
        while j < size and kept(j, unit(j)):
            j += unit(j)
        out[f"0x{i:04X}"] = bytes(raw[start + i:start + j]).hex()
        i = j
    return out


def put_unknown(out: bytearray, unknown, base: int = 0, size: int | None = None, what: str = "") -> None:
    """Write the ``"unknown"`` bytes of a view (``unknown_bytes``) back."""
    if not unknown:
        return
    if not isinstance(unknown, dict):
        raise FormatError(f"{what}unknown: expected an object", 0)
    limit = len(out) - base if size is None else size
    for key, text in unknown.items():
        try:
            offset, data = int(key, 16), bytes.fromhex(text)
        except (TypeError, ValueError):
            raise FormatError(f"{what}unknown {key!r}: expected \"0x<offset>\": \"<hex bytes>\"", 0) from None
        if offset < 0 or offset + len(data) > limit:
            raise FormatError(f"{what}unknown {key}: outside the record of {limit} bytes", 0)
        out[base + offset:base + offset + len(data)] = data


def covered(fields, base: int = 0) -> list[tuple[int, int]]:
    return [(base + f.offset, f.size) for f in fields]


def header_view(header) -> dict:
    return {"version": header.version, "revision": header.revision, "source_hash": header.source_hash}


def header_bytes(view: dict, ext: str) -> bytes:
    from .sno import expected_version

    build = view["build"]
    head = view.get("header") or {}
    version = head.get("version") or expected_version(ext, build) or 1
    return struct.pack(build_order(build) + "4I", SNO_SIGNATURE, version, head.get("revision", 1),
                       head.get("source_hash", 0))


def check_view(view, form: str, builds=("switch", "x360", "ps3")) -> str:
    """The build of a view of format ``form``, after checking its format and build."""
    if not isinstance(view, dict) or view.get("format") != form:
        raise FormatError(f"not a {form} view (format {view.get('format') if isinstance(view, dict) else None!r})", 0)
    build = view.get("build")
    if build not in builds:
        raise FormatError(f"build {build!r}: give one of {', '.join(builds)}", 0)
    if isinstance(view.get("handle"), bool) or not isinstance(view.get("handle"), int):
        raise FormatError("handle: expected a whole number", 0)
    return build


def build_file(view: dict, ext: str, top: bytes, arrays: dict | None = None) -> bytes:
    """The file of a view: the header, the top record (its handle set from the view) and the element records of
    each array (``{pair path: [element bytes]}``), laid out by ``sno_layout``."""
    from . import sno_layout as L

    build = view["build"]
    name = L.top_record(build, ext)
    size = L.record_layout(build, ext, name).size
    if len(top) != size:
        raise FormatError(f"{name}: {len(top)} bytes, expected {size}", 0)
    raw = bytearray(top)
    struct.pack_into(build_order(build) + "i", raw, 0, view["handle"])
    tree = L.SnoTree(build, ext, header_bytes(view, ext), L.Record(name, raw))
    slots = {slot.path: slot for slot in L.pair_slots(build, ext, name)}
    for path, elements in (arrays or {}).items():
        element = slots[path].field.element
        L.set_elements(tree, path, [L.Record(element, bytearray(e)) for e in elements])
    return L.write_tree(tree)


def read_tree(data: bytes, ext: str, build: str | None = None):
    """The parsed file: ``(tree, header, {pair path: [element bytes]})``. A file the view cannot give back as it is
    (bytes after the last block, a pair sharing another's block, bytes after the last whole element) is refused."""
    from . import sno_layout as L
    from .sno import parse_header

    header = parse_header(data, build)
    tree = L.parse_tree(data, ext, build)
    if tree.trailing:
        raise FormatError(f"{len(tree.trailing)} bytes after the last block", len(data) - len(tree.trailing))
    arrays = {}
    for slot in L.pair_slots(tree.build, ext, tree.top.name):
        value = tree.top.pairs.get(slot.offset)
        if value is None or value.block is None:
            arrays[slot.path] = []
            continue
        if value.shared or value.alias_of is not None or value.block.extra or value.size is not None:
            raise FormatError(f"{slot.path}: a shared or partial block", slot.offset)
        arrays[slot.path] = [bytes(e.raw) for e in value.block.elements or ()]
    return tree, header, arrays


# The views of stage 41 (and stage 42): extension -> (folder of ``data/<folder>/<handle>.json``, module, reader, writer).
VIEWS = {
    "aib": ("ai_behavior", "ai", "read_ai_behavior", "write_ai_behavior"),
    "ais": ("ai_state", "ai", "read_ai_state", "write_ai_state"),
    "adv": ("adventure", "encounter", "read_adventure", "write_adventure"),
    "bos": ("boss_encounter", "encounter", "read_boss_encounter", "write_boss_encounter"),
    "enc": ("encounter", "encounter", "read_encounter", "write_encounter"),
    "act": ("act_info", "act", "read_act", "write_act"),
    "qsr": ("quest_range", "act", "read_quest_range", "write_quest_range"),
    "aco": ("accolade", "act", "read_accolade", "write_accolade"),
    # stage 42: level areas and timed events
    "lvl": ("level_area", "level_area", "read_level_area", "write_level_area"),
    "tme": ("timed_event", "level_area", "read_timed_event", "write_timed_event"),
    "dfn": ("dungeon_finder", "dungeon_finder", "read_dungeon_finder", "write_dungeon_finder"),  # stage 46
}


def view_of(ext: str):
    """``(folder, reader, writer)`` of a stage-41 view; a reader takes ``(data, build, names)``."""
    import importlib

    folder, module, read, write = VIEWS[ext]
    found = importlib.import_module(f"{__package__}.{module}")
    return folder, getattr(found, read), getattr(found, write)
