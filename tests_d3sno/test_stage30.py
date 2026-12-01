"""Stage 30 (``68_export_hardpoints.md``): an appearance's hardpoints in the glb's top-level extras and in
``data/app/<h>.json`` (AH1), and bone names on the joint nodes (AH2). Every file is synthetic."""

import _libpath  # noqa: F401  (python -I: the library folder on sys.path)
import json
import unittest

import builders as B
import export_fixture as F
import test_stage21 as S21
import d3sno
from d3sno import appearance as P
from d3sno import export as E
from d3sno import hardpoints as H
from d3sno import index_write as IW
from d3sno import mesh_import as MI
from d3sno.app_parts import name_hash
from d3sno.datafiles import DATA
from d3sno.index import TocEntry
from d3sno.sno import group_by_extension

APP = 6801
UNKNOWN = 0x9ABCDEF0  # no listed name has this hash
BONES = [(name_hash("pelvis"), -1, (0.0, 0.0, 1.0)), (0x99, 0, (0.0, 0.0, 2.0))]
HARDPOINTS = [
    (name_hash("default"), 0, -1, (0.0, 0.0, 0.0, 1.0), (0.0, 0.0, 0.0)),
    (name_hash("hp_helm"), 0, 1, (0.0, 0.0, 0.6, 0.8), (-0.0789, 0.0, 7.3035)),
    (UNKNOWN, 2, 0, (0.5, 0.5, 0.5, 0.5), (1.0, 2.0, 3.0)),
]
TRIANGLE = [(0, 0, 0), (10, 0, 0), (0, 10, 0)]


def f32(value):
    return E.plain(float(value))


def knight(hardpoints=HARDPOINTS, order="<") -> bytes:
    return B.build_app_switch(version=302 if order == ">" else 306, order=order, bones=BONES,
                              hardpoints=hardpoints, sub_objects=[{"rigid": TRIANGLE, "index_count": 3}])


def glb_json(app) -> dict:
    return MI.read_gltf(E._mesh_glb(app, APP)).json


class Lists(unittest.TestCase):
    def test_shipped_lists(self):
        names = (DATA / H.HARDPOINT_NAMES).read_text(encoding="utf-8").split()
        self.assertEqual(len(names), 38)
        self.assertIn("hp_bodytrail_top", names)
        self.assertEqual((DATA / H.BONE_NAMES).read_text(encoding="utf-8").split(), [
            "pelvis", "spine2", "spine3", "head", "jaw1", "right_wrist", "left_wrist", "right_weapon",
            "left_weapon", "left_shield", "right_shoulderpad", "left_shoulderpad"])
        self.assertEqual(H.hardpoint_name(name_hash("hp_left_shoulderpad")), "hp_left_shoulderpad")
        self.assertEqual(H.hardpoint_name(name_hash("HP_Helm")), "hp_helm")  # the hash lowers A..Z
        self.assertIsNone(H.hardpoint_name(UNKNOWN))
        self.assertIsNone(H.hardpoint_name(name_hash("pelvis")))  # a bone name is not a hardpoint name
        self.assertEqual(H.bone_name(name_hash("jaw1")), "jaw1")


class Hardpoints(unittest.TestCase):
    """AH1."""

    def expected(self):
        return [{"index": i, "hash": h, "name": n, "bone": b, "flag": f, "rotation": [f32(c) for c in r],
                 "position": [f32(c) for c in p]}
                for i, ((h, f, b, r, p), n) in enumerate(zip(HARDPOINTS, ["default", "hp_helm", None]))]

    def test_glb(self):
        for order in "<>":
            with self.subTest(order=order):
                app = P.parse_appearance(knight(order=order))
                self.assertEqual(app.warnings, [])
                document = glb_json(app)
                self.assertEqual(document["extras"][H.EXTRAS_KEY], self.expected())
                self.assertEqual(document["extras"][H.EXTRAS_KEY][2]["hash"], UNKNOWN)  # unsigned
                self.assertIn("d3sno_export", document["extras"])

    def test_app_json(self):
        app = P.parse_appearance(knight())
        document = json.loads(E.dumps(E.parts_looks.app_json(app)))
        self.assertEqual(document["hardpoints"], self.expected())

    def test_none(self):
        app = P.parse_appearance(knight(hardpoints=()))
        self.assertEqual(app.hardpoints, [])
        self.assertEqual(glb_json(app)["extras"][H.EXTRAS_KEY], [])
        self.assertEqual(json.loads(E.dumps(E.parts_looks.app_json(app)))["hardpoints"], [])

    def test_bone_finds_the_joint(self):
        app = P.parse_appearance(knight())
        document = glb_json(app)
        skin_joints = document["skins"][0]["joints"] if "skins" in document else list(range(len(app.bones)))
        bone = document["extras"][H.EXTRAS_KEY][1]["bone"]
        self.assertEqual(document["nodes"][skin_joints[bone]]["name"], f"bone_1_{0x99:08X}")

    def test_import_unchanged(self):
        data = knight()
        app = P.parse_appearance(data)
        self.assertEqual(MI.import_mesh(app, E._mesh_glb(app, APP)), data)


class BoneNames(unittest.TestCase):
    """AH2."""

    def test_joint_nodes(self):
        app = P.parse_appearance(knight())
        for document in (glb_json(app), P.to_gltf_skeleton(app)):
            nodes = document["nodes"]
            self.assertEqual(nodes[0]["name"], f"bone_0_{name_hash('pelvis'):08X}")  # the name does not change
            self.assertEqual(nodes[0]["extras"][H.BONE_KEY], {"index": 0, "hash": name_hash("pelvis"),
                                                             "name": "pelvis"})
            self.assertNotIn("extras", nodes[1])


def game_files():
    toc = IW.write_core_toc([TocEntry(group_by_extension("app").id, APP, "Knight")], "switch")
    return {"Common": {F.name_of("app", "Knight"): F.with_handle(knight(), APP, "<"), "CoreTOC.dat": toc}}


class Export(unittest.TestCase):
    def test_export_and_apply(self):
        s = S21.Setup(self, files=game_files())
        glb = MI.read_gltf((s.export / f"meshes/{APP}.glb").read_bytes()).json
        document = json.loads((s.export / f"data/app/{APP}.json").read_text(encoding="utf-8"))
        self.assertEqual(glb["extras"][H.EXTRAS_KEY], document["hardpoints"])
        self.assertEqual([h["name"] for h in document["hardpoints"]], ["default", "hp_helm", None])
        report, out = s.ok()
        self.assertEqual(report["changed"], [])
        self.assertFalse(any(out.rglob("*.cpk")))  # nothing written


class Version(unittest.TestCase):
    def test_version(self):
        self.assertGreaterEqual(tuple(int(p) for p in d3sno.__version__.split(".")), (0, 30, 0))
        self.assertGreaterEqual(d3sno.STAGE, 30)


if __name__ == "__main__":
    unittest.main()
