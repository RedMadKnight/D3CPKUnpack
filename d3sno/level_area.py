"""Level areas (``.lvl``, group 22) and timed events (``.tme``, group 60) as views (stage 42).

A level area is the part of a world that the map, the waypoints and the spawning rules name: ``Act 1 - Old
Ruins``, a dungeon level, a boss arena. The view gives its parent and open-world display areas and its server
data: the gizmo spawns by gizmo location (what a gizmo marker of each location index may become: chests, shrines,
wells, with spawn counts, a no-spawn chance, a condition and weighted choices) and the spawn populations (named
monster populations with a weight, farming multipliers, pick counts and spawn groups; each group has a
distribution, density or exact count, chance, team, type, condition and the monsters it spawns, with rarity,
count and spread). A timed event holds one duration.

Record offsets (``data/f62_layouts.tsv``; the PS3 places of the older revision come from the files, by comparing
PS3 files with the Switch file of the same name):

``LevelAreaDefinition`` (40 bytes; PS3 32): ``dwFlags`` 0x0C, ``snoParentLevelArea`` 0x10,
``snoOpenWorldDisplayLevelArea`` 0x14 (group 22; on PS3 both words are 0 in every file, so the PS3 view has
neither), ``ptServerData`` pair 0x20 (PS3 0x18).

``LevelAreaServerData`` (864 bytes; PS3 9200): ``snoLevelAreaOverrideForGizmoLocs`` 0x00 (PS3 0x10),
``tGizmoLocSet.arSpawnArray[0..51]`` 16 bytes each from 0x08, the entry pair at +8 (PS3: 26 of 352 bytes from
0x20, the pair at +0, the other 344 bytes kept as ``unknown``), ``snoLevelAreaOverrideForSpawns`` 0x348 (no known
PS3 place), the population count 0x34C (PS3 0x23D8) and ``arSpawnPopulations`` pair 0x358 (PS3 0x23E8).

``GizmoLocSpawnEntry`` (40 bytes): ``nSpawnMin`` 0, ``nSpawnMax`` 4, ``snoRequiredQuest`` 8, ``dwFlags`` 0x0C,
``flNoSpawnChance`` 0x10 (a fraction), ``snoCondition`` 0x14 (group 51), ``arChoice`` pair 0x20.
PS3 (20 bytes): spawn min 0, spawn max 4 and one choice's ``SNOName`` at 8 (group and handle, group 1 for every
actor); the word at 0x10 stays ``unknown``.

``GizmoLocSpawnChoice`` (20 bytes): ``snonameToSpawn`` 0 (``SNOName``: group, handle), ``bForceRandomFacing`` 8,
``flWeight`` 0x0C, ``nMaxTimesPicked`` 0x10.

``LevelAreaSpawnPopulation`` (152 bytes; PS3 128): ``szName`` 0 (64 bytes), ``nWeight`` 0x40,
``flFarmingDensityMult`` 0x44, ``flFarmingUnitMult`` 0x48, ``arSpawnGroupPickCounts[4]`` 0x4C,
``arMaxSpawnGroupPickCounts[4]`` 0x5C, the group count 0x6C, ``arSpawnGroups`` pair 0x78,
``arDungeonFinderWeatherSNOs`` pair 0x88 (group 47) and ``snoDungeonFinderOverrideBossEncounter`` 0x90 (group 15;
neither on PS3).

``LevelAreaSpawnGroup`` (56 bytes; PS3 48): ``eSpawnDistribution`` 0 (``SpawnGroupDistribution``),
``flSpawnDensity`` 4, ``flSpawnChance`` 8, ``nSpawnExactCount`` 0x0C, the item count 0x10, ``arSpawnItems`` pair
0x20, ``eTeam`` 0x28 (``gTeamNames``), ``eType`` 0x2C, ``snoCondition`` 0x30 (group 51; not on PS3).

``LevelAreaSpawnItem`` (32 bytes, all builds): ``snonameToSpawn`` 0, ``eMonsterRarity`` 8 (``gMonsterRarity``),
``nSpawnCountMin`` 0x0C, ``nSpawnCountMax`` 0x10, ``nSpawnSpreadMin`` 0x14, ``nSpawnSpreadMax`` 0x18,
``flFarmingUnitMult`` 0x1C.

``TimedEventDefinition`` (16 bytes): ``dwDuration`` 0x0C, in ticks (60 a second).

The count words follow their lists (``s14_count_links.tsv``); they are not in the view. A file points equal blocks
at one block (every stored file does, on every build); ``write_level_area`` does the same.
"""

