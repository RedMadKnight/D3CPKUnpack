"""Script events of a ``.pow``: the handlers its script defines, the buff events it enables,
and the message dispatcher its template selects (``07_scripts.md``; stage 50).

Only names and tables are kept here; the reading is a walk over the Lua 5.1 bytecode.

- ``ENTRY_NAMES``: the engine's entry-point names, in its order (``07_scripts.md``,
  "Entry-point names and how a handler is called").
- ``BUFF_EVENTS``: the 36 buff event suffixes in the engine's order. The handler of event
  ``e`` of buff ``n`` is the global function ``Buff<n><suffix>``; it runs only after
  ``Hydra.PowerBuffEnable<suffix>(buff[, flag])`` (``PeriodicEffect``:
  ``(buff, seconds, flag)``). ``buff`` is what ``Hydra.PowerCreateBuff`` returned:
  ``PowerCreateBuff(n, flag, duration)`` makes buff ``n``; ``PowerCreateBuff(flag,
  duration)`` takes as ``n`` the number of buffs the power has made so far.
- ``EVENT_FLAGS``: what the optional flag of an enable call means, by the engine's field
  names.
- ``TEMPLATE_DISPATCHERS``: the message handler the engine uses for each power template
  (``TAG_POWER_TEMPLATE``) when the power has a script.
"""

from __future__ import annotations

import re

from .luachunk import LuaChunk, OPCODES, parse_chunk

ENTRY_NAMES = (
    "OnCreate", "OnStart", "OnContact0", "OnContact1", "OnContact2", "OnContact3",
    "OnProjectileImpact", "OnProjectileWallBounce", "OnProjectileToadIdle",
    "OnEnd", "OnInterrupt", "OnBossEncounterCleanup",
)

BUFF_EVENTS = (
    "PeriodicEffect", "OnDoDamageEffect", "OnHitEffect", "OnFirstHitAttemptEffect",
    "OnGetHitEffect", "OnAttackEffect", "OnDodgeEffect", "OnCostEffect",
    "OnHealFromSkillEffect", "OnKillEffect", "OnAssistEffect", "OnItemPickupEffect",
    "DamageShieldEffect", "OnExpirationEffect", "OnRemovalEffect", "OnDeathEffect",
    "OnReflectEffect", "OnProjectileCreateEffect", "OnKnockbackLandEffect", "OnPetAddEffect",
    "OnMessageEffect", "OnResourceGainEffect", "OnGetHitWithCrowdControlEffect",
    "OnHitWithCrowdControlEffect", "OnEquipmentChangeEffect", "OnSkillChangeEffect",
    "OnCalloutEventEffect", "OnGizmoOperatedEffect", "OnWreckableDestroyedEffect",
    "OnTeleportedEffect", "OnPowerDamageInitEffect", "OnLootDropEffect", "OnItemSoldEffect",
    "OnLevelEffect", "OnCorpseConsumedEffect", "OnPetDismissEffect",
)
BUFF_COUNT = 32
TICKS_PER_SECOND = 60

# The flag of an enable call, for the 4 events that store it: JSON key, engine field name.
EVENT_FLAGS = {
    "PeriodicEffect": ("hits_on_first_tick", "bHitsOnFirstTick"),
    "OnHitEffect": ("trigger_on_hit_for_pets", "bTriggerOnHitForPets"),
    "OnDoDamageEffect": ("trigger_on_damage_for_pets", "bTriggerOnDamageForPets"),
    "DamageShieldEffect": ("damage_shield_on_stagger", "bProcessDamageShieldOnStaggerDamage"),
}
PERSIST_AFTER_DEATH = "PersistAfterDeath"  # not an event: clears "remove on death" (INFERRED)
ENABLE_PREFIX = "PowerBuffEnable"

# Power template value -> dispatcher of a scripted power. Templates not listed have none;
# 4, 21 and 23 use an engine-only handler (gizmo, potion, use item) and no script events.
TEMPLATE_DISPATCHERS = {
    3: "animation", 6: "animation",
    7: "non_animation", 8: "non_animation", 9: "non_animation", 11: "non_animation",
    24: "non_animation", 25: "non_animation", 35: "non_animation",
    30: "special_walk", 41: "special_walk",
    40: "looping_animation",
    4: "engine_gizmo", 21: "engine_potion", 23: "engine_use_item",
}
TEMPLATE_TAG = 0x50000  # TAG_POWER_TEMPLATE in the General map
TEMPLATE_DEFAULT = 6  # ANIMATION_POWER, the tag's default

_BUFF_NAME = re.compile(r"^Buff(\d+)(.+)$")
_OP = {name: i for i, name in enumerate(OPCODES)}
_UNKNOWN = object()
_MAX_VALUES = 8  # a register with more possible values than this is unknown
_MAX_VISITS = 64  # per instruction, while looking for the fixed point


