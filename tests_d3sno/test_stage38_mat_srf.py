"""Stage 38: materials (``.mat``) as a material view and surfaces (``.srf``) as a surface view, on all three
builds, and both written back from their views. Every file is synthetic; exports go to a temporary folder outside any git working tree."""

import _libpath  # noqa: F401  (python -I: the library folder on sys.path)
import json
import shutil
import struct
import unittest

import export_fixture as F
from d3sno import apply as AP
from d3sno import archive as A
from d3sno import effects as E
from d3sno import export as X
from d3sno import index_write as IW
from d3sno import surface as S
from d3sno.binary import FormatError
from d3sno.index import TocEntry
from d3sno.sno import group_by_extension

MAT, SRF = 8901, 8902
ORDERS = {"switch": "<", "ps3": ">", "x360": ">"}
MAT_VERSIONS = {"ps3": 25, "x360": 31, "switch": 37}
SRF_VERSIONS = {"ps3": 21, "x360": 23, "switch": 24}


def header(build: str, version: int, handle: int, size: int) -> bytearray:
    out = bytearray(size)
    struct.pack_into(ORDERS[build] + "IIIII", out, 0, 0xDEADBEEF, version, 1, 0x1234, handle)
    return out


def tag_map(order: str, records) -> bytes:
    """``records``: (type, tag, value); type 1 is a float."""
    out = struct.pack(order + "I", len(records))
    for kind, tag, value in records:
        out += struct.pack(order + ("IIf" if kind == 1 else "IIi"), kind, tag, value)
    return out


def align8(out: bytearray) -> None:
    while (len(out) - 0x10) % 8:
        out.append(0)


def srf_file(build="switch", kind=7, records=((2, 0x50000, 1633), (2, 0x50004, 28189), (2, 0x50005, 27858))):
    """The layout as the stage-38 description gives it: type at 0x24, tag-map pair at 0x28."""
    o = ORDERS[build]
    fixed = 0x34 if build == "ps3" else 0x38
    out = header(build, SRF_VERSIONS[build], SRF, fixed)
    tags = tag_map(o, records)
    struct.pack_into(o + "IiiII", out, 0x1C, 0, -1, kind, fixed - 0x10, len(tags))
    return bytes(out + tags)


# file offsets: fixed part end, texture-list pair, entry size, animation pair and handle in an entry
MAT_LAYOUT = {"switch": (0x98, 0x7C, 32, 0x08, 0x18), "ps3": (0x78, 0x5C, 24, 0x04, 0x14)}


def mat_file(build="switch", records=(), textures=((1, 501, b""),), colours=None):
    """``textures``: (slot, texture handle, animation block bytes)."""
    o = ORDERS[build]
    layout = "ps3" if build == "ps3" else "switch"
    fixed, list_at, width, anim_at, handle_at = MAT_LAYOUT[layout]
    out = header(build, MAT_VERSIONS[build], MAT, fixed)
    struct.pack_into(o + "i", out, 0x30, 4242)  # shader map
    if layout == "switch":
        for i, rgba in enumerate(colours or [(1.0, 1.0, 1.0, 1.0)] * 4):
            struct.pack_into(o + "4f", out, 0x34 + 16 * i, *rgba)
        struct.pack_into(o + "fi", out, 0x74, 360.0, -2)
    else:
        for i, (rgba, k) in enumerate(colours or [((255, 255, 255, 255), 1.0)] * 4):
            out[0x34 + 8 * i:0x38 + 8 * i] = bytes(rgba)
            struct.pack_into(o + "f", out, 0x38 + 8 * i, k)
        struct.pack_into(o + "fi", out, 0x54, 360.0, -2)
    tags = tag_map(o, records)
    struct.pack_into(o + "II", out, 0x20, len(out) - 0x10, len(tags))
    out += tags
    align8(out)
    entries_at = len(out)
    out += bytes(width * len(textures))
    struct.pack_into(o + "II", out, list_at, entries_at - 0x10, width * len(textures))
    for i, (slot, handle, block) in enumerate(textures):
        at = entries_at + i * width
        struct.pack_into(o + "i", out, at, slot)
        struct.pack_into(o + "i", out, at + handle_at, handle)
        if block:
            align8(out)
            struct.pack_into(o + "II", out, at + anim_at, len(out) - 0x10, len(block))
            out += block
    return bytes(out)


