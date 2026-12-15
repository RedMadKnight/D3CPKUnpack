"""Stage 50: a power's script events (``d3sno.power_events``), from made-up Lua chunks."""

import _libpath  # noqa: F401  (python -I: the library folder on sys.path)
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import builders as B
from d3sno import cli
from d3sno import power as P
from d3sno import power_events as E
from d3sno.lua_write import dump_chunk, encode_abc, encode_abx, encode_asbx
from d3sno.luachunk import LuaFunction, parse_chunk


class Fn:
    """A tiny assembler: ``k`` adds a constant, the opcode methods add instructions."""

    def __init__(self, upvalues=0):
        self.code, self.consts, self.protos, self.upvalues = [], [], [], upvalues

    def k(self, value):
        if value not in self.consts or isinstance(value, bool):
            self.consts.append(value)
            return len(self.consts) - 1
        return self.consts.index(value)

    def op(self, name, a, b=0, c=0):
        self.code.append(encode_abc(name, a, b, c))
        return self

    def bx(self, name, a, value):
        self.code.append(encode_abx(name, a, value))
        return self

    def jmp(self, offset):
        self.code.append(encode_asbx("JMP", 0, offset))
        return self

    def hydra(self, reg, name):
        self.bx("GETGLOBAL", reg, self.k(b"Hydra"))
        return self.op("GETTABLE", reg, reg, 256 + self.k(name.encode()))

    def number(self, reg, value):
        return self.bx("LOADK", reg, self.k(float(value)))

    def done(self) -> LuaFunction:
        self.code.append(encode_abc("RETURN", 0, 1))
        return LuaFunction(None, 0, 0, self.upvalues, 0, 0, 20, self.code, self.consts, self.protos)


def on_start() -> LuaFunction:
    f = Fn()
    # buff = Hydra.PowerCreateBuff(0, true, 5); Hydra.PowerBuffEnableOnHitEffect(buff, true)
    f.hydra(0, "PowerCreateBuff").number(1, 0).op("LOADBOOL", 2, 1).number(3, 5).op("CALL", 0, 4, 2)
    f.hydra(1, "PowerBuffEnableOnHitEffect").op("MOVE", 2, 0).op("LOADBOOL", 3, 1).op("CALL", 1, 3, 1)
    # index = 1; if <unknown> then index = 2 end  (an index chosen by rune)
    f.number(4, 1).op("TEST", 5, 0, 0).jmp(1).number(4, 2)
    f.hydra(6, "PowerCreateBuff").op("MOVE", 7, 4).op("LOADBOOL", 8, 0).number(9, 1).op("CALL", 6, 4, 2)
    # Hydra.PowerBuffEnablePeriodicEffect(buff, 0.5, true)
    f.hydra(7, "PowerBuffEnablePeriodicEffect").op("MOVE", 8, 6).number(9, 0.5).op("LOADBOOL", 10, 1)
    f.op("CALL", 7, 4, 1)
    return f.done()


def on_end() -> LuaFunction:
    f = Fn()
    # first = Hydra.PowerCreateBuff(true, 3); second = Hydra.PowerCreateBuff(false, 1)
    f.hydra(0, "PowerCreateBuff").op("LOADBOOL", 1, 1).number(2, 3).op("CALL", 0, 3, 2)
    f.hydra(1, "PowerCreateBuff").op("LOADBOOL", 2, 0).number(3, 1).op("CALL", 1, 3, 2)
    f.hydra(2, "PowerBuffEnableOnExpirationEffect").op("MOVE", 3, 1).op("CALL", 2, 2, 1)
    f.hydra(2, "PowerBuffEnablePersistAfterDeath").op("MOVE", 3, 0).op("LOADBOOL", 4, 1).op("CALL", 2, 3, 1)
    # Hydra.PowerBuffEnableOnKillEffect(<a value the walk cannot know>)
    f.hydra(2, "PowerBuffEnableOnKillEffect").op("GETUPVAL", 3, 0).op("CALL", 2, 2, 1)
    return f.done()


def script(build: str) -> bytes:
    main = Fn()
    main.protos = [on_start(), on_end(), Fn().done()]
    for name, proto in (("OnStart", 0), ("OnEnd", 1), ("Buff0OnHitEffect", 2), ("Buff1PeriodicEffect", 2),
                        ("Buff2OnExpirationEffect", 2), ("Buff3OnHiteffect", 2)):
        main.bx("CLOSURE", 0, proto).bx("SETGLOBAL", 0, main.k(name.encode()))
    return dump_chunk(main.done(), build)


