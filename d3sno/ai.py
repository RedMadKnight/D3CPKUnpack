"""AI behaviours (``.aib``, group 3) and AI states (``.ais``, group 4) as views (stage 41).

A behaviour is a list of eight state slots; each slot links an AI state file (``"states"``, null when empty).
A state has two decisions (``arDecision[0]``, ``arDecision[1]``), each a list of entries. An entry is one thing the
monster may do: its power, the target type, a movement style, the conditions that must hold, a weight and
priority, cool-up and cool-down times, and ``state_switch``: the behaviour's state slot (0 to 7) the monster goes
to, -1 for none. ``state_switch`` is a slot number of the behaviour that uses the state: the eight slots and the
values 0 to 7 match, read from the data (no table names it).

Record offsets (the record starts at file 0x10; the names are those of ``data/f62_layouts.tsv``):

``.aib`` (48 bytes; 44 on PS3, without ``dwPad``):

====== ======== ==================== ====================================================================
0x0C   8 x SNO  arAIState[0..7]      AI state files (group 4)
0x2C   u32      dwPad                0; not on PS3
====== ======== ==================== ====================================================================

``.ais`` (64 bytes): two ``AIDecision`` records of 24 bytes at 0x10 and 0x28, each an entry count at +0 and the
entry list's pair at +0x10. The count equals the list's length in every file; the writer sets it.

The four times are whole 32-bit words of ticks (60 a second): the table names them ``TIME_SHORT`` (16 bits), but
cool-downs of 600,000 and 6,000,000 ticks fill the upper half on every build.

``AIEntry`` (184 bytes on Switch and Xbox 360; 128 on PS3):

=========== =========== ============== ==========================================================================
Switch/360  PS3         name           view
=========== =========== ============== ==========================================================================
0x00        0x00        dwPriority     ``priority``
0x04        0x04        dwCoolUpMin    ``cool_up.min``: ticks
0x08        0x08        dwCoolUpDelta  ``cool_up.random``: ticks, a random extra up to this
0x0C        0x0C        dwWeight       ``weight``
0x10 + 28n  0x10 + 28n  arCondition[n] ``conditions``: five on Switch and Xbox 360, three on PS3
0x9C        0x64        snoPower       ``power`` (group 29)
0xA0        0x68        gbidMovement.. ``movement_style``: a game-balance id
0xA4        0x6C        ePowerTarget.. ``power_target_type`` (no names known)
0xA8        0x70        dwCoolDownMin  ``cool_down.min``: ticks
0xAC        0x74        dwCoolDownDe.. ``cool_down.random``: ticks
0xB0        0x78        eCoolDown      ``cool_down_type`` (no names known)
0xB4        0x7C        eStateSwitch   ``state_switch``: a state slot of the behaviour, -1 none
=========== =========== ============== ==========================================================================

``AICondition`` (28 bytes): Switch and Xbox 360 ``eCondition`` +0, ``eConditionTargetType`` +4, four float
parameters +8, ``snoPower`` +24. PS3: ``eCondition`` +0, ``eConditionTargetType`` +4, a word of its own at +8
(0 to 3; kept under the condition's ``unknown``), the four parameters at +12; no power. The view lists the
conditions up to the last one that is not empty (condition -1, target -1, parameters 0, power -1); the writer fills
the rest with empty ones. Condition and target-type numbers have no names in the tables.

``write_ai_behavior`` and ``write_ai_state`` build the file from the view alone.
"""

from __future__ import annotations

import struct

from .binary import FormatError, build_order
from .record_view import (Field, build_file, check_view, covered, header_view, put_fields, put_unknown, read_fields,
                          read_tree, unknown_bytes)

__all__ = ["read_ai_behavior", "write_ai_behavior", "read_ai_state", "write_ai_state", "BEHAVIOR_FORMAT",
           "STATE_FORMAT", "FORMAT_VERSION", "STATE_SLOTS", "ENTRY_SIZE", "CONDITIONS"]

BEHAVIOR_FORMAT = "d3sno-ai-behavior"
STATE_FORMAT = "d3sno-ai-state"
FORMAT_VERSION = 1
STATE_SLOTS = 8
_STATES = 0x0C
_STATE_GROUP, _POWER_GROUP = 4, 29
ENTRY_SIZE = {"switch": 184, "x360": 184, "ps3": 128}
CONDITIONS = {"switch": 5, "x360": 5, "ps3": 3}
_CONDITION_SIZE = 28
_DECISIONS = (0x10, 0x28)  # AIDecision records in the state record: count at +0, pair at +0x10
_PAIR = 0x10

