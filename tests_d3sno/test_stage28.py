"""Stage 28 (``66_export_cloth_skin.md``): fat-vertex sub-objects skinned from their compact influences in the export
(AN1), the cloth record as ``extras.d3sno_cloth`` (AN2), and edited weights written back by ``mesh-import`` and
``apply`` (AN3). Every file is synthetic."""

import _libpath  # noqa: F401  (python -I: the library folder on sys.path)
import json
import struct
import unittest

import builders as B
import export_fixture as F
import test_stage21 as S21
import d3sno
from d3sno import appearance as P
from d3sno import cloth_skin as CS
from d3sno import export as E
from d3sno import index_write as IW
from d3sno import mesh_import as MI
from d3sno.binary import FormatError
from d3sno.index import TocEntry
from d3sno.sno import group_by_extension

BONES = [(0x10, -1, (0.0, 0.0, 0.0)), (0x11, 0, (0.0, 0.0, 1.0))]
# four render vertices on three cloth vertices: render vertex 3 is a seam copy of render vertex 0
RENDER = [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 10.0, 0.0), (0.0, 0.0, 0.0)]
INFLUENCES = [((1, 153), (0, 102), (0, 0)), ((0, 255), (0, 0), (0, 0)), ((1, 216), (0, 38), (0, 0)),
              ((1, 153), (0, 102), (0, 0))]
CAPE = 6601


def compact(influences) -> bytes:
    return b"".join(bytes(x for pair in triple for x in pair) for triple in influences)


def arrays(bones=True, render=4):
    """Cloth vertices 0 and 1 pinned; their staples as in the description's example. ``render`` render vertices
    (4: the seam copy of vertex 0)."""
    out = B.cloth_arrays(RENDER[:3], [(0, 1, 2)], pins=(0, 1), bones=2 if bones else 0)
    out["mapping"] = [0, 1, 2, 0][:render]
    if bones:
        out["staples"] = [(0, (1, 0, 0), (0.6, 0.4, 0.0)), (1, (0, 0, 0), (1.0, 0.0, 0.0))]
    return out


def cape(order="<", bones=True, influences=INFLUENCES) -> bytes:
    """An appearance with one cloth-only sub-object (switch, or x360 with ``order`` ">")."""
    spec = {"index_count": 6, "fat": RENDER, "indices": (0, 1, 2, 3, 2, 1), "cloth": arrays(bones)}
    if bones:
        spec["influences"] = compact(influences)
    return B.build_app_switch(version=302 if order == ">" else 306, order=order, bones=BONES if bones else (),
                              sub_objects=[spec])


def ps3_cape(influences=INFLUENCES[:3]) -> bytes:
    return B.build_app_ps3(bones=BONES, fat=RENDER[:3], cloth=True, influences=compact(influences),
                           arrays=arrays(render=3))


def builds():
    return (("switch", cape()), ("x360", cape(">")), ("ps3", ps3_cape()))


def node_of(document: dict) -> dict:
    return next(n for n in document["nodes"] if "mesh" in n)


def rows(document, primitive: dict, name: str) -> list:
    return [tuple(r) for r in document.accessor(primitive["attributes"][name])]


def glb_of(app) -> MI.GltfDocument:
    return MI.read_gltf(E._mesh_glb(app, CAPE))


