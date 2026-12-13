"""Dungeon finders (``.dfn``) as a view, and back (stage 46).

A dungeon finder (``DungeonFinder\\*.dfn``: four files on Switch, five on Xbox 360, none on PS3) is a list of level
tables. Each table names a world tileset, its weight, three density multipliers and a boss encounter, then two
lists: the transitions to the next world, each with its weight, and the populations, each a level area and the name
of one of its populations, with a weight. The view (format ``d3sno-dungeon-finder``)::

    tables: [{tileset, weight, share_percent, spawn_group_density, elite_spawn_group_density, gizmo_density,
              boss_encounter, elite_population*, exclude_from_tiered_rift*,
              transitions: [{next_world, weight, share_percent, exclude_from_tiered_rift*, next_table}],
              populations: [{level_area, name, weight, share_percent, playstation_only,
                             exclude_from_tiered_rift*}]}]

(* Switch only.) Links are ``{"group", "handle", "path"}`` (worlds group 48, level areas 22, boss encounters 15).

The three weight totals (``flTotalDungeonFinderLevelWeights``, ``flTotalTransitionWeights``,
``flTotalPopulationWeights``) and the transitions' ``nTableIndex`` are 0 in every stored file of both builds: they
are not kept in the files. The view gives the totals as ``total_weight`` and each entry's ``share_percent`` (its
weight over its list's total), and each transition's ``next_table`` (the index of the first table whose tileset is
its next world, or null); none of these is read back. Each record's 8 words before an array's pair, and the words
the layout does not name, are 0 in every stored file; a non-zero one is kept under ``unknown``.

``write_dungeon_finder`` builds the file from the view alone: tables, transitions and populations may be edited,
added or removed. Every stored file of both builds is written back byte for byte.
"""

from __future__ import annotations

import struct

from .binary import FormatError, build_order
from .record_view import (Field, check_view, covered, header_bytes, header_view, put_fields, put_unknown,
                          read_fields, read_tree, unknown_bytes)

__all__ = ["read_dungeon_finder", "write_dungeon_finder", "DUNGEON_FINDER_FORMAT", "FORMAT_VERSION"]

DUNGEON_FINDER_FORMAT = "d3sno-dungeon-finder"
FORMAT_VERSION = 1
BUILDS = ("switch", "x360")
NAME_SIZE = 64
_WORLD, _LEVEL_AREA, _ENCOUNTER = 48, 22, 15

_TABLE = [Field("tileset", 0x00, "sno", _WORLD), Field("weight", 0x04, "float"),
          Field("spawn_group_density", 0x28, "float"), Field("elite_spawn_group_density", 0x2C, "float"),
          Field("gizmo_density", 0x30, "float"), Field("boss_encounter", 0x34, "sno", _ENCOUNTER)]
_TABLE_SWITCH = _TABLE + [Field("elite_population", 0x38, "sno", _LEVEL_AREA),
                          Field("exclude_from_tiered_rift", 0x3C, "int")]
_TRANSITION = [Field("next_world", 0x00, "sno", _WORLD), Field("weight", 0x04, "float")]
_TRANSITION_SWITCH = _TRANSITION + [Field("exclude_from_tiered_rift", 0x08, "int")]
_POPULATION = [Field("level_area", 0x00, "sno", _LEVEL_AREA), Field("weight", 0x44, "float"),
               Field("playstation_only", 0x48, "int")]
_POPULATION_SWITCH = _POPULATION + [Field("exclude_from_tiered_rift", 0x4C, "int")]
# the words the game fills in: totals and the transitions' table index (0 in every stored file)
_TOP_TOTAL = 0x20
_TOTALS = {"switch": 0x40, "x360": 0x38}  # transition total, then the population total
_TABLE_INDEX = 0x0C  # Switch transitions
# (array pair, the 8 words before it) of each record
_TOP_PAIR = 0x18
_TRANSITIONS_PAIR, _POPULATIONS_PAIR = 0x10, 0x20


def _fields(build: str):
    switch = build == "switch"
    return ((_TABLE_SWITCH if switch else _TABLE), (_TRANSITION_SWITCH if switch else _TRANSITION),
            (_POPULATION_SWITCH if switch else _POPULATION))


def _elements(record, at: int, what: str) -> list:
    value = record.pairs.get(at)
    if value is None or value.block is None:
        return []
    if value.alias_of is not None or value.block.extra or value.size is not None:
        raise FormatError(f"{what}: a block the view cannot give back", at)
    return list(value.block.elements or ())


