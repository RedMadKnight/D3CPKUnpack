"""Stage 45: an adventure's marker set, resolved in its view (``placement``). Synthetic files of the test builders
only; the export goes to a temporary folder outside any git working tree."""

import _libpath  # noqa: F401  (python -I: the library folder on sys.path)
import json
import math
import unittest

import builders as B
import export_fixture as F
import test_stage41_ai_encounter_act as S41
from d3sno import encounter as ENC
from d3sno import export as X
from d3sno import index_write as IW
from d3sno.index import TocEntry
from d3sno.material_write import encode_tag_map
from d3sno.sno import group_by_extension

SET = 106020  # the marker set of ``S41.adv_file``
YAW90 = (0.0, 0.0, math.sin(math.pi / 4), math.cos(math.pi / 4))


def mrk_file(build="switch"):
    markers = [
        {"hash": 0x301, "type": 0, "group": 1, "handle": 501, "position": (1.0, 2.0, 0.0), "rotation": YAW90,
         "tags": encode_tag_map([(1, 0x80000, 1.5)], build), "links": [(0x302, 0)]},
        {"hash": 0x302, "type": 10, "group": 15, "handle": -1, "position": (-3.0, 0.0, 0.5),
         "rotation": (0.5, 0.0, 0.0, math.sqrt(0.75))},
        {"hash": 0x303, "type": 28, "group": 1, "handle": 502},
    ]
    return B.build_mrk(build, markers=markers, circles=[(4.0, 5.0, 6.0)], special=[2], handle=SET)


class Placement(unittest.TestCase):
    def test_markers_resolved(self):
        for build in ("switch", "x360", "ps3"):
            with self.subTest(build=build):
                data = S41.adv_file(build)
                view = json.loads(X.dumps(ENC.read_adventure(data, build, S41.NAMES, mrk_file(build))))
                self.assertEqual(ENC.write_adventure(view), data)  # ``placement`` is not read back
                place = view["placement"]
                self.assertEqual(place["marker_set"], {"group": "mrk", "handle": SET})
                self.assertEqual(place["rotation"], {"kind": "steps", "degrees": [-45.0, 45.0]})
                self.assertEqual(place["no_spawn_radius"], 40.0)
                self.assertEqual(place["no_spawn_circles"], [[4.0, 5.0, 6.0]])
                self.assertEqual((place["label"], place["always_active"]), (-1, True))
                self.assertEqual(place["rule"], ENC.PLACEMENT_RULE)
                first, second, third = place["markers"]
                self.assertEqual((first["type"], first["position"], first["yaw_degrees"]), ("actor", [1.0, 2.0, 0.0], 90.0))
                self.assertEqual(first["reference"]["handle"], 501)
                self.assertEqual(first["tags"], [{"tag": "0x80000", "name": "Scale", "value": 1.5}])
                self.assertEqual(first["links"], [[0x302, 0]])
                self.assertEqual(second["type"], "encounter")
                self.assertIsNone(second["reference"])
                self.assertNotIn("yaw_degrees", second)  # turned about x as well
                self.assertNotIn("tags", second)
                self.assertEqual((third["type"], third.get("special")), ("map", True))

    def test_rotation_choices(self):
        def kind(low, high, step):
            view = {k: {"degrees": v} for k, v in (("rotation_min", low), ("rotation_max", high), ("rotation_step", step))}
            return ENC._rotation_choices(view)

        self.assertEqual(kind(0.0, 0.0, 0.0), {"kind": "fixed", "degrees": [0.0]})
        self.assertEqual(kind(0.0, 270.0, 90.0)["degrees"], [0.0, 90.0, 180.0, 270.0])
        self.assertEqual(len(kind(0.0, 329.99997, 30.0)["degrees"]), 12)
        self.assertEqual(kind(-30.0, 30.0, 0.0), {"kind": "range", "from_degrees": -30.0, "to_degrees": 30.0})


class Export(unittest.TestCase):
    def test_view_has_placement(self):
        root = F.temp_root(self)
        adv = F.with_handle(S41.adv_file(), 9100, "<")
        files = {F.name_of("adv", "Test_adv"): adv, F.name_of("mrk", "Test_set"): mrk_file(),
                 "CoreTOC.dat": IW.write_core_toc([TocEntry(group_by_extension("adv").id, 9100, "Test_adv"),
                                                   TocEntry(24, SET, "Test_set")], "switch")}
        game = F.write_game(root / "game", {"Common": files})
        result = X.export_game(game, root / "out", created="X", groups=["adv"])
        self.assertEqual(result.exit_code, 0, result.message)
        view = json.loads((root / "out" / "data/adventure/9100.json").read_text(encoding="utf-8"))
        self.assertEqual(view["placement"]["marker_set"]["path"], "MarkerSet\\Test_set.mrk")
        self.assertEqual(len(view["placement"]["markers"]), 3)
        self.assertEqual(ENC.write_adventure(view), adv)


if __name__ == "__main__":
    unittest.main()