from __future__ import annotations

import csv
import struct
from functools import lru_cache

from .binary import ByteView, FormatError, build_order
from .record_view import (Field, check_view, covered, header_bytes, header_view, put_fields, put_unknown,
                          read_fields, unknown_bytes)
from .sno import group_by_extension, group_by_id, parse_header

__all__ = ["read_level_area", "write_level_area", "read_timed_event", "write_timed_event", "LEVEL_AREA_FORMAT",
           "TIMED_EVENT_FORMAT", "FORMAT_VERSION"]

LEVEL_AREA_FORMAT = "d3sno-level-area"
TIMED_EVENT_FORMAT = "d3sno-timed-event"
FORMAT_VERSION = 1
_LEVEL_AREA, _CONDITION, _WEATHER, _ENCOUNTER = 22, 51, 47, 15
NAME_SIZE = 64

_TOP = [Field("flags", 0x0C, "uint"), Field("parent_level_area", 0x10, "sno", _LEVEL_AREA),
        Field("open_world_display_level_area", 0x14, "sno", _LEVEL_AREA)]
_TOP_PS3 = _TOP[:1]  # the PS3 words at 0x10 and 0x14 are 0 in every file: no level-area links there
_CHOICE = [Field("force_random_facing", 8, "bool"), Field("weight", 0x0C, "float"),
           Field("max_times_picked", 0x10, "int")]
_ENTRY = [Field("spawn_min", 0, "int"), Field("spawn_max", 4, "int"), Field("required_quest", 8, "int"),
          Field("flags", 0x0C, "uint"), Field("no_spawn_chance", 0x10, "float"),
          Field("condition", 0x14, "sno", _CONDITION)]
_ENTRY_PS3 = [Field("spawn_min", 0, "int"), Field("spawn_max", 4, "int")]
_POPULATION = [Field("weight", 0x40, "int"), Field("farming_density_mult", 0x44, "float"),
               Field("farming_unit_mult", 0x48, "float")]
_PICKS = (("spawn_group_pick_counts", 0x4C), ("max_spawn_group_pick_counts", 0x5C))
_BOSS_OVERRIDE = Field("dungeon_finder_override_boss_encounter", 0x90, "sno", _ENCOUNTER)
_GROUP = [Field("spawn_density", 4, "float"), Field("spawn_chance", 8, "float"),
          Field("spawn_exact_count", 0x0C, "int"), Field("team", 0x28, "team"), Field("type", 0x2C, "int")]
_GROUP_CONDITION = Field("condition", 0x30, "sno", _CONDITION)
_ITEM = [Field("count_min", 0x0C, "int"), Field("count_max", 0x10, "int"), Field("spread_min", 0x14, "int"),
         Field("spread_max", 0x18, "int"), Field("farming_unit_mult", 0x1C, "float")]


@lru_cache(maxsize=None)
def _enum_names(table: str, key: str) -> dict[int, str]:
    """``{value: name}`` of an enum: ``f58_enums.tsv`` (``<enum> value <name> <value>``) or ``cov_enums_core.tsv``
    (``tag_value:<name> <value> <name>``)."""
    from .datafiles import DATA

    out = {}
    with open(DATA / table, encoding="utf-8", newline="") as handle:
        for row in csv.reader(handle, delimiter="\t"):
            if table == "f58_enums.tsv" and len(row) >= 4 and row[0] == key and row[1] == "value":
                out[int(row[3])] = row[2]
            elif table != "f58_enums.tsv" and len(row) >= 3 and row[0] == key and row[2]:
                out[int(row[1])] = row[2]
    return out


def _named(value: int, table: str, key: str) -> dict:
    return {"value": value, "name": _enum_names(table, key).get(value)}


def _named_value(view: dict, key: str, what: str) -> int:
    value = view.get(key)
    if value is None:
        return 0
    if isinstance(value, dict):
        value = value.get("value")
    if isinstance(value, bool) or not isinstance(value, int):
        raise FormatError(f"{what}{key}: expected an object with a whole-number \"value\"", 0)
    return value


# --- SNONames and names ------------------------------------------------------------------------------------