def _keep(document: dict, raw: bytes, taken) -> dict:
    found = unknown_bytes(raw, taken)
    if found:
        document["unknown"] = found
    return document


def _share(weight, total):
    if not isinstance(weight, (int, float)) or not total:
        return None
    return float(f"{100.0 * weight / total:.6g}")


def _total(entries) -> float:
    return float(f"{sum(e['weight'] for e in entries if isinstance(e.get('weight'), (int, float))):.7g}")


def _read_name(raw: bytes) -> tuple[str | None, int]:
    stored = bytes(raw[:NAME_SIZE])
    end = stored.find(b"\0")
    text = stored if end < 0 else stored[:end]
    try:
        return text.decode("utf-8"), min(len(text) + 1, NAME_SIZE)
    except UnicodeDecodeError:
        return None, 0


def _pair_words(at: int) -> list[tuple[int, int]]:
    return [(at - 8, 16)]


# --- reading -------------------------------------------------------------------------------------------------

def read_dungeon_finder(data: bytes, build: str | None = None, names=None) -> dict:
    """The view of one ``.dfn`` file. ``names`` (optional) maps ``(group, handle)`` to an index name."""
    tree, header, _ = read_tree(data, "dfn", build)
    if tree.build not in BUILDS:
        raise FormatError(f"no dungeon finder view for {tree.build}", 0)
    order = build_order(tree.build)
    table_fields, transition_fields, population_fields = _fields(tree.build)
    totals = _TOTALS[tree.build]
    top = bytes(tree.top.raw)
    document = {"format": DUNGEON_FINDER_FORMAT, "version": FORMAT_VERSION, "build": tree.build,
                "handle": header.handle, "header": header_view(header)}
    tables = []
    for k, record in enumerate(_elements(tree.top, _TOP_PAIR, "tables")):
        raw = bytes(record.raw)
        table = read_fields(raw, order, table_fields, names)
        transitions = []
        for j, element in enumerate(_elements(record, _TRANSITIONS_PAIR, f"tables/{k}/transitions")):
            row = bytes(element.raw)
            entry = read_fields(row, order, transition_fields, names)
            taken = covered(transition_fields)
            if tree.build == "switch":
                taken.append((_TABLE_INDEX, 4))
                stored = struct.unpack_from(order + "i", row, _TABLE_INDEX)[0]
                if stored:
                    entry["stored_table_index"] = stored
            transitions.append(_keep(entry, row, taken))
        populations = []
        for j, element in enumerate(_elements(record, _POPULATIONS_PAIR, f"tables/{k}/populations")):
            row = bytes(element.raw)
            entry = read_fields(row, order, population_fields, names)
            name, size = _read_name(row[4:4 + NAME_SIZE])
            if name is None:
                raise FormatError(f"tables/{k}/populations/{j}/name: not UTF-8", 4)
            entry = {"level_area": entry.pop("level_area"), "name": name, **entry}
            populations.append(_keep(entry, row, covered(population_fields) + [(4, size)]))
        taken = covered(table_fields) + _pair_words(_TRANSITIONS_PAIR) + _pair_words(_POPULATIONS_PAIR)
        stored = struct.unpack_from(order + "2f", raw, totals)
        taken.append((totals, 8))
        table["transitions"] = transitions
        table["populations"] = populations
        if any(stored):
            table["stored_totals"] = list(stored)
        tables.append(_keep(table, raw, taken))
    tilesets = [t["tileset"]["handle"] if isinstance(t.get("tileset"), dict) else None for t in tables]
    total = _total(tables)
    for table in tables:
        table["share_percent"] = _share(table.get("weight"), total)
        for key in ("transitions", "populations"):
            list_total = _total(table[key])
            table[f"{key}_total_weight"] = list_total
            for entry in table[key]:
                entry["share_percent"] = _share(entry.get("weight"), list_total)
        for entry in table["transitions"]:
            target = entry["next_world"]["handle"] if isinstance(entry.get("next_world"), dict) else None
            entry["next_table"] = tilesets.index(target) if target in tilesets else None
    document["total_weight"] = total
    stored_total = struct.unpack_from(order + "f", top, _TOP_TOTAL)[0]
    if stored_total:
        document["stored_total"] = stored_total
    document["tables"] = tables
    return _keep(document, top, [(0, 4), (_TOP_TOTAL, 4)] + _pair_words(_TOP_PAIR))