class Skin(unittest.TestCase):
    """AN1."""

    def test_skinned_from_influences(self):
        for build, data in builds():
            with self.subTest(build=build):
                app = P.parse_appearance(data)
                self.assertEqual(app.warnings, [])
                self.assertEqual([d.kind for d in app.sub_objects[0].draws], ["fat"])
                document = glb_of(app)
                node = node_of(document.json)
                self.assertEqual(node["skin"], 0)
                self.assertEqual(document.json["skins"][0]["joints"], [0, 1])
                primitive = document.json["meshes"][node["mesh"]]["primitives"][0]
                n = len(app.sub_objects[0].draws[0].positions)
                joints, weights = rows(document, primitive, "JOINTS_0"), rows(document, primitive, "WEIGHTS_0")
                self.assertEqual(joints, [(1, 0, 0, 0), (0, 0, 0, 0), (1, 0, 0, 0), (1, 0, 0, 0)][:n])
                want = [(0.6, 0.4, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0), (216 / 254, 38 / 254, 0.0, 0.0),
                        (0.6, 0.4, 0.0, 0.0)][:n]
                for got, expected in zip(weights, want):
                    self.assertAlmostEqual(sum(got), 1.0, places=6)
                    for a, b in zip(got, expected):
                        self.assertAlmostEqual(a, b, places=6)

    def test_pinned_weights_equal_staples(self):
        """The example of the description: on pinned vertices the bytes / 255 are the staple weights."""
        app = P.parse_appearance(cape())
        sub = app.sub_objects[0]
        skin = CS.cloth_skin(app, sub, sub.draws[0])
        for render, cloth_vertex in enumerate(sub.cloth.mapping):
            staple = next((s for s in sub.cloth.staples if s.vertex == cloth_vertex), None)
            if staple is None:
                continue
            for (bone, byte), s_bone, s_weight in zip(skin.influences[render], staple.bones, staple.weights):
                if s_weight:
                    self.assertEqual(bone, s_bone)
                    self.assertLessEqual(abs(byte / 255 - s_weight), 1 / 255)

    def test_without_bones(self):
        app = P.parse_appearance(cape(bones=False))
        self.assertEqual(app.sub_objects[0].influences, [])
        document = glb_of(app)
        node = node_of(document.json)
        self.assertNotIn("skin", node)
        self.assertNotIn("skins", document.json)
        primitive = document.json["meshes"][node["mesh"]]["primitives"][0]
        self.assertNotIn("JOINTS_0", primitive["attributes"])
        self.assertIn(CS.EXTRAS_KEY, node["extras"])  # AN2 holds without bones

    def test_unweighted(self):
        influences = list(INFLUENCES)
        influences[2] = ((1, 0), (0, 0), (0, 0))
        app = P.parse_appearance(cape(influences=influences))
        document = glb_of(app)
        primitive = document.json["meshes"][0]["primitives"][0]
        self.assertEqual(rows(document, primitive, "JOINTS_0")[2], (0, 0, 0, 0))
        self.assertEqual(rows(document, primitive, "WEIGHTS_0")[2], (1.0, 0.0, 0.0, 0.0))
        self.assertEqual(CS.unweighted_vertices(app, app.sub_objects),
                         [{"geo_set": 0, "sub_object": 0, "draw": 0, "vertices": [2]}])
        self.assertEqual(CS.unweighted_vertices(P.parse_appearance(cape()), P.parse_appearance(cape()).sub_objects),
                         [])

    def test_not_skinned_when_influences_do_not_fit(self):
        app = P.parse_appearance(cape(influences=INFLUENCES[:3]))  # three entries for four render vertices
        self.assertIsNone(CS.cloth_skin(app, app.sub_objects[0], app.sub_objects[0].draws[0]))
        app = P.parse_appearance(cape(influences=[((7, 255), (0, 0), (0, 0))] * 4))  # bone 7 of 2
        self.assertIsNone(CS.cloth_skin(app, app.sub_objects[0], app.sub_objects[0].draws[0]))
        self.assertNotIn("skins", P.to_gltf(app))

    def test_skeleton_document_matches(self):
        """The animation export's joint nodes follow the same skin decision (``to_gltf_skeleton``)."""
        app = P.parse_appearance(cape())
        names = [n["name"] for n in P.to_gltf_skeleton(app)["nodes"]]
        self.assertEqual(names, [n["name"] for n in P.to_gltf(app)["nodes"] if "mesh" not in n])