_HEAD = [Field("priority", 0x00, "int"), Field("weight", 0x0C, "int")]
_COOL_UP = [Field("min", 0x04, "ticks"), Field("random", 0x08, "ticks")]
_TAIL = {
    "switch": 0x9C, "x360": 0x9C, "ps3": 0x64,
}
_TAIL_FIELDS = [Field("power", 0x00, "sno", _POWER_GROUP), Field("movement_style", 0x04, "gbid"),
                Field("power_target_type", 0x08, "int"), Field("cool_down_type", 0x14, "int"),
                Field("state_switch", 0x18, "int")]
_COOL_DOWN = [Field("min", 0x0C, "ticks"), Field("random", 0x10, "ticks")]
_CONDITION = {
    "switch": [Field("condition", 0, "int"), Field("target_type", 4, "int"), Field("p0", 8, "float"),
               Field("p1", 12, "float"), Field("p2", 16, "float"), Field("p3", 20, "float"),
               Field("power", 24, "sno", _POWER_GROUP)],
    "ps3": [Field("condition", 0, "int"), Field("target_type", 4, "int"), Field("p0", 12, "float"),
            Field("p1", 16, "float"), Field("p2", 20, "float"), Field("p3", 24, "float")],
}
_CONDITION["x360"] = _CONDITION["switch"]
_EMPTY_CONDITION = {"switch": struct.pack("<iiffffi", -1, -1, 0, 0, 0, 0, -1),
                    "x360": struct.pack(">iiffffi", -1, -1, 0, 0, 0, 0, -1),
                    "ps3": struct.pack(">iiiffff", -1, -1, 0, 0, 0, 0, 0)}


def _with_unknown(document: dict, raw: bytes, taken, start: int = 0, end: int | None = None) -> dict:
    found = unknown_bytes(raw, taken, start, end)
    if found:
        document["unknown"] = found
    return document


# --- behaviours ----------------------------------------------------------------------------------------------

def _behavior_fields() -> list:
    return [Field(f"state{k}", _STATES + 4 * k, "sno", _STATE_GROUP) for k in range(STATE_SLOTS)]


def read_ai_behavior(data: bytes, build: str | None = None, names=None) -> dict:
    """The view of one ``.aib`` file. ``names`` (optional) maps ``(group, handle)`` to an index name."""
    tree, header, _ = read_tree(data, "aib", build)
    raw = bytes(tree.top.raw)
    fields = _behavior_fields()
    values = read_fields(raw, build_order(tree.build), fields, names)
    document = {"format": BEHAVIOR_FORMAT, "version": FORMAT_VERSION, "build": tree.build, "handle": header.handle,
                "header": header_view(header), "states": [values[f.key] for f in fields]}
    return _with_unknown(document, raw, [(0, 4)] + covered(fields))


def write_ai_behavior(view: dict) -> bytes:
    """The ``.aib`` file of a behaviour view."""
    from . import sno_layout as L

    build = check_view(view, BEHAVIOR_FORMAT)
    states = view.get("states", [])
    if not isinstance(states, list) or len(states) > STATE_SLOTS:
        raise FormatError(f"states: a list of at most {STATE_SLOTS} links", 0)
    raw = bytearray(L.record_layout(build, "aib", L.top_record(build, "aib")).size)
    values = {f"state{k}": states[k] if k < len(states) else None for k in range(STATE_SLOTS)}
    order = build_order(build)
    put_fields(raw, order, _behavior_fields(), values, what="states/")
    put_unknown(raw, view.get("unknown"))
    return build_file(view, "aib", bytes(raw))


# --- states --------------------------------------------------------------------------------------------------

def _read_condition(raw: bytes, at: int, build: str, order: str, names) -> dict:
    fields = _CONDITION[build]
    values = read_fields(raw, order, fields, names, at)
    condition = {"condition": values["condition"], "target_type": values["target_type"],
                 "params": [values["p0"], values["p1"], values["p2"], values["p3"]]}
    if "power" in values:
        condition["power"] = values["power"]
    return _with_unknown(condition, raw, covered(fields), at, at + _CONDITION_SIZE)


def _read_entry(raw: bytes, build: str, order: str, names) -> dict:
    head = read_fields(raw, order, _HEAD, names)
    tail_at = _TAIL[build]
    tail = read_fields(raw, order, _TAIL_FIELDS, names, tail_at)
    count = CONDITIONS[build]
    stored = [raw[0x10 + _CONDITION_SIZE * n:0x10 + _CONDITION_SIZE * (n + 1)] for n in range(count)]
    used = count
    while used and stored[used - 1] == _EMPTY_CONDITION[build]:
        used -= 1
    entry = {
        "priority": head["priority"], "weight": head["weight"],
        "cool_up": read_fields(raw, order, _COOL_UP, names),
        "cool_down": read_fields(raw, order, _COOL_DOWN, names, tail_at),
        "conditions": [_read_condition(raw, 0x10 + _CONDITION_SIZE * n, build, order, names) for n in range(used)],
        **{k: tail[k] for k in ("power", "movement_style", "power_target_type", "cool_down_type", "state_switch")},
    }
    taken = covered(_HEAD) + covered(_COOL_UP) + [(0x10, _CONDITION_SIZE * count)] + \
        covered(_TAIL_FIELDS, tail_at) + covered(_COOL_DOWN, tail_at)
    return _with_unknown(entry, raw, taken)