def short_block(order: str, tiling=(1.0, 2.0), scroll=(0.000416, 0.0)) -> bytes:
    return struct.pack(order + "i4f", 2, *tiling, *scroll)


def full_block(order: str, u=10.0, v=5.0) -> bytes:
    words = [0.0] * 35
    words[0], words[5] = u, v
    return struct.pack(order + "i35f", 1, *words)


class Surface(unittest.TestCase):
    def test_water_on_every_build(self):
        for build in ORDERS:
            view = S.read_surface(srf_file(build), build)
            self.assertEqual((view["format"], view["build"], view["handle"]), ("d3sno-surface", build, SRF))
            self.assertEqual(view["type"], {"value": 7, "name": "WATER"})
            self.assertEqual(view["particles"], {
                "splash": {"group": "prt", "handle": 1633}, "splash_ripple": None,
                "footstep": {"group": "prt", "handle": 28189}, "residual_footstep": {"group": "prt", "handle": 27858}})
            self.assertEqual((view["flags"], view["particle_system"]), (0, None))
            self.assertNotIn("other_tags", view)

    def test_footstep_sound_tags(self):
        sounds = S.read_surface(srf_file(kind=2, records=()), "switch")["footstep_sound_tags"]
        self.assertEqual({k: v["tag"] for k, v in sounds.items()}, {"run": 0x10202, "walk": 0x11002, "slide": 0x11102})
        self.assertEqual(sounds["run"]["name"], "Run Stone")
        self.assertEqual(S.read_surface(srf_file(kind=11, records=()), "switch")["footstep_sound_tags"]["walk"]["name"],
                         "Walk Wood")

    def test_type_names(self):
        self.assertEqual([S.surface_type_name(v) for v in (0, 8, 10, 15)], ["GRASS", "METAL_GRATE", "SLIME", "BLOOD"])

    def test_short_file_is_refused(self):
        with self.assertRaises(FormatError):
            S.read_surface(srf_file()[:0x2C], "switch")


class Material(unittest.TestCase):
    def five_layer(self, build):
        o = ORDERS[build]
        records = [(2, 0x30402, 36934), (2, 0x30400, 36934), (2, 0x30401, 36936), (2, 0x30200, 777),
                   (2, 0x30404, 36936), (2, 0x30403, 36936), (1, 0x30102, 2.0)]
        textures = [(1, 601, full_block(o)), (3, -1, b""), (11, 611, short_block(o)), (13, 613, b""),
                    (15, 615, b""), (17, 617, b""), (19, 619, b"")]
        return mat_file(build, records, textures)

    def test_layers(self):
        for build in ORDERS:
            view = S.read_material_view(self.five_layer(build), build)
            self.assertEqual((view["format"], view["build"], view["handle"]), ("d3sno-material", build, MAT))
            layers = view["layers"]
            self.assertEqual([(l["layer"], l["diffuse_slot"], l["texture"]["handle"], l["surface"]["handle"])
                              for l in layers],
                             [(0, 1, 601, 36934), (1, 11, 611, 36936), (2, 13, 613, 36934), (3, 15, 615, 36936),
                              (4, 17, 617, 36936)])
            self.assertEqual([l["clutter"] for l in layers], [{"group": "prt", "handle": 777}] + [None] * 4)
            self.assertTrue(view["walkable"])
            self.assertEqual(view["tags"], [{"tag": 0x30102, "type": 1, "name": "Normal Map Scale", "value": 2.0}])

    def test_textures_and_animation(self):
        view = S.read_material_view(self.five_layer("switch"), "switch")
        slots = [(t["slot"]["value"], t["texture"]) for t in view["textures"]]
        self.assertEqual(slots[1], (3, None))  # -1: a slot without a texture
        self.assertEqual(view["textures"][0]["slot"]["name"], "SHADERTEX_FIRST_SHADERTEX")
        full = view["textures"][0]["animation"]
        self.assertEqual((full["form"], full["size"], full["mode"], full["tiling"]), ("full", 144, 1, [10.0, 5.0]))
        short = view["textures"][2]["animation"]
        self.assertEqual((short["form"], short["mode"], short["tiling"]), ("short", 2, [1.0, 2.0]))
        self.assertAlmostEqual(short["scroll_per_tick"][0], 0.000416, places=7)
        self.assertEqual(view["textures"][3]["animation"], {"form": "none", "size": 0})
        self.assertEqual((view["shader_map"], view["power"], view["sort_priority"]),
                         ({"group": "shm", "handle": 4242}, 360.0, -2))

    def test_force_non_walkable(self):
        view = S.read_material_view(mat_file(records=[(0, 0x30104, 1)]), "switch")
        self.assertEqual((view["walkable"], view["layers"], view["tags"]), (False, [], []))

    def test_ps3_colours(self):
        colours = [((255, 255, 255, 255), 1.0), ((255, 255, 255, 255), 1.0), ((0x22, 0x22, 0x22, 0), 2.0),
                   ((255, 255, 255, 0), 1.0)]
        view = S.read_material_view(mat_file("ps3", colours=colours), "ps3")
        specular = view["colours"]["specular"]
        self.assertEqual(specular["stored"], {"bytes": [0x22, 0x22, 0x22, 0], "intensity": 2.0})
        for got in specular["rgba"][:3]:
            self.assertAlmostEqual(got, 0x22 / 255 * 2.0, places=6)
        self.assertEqual(specular["rgba"][3], 0.0)
        self.assertEqual(view["colours"]["emissive"]["rgba"], [1.0, 1.0, 1.0, 0.0])
        switch = S.read_material_view(mat_file("switch", colours=[(0.5, 0.25, 0.0, 1.0)] * 4), "switch")
        self.assertEqual(switch["colours"]["ambient"], {"rgba": [0.5, 0.25, 0.0, 1.0]})


