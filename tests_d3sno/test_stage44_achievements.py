"""Stage 44: achievement tables (``.achu``) as a view and back. Every file is synthetic protobuf, encoded here by
hand from the field numbers of ``cov_achu.tsv``; CLI output goes to a temporary folder outside any git working
tree."""

import _libpath  # noqa: F401  (python -I: the library folder on sys.path)
import json
import unittest

import export_fixture as F
from d3sno import achievements as AC
from d3sno import cli
from d3sno import export as X
from d3sno.binary import FormatError


def varint(value: int) -> bytes:
    out = bytearray()
    while value >= 0x80:
        out.append(value & 0x7F | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def field(number: int, value) -> bytes:
    """A varint (int), fixed32 (``("f32", n)``) or length-delimited (bytes) field."""
    if isinstance(value, tuple):
        return varint(number << 3 | 5) + value[1].to_bytes(4, "little")
    if isinstance(value, bytes):
        return varint(number << 3 | 2) + varint(len(value)) + value
    return varint(number << 3) + varint(value)


def attribute(key: bytes, value: bytes) -> bytes:
    return field(1, key) + field(2, value)


ACH_ID = 74987243307038  # a 64-bit id, as the stored files use
CATEGORY = field(1, 10) + field(2, 0) + field(4, 0) + field(5, attribute(b"Icon", b"tab_story"))
EVENT = field(1, 1) + field(2, 0xFFFFFFFFFFFFFFFF) + field(3, field(1, 103) + field(2, ("f32", 7)) + field(3, 0)
                                                               + field(4, 2))
ACHIEVEMENT = (field(1, ACH_ID) + field(3, 10) + field(5, 10) + field(6, (1 << 8) | (1 << 25)) + field(7, 0)
               + field(9, attribute(b"Title", b"First steps")) + field(9, attribute(b"Raw", b"\xff\x00")))
CRITERION = (field(1, ACH_ID + 1) + field(2, ACH_ID) + field(4, EVENT) + field(6, 1) + field(8, ("f32", 0x1234))
             + field(9, 0))
ACHU = (field(1, CATEGORY) + field(2, ACHIEVEMENT) + field(3, CRITERION) + field(4, attribute(b"Version", b"3")))


class View(unittest.TestCase):
    def test_fields_and_round_trip(self):
        view = json.loads(X.dumps(AC.read_achievements(ACHU, "switch")))
        self.assertEqual(AC.write_achievements(view), ACHU)
        self.assertEqual((view["format"], view["build"]), (AC.ACHIEVEMENTS_FORMAT, "switch"))
        self.assertEqual(view["categories"], [{"id": 10, "parent_id": 0, "order_hint": 0,
                                               "attributes": [{"key": "Icon", "value": "tab_story"}]}])
        achievement = view["achievements"][0]
        self.assertEqual(achievement["id"], ACH_ID)
        self.assertNotIn("superseding_id", achievement)  # left out of the message: no key
        self.assertEqual(achievement["order_hint"], 0)  # a stored 0 stays a key
        self.assertEqual(achievement["flags"], {"value": (1 << 8) | (1 << 25),
                                                "names": ["ACHIEVEMENT_FLAG_HIDDEN", "bit_25"]})
        self.assertEqual(achievement["attributes"][1], {"key": "Raw", "value": {"hex": "ff00"}})
        criterion = view["criteria"][0]
        self.assertEqual(criterion["evaluation_class"], 0x1234)
        self.assertEqual(criterion["flags"], {"value": 0, "names": []})
        event = criterion["advance_event"]
        self.assertEqual(event["comparand"], 0xFFFFFFFFFFFFFFFF)
        self.assertEqual(event["modifiers"], [{"condition_id": {"value": 103, "name": "MODIFIER_MONSTER_RARITY_EQUALS"},
                                               "target": 7, "operand": 0, "comparand": 2}])
        self.assertEqual(view["attributes"], [{"key": "Version", "value": "3"}])
        self.assertEqual(AC.check_achievements(view), [])

    def test_edits(self):
        view = AC.read_achievements(ACHU)
        self.assertNotIn("build", view)
        view["achievements"][0]["points"] = 25
        view["achievements"][0]["superseding_id"] = 5
        view["criteria"][0]["advance_event"]["modifiers"].append({"condition_id": 104, "comparand": 3})
        del view["categories"][0]["attributes"]
        data = AC.write_achievements(view)
        again = AC.read_achievements(data)
        self.assertEqual(again["achievements"][0]["points"], 25)
        self.assertEqual(again["criteria"][0]["advance_event"]["modifiers"][1],
                         {"condition_id": {"value": 104, "name": "MODIFIER_MONSTER_RARITY_GREATER_THAN"}, "comparand": 3})
        self.assertNotIn("attributes", again["categories"][0])
        self.assertEqual(AC.check_achievements(again), ["achievements/0: superseding_id 5 is no achievement"])
        self.assertEqual(list(again["achievements"][0]), ["id", "superseding_id", "category_id", "points", "flags",
                                                          "order_hint", "attributes"])  # field-number order

    def test_refusals(self):
        bad_reads = (
            ACHU + b"\x80",  # a varint that runs past the end
            field(9, 1),  # a field the table does not have
            field(2, field(3, 10) + field(1, ACH_ID)),  # out of field-number order
            field(2, field(1, 5) + field(1, 6)),  # a single field twice
            field(2, varint(1 << 3) + b"\x85\x00"),  # a varint not in its shortest form
            field(2, field(1, b"x")),  # wire type not the table's
        )
        for data in bad_reads:
            with self.assertRaises(FormatError):
                AC.read_achievements(data)
        view = AC.read_achievements(ACHU)
        for change in (lambda v: v["achievements"][0].update(colour=1),
                       lambda v: v["achievements"][0].update(points=-1),
                       lambda v: v["achievements"][0].update(points=True),
                       lambda v: v["criteria"][0].update(evaluation_class=1 << 32),
                       lambda v: v["categories"][0].update(attributes={"key": "x"}),
                       lambda v: v["categories"][0]["attributes"][0].update(value=5),
                       lambda v: v.update(format="d3sno-encounter"),
                       lambda v: v.update(extra=[])):
            bad = json.loads(json.dumps(view))
            change(bad)
            with self.assertRaises(FormatError):
                AC.write_achievements(bad)


class Cli(unittest.TestCase):
    def test_to_view_and_back(self):
        root = F.temp_root(self)
        (root / "a.achu").write_bytes(ACHU)
        self.assertIn("achievements", cli._WRITE_COMMANDS)
        self.assertEqual(cli.main(["achievements", str(root / "a.achu"), "-o", str(root / "a.json"), "--build", "ps3"]),
                         0)
        view = json.loads((root / "a.json").read_text(encoding="utf-8"))
        self.assertEqual(view["build"], "ps3")
        view["achievements"][0]["points"] = 50
        (root / "b.json").write_text(json.dumps(view), encoding="utf-8")
        self.assertEqual(cli.main(["achievements", str(root / "b.json"), "-o", str(root / "b.achu")]), 0)
        self.assertEqual(AC.read_achievements((root / "b.achu").read_bytes())["achievements"][0]["points"], 50)
        (root / "c.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(cli.main(["achievements", str(root / "c.json"), "-o", str(root / "c.achu")]), 2)


if __name__ == "__main__":
    unittest.main()