class ClothRecord(unittest.TestCase):
    """AN2."""

    def test_form(self):
        for build, data in builds():
            with self.subTest(build=build):
                app = P.parse_appearance(data)
                extras = node_of(glb_of(app).json)["extras"][CS.EXTRAS_KEY]
                # ``42`` V27-1: the export holds no empty array, so the empty ``bending`` is left out
                self.assertEqual(set(extras), {"vertices", "inv_mass", "mapping", "faces", "staples", "distance",
                                               "islands", "area"})
                self.assertEqual(set(CS.cloth_json(app.sub_objects[0].cloth)), set(extras) | {"bending"})
                cloth = app.sub_objects[0].cloth
                # model axes: (wp.z, wp.x, wp.y); the builder stored wp from the model positions
                self.assertEqual(extras["vertices"], [list(p) for p in RENDER[:3]])
                self.assertEqual(extras["vertices"][1], [cloth.vertices[1].wp[2], cloth.vertices[1].wp[0],
                                                         cloth.vertices[1].wp[1]])
                self.assertEqual(extras["inv_mass"], [0.0, 0.0, 1.0])
                self.assertEqual(extras["mapping"], [0, 1, 2, 0][:len(cloth.mapping)])
                self.assertEqual(extras["faces"], [[0, 1, 2]])
                self.assertEqual(extras["staples"], [{"vertex": 0, "bones": [1, 0, 0], "weights": [0.6, 0.4, 0.0]},
                                                     {"vertex": 1, "bones": [0, 0, 0], "weights": [1.0, 0.0, 0.0]}])
                self.assertEqual([d["vertices"] for d in extras["distance"]], [list(c.vertices) for c in cloth.distance])
                self.assertEqual(CS.cloth_json(cloth)["bending"], [])
                self.assertEqual(extras["islands"], cloth.island_count)
                self.assertEqual(extras["area"], E.plain(cloth.area))

    def test_first_face_count_faces_and_float_text(self):
        app = P.parse_appearance(cape())
        cloth = app.sub_objects[0].cloth
        cloth.faces.append(cloth.faces[0])  # an extra entry after nFaceCount stays in the file only
        cloth.area = float("nan")
        document = CS.cloth_json(cloth)
        self.assertEqual(len(document["faces"]), cloth.face_count)
        self.assertEqual(document["area"], "nan")
        self.assertEqual(CS.cloth_json(P.parse_appearance(cape()).sub_objects[0].cloth)["inv_mass"][2], 1.0)


def weights_of(document: dict, binary: bytearray):
    primitive = document["meshes"][0]["primitives"][0]
    accessor = document["accessors"][primitive["attributes"]["WEIGHTS_0"]]
    view = document["bufferViews"][accessor["bufferView"]]
    return view.get("byteOffset", 0) + accessor.get("byteOffset", 0)


def set_weights(glb: bytes, vertex: int, values) -> bytes:
    document, binary = S21.glb_parts(glb)
    start = weights_of(document, binary)
    struct.pack_into("<4f", binary, start + 16 * vertex, *values)
    return S21.glb_join(document, binary)


def node_named(document: dict, sub_object: int) -> dict:
    return next(n for n in document["nodes"] if "mesh" in n
                and document["meshes"][n["mesh"]]["extras"]["d3sno"]["sub_object"] == sub_object)


def set_weights_of(glb: bytes, sub_object: int, vertex: int, values) -> bytes:
    document, binary = S21.glb_parts(glb)
    primitive = document["meshes"][node_named(document, sub_object)["mesh"]]["primitives"][0]
    accessor = document["accessors"][primitive["attributes"]["WEIGHTS_0"]]
    start = document["bufferViews"][accessor["bufferView"]].get("byteOffset", 0) + accessor.get("byteOffset", 0)
    struct.pack_into("<4f", binary, start + 16 * vertex, *values)
    return S21.glb_join(document, binary)


def edit_extras(glb: bytes, change) -> bytes:
    document, binary = S21.glb_parts(glb)
    change(node_of(document)["extras"][CS.EXTRAS_KEY])
    return S21.glb_join(document, binary)


