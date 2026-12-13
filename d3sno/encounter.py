"""Encounters (``.enc``, group 15), boss encounters (``.bos``, group 64) and adventures (``.adv``, group 2) as
views (stage 41).

An encounter is a marker actor (``symbol``) that the game replaces by one of its spawn options, picked by weight:
the view lists each option's actor, weight, ``chance_percent`` (its weight over the total, for reading), team and,
on Switch, the condition that must hold. A boss encounter names the boss fight: its text labels, the quest range
in which it runs, its worlds and scripts, and how it resets. An adventure places an adventure marker actor with a
marker set, a radius kept free of spawns and a random rotation.

Record offsets (the record starts at file 0x10; the names are those of ``data/f62_layouts.tsv``):

``.enc`` (32 bytes): ``snoSymbol`` 0x0C (actor), ``arSpawnOptions`` pair 0x18. ``EncounterSpawnOption`` is 16 bytes
on Switch (``snoSpawn`` +0 actor, ``nWeight`` +4, ``eTeam`` +8, ``snoCondition`` +0xC, group 51), 12 bytes on Xbox
360 (no condition) and 16 bytes on PS3, whose word at +0xC is not a condition (0 or a small number; kept under
the option's ``unknown``). ``eTeam`` is named by ``gTeamNames``.

``.adv`` (36 bytes, all builds): ``snoSymbolActor`` 0x0C, ``wdNoSpawnRadius`` 0x10 (world units),
``aRotationMin`` 0x14, ``aRotationMax`` 0x18, ``aRotationStep`` 0x1C (radians), ``snoMarkerSet`` 0x20.

``.bos`` (104 bytes Switch and Xbox 360, 88 PS3):

====== ====== ===================================== =================================================================
Switch PS3    name                                  view
====== ====== ===================================== =================================================================
0x0C   0x0C   hEncounterNameLabel ... hTauntText..  ``labels``: four text-label hashes (name, information,
                                                    instruction to join, taunt)
0x1C   0x1C   hMural                                ``mural``
0x20   0x20   bResetOnFail                          ``reset_on_fail``
0x24   0x24   bWorkAsPortalBeforeQuestRange         ``work_as_portal_before_quest_range``
0x28   0x28   bCleanupMonstersAndPowers             ``cleanup_monsters_and_powers``
0x2C   0x2C   bResetQuestStep                       ``reset_quest_step``
0x30   --     bAlwaysWorkAsPortalInOpenWorldGames   ``always_work_as_portal_in_open_world_games``
0x34   --     bShowUIInSinglePlayer                 ``show_ui_in_single_player``
0x38   0x30   uEntranceGUID                         ``entrance_guid``
0x3C   0x34   flFadeInTime                          ``fade_in_time`` (no unit in the tables)
0x40   0x38   snoQuestRange                         ``quest_range`` (group 58)
0x44   0x3C   arrWorlds[0..3]                       ``worlds`` (group 48)
0x54   0x4C   arrScripts[0..2]                      ``scripts`` (group 35)
0x60   --     snoWaypointLevelArea                  ``waypoint_level_area`` (group 22)
0x64   --     snoActor                              ``actor`` (group 1)
====== ====== ===================================== =================================================================

The PS3 places come from the files: every PS3 value equals the Switch value of the same boss at the place given.

``write_encounter``, ``write_boss_encounter`` and ``write_adventure`` build the file from the view alone.
"""

from __future__ import annotations

from .binary import FormatError, build_order
from .record_view import (Field, build_file, check_view, covered, header_view, put_fields, put_unknown, read_fields,
                          read_tree, unknown_bytes)

__all__ = ["read_encounter", "write_encounter", "read_boss_encounter", "write_boss_encounter", "read_adventure",
           "write_adventure", "ENCOUNTER_FORMAT", "BOSS_FORMAT", "ADVENTURE_FORMAT", "FORMAT_VERSION",
           "OPTION_SIZE", "adventure_placement", "PLACEMENT_RULE"]

