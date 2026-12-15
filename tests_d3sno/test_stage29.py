"""Stage 29 (``67_export_parts_looks.md``): each sub-object's ``name_info`` in its glb node (AP1), the looks and the
materials' per-look flags, visibility and textures in ``data/app/<h>.json`` (AP2), and the actor's looks (AP3).
Every file is synthetic."""

import _libpath  # noqa: F401  (python -I: the library folder on sys.path)
import json
import struct
import unittest

import builders as B
import export_fixture as F
import test_stage21 as S21
import d3sno
from d3sno import appearance as P
from d3sno import export as E
from d3sno import index_write as IW
from d3sno import json_import as J
from d3sno import mesh_import as MI
from d3sno import parts_looks as PL
from d3sno.app_parts import name_hash
from d3sno.index import TocEntry
from d3sno.sno import group_by_extension

APP, ACR, TEX_A, TEX_B = 6701, 6702, 6703, 6704
MAT_1, MAT_2 = 0x8019A51A, 0xBBB
LOOKS = (name_hash("a"), name_hash("b"), name_hash("c"))  # 97, 98, 99
NAME_INFOS = [
    PL.PLAIN_PART,  # a plain part
    2 << 16 | 0 << 24 | 0b0110,  # slot 2, component 0
    2 << 16 | 5 << 24 | 0b0110,  # slot 2, component 5
    1 << 8 | 0b0001,  # hair, style 1
]
ASSIGN = (MAT_1, MAT_1, MAT_2, MAT_1)
SUB_HASHES = (0x11, 0xC60E0418, 0x13, 0x14)
TRIANGLE = [(0, 0, 0), (10, 0, 0), (0, 10, 0)]


def set_name_info(data: bytes, index: int, value: int, order="<") -> bytes:
    out = bytearray(data)
    table = struct.unpack_from(order + "I", out, 0x74)[0] + 0x10
    struct.pack_into(order + "I", out, table + index * 240 + 0x5C, value)
    return bytes(out)


def parts_app(order="<") -> bytes:
    """Four sub-objects (plain, slot 2 component 0, slot 2 component 5, hair style 1); two materials and three
    looks; material 2 is visible in look 1 only."""
    version = 302 if order == ">" else 306
    build = "x360" if order == ">" else "switch"
    data = B.build_app_switch(version=version, order=order, sub_objects=[
        {"rigid": TRIANGLE, "index_count": 3} for _ in range(4)], indices=(0, 1, 2) * 4)
    entries = [(MAT_1, [[(1, TEX_A)], [(1, TEX_A), (3, -1)], [(1, TEX_B)]]),
               (MAT_2, [[(1, TEX_B)], [(1, TEX_A)], [(1, -1)]])]
    data = B.add_app_materials(data, build, list(LOOKS), entries, flags={MAT_1: [1, 1, 3], MAT_2: [2, 1, 0]})
    for i, (value, material, sub_hash) in enumerate(zip(NAME_INFOS, ASSIGN, SUB_HASHES)):
        data = B.set_sub_object_material(data, build, i, material, sub_hash)
        data = set_name_info(data, i, value, order)
    return data


def nodes_of(document: dict) -> list:
    return [n for n in document["nodes"] if "mesh" in n]


