"""Acts (``.act``, group 56), quest ranges (``.qsr``, group 58) and accolades (``.aco``, group 66) as views
(stage 41).

An act lists its quests in order, its waypoints (the waypoint map: world, level area, the three button images,
the quest range in which the waypoint shows, the zone label and the place on the map), the default start location
and six start-location overrides, each for a quest range. A quest range is a list of ranges from a quest step to a
quest step. An accolade has only an icon.

Record offsets (the record starts at file 0x10; the names are those of ``data/f62_layouts.tsv``):

``.act`` (4,192 bytes Switch, 4,200 Xbox 360, 1,040 PS3): the quest list pair at 0x0C (``ActQuestInfo``: one quest
link, group 31), then the waypoints, the default start and the overrides.

=============== ============== ================================================================================
Switch / 360    PS3            fields
=============== ============== ================================================================================
0x20 + 40n      0x20 + 36n     ``WaypointInfo``, 100 slots (PS3: 25). Switch: dwFlags +0, snoWorld +4,
                               snoLevelArea +8, hWaypointButtonNormal / MouseOver / Pushed +0xC to +0x14,
                               snoQuestRange +0x18, hZoneLabel +0x1C, pointMapLocation x, y +0x20, +0x24.
                               PS3: snoWorld +0, snoLevelArea +4, the buttons +8 to +0x10, snoQuestRange +0x1C,
                               hZoneLabel +0x20; no flags and no map place; its words at +0x14 and +0x18 are
                               kept under the waypoint's ``unknown``
0xFC0           0x3A4          ``tStartLocDefault``: snoWorld, uEntranceGUID, snoDestLevelArea
0xFCC + 24n     0x3B0 + 16n    ``aStartLocOverride[0..5]``: the start location, snoQuestRange; Switch also
                               snoHubWorld +0x10 and bDisallowReturnToTown +0x14
0x105C          --             Xbox 360 only: a DungeonFinder file (group 69) of the act's number
=============== ============== ================================================================================

The PS3 and Xbox 360 places come from the files (the PS3 rows of the table do not fit together): every value equals
the Switch value of the same act at the place given. The view lists the waypoints up to the last one that is not
empty (Switch and Xbox 360: flags 1, no world, no level area, no buttons, no quest range, no label, map place 0, 0;
PS3: the same without flags and place); the writer fills the other slots with empty ones.

``.qsr``: Switch and Xbox 360 (32 bytes) hold a count at 0x0C and the range list's pair at 0x18 (``QuestRange``, 16
bytes: tStart.snoQuest, tStart.nStepUID, tEnd.snoQuest, tEnd.nStepUID); the count equals the list's length in every
file and the writer sets it. PS3 (28 bytes) holds exactly one range, inline at 0x0C.

``.aco`` (16 bytes): ``hIcon`` at 0x0C (PS3: the only word after the record header).

``write_act``, ``write_quest_range`` and ``write_accolade`` build the file from the view alone.
"""

from __future__ import annotations

import struct

from .binary import FormatError, build_order
from .record_view import (Field, build_file, check_view, covered, header_view, put_fields, put_unknown, read_fields,
                          read_tree, unknown_bytes)

__all__ = ["read_act", "write_act", "read_quest_range", "write_quest_range", "read_accolade", "write_accolade",
           "ACT_FORMAT", "QUEST_RANGE_FORMAT", "ACCOLADE_FORMAT", "FORMAT_VERSION", "WAYPOINT_SLOTS",
           "START_OVERRIDES"]

ACT_FORMAT = "d3sno-act"
QUEST_RANGE_FORMAT = "d3sno-quest-range"
ACCOLADE_FORMAT = "d3sno-accolade"
FORMAT_VERSION = 1
_QUEST, _WORLD, _LEVEL_AREA, _QUEST_RANGE, _DUNGEON_FINDER = 31, 48, 22, 58, 69

WAYPOINT_SLOTS = {"switch": 100, "x360": 100, "ps3": 25}
START_OVERRIDES = 6
_WAYPOINTS = 0x20
_WAYPOINT_SIZE = {"switch": 40, "x360": 40, "ps3": 36}
_DEFAULT = {"switch": 0xFC0, "x360": 0xFC0, "ps3": 0x3A4}
_OVERRIDE_SIZE = {"switch": 24, "x360": 24, "ps3": 16}
_X360_DUNGEON_FINDER = 0x105C
_QUESTS_PAIR = 0x0C