ENCOUNTER_FORMAT = "d3sno-encounter"
BOSS_FORMAT = "d3sno-boss-encounter"
ADVENTURE_FORMAT = "d3sno-adventure"
FORMAT_VERSION = 1
_ACTOR, _CONDITION, _MARKER_SET, _QUEST_RANGE, _WORLD, _SCRIPT, _LEVEL_AREA = 1, 51, 24, 58, 48, 35, 22

OPTION_SIZE = {"switch": 16, "x360": 12, "ps3": 16}
_SYMBOL = [Field("symbol", 0x0C, "sno", _ACTOR)]
_ENCOUNTER_PAIR = 0x18
_OPTION = [Field("actor", 0, "sno", _ACTOR), Field("weight", 4, "int"), Field("team", 8, "team")]
_OPTION_CONDITION = Field("condition", 12, "sno", _CONDITION)

_ADVENTURE = [Field("symbol_actor", 0x0C, "sno", _ACTOR), Field("no_spawn_radius", 0x10, "float"),
              Field("rotation_min", 0x14, "angle"), Field("rotation_max", 0x18, "angle"),
              Field("rotation_step", 0x1C, "angle"), Field("marker_set", 0x20, "sno", _MARKER_SET)]

_LABELS = ("name", "information", "instruction_join", "taunt")
_BOSS_FLAGS = ("reset_on_fail", "work_as_portal_before_quest_range", "cleanup_monsters_and_powers",
               "reset_quest_step")


def _boss_fields(build: str) -> list:
    fields = [Field(f"label_{key}", 0x0C + 4 * k, "uint") for k, key in enumerate(_LABELS)]
    fields.append(Field("mural", 0x1C, "uint"))
    fields += [Field(key, 0x20 + 4 * k, "bool") for k, key in enumerate(_BOSS_FLAGS)]
    at = 0x30
    if build != "ps3":
        fields += [Field("always_work_as_portal_in_open_world_games", 0x30, "bool"),
                   Field("show_ui_in_single_player", 0x34, "bool")]
        at = 0x38
    fields += [Field("entrance_guid", at, "int"), Field("fade_in_time", at + 4, "float"),
               Field("quest_range", at + 8, "sno", _QUEST_RANGE)]
    fields += [Field(f"world{k}", at + 12 + 4 * k, "sno", _WORLD) for k in range(4)]
    fields += [Field(f"script{k}", at + 28 + 4 * k, "sno", _SCRIPT) for k in range(3)]
    if build != "ps3":
        fields += [Field("waypoint_level_area", 0x60, "sno", _LEVEL_AREA), Field("actor", 0x64, "sno", _ACTOR)]
    return fields


def _document(form: str, tree, header) -> dict:
    return {"format": form, "version": FORMAT_VERSION, "build": tree.build, "handle": header.handle,
            "header": header_view(header)}


def _unknown(document: dict, raw: bytes, taken) -> dict:
    found = unknown_bytes(raw, taken)
    if found:
        document["unknown"] = found
    return document


def _top(build: str, ext: str) -> bytearray:
    from . import sno_layout as L

    return bytearray(L.record_layout(build, ext, L.top_record(build, ext)).size)


# --- encounters ----------------------------------------------------------------------------------------------

def _option_fields(build: str) -> list:
    return _OPTION + ([_OPTION_CONDITION] if build == "switch" else [])


def read_encounter(data: bytes, build: str | None = None, names=None) -> dict:
    """The view of one ``.enc`` file. ``names`` (optional) maps ``(group, handle)`` to an index name."""
    tree, header, arrays = read_tree(data, "enc", build)
    order = build_order(tree.build)
    raw = bytes(tree.top.raw)
    fields = _option_fields(tree.build)
    options = []
    for element in next(iter(arrays.values())):
        option = read_fields(element, order, fields, names)
        options.append(_unknown(option, element, covered(fields)))
    total = sum(o["weight"] for o in options)
    for option in options:
        option["chance_percent"] = round(100 * option["weight"] / total, 4) if total > 0 else None
    document = _document(ENCOUNTER_FORMAT, tree, header)
    document.update(read_fields(raw, order, _SYMBOL, names))
    document.update(spawn_options=options, total_weight=total)
    return _unknown(document, raw, [(0, 4)] + covered(_SYMBOL) + [(_ENCOUNTER_PAIR, 8)])