class Parts(unittest.TestCase):
    """AP1."""

    def test_glb_nodes(self):
        for order in "<>":
            with self.subTest(order=order):
                app = P.parse_appearance(parts_app(order))
                self.assertEqual(app.warnings, [])
                document = MI.read_gltf(E._mesh_glb(app, APP)).json
                parts = [n["extras"][PL.EXTRAS_KEY] for n in nodes_of(document)]
                self.assertEqual([p["name_info"] for p in parts], NAME_INFOS)
                self.assertEqual(parts[0], {"name_info": 8, "hair": False, "is_slot": False, "is_component": False,
                                            "missed_hydra_combine": True, "hair_style": 0, "slot": 0, "component": 0,
                                            "material_hash": MAT_1, "sub_hash": 0x11})
                self.assertEqual([(p["slot"], p["component"], p["is_slot"], p["is_component"]) for p in parts[1:3]],
                                 [(2, 0, True, True), (2, 5, True, True)])
                self.assertEqual((parts[3]["hair"], parts[3]["hair_style"], parts[3]["is_slot"]), (True, 1, False))
                self.assertEqual(parts[1]["sub_hash"], 0xC60E0418)  # unsigned
                self.assertEqual(parts[2]["material_hash"], MAT_2)

    def test_description_example(self):
        # the description's example value 16842754 is 0x01010002: by its bit layout slot 1, component 1 (Q1088);
        # slot 2, component 1 is 0x01020002
        self.assertEqual(PL.name_info_fields(16842754), {
            "name_info": 16842754, "hair": False, "slot": 1, "component": 1, "hair_style": 0, "is_slot": True,
            "is_component": False, "missed_hydra_combine": False})
        self.assertEqual(PL.name_info_fields(0x01020002), {
            "name_info": 0x01020002, "hair": False, "slot": 2, "component": 1, "hair_style": 0, "is_slot": True,
            "is_component": False, "missed_hydra_combine": False})
        self.assertEqual(PL.name_info_fields(-1)["name_info"], 0xFFFFFFFF)

    def test_ps3_name(self):
        app = P.parse_appearance(B.build_app_ps3())
        self.assertIsNone(app.sub_objects[0].name_info)
        part = nodes_of(P.to_gltf(app))[0]["extras"][PL.EXTRAS_KEY]
        self.assertEqual(part["name"], "Body")
        self.assertNotIn("name_info", part)
        self.assertNotIn("slot", part)
        self.assertIn("material_hash", part)

    def test_import_unchanged(self):
        """The node extras do not change the import: the unchanged glb gives the stored bytes."""
        data = parts_app()
        app = P.parse_appearance(data)
        self.assertEqual(MI.import_mesh(app, E._mesh_glb(app, APP)), data)


class Looks(unittest.TestCase):
    """AP2."""

    def test_app_json(self):
        for order in "<>":
            with self.subTest(order=order):
                app = P.parse_appearance(parts_app(order))
                document = PL.app_json(app)
                self.assertEqual(document["build"], "x360" if order == ">" else "switch")
                self.assertEqual(document["looks"], [{"index": 0, "hash": 97}, {"index": 1, "hash": 98},
                                                     {"index": 2, "hash": 99}])
                self.assertEqual([m["hash"] for m in document["materials"]], [MAT_1, MAT_2])
                first, second = document["materials"]
                self.assertEqual([(l["index"], l["flags"], l["visible"]) for l in first["looks"]],
                                 [(0, 1, True), (1, 1, True), (2, 3, True)])
                self.assertEqual([(l["flags"], l["visible"]) for l in second["looks"]],
                                 [(2, False), (1, True), (0, False)])
                def plain_slots(look):  # stage 49 adds each slot's animation block reading
                    return [{k: v for k, v in t.items() if k != "animation"} for t in look["textures"]]

                self.assertEqual(plain_slots(first["looks"][1]), [{"type": 1, "texture": {"group": "tex",
                                                                                         "handle": TEX_A}},
                                                                 {"type": 3, "texture": None}])
                self.assertEqual(plain_slots(second["looks"][2]), [{"type": 1, "texture": None}])
                self.assertEqual(first["looks"][1]["textures"][0]["animation"]["bytes"], 4)  # the builder's "anim"
                self.assertEqual(first["looks"][0]["shader_map"], {"group": "shm", "handle": 77})
                self.assertEqual(document["header"]["byte_order"], "big" if order == ">" else "little")

    def test_flags_read(self):
        app = P.parse_appearance(parts_app())
        self.assertEqual([m.flags for m in app.material_data.materials], [[1, 1, 3], [2, 1, 0]])


def game_files():
    toc = IW.write_core_toc([TocEntry(group_by_extension(ext).id, handle, stem) for ext, handle, stem in (
        ("app", APP, "Knight"), ("acr", ACR, "Knight"), ("tex", TEX_A, "Plate"), ("tex", TEX_B, "Cloth"))],
        "switch")
    acr = F.with_handle(B.build_record("switch", "actor", {
        "self_handle": ACR, "appearance_ref": APP, "anim_set_ref": -1, "physics_mesh_ref": -1, "monster_ref": -1,
        "anim_tree_ref": -1, "actor_kind": 1, "look_hash_1": 97, "look_weight_1": 100, "look_hash_2": 98,
        "look_weight_2": 0}), ACR, "<")
    tex_a = F.with_handle(B.build_tex("switch", 0, 4, 4, bytes(range(64))), TEX_A, "<")
    tex_b = F.with_handle(B.build_tex("switch", 0, 4, 4, bytes(range(1, 65))), TEX_B, "<")
    return {"Common": {F.name_of("app", "Knight"): F.with_handle(parts_app(), APP, "<"),
                       F.name_of("acr", "Knight"): acr, F.name_of("tex", "Plate"): tex_a,
                       F.name_of("tex", "Cloth"): tex_b, "CoreTOC.dat": toc}}


