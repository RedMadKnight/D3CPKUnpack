"""Effect groups (``.efg``, group 14) as an effect group view (stage 39), and the trigger event they share with
ropes, actors and animations.

An effect group is a list of effect items and a rule that picks among them (``EffectWeightMethod``: pick one, some
or all, or by resource level, team, rarity, look, rune, class ...). Each item has a weight and a hash (the value the
rule compares, a look or rune hash) and one message-triggered event: on message ``msg_key`` the event of type
``TriggeredEventType`` starts a file (an object, a trail, a rope, a sound ...) and attaches it at up to two
hardpoints.

The trigger event (192 bytes on every build in an ``EffectItem``; 184 without the weight and hash in a rope's
``MsgTriggeredEvent``) is read by the names of ``data/f62_layouts.tsv``. The file it starts is ``snoname``, an SNO
group number, with the handle in the word after it (event +0x30 in an effect item at 0x3C, in a rope event at
0x34): ``starts`` gives both as a link. ``attachment_type`` is kept as a number; the files it goes with in the
game data are:

====== =========================================================================================
type   files started (Switch effect groups and ropes)
====== =========================================================================================
0      actors, effect groups, ropes, trails, or none (look, shadow, hit flash ... events)
1      particles mostly; also actors, effect groups, ropes, trails
2      lights
3      sounds
5      ambient sounds
6      explosions
11     camera shakes
12     vibrations
====== =========================================================================================

Each hardpoint link is a hash (``hardpoint.name`` from ``data/f68_hardpoint_names.txt`` where known), a hash flag
and its source (``HardpointSource``). The word at event +4 (an item's 0x10, 255 in most files) has no name and
stays in ``raw``.

``read_effect_group`` gives the document the export writes as ``data/effect_group/<handle>.json`` beside the
generic ``data/efg/<handle>.json``; ``write_effect_group`` builds the file from it alone (``fx_view``).
"""

from __future__ import annotations

from . import fx_view as V
from .fx_view import Field, Hook, Items
from .sno import group_by_extension, group_by_id

__all__ = ["read_effect_group", "write_effect_group", "FORMAT", "FORMAT_VERSION", "SPEC", "event_spec"]

FORMAT = "d3sno-effect-group"
FORMAT_VERSION = 1


def _starts(prefix: str):
    """The file an event starts: ``<prefix>snoname`` (group) and the unnamed word after it (handle)."""
    name = prefix + "snoname"

    def key(ctx, table):
        row = V._row(ctx, table, name)
        return None if row is None or row.offset is None else f"0x{row.offset + 4:04X}"

    def read(ctx, rest, table):
        word = key(ctx, table)
        unnamed = dict(rest.get("unnamed") or {})
        if name not in rest or word is None or word not in unnamed:
            return V.MISSING
        group = rest.pop(name)
        handle = unnamed.pop(word)
        handle = handle - (1 << 32) if handle >= 1 << 31 else handle
        if unnamed:
            rest["unnamed"] = unnamed
        else:
            rest.pop("unnamed")
        if group_by_id(group) is not None and handle != -1:
            return V.link_json(group, handle, ctx.names)
        if group == -1 and handle == -1:
            return None
        return {"group_id": group, "handle": handle}

    def write(ctx, value, record, table):
        if value is None:
            group, handle = -1, -1
        elif "group_id" in value:
            group, handle = value["group_id"], value["handle"]
        else:
            group, handle = group_by_extension(value["group"]).id, value["handle"]
        record[name] = group
        record["unnamed"] = {**(record.get("unnamed") or {}), key(ctx, table): handle & 0xFFFFFFFF}

    return read, write