def _snoname(raw: bytes, order: str, at: int, names=None) -> dict:
    """An ``SNOName`` (group, handle): ``{"group": "<ext>", "handle": n, "path": ...}``; a group the table does not
    know stays a number."""
    group, handle = struct.unpack_from(order + "ii", raw, at)
    info = group_by_id(group)
    if info is None:
        return {"group": group, "handle": handle}
    out = {"group": info.extension, "handle": handle}
    name = names.get((group & 0xFFFFFFFF, handle & 0xFFFFFFFF)) if names else None
    if name is not None:
        out["path"] = f"{info.name}\\{name}.{info.extension}"
    return out


def _put_snoname(out: bytearray, order: str, at: int, value, what: str) -> None:
    if value is None:
        struct.pack_into(order + "ii", out, at, 0, 0)
        return
    if not isinstance(value, dict):
        raise FormatError(f"{what}: expected an object with \"group\" and \"handle\"", 0)
    group, handle = value.get("group"), value.get("handle")
    if isinstance(group, str):
        info = group_by_extension(group)
        if info is None:
            raise FormatError(f"{what}: unknown group {group!r}", 0)
        group = info.id
    for part, number in (("group", group), ("handle", handle)):
        if isinstance(number, bool) or not isinstance(number, int):
            raise FormatError(f"{what}: {part} {number!r} is not a whole number", 0)
    try:
        struct.pack_into(order + "ii", out, at, group, handle)
    except struct.error as exc:
        raise FormatError(f"{what}: {exc}", 0) from None


def _read_name(raw: bytes) -> tuple[str | None, int]:
    """``szName``: the text up to the first zero byte and the bytes it covers (with that zero)."""
    stored = bytes(raw[:NAME_SIZE])
    end = stored.find(b"\0")
    text = stored if end < 0 else stored[:end]
    try:
        return text.decode("utf-8"), min(len(text) + 1, NAME_SIZE)
    except UnicodeDecodeError:
        return None, 0


def _put_name(out: bytearray, name, what: str) -> None:
    if name is None:
        return
    if not isinstance(name, str):
        raise FormatError(f"{what}name: expected text", 0)
    data = name.encode("utf-8")
    if len(data) > NAME_SIZE or b"\0" in data:
        raise FormatError(f"{what}name: at most {NAME_SIZE} bytes of UTF-8 without a zero byte", 0)
    out[:len(data)] = data


# --- the tree ------------------------------------------------------------------------------------------------

class _Shape:
    """The pair slots of one build's records, from the layout table."""

    def __init__(self, build: str) -> None:
        from . import sno_layout as L

        self.build, self.order = build, build_order(build)
        self.top = L.top_record(build, "lvl")

        def slot(record: str, element: str | None = None, kind: str | None = None):
            for s in L.pair_slots(build, "lvl", record):
                if (element is None or s.field.element == element) and (kind is None or s.field.kind == kind):
                    return s
            return None

        self.server_slot = slot(self.top, kind="array")
        self.server = self.server_slot.field.element
        self.gizmo_slots = [s for s in L.pair_slots(build, "lvl", self.server)
                            if s.field.element == "GizmoLocSpawnEntry"]
        self.population_slot = slot(self.server, "LevelAreaSpawnPopulation")
        self.entry = "GizmoLocSpawnEntry"
        self.choice_slot = slot(self.entry, "GizmoLocSpawnChoice")
        self.population = "LevelAreaSpawnPopulation"
        self.group_slot = slot(self.population, "LevelAreaSpawnGroup")
        self.weather_slot = slot(self.population, "SNO")
        self.group = "LevelAreaSpawnGroup"
        self.item_slot = slot(self.group, "LevelAreaSpawnItem")
        self.counts = {link.pair_offset: link.count_offset for name in (self.server, self.population, self.group)
                       for link in L.count_links(build, "lvl", name)}
        self.ps3 = build == "ps3"

    def size(self, name: str) -> int:
        from . import sno_layout as L

        return L.record_layout(self.build, "lvl", name).size

    def pair_ranges(self, name: str) -> list[tuple[int, int]]:
        """The pair words and count words of a record: written by the layout, not by the view."""
        from . import sno_layout as L

        out = []
        for s in L.pair_slots(self.build, "lvl", name):
            out.append((s.offset, 8))
            if s.offset in self.counts:
                out.append((self.counts[s.offset], 4))
        return out


def _elements(record, slot) -> list:
    value = record.pairs.get(slot.offset) if slot is not None else None
    if value is None or value.block is None:
        return []
    if value.alias_of is not None or value.block.extra or value.size is not None:
        raise FormatError(f"{slot.path}: a block the view cannot give back", slot.offset)
    return list(value.block.elements or ())