class Export(unittest.TestCase):
    """AP1 to AP3 through ``export`` and ``apply``."""

    def test_export_and_apply(self):
        s = S21.Setup(self, files=game_files())
        rows = [e for e in s.manifest["entries"] if e["group"] == "app"]
        self.assertEqual(sorted(e["path"] for e in rows), [f"data/app/{APP}.json", f"meshes/{APP}.glb"])
        self.assertEqual(rows[0]["source"], rows[1]["source"])
        document = json.loads((s.export / f"data/app/{APP}.json").read_text(encoding="utf-8"))
        self.assertEqual(document, json.loads(E.dumps(PL.app_json(P.parse_appearance(
            F.with_handle(parts_app(), APP, "<"))))))
        self.assertEqual(len(document["materials"][1]["looks"]), 3)
        glb = MI.read_gltf((s.export / f"meshes/{APP}.glb").read_bytes()).json
        self.assertEqual([n["extras"][PL.EXTRAS_KEY]["name_info"] for n in nodes_of(glb)], NAME_INFOS)
        actor = json.loads((s.export / f"data/acr/{ACR}.json").read_text(encoding="utf-8"))
        self.assertEqual(actor["looks"], [{"hash": 97, "weight": 100}, {"hash": 98, "weight": 0}])
        coverage = json.loads((s.export / "coverage.json").read_text(encoding="utf-8"))
        self.assertEqual(coverage["groups"]["app"]["exported"], 1)
        report, out = s.ok()
        self.assertEqual(report["changed"], [])
        self.assertFalse(any(out.rglob("*.cpk")))  # nothing written

    def test_selected_export(self):
        """``64``: a selected export writes the new entry too."""
        root = F.temp_root(self)
        game = F.write_game(root / "game", game_files())
        result = E.export_game(game, root / "out", created="X", select=["acr:Knight"])
        self.assertEqual(result.exit_code, 0, result.message)
        self.assertTrue((root / "out" / f"data/app/{APP}.json").is_file())
        self.assertTrue((root / "out" / f"textures/{TEX_B}.png").is_file())  # a texture of another look


class ActorLooks(unittest.TestCase):
    """AP3."""

    def test_order_and_trailing_entries(self):
        data = B.build_record("switch", "actor", {"self_handle": 5, "look_hash_1": 97, "look_weight_1": 100,
                                                  "look_hash_2": 98, "look_weight_2": 0})
        self.assertEqual(E._actor_json(data, "switch")["looks"], [{"hash": 97, "weight": 100},
                                                                  {"hash": 98, "weight": 0}])
        data = B.build_record("switch", "actor", {"self_handle": 5, "look_hash_3": 99, "look_weight_3": 7})
        self.assertEqual(E._actor_json(data, "switch")["looks"], [{"hash": 0, "weight": 0}, {"hash": 0, "weight": 0},
                                                                  {"hash": 99, "weight": 7}])
        self.assertEqual(E._actor_json(B.build_record("switch", "actor", {"self_handle": 5}), "switch")["looks"], [])

    def test_import_through_looks(self):
        """The list is a second path of the stored words: unchanged it writes nothing, an edit there is written."""
        data = B.build_record("switch", "actor", {"self_handle": 5, "look_hash_1": 97, "look_weight_1": 100})
        document = json.loads(E.dumps(E._actor_json(data, "switch")))
        self.assertEqual(J.import_json("acr", data, "switch", document).data, data)
        document["looks"][0]["weight"] = 60
        out = J.import_json("acr", data, "switch", document).data
        self.assertEqual(E._actor_json(out, "switch")["looks"], [{"hash": 97, "weight": 60}])
        self.assertEqual(E._actor_json(out, "switch")["fields"]["look_weight_1"], 60)


class Version(unittest.TestCase):
    def test_version(self):
        self.assertGreaterEqual(tuple(int(p) for p in d3sno.__version__.split(".")), (0, 29, 0))
        self.assertGreaterEqual(d3sno.STAGE, 29)


if __name__ == "__main__":
    unittest.main()