# --- writing -------------------------------------------------------------------------------------------------

def _list(value, what: str) -> list:
    if value is None:
        return []
    if not isinstance(value, list):
        raise FormatError(f"{what}: expected a list", 0)
    for k, item in enumerate(value):
        if not isinstance(item, dict):
            raise FormatError(f"{what}/{k}: expected an object", 0)
    return value


def _set(record, at: int, elements: list) -> None:
    from . import sno_layout as L

    record.pairs[at] = L.PairValue(L.Block(elements=elements) if elements else None)


def _put_float(raw: bytearray, order: str, at: int, value, what: str) -> None:
    if value is None:
        return
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise FormatError(f"{what}: expected a number", 0)
    struct.pack_into(order + "f", raw, at, value)


def write_dungeon_finder(view: dict) -> bytes:
    """The ``.dfn`` file of a dungeon-finder view (``total_weight``, ``share_percent``, ``*_total_weight`` and
    ``next_table`` are not read)."""
    from . import sno_layout as L

    build = check_view(view, DUNGEON_FINDER_FORMAT, BUILDS)
    order = build_order(build)
    table_fields, transition_fields, population_fields = _fields(build)
    totals = _TOTALS[build]
    top = L.new_record(build, "dfn", L.top_record(build, "dfn"))
    put_unknown(top.raw, view.get("unknown"))
    struct.pack_into(order + "i", top.raw, 0, view["handle"])
    _put_float(top.raw, order, _TOP_TOTAL, view.get("stored_total"), "stored_total")
    element = {"table": "DungeonFinderLevelTable", "transition": "WeightedTransition",
               "population": "WeightedPopulation"}
    tables = []
    for k, table in enumerate(_list(view.get("tables"), "tables")):
        what = f"tables/{k}/"
        record = L.new_record(build, "dfn", element["table"])
        put_fields(record.raw, order, table_fields, table, what=what)
        put_unknown(record.raw, table.get("unknown"), what=what)
        stored = table.get("stored_totals")
        if stored is not None:
            if not (isinstance(stored, list) and len(stored) == 2):
                raise FormatError(f"{what}stored_totals: expected two numbers", 0)
            for j, value in enumerate(stored):
                _put_float(record.raw, order, totals + 4 * j, value, f"{what}stored_totals/{j}")
        transitions = []
        for j, entry in enumerate(_list(table.get("transitions"), f"{what}transitions")):
            here = f"{what}transitions/{j}/"
            row = L.new_record(build, "dfn", element["transition"])
            put_fields(row.raw, order, transition_fields, entry, what=here)
            put_unknown(row.raw, entry.get("unknown"), what=here)
            if build == "switch" and entry.get("stored_table_index") is not None:
                index = entry["stored_table_index"]
                if isinstance(index, bool) or not isinstance(index, int):
                    raise FormatError(f"{here}stored_table_index: expected a whole number", 0)
                struct.pack_into(order + "i", row.raw, _TABLE_INDEX, index)
            transitions.append(row)
        populations = []
        for j, entry in enumerate(_list(table.get("populations"), f"{what}populations")):
            here = f"{what}populations/{j}/"
            row = L.new_record(build, "dfn", element["population"])
            put_fields(row.raw, order, population_fields, entry, what=here)
            put_unknown(row.raw, entry.get("unknown"), what=here)
            name = entry.get("name", "")
            if not isinstance(name, str):
                raise FormatError(f"{here}name: expected text", 0)
            data = name.encode("utf-8")
            if len(data) >= NAME_SIZE or b"\0" in data:
                raise FormatError(f"{here}name: at most {NAME_SIZE - 1} bytes of UTF-8 without a zero byte", 0)
            row.raw[4:4 + len(data)] = data
            populations.append(row)
        _set(record, _TRANSITIONS_PAIR, transitions)
        _set(record, _POPULATIONS_PAIR, populations)
        tables.append(record)
    _set(top, _TOP_PAIR, tables)
    from .effects import _Pooler

    tree = L.SnoTree(build, "dfn", header_bytes(view, "dfn"), top)
    _Pooler(tree).run(tree.top, L.BODY)  # equal blocks are stored once, as the stored files hold them
    return L.write_tree(tree, derive=True)
