"""Stage 26 (``63_export_anim_sets.md``): the group ``ans`` in ``export`` (AK1 to AK3). Synthetic data only; every
output goes to a temporary folder outside any git working tree."""

import _libpath  # noqa: F401  (python -I: the library folder on sys.path)
import json
import unittest

import builders as B
import export_fixture as F
import d3sno
from d3sno import export as E
from d3sno import tags

ANS, PARENT, DAMAGED = F.ANS, 801, 802
NEUTRAL, DEATH, UNKNOWN = 0x11000, 0x11010, 0x7777  # two tags of the table ``anim`` and one it does not hold


def files():
    """The switch set of stage 18 with its anim set replaced: a parent, a default map of three records (two
    animation handles, one of them -1, and an int record) and two weapon maps, one of them empty; plus the parent
    and a damaged anim set."""
    out = F.switch_files()
    o = "<"
    common = out["Common"]
    common[F.name_of("ans", "Hero")] = F.with_handle(B.build_ans(
        "switch", default=[(2, NEUTRAL, F.ANI), (2, DEATH, -1), (0, UNKNOWN, 5)],
        weapons={0: [(2, NEUTRAL, F.LONE_ANI)], 1: []}, parent=PARENT), ANS, o)
    common[F.name_of("ans", "Parent")] = F.with_handle(B.build_ans("switch", default=[(2, DEATH, F.ANI)]), PARENT, o)
    common[F.name_of("ans", "Damaged")] = F.with_handle(B.sno_head(1, o) + bytes(16), DAMAGED, o)
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self.root = F.temp_root(self)
        self.game = F.write_game(self.root / "game", files())

    def export(self, name="out", **options):
        out = self.root / name
        result = E.export_game(self.game, out, created="2026-01-01T00:00:00Z", **options)
        self.assertEqual(result.exit_code, 0, result.message)
        return result, out


class Form(Base):
    """AK2."""

    def test_anim_set_json(self):
        result, out = self.export()
        document = json.loads((out / f"data/ans/{ANS}.json").read_text(encoding="utf-8"))
        self.assertEqual(set(document), {"header", "build", "parent", "default", "weapons"})
        self.assertEqual(document["build"], "switch")
        self.assertEqual(document["header"]["handle"], ANS)
        self.assertEqual(document["header"]["byte_order"], "little")
        self.assertEqual(document["parent"], {"group": "ans", "handle": PARENT})
        records = document["default"]["records"]
        self.assertEqual([r["tag"] for r in records], [NEUTRAL, DEATH, UNKNOWN])  # stored order
        self.assertEqual(records[0]["animation"], {"group": "ani", "handle": F.ANI})
        self.assertEqual(records[0]["value"], F.ANI)
        self.assertEqual(records[0]["type"], {"value": 2, "name": "sno"})
        self.assertIsNone(records[1]["animation"])
        self.assertEqual(records[1]["value"], -1)  # values stay as stored
        self.assertNotIn("animation", records[2])
        self.assertEqual(records[2]["value"], 5)
        self.assertEqual(set(records[2]), {"tag", "type", "value", "name"})
        weapons = document["weapons"]
        self.assertEqual([w["index"] for w in weapons], list(range(28)))
        self.assertEqual(weapons[0]["records"][0]["animation"], {"group": "ani", "handle": F.LONE_ANI})
        self.assertEqual(weapons[1]["records"], [])
        self.assertNotIn("error", document["default"])
        parent = json.loads((out / f"data/ans/{PARENT}.json").read_text(encoding="utf-8"))
        self.assertIsNone(parent["parent"])
        self.assertEqual([r["tag"] for r in parent["default"]["records"]], [DEATH])  # not merged

    def test_names(self):
        result, out = self.export()
        records = json.loads((out / f"data/ans/{ANS}.json").read_text(encoding="utf-8"))["default"]["records"]
        self.assertEqual(records[0]["name"], tags.tag_name("anim", NEUTRAL))
        self.assertEqual(records[0]["name"], "Neutral")
        self.assertEqual(records[1]["name"], "Death 1")
        self.assertIsNone(records[2]["name"])
        self.assertIsNone(tags.tag_name("anim", UNKNOWN))

    def test_ps3_indexes(self):
        data = F.with_handle(B.build_ans("ps3", default=[(2, NEUTRAL, 9)]), 900, ">")
        document = E._anim_set_json(data, "ps3")
        self.assertEqual([w["index"] for w in document["weapons"]], list(range(19)))
        self.assertEqual(document["header"]["byte_order"], "big")
        self.assertIsNone(document["parent"])

    def test_map_error(self):
        tag_map = E.TagMap("default", None, [], error="records stop early")
        self.assertEqual(E._anim_map(tag_map), {"records": [], "error": "records stop early"})