def floor_material_of(build="switch") -> bytes:
    return mat_file(build, records=[(2, 0x30400, SRF)], textures=((1, 501, b""), (2, 502, b"")))


def floor_material() -> bytes:
    return floor_material_of()


def through_json(view: dict) -> dict:
    return json.loads(X.dumps(view))


class Import(unittest.TestCase):
    def test_surface_round_trip(self):
        for build in ORDERS:
            for records in ((), ((2, 0x50005, 27858), (2, 0x50000, 1633)), ((2, 0x50004, 1), (0, 0x50002, 7))):
                data = srf_file(build, 10, records)
                self.assertEqual(S.write_surface(through_json(S.read_surface(data, build))), data, (build, records))

    def test_surface_edit(self):
        view = through_json(S.read_surface(srf_file("ps3"), "ps3"))
        view["type"]["value"] = 14
        view["particles"]["splash_ripple"] = {"group": "prt", "handle": 28189}
        again = S.read_surface(S.write_surface(view), "ps3")
        self.assertEqual((again["type"]["name"], again["particles"]["splash_ripple"]["handle"]), ("SNOW", 28189))
        self.assertEqual(again["tag_order"], [0x50000, 0x50004, 0x50005, 0x50001])

    def test_material_round_trip(self):
        """The writer lays a material out as the game files are; a view read from what it wrote gives it again."""
        for build in ORDERS:
            for data in (Material().five_layer(build), mat_file(build, [(0, 0x30104, 1)]), floor_material_of(build)):
                written = S.write_material_view(through_json(S.read_material_view(data, build)))
                self.assertEqual(through_json(S.read_material_view(written, build)),
                                 through_json(S.read_material_view(data, build)))
                self.assertEqual(S.write_material_view(through_json(S.read_material_view(written, build))), written)

    def test_material_edit(self):
        view = through_json(S.read_material_view(Material().five_layer("switch"), "switch"))
        view["walkable"] = False
        view["layers"][1]["surface"]["handle"] = 36941
        view["textures"][0]["animation"]["words"][0] = 20.0
        again = S.read_material_view(S.write_material_view(view), "switch")
        self.assertEqual((again["walkable"], again["force_non_walkable"], again["layers"][1]["surface"]["handle"]),
                         (False, 1, 36941))
        self.assertEqual(again["textures"][0]["animation"]["tiling"], [20.0, 5.0])
        self.assertEqual(again["tag_order"][-1], 0x30104)