def event_spec(prefix: str) -> tuple:
    """The trigger event's fields, its leaves named ``<prefix><leaf>``."""
    p = prefix
    read, write = _starts(p)
    spec = [
        Field(("type",), p + "eType"),
        Hook(("starts",), read, write),
        Field(("attachment_type",), p + "eAttachmentType"),
        Field(("conditions", "delay", "min"), p + "tConditions.dwDelayMin"),
        Field(("conditions", "delay", "delta"), p + "tConditions.dwDelayDelta"),
        Field(("conditions", "repeat_time", "min"), p + "tConditions.dwRepeatTimeMin"),
        Field(("conditions", "repeat_time", "delta"), p + "tConditions.dwRepeatTimeDelta"),
        Field(("conditions", "impulse", "min"), p + "tConditions.flImpulseMin"),
        Field(("conditions", "impulse", "delta"), p + "tConditions.flImpulseDelta"),
        Field(("conditions", "material"), p + "tConditions.eMaterial"),
        Field(("conditions", "flags"), p + "tConditions.dwConditionFlags"),
        Field(("id",), p + "dwID"),
        Field(("pin_flags",), p + "dwPinFlags"),
        Field(("rune", "type"), p + "eRuneType"),
        Field(("rune", "used"), p + "bUseRuneType"),
    ]
    for k in range(2):
        link = f"{p}tHardpointLinks[{k}]."
        spec += [Field(("attach_points", k, "hardpoint"), link + "tHash.dwHash", "hardpoint"),
                 Field(("attach_points", k, "hash_flag"), link + "tHash.dwHashFlag"),
                 Field(("attach_points", k, "source"), link + "eSource")]
    spec += [
        Field(("look", "hash"), p + "tLookLink.dwLookHash"),
        Field(("look", "padding"), p + "tLookLink.dwLookHashPadding"),
        Field(("constraint", "hash"), p + "tConstraintLink.dwHash"),
        Field(("constraint", "padding"), p + "tConstraintLink.dwHashPadding"),
        Field(("anim_tag",), p + "dwAnimTag"),
        Field(("alpha",), p + "flAlpha"),
        Field(("msg_pass_method",), p + "eMsgPassMethod"),
        Field(("msg_key",), p + "dwMsgKey"),
        Field(("trigger_flags",), p + "dwTriggerFlags"),
        Field(("ignore_owner", "scale"), p + "fIgnoreOwnerScale"),
        Field(("ignore_owner", "alpha"), p + "fIgnoreOwnerAlpha"),
        Field(("scale",), p + "flScale"),
        Field(("fade_time",), p + "flFadeTime"),
        Field(("particle_scalar", "used"), p + "fUseParticleScalar"),
        Field(("particle_scalar", "value"), p + "flParticleScalar"),
        Field(("minimum_speed", "used"), p + "fUseMinimumSpeed"),
        Field(("minimum_speed", "speed"), p + "flMinimumSpeed"),
        Field(("footstep_type",), p + "eFootstepType"),
        Field(("outro_anim_type",), p + "eOutroAnimType"),
        Field(("spawned_actor_life",), p + "dwSpawnedActorLife"),
        Field(("hit_flash", "add", "colour"), p + "rgbaColorAdd"),
        Field(("hit_flash", "add", "duration"), p + "nHitFlashAddDuration"),
        Field(("hit_flash", "multiply", "colour"), p + "rgbaColorMul"),
        Field(("hit_flash", "multiply", "duration"), p + "nHitFlashMulDuration"),
    ]
    return tuple(spec)


def record_header_spec() -> tuple:
    return (Field(("record_header", "lock_count"), "tHeader.nLockCount"),
            Field(("record_header", "flags"), "tHeader.dwFlags"))


ITEM_SPEC = (
    Field(("weight",), "dwWeight"),
    Field(("hash",), "dwHash"),
    Field(("msg_key",), "tMsgTriggeredEvents.dwMsgKey"),
    *(Field(("event",) + f.path, f.leaf, f.kind) if isinstance(f, Field) else Hook(("event",) + f.path, f.read, f.write)
      for f in event_spec("tMsgTriggeredEvents.tTriggerEvent.")),
)

SPEC = (
    *record_header_spec(),
    Field(("flags",), "dwEffectFlags"),
    Field(("weight_method",), "nEffectWeightMethod"),
    Field(("pick", "min"), "nMinToPick"),
    Field(("pick", "max"), "nMaxToPick"),
    Field(("power",), "snoPower"),
    *(Field(("played_bits", k), f"fPlayedBit[{k}]") for k in range(16)),
    Items(("items",), "ptEffects", ITEM_SPEC),
)


def read_effect_group(data: bytes, build: str | None = None, names=None) -> dict:
    """The effect group view of one ``.efg`` file. ``names`` (optional) maps ``(group, handle)`` to a name and adds
    each link's ``path``."""
    return V.read_view(data, "efg", build, SPEC, FORMAT, FORMAT_VERSION, names)


def write_effect_group(view: dict) -> bytes:
    """The ``.efg`` file of an effect group view (edited or not), from the view alone."""
    return V.write_view(view, "efg", SPEC, FORMAT)