def _value_words(record, slot, order: str) -> list[int]:
    value = record.pairs.get(slot.offset) if slot is not None else None
    if value is None or value.block is None:
        return []
    data = value.block.data or b""
    if value.size is not None or len(data) % 4:
        raise FormatError(f"{slot.path}: a block the view cannot give back", slot.offset)
    return list(struct.unpack(f"{order}{len(data) // 4}i", data))


def _keep(document: dict, raw: bytes, taken) -> dict:
    found = unknown_bytes(raw, taken)
    if found:
        document["unknown"] = found
    return document


# --- reading -------------------------------------------------------------------------------------------------

def read_level_area(data: bytes, build: str | None = None, names=None) -> dict:
    """The view of one ``.lvl`` file. ``names`` (optional) maps ``(group, handle)`` to an index name."""
    from . import sno_layout as L

    header = parse_header(data, build)
    tree = L.parse_tree(data, "lvl", build)
    if tree.trailing:
        raise FormatError(f"{len(tree.trailing)} bytes after the last block", len(data) - len(tree.trailing))
    shape = _Shape(tree.build)
    order = shape.order
    raw = bytes(tree.top.raw)
    document = {"format": LEVEL_AREA_FORMAT, "version": FORMAT_VERSION, "build": tree.build, "handle": header.handle,
                "header": header_view(header)}
    top = _TOP_PS3 if shape.ps3 else _TOP
    document.update(read_fields(raw, order, top, names))
    document["server_data"] = [_read_server(shape, record, names) for record in _elements(tree.top, shape.server_slot)]
    return _keep(document, raw, [(0, 4)] + covered(top) + shape.pair_ranges(shape.top))


def _gizmo_override(shape: _Shape) -> Field:
    return Field("gizmo_override_level_area", 0x10 if shape.ps3 else 0, "sno", _LEVEL_AREA)


def _spawn_override(shape: _Shape) -> list:
    return [] if shape.ps3 else [Field("spawn_override_level_area", 0x348, "sno", _LEVEL_AREA)]


def _read_server(shape: _Shape, record, names) -> dict:
    raw = bytes(record.raw)
    fields = [_gizmo_override(shape)] + _spawn_override(shape)
    out = read_fields(raw, shape.order, fields, names)
    gizmos = {}
    for k, slot in enumerate(shape.gizmo_slots):
        entries = [_read_entry(shape, e, names) for e in _elements(record, slot)]
        if entries:
            gizmos[str(k)] = entries
    out["gizmo_spawns"] = gizmos
    out["populations"] = [_read_population(shape, e, names) for e in _elements(record, shape.population_slot)]
    return _keep(out, raw, covered(fields) + shape.pair_ranges(shape.server))


def _read_entry(shape: _Shape, record, names) -> dict:
    raw = bytes(record.raw)
    if shape.ps3:
        out = read_fields(raw, shape.order, _ENTRY_PS3, names)
        out["actor"] = _snoname(raw, shape.order, 8, names)
        return _keep(out, raw, covered(_ENTRY_PS3) + [(8, 8)])
    out = read_fields(raw, shape.order, _ENTRY, names)
    choices = []
    for element in _elements(record, shape.choice_slot):
        eraw = bytes(element.raw)
        choice = {"actor": _snoname(eraw, shape.order, 0, names)}
        choice.update(read_fields(eraw, shape.order, _CHOICE, names))
        choices.append(_keep(choice, eraw, [(0, 8)] + covered(_CHOICE)))
    out["choices"] = choices
    return _keep(out, raw, covered(_ENTRY) + shape.pair_ranges(shape.entry))


def _population_fields(shape: _Shape) -> list:
    return _POPULATION + ([] if shape.ps3 else [_BOSS_OVERRIDE])


def _read_population(shape: _Shape, record, names) -> dict:
    raw = bytes(record.raw)
    view = ByteView(raw, shape.order)
    name, name_size = _read_name(raw)
    out = {"name": name}
    fields = _population_fields(shape)
    out.update(read_fields(raw, shape.order, fields, names))
    taken = [(0, name_size)] + covered(fields) + shape.pair_ranges(shape.population)
    for key, at in _PICKS:
        out[key] = [view.i32(at + 4 * k, key) for k in range(4)]
        taken.append((at, 16))
    if shape.weather_slot is not None:
        out["dungeon_finder_weathers"] = [_link(_WEATHER, h, names) for h in
                                          _value_words(record, shape.weather_slot, shape.order)]
    out["spawn_groups"] = [_read_group(shape, e, names) for e in _elements(record, shape.group_slot)]
    return _keep(out, raw, taken)