_BUTTONS = ("normal", "mouse_over", "pushed")
_WAYPOINT = {
    "switch": [Field("flags", 0, "uint"), Field("world", 4, "sno", _WORLD), Field("level_area", 8, "sno", _LEVEL_AREA),
               *[Field(f"button_{key}", 12 + 4 * k, "uint") for k, key in enumerate(_BUTTONS)],
               Field("quest_range", 24, "sno", _QUEST_RANGE), Field("zone_label", 28, "uint"),
               Field("map_x", 32, "int"), Field("map_y", 36, "int")],
    "ps3": [Field("world", 0, "sno", _WORLD), Field("level_area", 4, "sno", _LEVEL_AREA),
            *[Field(f"button_{key}", 8 + 4 * k, "uint") for k, key in enumerate(_BUTTONS)],
            Field("quest_range", 28, "sno", _QUEST_RANGE), Field("zone_label", 32, "uint")],
}
_WAYPOINT["x360"] = _WAYPOINT["switch"]
_EMPTY_WAYPOINT = {"switch": struct.pack("<Iii3IiIii", 1, -1, -1, 0, 0, 0, -1, 0xFFFFFFFF, 0, 0),
                   "x360": struct.pack(">Iii3IiIii", 1, -1, -1, 0, 0, 0, -1, 0xFFFFFFFF, 0, 0),
                   "ps3": struct.pack(">ii3IIIiI", -1, -1, 0, 0, 0, 0, 0, -1, 0xFFFFFFFF)}
_LOCATION = [Field("world", 0, "sno", _WORLD), Field("entrance_guid", 4, "int"),
             Field("level_area", 8, "sno", _LEVEL_AREA)]
_OVERRIDE = {"switch": [Field("quest_range", 12, "sno", _QUEST_RANGE), Field("hub_world", 16, "sno", _WORLD),
                        Field("disallow_return_to_town", 20, "bool")],
             "ps3": [Field("quest_range", 12, "sno", _QUEST_RANGE)]}
_OVERRIDE["x360"] = _OVERRIDE["switch"]

_RANGE = [Field("start_quest", 0, "sno", _QUEST), Field("start_step", 4, "int"), Field("end_quest", 8, "sno", _QUEST),
          Field("end_step", 12, "int")]
_RANGE_COUNT, _RANGE_PAIR, _PS3_RANGE = 0x0C, 0x18, 0x0C
_ICON = [Field("icon", 0x0C, "uint")]


def _document(form: str, tree, header) -> dict:
    return {"format": form, "version": FORMAT_VERSION, "build": tree.build, "handle": header.handle,
            "header": header_view(header)}


def _unknown(document: dict, raw: bytes, taken, start: int = 0, end: int | None = None) -> dict:
    found = unknown_bytes(raw, taken, start, end)
    if found:
        document["unknown"] = found
    return document


def _top(build: str, ext: str) -> bytearray:
    from . import sno_layout as L

    return bytearray(L.record_layout(build, ext, L.top_record(build, ext)).size)


def _pair_path(build: str, ext: str) -> str:
    from . import sno_layout as L

    return L.pair_slots(build, ext, L.top_record(build, ext))[0].path


# --- acts ----------------------------------------------------------------------------------------------------

def _read_waypoint(raw: bytes, at: int, build: str, order: str, names) -> dict:
    fields = _WAYPOINT[build]
    values = read_fields(raw, order, fields, names, at)
    waypoint = {key: values[key] for key in ("world", "level_area", "quest_range", "zone_label")}
    waypoint["buttons"] = {key: values[f"button_{key}"] for key in _BUTTONS}
    if "flags" in values:
        waypoint["flags"] = {"value": values["flags"], "bits": [b for b in range(32) if values["flags"] >> b & 1]}
        waypoint["map_location"] = [values["map_x"], values["map_y"]]
    return _unknown(waypoint, raw, covered(fields), at, at + _WAYPOINT_SIZE[build])


def _read_location(raw: bytes, at: int, order: str, names) -> dict:
    return read_fields(raw, order, _LOCATION, names, at)