def write_encounter(view: dict) -> bytes:
    """The ``.enc`` file of an encounter view (``chance_percent`` and ``total_weight`` are not read)."""
    from . import sno_layout as L

    build = check_view(view, ENCOUNTER_FORMAT)
    order = build_order(build)
    raw = _top(build, "enc")
    put_fields(raw, order, _SYMBOL, view)
    put_unknown(raw, view.get("unknown"))
    options = view.get("spawn_options", [])
    if not isinstance(options, list):
        raise FormatError("spawn_options: expected a list", 0)
    fields = _option_fields(build)
    elements = []
    for k, option in enumerate(options):
        if not isinstance(option, dict):
            raise FormatError(f"spawn_options/{k}: expected an object", 0)
        out = bytearray(OPTION_SIZE[build])
        put_fields(out, order, fields, option, what=f"spawn_options/{k}/")
        put_unknown(out, option.get("unknown"), what=f"spawn_options/{k}/")
        elements.append(bytes(out))
    path = L.pair_slots(build, "enc", L.top_record(build, "enc"))[0].path
    return build_file(view, "enc", bytes(raw), {path: elements})


# --- boss encounters -----------------------------------------------------------------------------------------

def read_boss_encounter(data: bytes, build: str | None = None, names=None) -> dict:
    """The view of one ``.bos`` file. ``names`` (optional) maps ``(group, handle)`` to an index name."""
    tree, header, _ = read_tree(data, "bos", build)
    raw = bytes(tree.top.raw)
    fields = _boss_fields(tree.build)
    values = read_fields(raw, build_order(tree.build), fields, names)
    document = _document(BOSS_FORMAT, tree, header)
    document["labels"] = {key: values.pop(f"label_{key}") for key in _LABELS}
    document["worlds"] = [values.pop(f"world{k}") for k in range(4)]
    document["scripts"] = [values.pop(f"script{k}") for k in range(3)]
    document.update(values)
    return _unknown(document, raw, [(0, 4)] + covered(fields))


def _fixed_list(view: dict, key: str, count: int) -> list:
    found = view.get(key, [])
    if not isinstance(found, list) or len(found) > count:
        raise FormatError(f"{key}: a list of at most {count}", 0)
    return found + [None] * (count - len(found))


def write_boss_encounter(view: dict) -> bytes:
    """The ``.bos`` file of a boss-encounter view."""
    build = check_view(view, BOSS_FORMAT)
    raw = _top(build, "bos")
    values = dict(view)
    labels = view.get("labels") or {}
    if not isinstance(labels, dict):
        raise FormatError("labels: expected an object", 0)
    values.update({f"label_{key}": labels.get(key) for key in _LABELS})
    values.update({f"world{k}": v for k, v in enumerate(_fixed_list(view, "worlds", 4))})
    values.update({f"script{k}": v for k, v in enumerate(_fixed_list(view, "scripts", 3))})
    put_fields(raw, build_order(build), _boss_fields(build), values)
    put_unknown(raw, view.get("unknown"))
    return build_file(view, "bos", bytes(raw))


# --- adventures ----------------------------------------------------------------------------------------------

def read_adventure(data: bytes, build: str | None = None, names=None, marker_set: bytes | None = None) -> dict:
    """The view of one ``.adv`` file. ``names`` (optional) maps ``(group, handle)`` to an index name. With
    ``marker_set`` (the bytes of the ``.mrk`` file the adventure names), the view also holds ``placement``
    (``adventure_placement``)."""
    tree, header, _ = read_tree(data, "adv", build)
    raw = bytes(tree.top.raw)
    document = _document(ADVENTURE_FORMAT, tree, header)
    document.update(read_fields(raw, build_order(tree.build), _ADVENTURE, names))
    document = _unknown(document, raw, [(0, 4)] + covered(_ADVENTURE))
    if marker_set is not None:
        document["placement"] = adventure_placement(document, marker_set, names)
    return document