def _link(group: int, handle: int, names) -> dict | None:
    from .record_view import link

    return link(group, handle, names)


def _group_fields(shape: _Shape) -> list:
    return _GROUP + ([] if shape.ps3 else [_GROUP_CONDITION])


def _read_group(shape: _Shape, record, names) -> dict:
    raw = bytes(record.raw)
    out = {"distribution": _named(ByteView(raw, shape.order).i32(0, "distribution"), "f58_enums.tsv",
                                  "SpawnGroupDistribution")}
    fields = _group_fields(shape)
    out.update(read_fields(raw, shape.order, fields, names))
    items = []
    for element in _elements(record, shape.item_slot):
        eraw = bytes(element.raw)
        item = {"actor": _snoname(eraw, shape.order, 0, names),
                "rarity": _named(ByteView(eraw, shape.order).i32(8, "rarity"), "cov_enums_core.tsv",
                                 "tag_value:gMonsterRarity")}
        item.update(read_fields(eraw, shape.order, _ITEM, names))
        items.append(_keep(item, eraw, [(0, 12)] + covered(_ITEM)))
    out["items"] = items
    return _keep(out, raw, [(0, 4)] + covered(fields) + shape.pair_ranges(shape.group))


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


def _set(record, slot, elements: list) -> None:
    from . import sno_layout as L

    record.pairs[slot.offset] = L.PairValue(L.Block(elements=elements) if elements else None)


def write_level_area(view: dict) -> bytes:
    """The ``.lvl`` file of a level-area view (the count words follow the lists; equal blocks are shared)."""
    from . import sno_layout as L
    from .effects import _Pooler

    build = check_view(view, LEVEL_AREA_FORMAT)
    shape = _Shape(build)
    order = shape.order
    top = L.new_record(build, "lvl", shape.top)
    put_fields(top.raw, order, _TOP_PS3 if shape.ps3 else _TOP, view)
    put_unknown(top.raw, view.get("unknown"))
    struct.pack_into(order + "i", top.raw, 0, view["handle"])
    servers = []
    for k, server in enumerate(_list(view.get("server_data"), "server_data")):
        servers.append(_write_server(shape, server, f"server_data/{k}/"))
    _set(top, shape.server_slot, servers)
    tree = L.SnoTree(build, "lvl", header_bytes(view, "lvl"), top)
    _Pooler(tree).run(tree.top, L.BODY)
    return L.write_tree(tree, derive=True)


def _write_server(shape: _Shape, view: dict, what: str):
    from . import sno_layout as L

    record = L.new_record(shape.build, "lvl", shape.server)
    put_fields(record.raw, shape.order, [_gizmo_override(shape)] + _spawn_override(shape), view, what=what)
    put_unknown(record.raw, view.get("unknown"), what=what)
    gizmos = view.get("gizmo_spawns") or {}
    if not isinstance(gizmos, dict):
        raise FormatError(f"{what}gizmo_spawns: expected an object of lists by gizmo location", 0)
    for key, entries in gizmos.items():
        if not (isinstance(key, str) and key.isdigit() and int(key) < len(shape.gizmo_slots)):
            raise FormatError(f"{what}gizmo_spawns: {key!r} is not a gizmo location 0 to "
                              f"{len(shape.gizmo_slots) - 1}", 0)
        here = f"{what}gizmo_spawns/{key}"
        _set(record, shape.gizmo_slots[int(key)],
             [_write_entry(shape, e, f"{here}/{k}/") for k, e in enumerate(_list(entries, here))])
    populations = _list(view.get("populations"), f"{what}populations")
    _set(record, shape.population_slot,
         [_write_population(shape, p, f"{what}populations/{k}/") for k, p in enumerate(populations)])
    return record