def read_act(data: bytes, build: str | None = None, names=None) -> dict:
    """The view of one ``.act`` file. ``names`` (optional) maps ``(group, handle)`` to an index name."""
    tree, header, arrays = read_tree(data, "act", build)
    build = tree.build
    order = build_order(build)
    raw = bytes(tree.top.raw)
    quest = [Field("quest", 0, "sno", _QUEST)]
    quests = []
    for element in next(iter(arrays.values())):
        quests.append(_unknown(read_fields(element, order, quest, names), element, covered(quest)))
    size = _WAYPOINT_SIZE[build]
    slots = [raw[_WAYPOINTS + size * k:_WAYPOINTS + size * (k + 1)] for k in range(WAYPOINT_SLOTS[build])]
    used = len(slots)
    while used and slots[used - 1] == _EMPTY_WAYPOINT[build]:
        used -= 1
    waypoints = [_read_waypoint(raw, _WAYPOINTS + size * k, build, order, names) for k in range(used)]
    default = _DEFAULT[build]
    overrides = []
    for n in range(START_OVERRIDES):
        at = default + 12 + _OVERRIDE_SIZE[build] * n
        override = {"start": _read_location(raw, at, order, names)}
        override.update(read_fields(raw, order, _OVERRIDE[build], names, at))
        overrides.append(override)
    document = _document(ACT_FORMAT, tree, header)
    document.update(quests=quests, waypoints=waypoints, start_location=_read_location(raw, default, order, names),
                    start_location_overrides=overrides)
    taken = [(0, 4), (_QUESTS_PAIR, 8), (_WAYPOINTS, size * len(slots)),
             (default, 12 + _OVERRIDE_SIZE[build] * START_OVERRIDES)]
    if build == "x360":
        document["dungeon_finder"] = read_fields(raw, order, [Field("x", _X360_DUNGEON_FINDER, "sno", _DUNGEON_FINDER)],
                                                 names)["x"]
        taken.append((_X360_DUNGEON_FINDER, 4))
    # unknown bytes of the waypoints inside their used slots are under each waypoint; those of empty slots are not
    # kept apart (the empty slots are equal to the empty waypoint)
    return _unknown(document, raw, taken)


def write_act(view: dict) -> bytes:
    """The ``.act`` file of an act view."""
    build = check_view(view, ACT_FORMAT)
    order = build_order(build)
    raw = _top(build, "act")
    size = _WAYPOINT_SIZE[build]
    waypoints = view.get("waypoints", [])
    if not isinstance(waypoints, list) or len(waypoints) > WAYPOINT_SLOTS[build]:
        raise FormatError(f"waypoints: a list of at most {WAYPOINT_SLOTS[build]} on {build}", 0)
    for k in range(WAYPOINT_SLOTS[build]):
        at = _WAYPOINTS + size * k
        if k >= len(waypoints):
            raw[at:at + size] = _EMPTY_WAYPOINT[build]
            continue
        waypoint = waypoints[k]
        if not isinstance(waypoint, dict):
            raise FormatError(f"waypoints/{k}: expected an object", 0)
        values = dict(waypoint)
        values.update({f"button_{key}": (waypoint.get("buttons") or {}).get(key) for key in _BUTTONS})
        flags = waypoint.get("flags")
        values["flags"] = flags.get("value") if isinstance(flags, dict) else flags
        place = waypoint.get("map_location") or [0, 0]
        if not isinstance(place, list) or len(place) != 2:
            raise FormatError(f"waypoints/{k}/map_location: expected [x, y]", 0)
        values["map_x"], values["map_y"] = place
        put_fields(raw, order, _WAYPOINT[build], values, at, what=f"waypoints/{k}/")
        put_unknown(raw, waypoint.get("unknown"), at, size, what=f"waypoints/{k}/")
    default = _DEFAULT[build]
    put_fields(raw, order, _LOCATION, view.get("start_location") or {}, default, what="start_location/")
    overrides = view.get("start_location_overrides", [])
    if not isinstance(overrides, list) or len(overrides) > START_OVERRIDES:
        raise FormatError(f"start_location_overrides: a list of at most {START_OVERRIDES}", 0)
    for n in range(START_OVERRIDES):
        at = default + 12 + _OVERRIDE_SIZE[build] * n
        override = overrides[n] if n < len(overrides) else {}
        if not isinstance(override, dict):
            raise FormatError(f"start_location_overrides/{n}: expected an object", 0)
        put_fields(raw, order, _LOCATION, override.get("start") or {}, at, what=f"start_location_overrides/{n}/")
        put_fields(raw, order, _OVERRIDE[build], override, at, what=f"start_location_overrides/{n}/")
    if build == "x360":
        put_fields(raw, order, [Field("dungeon_finder", _X360_DUNGEON_FINDER, "sno", _DUNGEON_FINDER)], view)
    put_unknown(raw, view.get("unknown"))
    quests = view.get("quests", [])
    if not isinstance(quests, list):
        raise FormatError("quests: expected a list", 0)
    elements = []
    for k, quest in enumerate(quests):
        out = bytearray(4)
        put_fields(out, order, [Field("quest", 0, "sno", _QUEST)], quest if isinstance(quest, dict) else {},
                   what=f"quests/{k}/")
        put_unknown(out, quest.get("unknown") if isinstance(quest, dict) else None, what=f"quests/{k}/")
        elements.append(bytes(out))
    return build_file(view, "act", bytes(raw), {_pair_path(build, "act"): elements})