class Groups(Base):
    """AK1, AK3."""

    def test_manifest_and_coverage(self):
        result, out = self.export()
        self.assertIn("ans", E.EXPORT_GROUPS)
        self.assertIn("ans", result.manifest["options"]["groups"])
        entries = [e for e in result.manifest["entries"] if e["group"] == "ans"]
        self.assertEqual([(e["handle"], e["path"]) for e in entries],
                         [(ANS, f"data/ans/{ANS}.json"), (PARENT, f"data/ans/{PARENT}.json")])
        self.assertEqual(entries[0]["name"], "Hero")
        cov = result.coverage["groups"]["ans"]
        self.assertEqual((cov["found"], cov["exported"], cov["skipped"]), (3, 2, 1))

    def test_damaged_is_skipped(self):
        result, out = self.export()
        files = result.coverage["groups"]["ans"]["files"]
        self.assertEqual([(f["handle"], f["reason"], f["exported"]) for f in files], [(DAMAGED, "parse_error", False)])
        self.assertFalse((out / f"data/ans/{DAMAGED}.json").exists())
        self.assertIn("data/mon/110.json", {e["path"] for e in result.manifest["entries"]})  # the export went on

    def test_groups_leave_it_out(self):
        result, out = self.export(groups="app,ani")
        self.assertEqual(result.manifest["options"]["groups"], ["ani", "app"])
        self.assertFalse((out / "data" / "ans").exists())
        self.assertFalse([e for e in result.manifest["entries"] if e["group"] == "ans"])
        self.assertEqual({(f["handle"], f["reason"]) for f in result.coverage["groups"]["ans"]["files"]},
                         {(ANS, "filtered"), (PARENT, "filtered"), (DAMAGED, "filtered")})
        # W18-6: the animation still finds its skeleton through the anim set
        self.assertIn(f"anims/{F.ANI}.glb", {e["path"] for e in result.manifest["entries"]})
        self.assertNotIn(F.ANI, [f["handle"] for f in result.coverage["groups"]["ani"]["files"]
                                 if f["reason"] == "missing_dependency"])

    def test_only_ans(self):
        result, out = self.export(groups="ans")
        self.assertEqual(result.manifest["options"]["groups"], ["ans"])
        self.assertEqual({e["group"] for e in result.manifest["entries"]}, {"ans"})

    def test_two_runs_are_equal(self):
        first, out1 = self.export("one")
        second, out2 = self.export("two")
        one = {p.relative_to(out1).as_posix(): p.read_bytes() for p in out1.rglob("*") if p.is_file()}
        two = {p.relative_to(out2).as_posix(): p.read_bytes() for p in out2.rglob("*") if p.is_file()}
        self.assertEqual(one, two)
        self.assertIn(f"data/ans/{ANS}.json", one)


class Version(unittest.TestCase):
    def test_version(self):
        self.assertGreaterEqual(tuple(int(p) for p in d3sno.__version__.split(".")), (0, 26, 0))
        self.assertGreaterEqual(d3sno.STAGE, 26)


if __name__ == "__main__":
    unittest.main()