class Import(unittest.TestCase):
    """AN3."""

    def test_unchanged_gives_stored_bytes(self):
        for build, data in builds():
            with self.subTest(build=build):
                app = P.parse_appearance(data)
                out, report = MI.import_mesh_report(app, E._mesh_glb(app, CAPE))
                self.assertEqual(out, data)
                self.assertEqual(report.changed, [])
                self.assertEqual(report.not_importable, [])

    def test_changed_weight_writes_the_new_byte(self):
        for build, data in builds():
            with self.subTest(build=build):
                app = P.parse_appearance(data)
                glb = set_weights(E._mesh_glb(app, CAPE), 0, (0.8, 0.2, 0.0, 0.0))
                out, report = MI.import_mesh_report(app, glb)
                self.assertEqual(report.changed, ["high-poly set, sub-object 0, draw 0"])
                self.assertEqual(len(out), len(data))
                lists = CS.influence_lists(out, build)
                self.assertEqual(CS.triples(lists[(0, 0)])[0], ((1, 204), (0, 51), (0, 0)))
                self.assertEqual(lists[(0, 0)][6:], CS.influence_lists(data, build)[(0, 0)][6:])
                self.assertEqual(sum(a != b for a, b in zip(out, data)), 2)  # the two weight bytes
                again = P.parse_appearance(out)
                self.assertEqual(again.warnings, [])
                self.assertEqual(again.sub_objects[0].draws, app.sub_objects[0].draws)

    def test_rounding_to_the_stored_bytes_keeps_the_stored_order(self):
        influences = list(INFLUENCES)
        influences[0] = ((0, 102), (1, 153), (0, 0))  # the stored order: bone 0 first
        data = cape(influences=influences)
        app = P.parse_appearance(data)
        glb = set_weights(E._mesh_glb(app, CAPE), 0, (0.4000001, 0.5999999, 0.0, 0.0))  # not the export form
        self.assertEqual(MI.import_mesh(app, glb), data)
        glb = set_weights(E._mesh_glb(app, CAPE), 0, (0.2, 0.8, 0.0, 0.0))  # new bytes: by descending byte
        out = MI.import_mesh(app, glb)
        self.assertEqual(CS.triples(CS.influence_lists(out, "switch")[(0, 0)])[0], ((1, 204), (0, 51), (0, 0)))

    def test_entry_rules(self):
        stored = ((1, 153), (0, 102), (0, 0))
        self.assertEqual(CS._entry(stored, [(1, 0.25), (0, 0.25), (1, 0.25), (3, 0.1), (2, 0.15)], "v"),
                         ((1, 142), (0, 71), (2, 43)))  # bone 1 added up, the three largest, sum 1
        self.assertEqual(CS._entry(stored, [(0, 1.0), (1, 0.001)], "v"), ((0, 255), (0, 0), (0, 0)))
        for bad in ([(0, -1.0)], [(0, float("nan"))], [], [(0, 0.0)]):
            with self.assertRaises(FormatError):
                CS._entry(stored, bad, "v")
        with self.assertRaises(FormatError):
            CS._entry(stored, [(300, 1.0)], "v")

    def test_unweighted_round_trip_and_edit(self):
        influences = list(INFLUENCES)
        influences[2] = ((1, 0), (0, 0), (0, 0))  # a weight-0 bone byte is kept by the round trip
        data = cape(influences=influences)
        app = P.parse_appearance(data)
        self.assertEqual(MI.import_mesh(app, E._mesh_glb(app, CAPE)), data)
        out = MI.import_mesh(app, set_weights(E._mesh_glb(app, CAPE), 2, (0.5, 0.5, 0.0, 0.0)))
        # joints 0, 0: bone 0 twice, added up
        self.assertEqual(CS.triples(CS.influence_lists(out, "switch")[(0, 0)])[2], ((0, 255), (0, 0), (0, 0)))

    def test_cloth_record_edit(self):
        for build, data in builds():
            with self.subTest(build=build):
                app = P.parse_appearance(data)
                glb = edit_extras(E._mesh_glb(app, CAPE), lambda c: c["vertices"][2].__setitem__(0, 1.5))
                out, report = MI.import_mesh_report(app, glb)
                self.assertEqual(out, data)  # the stored record is kept
                self.assertEqual(report.not_importable,
                                 [{"label": "high-poly set, sub-object 0", "reason": "cloth_record_edit"}])
                self.assertTrue(any("cloth_record_edit" in w for w in report.warnings))
                # with a weight change too: the weight is written, the record is kept
                both = set_weights(glb, 0, (0.8, 0.2, 0.0, 0.0))
                out, report = MI.import_mesh_report(app, both)
                self.assertEqual(P.parse_appearance(out).sub_objects[0].cloth, app.sub_objects[0].cloth)
                self.assertEqual(CS.triples(CS.influence_lists(out, build)[(0, 0)])[0], ((1, 204), (0, 51), (0, 0)))
                self.assertEqual(len(report.not_importable), 1)
        self.assertFalse(CS.cloth_record_edited(CS.cloth_json(app.sub_objects[0].cloth), app.sub_objects[0].cloth))
        self.assertTrue(CS.cloth_record_edited({}, None))

    def test_other_values_still_kept(self):
        """V21-1 is unchanged: a moved fat position is still refused."""
        app = P.parse_appearance(cape())
        document, binary = S21.glb_parts(E._mesh_glb(app, CAPE))
        accessor = document["accessors"][document["meshes"][0]["primitives"][0]["attributes"]["POSITION"]]
        start = document["bufferViews"][accessor["bufferView"]].get("byteOffset", 0)
        struct.pack_into("<f", binary, start, 0.5)
        accessor["max"][0] = max(accessor["max"][0], 0.5)
        with self.assertRaises(FormatError):
            MI.import_mesh(app, S21.glb_join(document, binary))

    def test_with_other_changes(self):
        """The new list goes to the cloth sub-object's place in the written file: a rigid part before it moves (the
        writer lays the file out), or is removed (the cloth sub-object moves up)."""
        rigid = {"rigid": [(0, 0, 0), (10, 0, 0), (0, 10, 0)], "index_count": 3}
        spec = {"index_count": 6, "fat": RENDER, "indices": (0, 1, 2, 3, 2, 1), "cloth": arrays(),
                "influences": compact(INFLUENCES)}
        data = B.build_app_switch(bones=BONES, sub_objects=[dict(rigid), dict(rigid), spec])
        app = P.parse_appearance(data)
        self.assertEqual(app.warnings, [])
        glb = set_weights_of(E._mesh_glb(app, CAPE), 2, 0, (0.8, 0.2, 0.0, 0.0))
        document, binary = S21.glb_parts(glb)
        accessor = document["accessors"][document["meshes"][0]["primitives"][0]["attributes"]["POSITION"]]
        start = document["bufferViews"][accessor["bufferView"]].get("byteOffset", 0)
        struct.pack_into("<f", binary, start, 1.0)  # rigid sub-object 0, vertex 0
        moved = MI.import_mesh(app, S21.glb_join(document, binary))
        self.assertEqual(P.parse_appearance(moved).sub_objects[0].draws[0].positions[0][0], 1.0)
        self.assertEqual(CS.triples(CS.influence_lists(moved, "switch")[(0, 2)])[0], ((1, 204), (0, 51), (0, 0)))
        self.assertEqual(CS.influence_lists(moved, "switch")[(0, 0)], b"")
        document, binary = S21.glb_parts(glb)
        del node_named(document, 0)["mesh"]  # sub-object 0 left out
        removed = MI.import_mesh(app, S21.glb_join(document, binary), missing="remove")
        lists = CS.influence_lists(removed, "switch")
        self.assertEqual(len(P.parse_appearance(removed).sub_objects), 2)
        self.assertEqual(CS.triples(lists[(0, 1)])[0], ((1, 204), (0, 51), (0, 0)))
        self.assertEqual(lists[(0, 1)][6:], compact(INFLUENCES)[6:])

    def test_patch_refuses_other_lengths(self):
        data = cape()
        with self.assertRaises(FormatError):
            CS.patch_influences(data, "switch", {(0, 0): bytes(6)})
        self.assertEqual(CS.patch_influences(data, "switch", {}), data)