# --- quest ranges --------------------------------------------------------------------------------------------

def _read_range(raw: bytes, at: int, order: str, names) -> dict:
    values = read_fields(raw, order, _RANGE, names, at)
    return {"start": {"quest": values["start_quest"], "step": values["start_step"]},
            "end": {"quest": values["end_quest"], "step": values["end_step"]}}


def read_quest_range(data: bytes, build: str | None = None, names=None) -> dict:
    """The view of one ``.qsr`` file. ``names`` (optional) maps ``(group, handle)`` to an index name. A step of -1
    is none (the whole quest)."""
    tree, header, arrays = read_tree(data, "qsr", build)
    order = build_order(tree.build)
    raw = bytes(tree.top.raw)
    document = _document(QUEST_RANGE_FORMAT, tree, header)
    if tree.build == "ps3":
        document["ranges"] = [_read_range(raw, _PS3_RANGE, order, names)]
        return _unknown(document, raw, [(0, 4)] + covered(_RANGE, _PS3_RANGE))
    elements = next(iter(arrays.values()))
    ranges = []
    for element in elements:
        ranges.append(_unknown(_read_range(element, 0, order, names), element, covered(_RANGE)))
    document["ranges"] = ranges
    count = struct.unpack_from(order + "i", raw, _RANGE_COUNT)[0]
    if count != len(ranges):
        document["count"] = count  # the stored count word, when it is not the list's length
    return _unknown(document, raw, [(0, 4), (_RANGE_COUNT, 4), (_RANGE_PAIR, 8)])


def _range_values(entry, what: str) -> dict:
    if not isinstance(entry, dict):
        raise FormatError(f"{what}: expected an object", 0)
    start, end = entry.get("start") or {}, entry.get("end") or {}
    return {"start_quest": start.get("quest"), "start_step": start.get("step", -1), "end_quest": end.get("quest"),
            "end_step": end.get("step", -1)}


def write_quest_range(view: dict) -> bytes:
    """The ``.qsr`` file of a quest-range view (PS3: exactly one range)."""
    build = check_view(view, QUEST_RANGE_FORMAT)
    order = build_order(build)
    raw = _top(build, "qsr")
    ranges = view.get("ranges", [])
    if not isinstance(ranges, list):
        raise FormatError("ranges: expected a list", 0)
    if build == "ps3":
        if len(ranges) != 1:
            raise FormatError("ranges: a PS3 quest range holds exactly one range", 0)
        put_fields(raw, order, _RANGE, _range_values(ranges[0], "ranges/0"), _PS3_RANGE, what="ranges/0/")
        put_unknown(raw, view.get("unknown"))
        return build_file(view, "qsr", bytes(raw))
    elements = []
    for k, entry in enumerate(ranges):
        out = bytearray(16)
        put_fields(out, order, _RANGE, _range_values(entry, f"ranges/{k}"), what=f"ranges/{k}/")
        put_unknown(out, entry.get("unknown"), what=f"ranges/{k}/")
        elements.append(bytes(out))
    struct.pack_into(order + "i", raw, _RANGE_COUNT, view.get("count", len(ranges)))
    put_unknown(raw, view.get("unknown"))
    return build_file(view, "qsr", bytes(raw), {_pair_path(build, "qsr"): elements})


# --- accolades -----------------------------------------------------------------------------------------------

def read_accolade(data: bytes, build: str | None = None, names=None) -> dict:
    """The view of one ``.aco`` file."""
    tree, header, _ = read_tree(data, "aco", build)
    raw = bytes(tree.top.raw)
    document = _document(ACCOLADE_FORMAT, tree, header)
    document.update(read_fields(raw, build_order(tree.build), _ICON))
    return _unknown(document, raw, [(0, 4)] + covered(_ICON))


def write_accolade(view: dict) -> bytes:
    """The ``.aco`` file of an accolade view."""
    build = check_view(view, ACCOLADE_FORMAT)
    raw = _top(build, "aco")
    put_fields(raw, build_order(build), _ICON, view)
    put_unknown(raw, view.get("unknown"))
    return build_file(view, "aco", bytes(raw))