# Stage 45: how an adventure's markers are placed. The positions and turns come from the files; the composition is
# the one d3sno uses to place a scene's markers in a world (``world.lay_out_world``), not checked against the game
# for adventures.
PLACEMENT_RULE = (
    "Marker positions and turns are relative to the adventure's origin (0, 0, 0), the place of the gizmo location "
    "that chose the adventure. One turn about the vertical (z) axis is picked from 'rotation'; a marker's place is "
    "the location's place plus its position turned by the location's turn and then the picked turn, and its own "
    "turn is composed after them. 'no_spawn_radius' (world units, around the origin) and 'no_spawn_circles' "
    "(x, y, radius in the marker set's space) keep other spawns out. 'symbol_actor' is an actor link of the "
    "adventure itself, not a marker. The marker set's label is -1 (always active) in every stored adventure, so "
    "its markers have no label of their own; conditions are only the markers' own tags (for example Quest Range, "
    "Start Disabled, Disabled In Open World Games).")


def _rotation_choices(view: dict) -> dict:
    def degrees(key):
        value = view.get(key)
        return value.get("degrees") if isinstance(value, dict) else value

    low, high, step = degrees("rotation_min"), degrees("rotation_max"), degrees("rotation_step")
    if None in (low, high, step):
        return {"kind": "unknown"}
    if step > 0 and high >= low:
        count = int((high - low) / step + 1e-3) + 1
        return {"kind": "steps", "degrees": [round(low + k * step, 4) for k in range(count)]}
    if low == high:
        return {"kind": "fixed", "degrees": [low]}
    return {"kind": "range", "from_degrees": low, "to_degrees": high}


def _plain(value):
    if isinstance(value, float):
        return float(f"{value:.7g}")
    if isinstance(value, (int, str)) or value is None:
        return value
    return str(value)


def adventure_placement(view: dict, marker_set: bytes, names=None) -> dict:
    """The marker set of an adventure view, resolved: every marker with its type, link, position, turn (and its
    yaw in degrees when it only turns about z), tags by name and links, plus the rotation choices and the rule
    (``PLACEMENT_RULE``)."""
    import math

    from . import world
    from .record_view import link
    from .tags import name_records

    found = world.parse_marker_set(marker_set, view.get("build"))
    special = set(found.special_indices)
    markers = []
    for index, marker in enumerate(found.markers):
        x, y, z, w = marker.rotation
        entry = {
            "index": index,
            "type": marker.type_name or marker.type,
            "name_hash": marker.name_hash,
            "reference": link(marker.group, marker.handle, names) if marker.group >= 0 else None,
            "position": [_plain(v) for v in marker.position],
            "rotation": [_plain(v) for v in marker.rotation],
        }
        if abs(x) < 1e-4 and abs(y) < 1e-4:
            entry["yaw_degrees"] = _plain(math.degrees(2 * math.atan2(z, w)))
        tags = []
        for record in name_records(marker.tags, "marker"):
            tag = {"tag": f"0x{record.record.tag:X}", "name": record.name, "value": _plain(record.record.value)}
            if record.value_name is not None:
                tag["value_name"] = record.value_name
            tags.append(tag)
        if tags:
            entry["tags"] = tags
        if marker.links:
            entry["links"] = [list(pair) for pair in marker.links]
        if index in special:
            entry["special"] = True
        markers.append(entry)
    low, high = found.bounds
    return {
        "marker_set": link(24, found.header.handle, names),
        "rotation": _rotation_choices(view),
        "no_spawn_radius": view.get("no_spawn_radius"),
        "no_spawn_circles": [[_plain(v) for v in circle] for circle in found.circles],
        "bounds": {"min": [_plain(v) for v in low], "max": [_plain(v) for v in high]},
        "label": found.label,
        "always_active": found.always_active,
        "flags": found.flags,
        "markers": markers,
        "rule": PLACEMENT_RULE,
    }


def write_adventure(view: dict) -> bytes:
    """The ``.adv`` file of an adventure view (``degrees`` and ``placement`` are not read)."""
    build = check_view(view, ADVENTURE_FORMAT)
    raw = _top(build, "adv")
    put_fields(raw, build_order(build), _ADVENTURE, view)
    put_unknown(raw, view.get("unknown"))
    return build_file(view, "adv", bytes(raw))