def _write_entry(shape: _Shape, view: dict, what: str):
    from . import sno_layout as L

    record = L.new_record(shape.build, "lvl", shape.entry)
    if shape.ps3:
        put_fields(record.raw, shape.order, _ENTRY_PS3, view, what=what)
        _put_snoname(record.raw, shape.order, 8, view.get("actor"), f"{what}actor")
        put_unknown(record.raw, view.get("unknown"), what=what)
        return record
    put_fields(record.raw, shape.order, _ENTRY, view, what=what)
    put_unknown(record.raw, view.get("unknown"), what=what)
    choices = []
    for k, choice in enumerate(_list(view.get("choices"), f"{what}choices")):
        here = f"{what}choices/{k}/"
        element = L.new_record(shape.build, "lvl", shape.choice_slot.field.element)
        _put_snoname(element.raw, shape.order, 0, choice.get("actor"), f"{here}actor")
        put_fields(element.raw, shape.order, _CHOICE, choice, what=here)
        put_unknown(element.raw, choice.get("unknown"), what=here)
        choices.append(element)
    _set(record, shape.choice_slot, choices)
    return record


def _write_population(shape: _Shape, view: dict, what: str):
    from . import sno_layout as L
    from .record_view import link_handle

    record = L.new_record(shape.build, "lvl", shape.population)
    _put_name(record.raw, view.get("name"), what)
    put_fields(record.raw, shape.order, _population_fields(shape), view, what=what)
    for key, at in _PICKS:
        values = view.get(key) or [0, 0, 0, 0]
        if not isinstance(values, list) or len(values) != 4 or any(
                isinstance(v, bool) or not isinstance(v, int) for v in values):
            raise FormatError(f"{what}{key}: expected a list of four whole numbers", 0)
        try:
            struct.pack_into(shape.order + "4i", record.raw, at, *values)
        except struct.error as exc:
            raise FormatError(f"{what}{key}: {exc}", 0) from None
    put_unknown(record.raw, view.get("unknown"), what=what)
    if shape.weather_slot is not None:
        weathers = view.get("dungeon_finder_weathers") or []
        if not isinstance(weathers, list):
            raise FormatError(f"{what}dungeon_finder_weathers: expected a list", 0)
        handles = [link_handle(w, f"{what}dungeon_finder_weathers/{k}") for k, w in enumerate(weathers)]
        data = struct.pack(f"{shape.order}{len(handles)}i", *handles)
        record.pairs[shape.weather_slot.offset] = L.PairValue(L.Block(data) if data else None)
    groups = _list(view.get("spawn_groups"), f"{what}spawn_groups")
    _set(record, shape.group_slot, [_write_group(shape, g, f"{what}spawn_groups/{k}/") for k, g in enumerate(groups)])
    return record


def _write_group(shape: _Shape, view: dict, what: str):
    from . import sno_layout as L

    record = L.new_record(shape.build, "lvl", shape.group)
    struct.pack_into(shape.order + "i", record.raw, 0, _named_value(view, "distribution", what))
    put_fields(record.raw, shape.order, _group_fields(shape), view, what=what)
    put_unknown(record.raw, view.get("unknown"), what=what)
    items = []
    for k, item in enumerate(_list(view.get("items"), f"{what}items")):
        here = f"{what}items/{k}/"
        element = L.new_record(shape.build, "lvl", shape.item_slot.field.element)
        _put_snoname(element.raw, shape.order, 0, item.get("actor"), f"{here}actor")
        struct.pack_into(shape.order + "i", element.raw, 8, _named_value(item, "rarity", here))
        put_fields(element.raw, shape.order, _ITEM, item, what=here)
        put_unknown(element.raw, item.get("unknown"), what=here)
        items.append(element)
    _set(record, shape.item_slot, items)
    return record


# --- timed events --------------------------------------------------------------------------------------------

_TIMED = [Field("duration", 0x0C, "ticks")]


def read_timed_event(data: bytes, build: str | None = None, names=None) -> dict:
    """The view of one ``.tme`` file: its duration in ticks and seconds."""
    from .record_view import read_tree

    tree, header, _ = read_tree(data, "tme", build)
    raw = bytes(tree.top.raw)
    document = {"format": TIMED_EVENT_FORMAT, "version": FORMAT_VERSION, "build": tree.build,
                "handle": header.handle, "header": header_view(header)}
    document.update(read_fields(raw, build_order(tree.build), _TIMED, names))
    return _keep(document, raw, [(0, 4)] + covered(_TIMED))


def write_timed_event(view: dict) -> bytes:
    """The ``.tme`` file of a timed-event view (``seconds`` is not read)."""
    from . import sno_layout as L
    from .record_view import build_file

    build = check_view(view, TIMED_EVENT_FORMAT)
    raw = bytearray(L.record_layout(build, "tme", L.top_record(build, "tme")).size)
    put_fields(raw, build_order(build), _TIMED, view)
    put_unknown(raw, view.get("unknown"))
    return build_file(view, "tme", bytes(raw))