def read_ai_state(data: bytes, build: str | None = None, names=None) -> dict:
    """The view of one ``.ais`` file. ``names`` (optional) maps ``(group, handle)`` to an index name."""
    tree, header, arrays = read_tree(data, "ais", build)
    order = build_order(tree.build)
    raw = bytes(tree.top.raw)
    paths = list(arrays)
    decisions = []
    for n, at in enumerate(_DECISIONS):
        entries = [_read_entry(e, tree.build, order, names) for e in arrays[paths[n]]]
        count = struct.unpack_from(order + "i", raw, at)[0]
        decision = {"entries": entries}
        if count != len(entries):
            decision["count"] = count  # the stored count word, when it is not the list's length
        decisions.append(decision)
    document = {"format": STATE_FORMAT, "version": FORMAT_VERSION, "build": tree.build, "handle": header.handle,
                "header": header_view(header), "decisions": decisions}
    taken = [(0, 4)] + [(at, 4) for at in _DECISIONS] + [(at + _PAIR, 8) for at in _DECISIONS]
    return _with_unknown(document, raw, taken)


def _condition_bytes(condition: dict, build: str, order: str, what: str) -> bytes:
    if not isinstance(condition, dict):
        raise FormatError(f"{what}: expected an object", 0)
    params = condition.get("params", [0, 0, 0, 0])
    if not isinstance(params, list) or len(params) != 4:
        raise FormatError(f"{what}params: expected 4 numbers", 0)
    out = bytearray(_CONDITION_SIZE)
    values = {"condition": condition.get("condition", -1), "target_type": condition.get("target_type", -1),
              "power": condition.get("power"), **{f"p{k}": params[k] for k in range(4)}}
    put_fields(out, order, _CONDITION[build], values, what=what)
    put_unknown(out, condition.get("unknown"), what=what)
    return bytes(out)


def _entry_bytes(entry: dict, build: str, order: str, what: str) -> bytes:
    if not isinstance(entry, dict):
        raise FormatError(f"{what}: expected an object", 0)
    out = bytearray(ENTRY_SIZE[build])
    put_fields(out, order, _HEAD, entry, what=what)
    put_fields(out, order, _COOL_UP, entry.get("cool_up") or {}, what=what + "cool_up/")
    tail_at = _TAIL[build]
    values = dict(entry)
    values.setdefault("state_switch", -1)
    values.setdefault("power_target_type", -1)
    values.setdefault("cool_down_type", -1)
    put_fields(out, order, _TAIL_FIELDS, values, tail_at, what=what)
    put_fields(out, order, _COOL_DOWN, entry.get("cool_down") or {}, tail_at, what=what + "cool_down/")
    conditions = entry.get("conditions", [])
    count = CONDITIONS[build]
    if not isinstance(conditions, list) or len(conditions) > count:
        raise FormatError(f"{what}conditions: a list of at most {count} on {build}", 0)
    for n in range(count):
        at = 0x10 + _CONDITION_SIZE * n
        out[at:at + _CONDITION_SIZE] = (_condition_bytes(conditions[n], build, order, f"{what}conditions/{n}/")
                                        if n < len(conditions) else _EMPTY_CONDITION[build])
    put_unknown(out, entry.get("unknown"), what=what)
    return bytes(out)


def write_ai_state(view: dict) -> bytes:
    """The ``.ais`` file of a state view."""
    from . import sno_layout as L

    build = check_view(view, STATE_FORMAT)
    order = build_order(build)
    decisions = view.get("decisions")
    if not isinstance(decisions, list) or len(decisions) != len(_DECISIONS):
        raise FormatError(f"decisions: a list of {len(_DECISIONS)}", 0)
    raw = bytearray(L.record_layout(build, "ais", L.top_record(build, "ais")).size)
    paths = [slot.path for slot in L.pair_slots(build, "ais", L.top_record(build, "ais"))]
    arrays = {}
    for n, (decision, at) in enumerate(zip(decisions, _DECISIONS)):
        entries = decision.get("entries", []) if isinstance(decision, dict) else None
        if not isinstance(entries, list):
            raise FormatError(f"decisions/{n}/entries: expected a list", 0)
        arrays[paths[n]] = [_entry_bytes(e, build, order, f"decisions/{n}/entries/{k}/") for k, e in enumerate(entries)]
        struct.pack_into(order + "i", raw, at, decision.get("count", len(entries)))
    put_unknown(raw, view.get("unknown"))
    return build_file(view, "ais", bytes(raw), arrays)