class Export(unittest.TestCase):
    def test_views_beside_the_generic_json(self):
        mat, srf = floor_material(), srf_file()
        toc = IW.write_core_toc([TocEntry(group_by_extension("mat").id, MAT, "Floor"),
                                 TocEntry(group_by_extension("srf").id, SRF, "Water")], "switch")
        root = F.temp_root(self)
        game = F.write_game(root / "game", {"Common": {F.name_of("mat", "Floor"): mat, F.name_of("srf", "Water"): srf,
                                                       "CoreTOC.dat": toc}})
        result = X.export_game(game, root / "out", created="X", groups=["mat", "srf"])
        self.assertEqual(result.exit_code, 0, result.message)

        def read(path):
            return json.loads((root / "out" / path).read_text(encoding="utf-8"))

        self.assertEqual(read(f"data/srf/{SRF}.json"), json.loads(X.dumps(E.decode(srf, "srf", "switch"))))
        self.assertEqual(read(f"data/surface/{SRF}.json"), json.loads(X.dumps(S.read_surface(srf, "switch"))))
        self.assertEqual(read(f"data/mat/{MAT}.json"), json.loads(X.dumps(X._material_json(mat, "switch"))))
        self.assertEqual(read(f"data/material/{MAT}.json"),
                         json.loads(X.dumps(S.read_material_view(mat, "switch"))))
        paths = {e["path"] for e in result.manifest["entries"] if e["group"] in ("mat", "srf")}
        self.assertEqual(paths, {f"data/mat/{MAT}.json", f"data/material/{MAT}.json", f"data/srf/{SRF}.json",
                                 f"data/surface/{SRF}.json"})


    def test_apply_writes_edited_views_back(self):
        mat = S.write_material_view(through_json(S.read_material_view(floor_material(), "switch")))  # game layout
        srf = srf_file()
        names = {"mat": F.name_of("mat", "Floor"), "srf": F.name_of("srf", "Water")}
        toc = IW.write_core_toc([TocEntry(group_by_extension("mat").id, MAT, "Floor"),
                                 TocEntry(group_by_extension("srf").id, SRF, "Water")], "switch")
        root = F.temp_root(self)
        game = F.write_game(root / "game", {"Common": {names["mat"]: mat, names["srf"]: srf, "CoreTOC.dat": toc}})
        self.assertEqual(X.export_game(game, root / "export", created="X", groups=["mat", "srf"]).exit_code, 0)
        shutil.copytree(root / "export", root / "edit")
        material_path = root / "edit" / f"data/material/{MAT}.json"
        view = json.loads(material_path.read_text(encoding="utf-8"))
        view["walkable"] = False
        material_path.write_text(json.dumps(view), encoding="utf-8")
        surface_path = root / "edit" / f"data/surface/{SRF}.json"
        view = json.loads(surface_path.read_text(encoding="utf-8"))
        view["type"]["value"] = 14
        surface_path.write_text(json.dumps(view), encoding="utf-8")
        result = AP.apply_export(game, root / "edit", root / "out")
        self.assertEqual(result.exit_code, 0, result.message)
        rows = {r["path"]: r for r in result.report["changed"]}
        self.assertEqual(rows[f"data/material/{MAT}.json"]["fields"], [{"path": "walkable"}])
        self.assertEqual(rows[f"data/surface/{SRF}.json"]["fields"], [{"path": "type/value"}])
        cpk = A.read_archive((root / "out" / "Common.cpk").read_bytes())
        written = {ext: cpk.read_file(cpk.find(name), 0) for ext, name in names.items()}
        self.assertFalse(S.read_material_view(written["mat"], "switch")["walkable"])
        self.assertEqual(S.read_surface(written["srf"], "switch")["type"]["name"], "SNOW")
        self.assertEqual(written["srf"][:0x24] + written["srf"][0x28:], srf[:0x24] + srf[0x28:])


if __name__ == "__main__":
    unittest.main()