def cape_game():
    toc = IW.write_core_toc([TocEntry(group_by_extension("app").id, CAPE, "Cape")], "switch")
    influences = list(INFLUENCES)
    influences[2] = ((0, 0), (0, 0), (0, 0))
    app = F.with_handle(cape(influences=influences), CAPE, "<")
    return {"Common": {F.name_of("app", "Cape"): app, "CoreTOC.dat": toc}}


class ExportAndApply(unittest.TestCase):
    """AN1 notes in the coverage; AN3 through ``apply``."""

    def test_coverage_note_and_apply(self):
        s = S21.Setup(self, files=cape_game())
        notes = [f for f in json.loads((s.export / "coverage.json").read_text())["groups"]["app"]["files"]
                 if f["reason"] == CS.UNWEIGHTED]
        self.assertEqual(len(notes), 1)
        self.assertEqual((notes[0]["handle"], notes[0]["vertices"], notes[0]["exported"]), (CAPE, 1, True))
        self.assertEqual(notes[0]["sub_objects"], [{"geo_set": 0, "sub_object": 0, "draw": 0, "vertices": [2]}])
        path = s.edit / f"meshes/{CAPE}.glb"
        glb = set_weights(path.read_bytes(), 0, (0.8, 0.2, 0.0, 0.0))
        path.write_bytes(edit_extras(glb, lambda c: c["inv_mass"].__setitem__(2, 0.5)))
        report, out = s.ok()
        row = S21.changed_rows(report)[f"meshes/{CAPE}.glb"]
        self.assertEqual(row["result"], "applied")
        self.assertEqual(row["not_importable"], [{"label": "high-poly set, sub-object 0", "reason": "cloth_record_edit"}])
        written = S21.stored(out, "Common", F.name_of("app", "Cape"))[0]
        self.assertEqual(CS.triples(CS.influence_lists(written, "switch")[(0, 0)])[0], ((1, 204), (0, 51), (0, 0)))


class Version(unittest.TestCase):
    def test_version(self):
        self.assertGreaterEqual(tuple(int(p) for p in d3sno.__version__.split(".")), (0, 28, 0))
        self.assertGreaterEqual(d3sno.STAGE, 28)


if __name__ == "__main__":
    unittest.main()