def _fields(word: int) -> tuple[int, int, int, int, int]:
    """opcode, A, B, C, Bx of a Lua 5.1 instruction."""
    return word & 0x3F, word >> 6 & 0xFF, word >> 23 & 0x1FF, word >> 14 & 0x1FF, word >> 14


def _text(value) -> str | None:
    return value.decode("latin-1") if isinstance(value, bytes) else None


def _join(x, y):
    if x is _UNKNOWN or y is _UNKNOWN:
        return _UNKNOWN
    joined = x | y
    return joined if len(joined) <= _MAX_VALUES else _UNKNOWN


def _single(values):
    """The one value of a set, else ``_UNKNOWN``."""
    if values is _UNKNOWN or len(values) != 1:
        return _UNKNOWN
    return next(iter(values))


def _constant_function(function, upvalues: list):
    """``frozenset({("returns", values)})`` for a function whose every value-returning
    ``return`` gives a constant or a known upvalue (for example a buff index chosen by rune)."""
    code = [_fields(w) for w in function.code]
    values = set()
    for pc, (op, a, b, _, _) in enumerate(code):
        name = OPCODES[op]
        if name == "RETURN" and b == 1:
            continue  # returns nothing
        if name == "TAILCALL" or (name == "RETURN" and (b != 2 or pc == 0)):
            return _UNKNOWN
        if name != "RETURN":
            continue
        pop, pa, pb, _, pbx = code[pc - 1]
        if pa != a:
            return _UNKNOWN
        if OPCODES[pop] == "LOADK":
            values.add(function.constants[pbx])
        elif OPCODES[pop] == "GETUPVAL" and pb < len(upvalues) and upvalues[pb] is not _UNKNOWN:
            values |= upvalues[pb]
        else:
            return _UNKNOWN
    return frozenset({("returns", frozenset(values))}) if values else _UNKNOWN