class Events(unittest.TestCase):
    def events(self, build="switch", general=()):
        data = B.build_power(build, general=general, script=script(build))
        return E.power_events(P.parse_power(data, build))

    def test_handlers_and_other_functions(self):
        doc = self.events()
        self.assertEqual(doc["handlers"], ["OnStart", "OnEnd"])
        self.assertEqual(doc["other_functions"], ["Buff3OnHiteffect"])  # never called: lower-case e
        self.assertEqual(doc["unresolved_enable_calls"], 1)

    def test_buff_rows(self):
        buffs = {b["index"]: b for b in self.events()["buffs"]}
        self.assertEqual(sorted(buffs), [0, 1, 2])
        zero, one, two = buffs[0], buffs[1], buffs[2]
        self.assertEqual(zero["handlers"], ["OnHitEffect"])
        self.assertEqual(zero["enabled"], ["OnHitEffect"])
        self.assertIs(zero["trigger_on_hit_for_pets"], True)
        self.assertIs(zero["persist_after_death"], True)
        self.assertIs(zero["remove_on_death"], False)
        self.assertEqual(zero["enabled_by_creation_order"], ["PersistAfterDeath"])

        self.assertEqual(one["enabled"], ["PeriodicEffect", "OnExpirationEffect"])
        self.assertEqual(one["enabled_by_choice"], ["PeriodicEffect"])
        self.assertEqual(one["enabled_by_creation_order"], ["OnExpirationEffect"])
        self.assertIs(one["hits_on_first_tick"], True)
        self.assertEqual((one["period_seconds"], one["period_ticks"]), (0.5, 30))
        self.assertEqual(one["no_enable_found"], [])

        self.assertEqual(two["handlers"], ["OnExpirationEffect"])
        self.assertEqual(two["enabled"], ["PeriodicEffect"])
        self.assertEqual(two["no_enable_found"], ["OnExpirationEffect"])
        self.assertNotIn("trigger_on_hit_for_pets", two)

    def test_template_and_dispatcher(self):
        doc = self.events()
        self.assertEqual((doc["template"], doc["template_stored"], doc["dispatcher"]), (6, False, "animation"))
        self.assertEqual(doc["template_name"], "ANIMATION_POWER")
        doc = self.events(general=[(0, E.TEMPLATE_TAG, 30)])
        self.assertEqual((doc["template"], doc["template_stored"], doc["dispatcher"]), (30, True, "special_walk"))
        self.assertEqual(E.TEMPLATE_DISPATCHERS[40], "looping_animation")
        self.assertEqual(E.TEMPLATE_DISPATCHERS[35], "non_animation")
        self.assertIsNone(E.TEMPLATE_DISPATCHERS.get(5))

    def test_builds_agree(self):
        self.assertEqual(self.events("switch"), self.events("ps3"))

    def test_no_script(self):
        doc = E.power_events(P.parse_power(B.build_power("switch"), "switch"))
        self.assertEqual((doc["handlers"], doc["buffs"], doc["unresolved_enable_calls"]), ([], [], 0))

    def test_json_ready(self):
        json.dumps(self.events())  # no sets, tuples of tags or sentinels left

    def test_tables(self):
        self.assertEqual(len(E.ENTRY_NAMES), 12)
        self.assertEqual(len(E.BUFF_EVENTS), 36)
        self.assertEqual(E.BUFF_EVENTS.index("DamageShieldEffect"), 12)
        self.assertEqual(E.BUFF_EVENTS.index("OnPetDismissEffect"), 35)
        self.assertEqual(set(E.EVENT_FLAGS), {"PeriodicEffect", "OnHitEffect", "OnDoDamageEffect",
                                              "DamageShieldEffect"})

    def test_constant_helper_function(self):
        # local function slot() return 4 end; Hydra.PowerBuffEnableOnKillEffect(Hydra.PowerCreateBuff(slot(), true, 1))
        main = Fn()
        helper = Fn()
        helper.code.append(encode_abx("LOADK", 0, helper.k(4.0)))
        helper.code.append(encode_abc("RETURN", 0, 2))
        main.protos = [helper.done()]
        main.bx("CLOSURE", 0, 0)
        main.hydra(1, "PowerCreateBuff").op("MOVE", 2, 0).op("CALL", 2, 1, 2).op("LOADBOOL", 3, 1)
        main.number(4, 1).op("CALL", 1, 4, 2)
        main.hydra(2, "PowerBuffEnableOnKillEffect").op("MOVE", 3, 1).op("CALL", 2, 2, 1)
        chunk = parse_chunk(dump_chunk(main.done(), "switch"), "switch")
        doc = E.read_events(chunk)
        self.assertEqual([(b["index"], b["enabled"]) for b in doc["buffs"]], [(4, ["OnKillEffect"])])


class Command(unittest.TestCase):
    def test_power_events_option(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "made_up.pow"
            path.write_bytes(B.build_power("switch", general=[(0, E.TEMPLATE_TAG, 40)], script=script("switch")))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = cli.main(["power", str(path), "--events"])
        self.assertEqual(code, 0)
        doc = json.loads(out.getvalue())
        self.assertEqual(doc["dispatcher"], "looping_animation")
        self.assertEqual(doc["handlers"], ["OnStart", "OnEnd"])


if __name__ == "__main__":
    unittest.main()