class _Walk:
    """Possible register values of one Lua function, joined where paths meet.

    A value is a frozenset of possible constants (numbers, booleans, nil, strings, and the
    tags ``("global", name)``, ``("hydra", name)``, ``("buff", index, by_order)`` and
    ``("returns", values)``), or ``_UNKNOWN``. The key ``"created"`` counts the buffs this
    function made while none had an explicit index."""

    def __init__(self, function, upvalues: list):
        self.function = function
        self.upvalues = upvalues
        self.code = function.code
        self.consts = function.constants

    def upvalue(self, index: int):
        return self.upvalues[index] if index < len(self.upvalues) else _UNKNOWN

    def run(self, found: list) -> None:
        code = self.code
        if not code:
            return
        states: dict[int, dict] = {0: {"created": frozenset({0})}}
        work = [0]
        visits: dict[int, int] = {}
        while work:
            pc = work.pop()
            visits[pc] = visits.get(pc, 0) + 1
            if visits[pc] > _MAX_VISITS:
                continue
            out = self.step(pc, dict(states[pc]), None)
            for nxt in self.next_pcs(pc):
                if not 0 <= nxt < len(code):
                    continue
                if nxt not in states:
                    states[nxt] = out
                    work.append(nxt)
                    continue
                old = states[nxt]
                merged = {k: _join(old.get(k, _UNKNOWN), out.get(k, _UNKNOWN)) for k in old.keys() | out.keys()}
                if merged != old:
                    states[nxt] = merged
                    work.append(nxt)
        for pc in sorted(states):
            self.step(pc, dict(states[pc]), found)

    def next_pcs(self, pc: int) -> list[int]:
        op, _, _, c, bx = _fields(self.code[pc])
        name = OPCODES[op]
        if name in ("RETURN", "TAILCALL"):
            return []
        if name == "JMP":
            return [pc + 1 + bx - 131071]
        if name == "FORLOOP":
            return [pc + 1 + bx - 131071, pc + 1]
        if name == "FORPREP":
            return [pc + 1 + bx - 131071]
        if name in ("EQ", "LT", "LE", "TEST", "TESTSET", "TFORLOOP"):
            return [pc + 1, pc + 2]
        if name == "LOADBOOL" and c:
            return [pc + 2]
        if name == "CLOSURE":
            return [pc + 1 + self.function.protos[bx].upvalue_count]
        return [pc + 1]

    def step(self, pc: int, regs: dict, found: list | None) -> dict:
        op, a, b, c, bx = _fields(self.code[pc])
        name = OPCODES[op]
        consts = self.consts

        def get(reg):
            return regs.get(reg, _UNKNOWN)

        def rk(x):
            return frozenset({consts[x - 256]}) if x >= 256 else get(x)

        if name == "GETGLOBAL":
            regs[a] = frozenset({("global", _text(consts[bx]))})
        elif name == "GETUPVAL":
            regs[a] = self.upvalue(b)
        elif name == "GETTABLE":
            base, key = _single(get(b)), _single(rk(c))
            if base == ("global", "Hydra") and isinstance(key, bytes):
                regs[a] = frozenset({("hydra", _text(key))})
            else:
                regs[a] = _UNKNOWN
        elif name == "LOADK":
            regs[a] = frozenset({consts[bx]})
        elif name == "LOADBOOL":
            regs[a] = frozenset({bool(b)})
        elif name == "LOADNIL":
            for r in range(a, b + 1):
                regs[r] = frozenset({None})
        elif name == "MOVE":
            regs[a] = get(b)
        elif name in ("CALL", "TAILCALL"):
            func = _single(get(a))
            args = [get(r) for r in range(a + 1, a + b)] if b else None
            if found is not None and isinstance(func, tuple) and func[0] == "hydra":
                found.append((func[1], args))
            result = _UNKNOWN
            if isinstance(func, tuple) and func[0] == "returns":
                result = func[1]
            elif func == ("hydra", "PowerCreateBuff") and args:
                result = self.create_buff(args, regs)
            for r in [r for r in regs if isinstance(r, int) and r >= a]:
                regs[r] = _UNKNOWN
            regs[a] = result
        elif name == "CLOSURE":
            child = self.function.protos[bx]
            inner = []
            for k in range(child.upvalue_count):
                pop, _, pb, _, _ = _fields(self.code[pc + 1 + k])
                inner.append(get(pb) if OPCODES[pop] == "MOVE" else self.upvalue(pb))
            if found is not None:
                _Walk(child, inner).run(found)
            regs[a] = _constant_function(child, inner)
        elif name in ("SETGLOBAL", "SETUPVAL", "SETTABLE", "SETLIST", "JMP", "RETURN",
                      "EQ", "LT", "LE", "TEST", "CLOSE"):
            pass
        elif name in ("FORPREP", "FORLOOP", "TFORLOOP", "VARARG"):
            for r in [r for r in regs if isinstance(r, int) and r >= a]:
                regs[r] = _UNKNOWN
        else:
            regs[a] = _UNKNOWN
            if name == "SELF":
                regs[a + 1] = _UNKNOWN
        return regs

    @staticmethod
    def create_buff(args: list, regs: dict):
        """``PowerCreateBuff(index, flag, duration)``: buff ``index``.
        ``PowerCreateBuff(flag, duration)``: the number of buffs the power has made so far,
        followed here while every earlier buff of this function had no index either."""
        first, created = args[0], regs.get("created", _UNKNOWN)
        if len(args) == 2 and first is not _UNKNOWN and all(isinstance(v, bool) for v in first):
            if created is _UNKNOWN:
                return _UNKNOWN
            regs["created"] = frozenset(n + 1 for n in created)
            return frozenset(("buff", n, True) for n in created)
        regs["created"] = _UNKNOWN
        if first is _UNKNOWN or not all(isinstance(v, float) and v == int(v) for v in first):
            return _UNKNOWN
        return frozenset(("buff", int(v), False) for v in first)


def _calls(function, upvalues: list | None = None) -> list[tuple[str, list | None]]:
    """Calls ``Hydra.<name>(...)`` in ``function`` and the functions nested in it, each
    argument the set of its possible constant values or ``_UNKNOWN``."""
    found: list = []
    _Walk(function, upvalues or []).run(found)
    return found


def _global_functions(chunk: LuaChunk) -> list[str]:
    """Names of global functions the script defines (``CLOSURE`` then ``SETGLOBAL``)."""
    names = []
    for function in chunk.main.walk():
        closures: set[int] = set()
        for word in function.code:
            op, a, _, _, bx = _fields(word)
            if op == _OP["CLOSURE"]:
                closures.add(a)
            elif op == _OP["SETGLOBAL"]:
                text = _text(function.constants[bx])
                if a in closures and text is not None and text not in names:
                    names.append(text)
            elif op != _OP["MOVE"]:
                closures.discard(a)
    return names


def _flag_value(args: list | None, position: int):
    """A flag argument: True / False (absent or ``nil`` is False), ``_UNKNOWN`` when it is
    not one constant."""
    if args is None:
        return _UNKNOWN
    if position >= len(args):
        return False
    value = _single(args[position])
    if value is None or value is False:
        return False
    if value is True:
        return True
    if isinstance(value, float):
        return value != 0
    return _UNKNOWN


def _merge(values: list):
    """The value every call agrees on, else None (unknown or different between calls)."""
    if any(v is _UNKNOWN for v in values):
        return None
    known = set(values)
    return known.pop() if len(known) == 1 else None


def _buff_indices(args: list | None) -> tuple[tuple[int, ...], bool] | None:
    """The buff of an enable call: the indices it may have (more than one when the script
    chooses the index, for example by rune), and whether an index comes from the order of
    creation (``PowerCreateBuff(flag, duration)``)."""
    if not args or args[0] is _UNKNOWN:
        return None
    indices, by_order = set(), False
    for value in args[0]:
        if isinstance(value, tuple) and value[0] == "buff":
            indices.add(value[1])
            by_order = by_order or value[2]
        elif isinstance(value, float) and value == int(value):
            indices.add(int(value))
        else:
            return None
    if not indices or not all(0 <= i < BUFF_COUNT for i in indices):
        return None
    return tuple(sorted(indices)), by_order


def template_name(value: int) -> str | None:
    from .tags import value_name

    return value_name("power_general", TEMPLATE_TAG, value)


def read_events(chunk: LuaChunk | None, template: int | None = None) -> dict:
    """The script events of a power as a JSON-ready dict (keys in the README, stage 50)."""
    template_value = TEMPLATE_DEFAULT if template is None else template
    document = {
        "template": template_value,
        "template_name": template_name(template_value),
        "template_stored": template is not None,
        "dispatcher": TEMPLATE_DISPATCHERS.get(template_value),
        "handlers": [],
        "other_functions": [],
        "unresolved_enable_calls": 0,
        "buffs": [],
    }
    if chunk is None:
        return document
    defined = _global_functions(chunk)
    buffs: dict[int, dict] = {}

    def buff(index: int) -> dict:
        return buffs.setdefault(index, {"handlers": set(), "enables": {}, "persist": [],
                                        "chosen": set(), "order": set()})

    for name in defined:
        if name in ENTRY_NAMES:
            continue
        match = _BUFF_NAME.match(name)
        if match and match.group(2) in BUFF_EVENTS and int(match.group(1)) < BUFF_COUNT:
            buff(int(match.group(1)))["handlers"].add(match.group(2))
        else:
            document["other_functions"].append(name)
    document["handlers"] = [n for n in ENTRY_NAMES if n in defined]

    unresolved = 0
    for name, args in _calls(chunk.main):
        if name is None or not name.startswith(ENABLE_PREFIX):
            continue
        event = name[len(ENABLE_PREFIX):]
        if event not in BUFF_EVENTS and event != PERSIST_AFTER_DEATH:
            continue
        found_buff = _buff_indices(args)
        if found_buff is None:
            unresolved += 1
            continue
        indices, by_order = found_buff
        for index in indices:
            row = buff(index)
            if len(indices) > 1:
                row["chosen"].add(event)
            if by_order:
                row["order"].add(event)
            if event == PERSIST_AFTER_DEATH:
                row["persist"].append(_flag_value(args, 1))
                continue
            entry = row["enables"].setdefault(event, {"flags": [], "seconds": []})
            if event == "PeriodicEffect":
                seconds = _single(args[1]) if len(args) > 1 else _UNKNOWN
                entry["seconds"].append(seconds if isinstance(seconds, float) else _UNKNOWN)
                entry["flags"].append(_flag_value(args, 2))
            else:
                entry["flags"].append(_flag_value(args, 1))
    document["unresolved_enable_calls"] = unresolved

    every = (*BUFF_EVENTS, PERSIST_AFTER_DEATH)
    for index in sorted(buffs):
        found = buffs[index]
        handlers = [e for e in BUFF_EVENTS if e in found["handlers"]]
        row = {
            "index": index,
            "handlers": handlers,
            "enabled": [e for e in BUFF_EVENTS if e in found["enables"]],
            "no_enable_found": [e for e in handlers if e not in found["enables"]],
            "enabled_by_choice": [e for e in every if e in found["chosen"]],
            "enabled_by_creation_order": [e for e in every if e in found["order"]],
        }
        for event, (key, _) in EVENT_FLAGS.items():
            if event in found["enables"]:
                row[key] = _merge(found["enables"][event]["flags"])
        periodic = found["enables"].get("PeriodicEffect")
        if periodic is not None:
            seconds = _merge(periodic["seconds"])
            row["period_seconds"] = seconds
            row["period_ticks"] = None if seconds is None else int(seconds * TICKS_PER_SECOND)
        if found["persist"]:
            persist = _merge(found["persist"])
            row["persist_after_death"] = persist
            row["remove_on_death"] = None if persist is None else not persist
        document["buffs"].append(row)
    return document


def power_events(pow_file) -> dict:
    """``read_events`` for a parsed ``.pow`` (``power.PowerFile``)."""
    record = pow_file.general.get(TEMPLATE_TAG)
    template = record.value if record is not None and isinstance(record.value, int) else None
    chunk = parse_chunk(pow_file.script, pow_file.build) if pow_file.script else None
    return read_events(chunk, template)
