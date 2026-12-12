"""Stage 34: cloth files (``.clt``) as a cloth-settings view and trail files (``.trl``) as a trail render view, on
all three builds. Every file is synthetic; exports go to a temporary folder outside any git working tree."""

import _libpath  # noqa: F401  (python -I: the library folder on sys.path)
import json
import struct
import unittest

import export_fixture as F
from d3sno import cloth_def as CD
from d3sno import effects as E
from d3sno import export as X
from d3sno import index_write as IW
from d3sno import trail as TR
from d3sno.binary import FormatError
from d3sno.index import TocEntry
from d3sno.sno import group_by_extension

CLT, TRL, SHM, TEX = 9401, 9402, 9403, 9404
ORDERS = {"switch": "<", "ps3": ">", "x360": ">"}
CLT_VERSIONS = {"ps3": 50, "x360": 51, "switch": 52}
TRL_VERSIONS = {"ps3": 38, "x360": 44, "switch": 45}


def header(build: str, version: int, handle: int) -> bytearray:
    out = bytearray(0x1C)
    struct.pack_into(ORDERS[build] + "IIIIIII", out, 0, 0xDEADBEEF, version, 1, 0x1234, handle, 0, 0)
    return out


def clt_file(build="switch", flags=4, wind_type=0, local=(0.0, 0.0, 0.0), planes=(0, 0, 0, 0), **floats) -> bytes:
    """A ``.clt`` at the stage-34 offsets; ``floats`` by view key (``density=0.5``)."""
    o = ORDERS[build]
    size = 0x64 if build == "ps3" else 0x74
    out = header(build, CLT_VERSIONS[build], CLT) + bytearray(size - 0x1C)
    struct.pack_into(o + "Ii", out, 0x1C, flags, 25)
    for key, value in floats.items():
        offset = 0x40 if key == "air_buoyancy" else CD.FIELDS[key]
        struct.pack_into(o + "f", out, offset, value)
    struct.pack_into(o + "4ii", out, 0x50, *planes, -1)
    if build != "ps3":
        struct.pack_into(o + "i3f", out, 0x64, wind_type, *local)
    return bytes(out)


# The trail layout as the stage-34 description gives it, written here on its own so that the reader is checked
# against the description, not against itself: first curve, stride, node pair, type, material, texture pair,
# entry size, entry block pair, entry texture.
TRAIL = {"switch": (0x38, 48, 0x28, 0xF8, 0x100, 0x14C, 32, 8, 24),
         "ps3": (0x38, 40, 0x20, 0xD8, 0xE0, 0x10C, 24, 4, 20)}
TRAIL["x360"] = TRAIL["switch"]


def trl_file(build="switch", block=144) -> bytes:
    o = ORDERS[build]
    curve, stride, node_pair, type_at, mat, tex_pair, entry, entry_block, entry_tex = TRAIL[build]
    out = header(build, TRL_VERSIONS[build], TRL) + bytearray(0x10 + TR.RECORD_SIZE[build] - 0x1C)
    struct.pack_into(o + "Iiiiiii", out, 0x1C, 5, 13, 2, 30, 0, 15, 1)

    def add(data: bytes) -> int:
        while len(out) % 4:
            out.append(0)
        pos = len(out)
        out.extend(data)
        return pos - 0x10

    colour = bytes([255, 128, 0, 255]) * 2 + struct.pack(o + "f", 0.0)
    alpha = struct.pack(o + "3f", 0.0, 0.0, 0.0) + struct.pack(o + "3f", 1.0, 0.5, 1.0)
    for k, (nodes, count) in enumerate(((colour, 1), (colour, 1), (alpha, 2), (alpha, 2))):
        at = curve + stride * k
        struct.pack_into(o + "IffIIff", out, at, count, 0.0, 1.0, 0, 0, 0.0, 1.0)
        struct.pack_into(o + "II", out, at + node_pair, add(nodes), len(nodes))
    struct.pack_into(o + "ii", out, type_at, 1, 6)
    struct.pack_into(o + "i", out, mat, SHM)
    if build == "ps3":
        for k in range(4):
            out[mat + 4 + 8 * k: mat + 8 + 8 * k] = bytes([255, 255, 255, 255])
            struct.pack_into(o + "f", out, mat + 8 + 8 * k, 2.0 if k == 2 else 1.0)
        struct.pack_into(o + "fi", out, mat + 36, 0.0, 3)
    else:
        struct.pack_into(o + "16f", out, mat + 4, *([1.0] * 16))
        struct.pack_into(o + "fi", out, mat + 68, 0.0, 3)
    words = [2, *[0] * 35] if block == 144 else [2, 0, 0, 0, 0][: block // 4]
    words_bytes = struct.pack(o + f"{len(words)}I", *words)
    if block == 144:
        words_bytes = bytearray(words_bytes)
        struct.pack_into(o + "f", words_bytes, 4 * 18, 1 / 60)
    elif block == 20:
        words_bytes = struct.pack(o + "I4f", 2, 0.5, 0.25, -1 / 60, 0.0)
    block_at = add(bytes(words_bytes))
    entries = bytearray(entry * 2)
    for k, (slot, texture) in enumerate(((1, TEX), (19, -1))):
        struct.pack_into(o + "I", entries, entry * k, slot)
        struct.pack_into(o + "II", entries, entry * k + entry_block, block_at, len(words_bytes))
        struct.pack_into(o + "i", entries, entry * k + entry_tex, texture)
    struct.pack_into(o + "II", out, tex_pair, add(bytes(entries)), len(entries))
    return bytes(out)


class Cloth(unittest.TestCase):
    def test_fields_on_every_build(self):
        for build in ORDERS:
            view = CD.read_cloth_definition(clt_file(build, flags=6, density=0.5, damping=5.0, air_buoyancy=-1 / 120,
                                                     planes=(1, 2, 0, 0)), build)
            self.assertEqual((view["build"], view["handle"], view["pre_step_count"]), (build, CLT, 25))
            self.assertEqual(view["flags"]["names"], ["CLOTHDEF_COLLIDE_WITH_SPHERES_BIT",
                                                      "CLOTHDEF_COLLIDE_WITH_LOCAL_SPHERES_BIT"])
            self.assertEqual((view["density"], view["damping"], view["planes"]), (0.5, 5.0, [1, 2, 0, 0]))
            self.assertAlmostEqual(view["air_buoyancy"]["per_s2"], -30.0, places=3)
            self.assertIsNone(view["ambient_sound"])

    def test_local_wind(self):
        view = CD.read_cloth_definition(clt_file("switch", wind_type=1, local=(-5.0, 0.0, 9.0)))
        self.assertEqual(view["wind"], {"type": 1, "name": "CLOTH_WIND_TYPE_LOCAL", "local": [-5.0, 0.0, 9.0]})
        ps3 = CD.read_cloth_definition(clt_file("ps3"), "ps3")
        self.assertEqual(ps3["wind"]["local"], None)

    def test_unknown_bit(self):
        view = CD.read_cloth_definition(clt_file(flags=12))
        self.assertEqual(view["flags"]["unknown_bits"], [3])

    def test_short_file(self):
        with self.assertRaises(FormatError):
            CD.read_cloth_definition(clt_file()[:0x60], "switch")

    def test_round_trip(self):
        for build in ORDERS:
            data = clt_file(build, flags=12, wind_type=1, local=(1.0, 2.0, 3.0), planes=(1, 0, 2, 0), density=0.7,
                            air_buoyancy=0.25, friction=float("nan"))
            document = json.loads(X.dumps(CD.read_cloth_definition(data, build)))
            self.assertEqual(CD.write_cloth_definition(document), data, build)


class Trail(unittest.TestCase):
    def test_fields_on_every_build(self):
        for build in ORDERS:
            view = TR.read_trail(trl_file(build), build, {(36, SHM): "trails_additive_bloom"})
            self.assertEqual((view["handle"], view["flags"]["bits"], view["trail_type"], view["circle_segments"]),
                             (TRL, [0, 2], 1, 6))
            self.assertEqual(view["length"], {"samples": 13, "random_extra": 2})
            self.assertEqual((view["duration"]["s"], view["outro"]["ticks"]), (0.5, 15))
            node = view["curves"]["colour_over_time"]["nodes"][0]
            self.assertEqual(node["bytes"][0], [255, 128, 0, 255])
            alpha = view["curves"]["alpha_over_length"]
            self.assertEqual((alpha["axis"], [n["min"] for n in alpha["nodes"]]), ("length", [0.0, 1.0]))
            material = view["material"]
            self.assertEqual((material["shader_map_name"], material["blend"], material["sort_priority"]),
                             ("trails_additive_bloom", "additive", 3))
            self.assertEqual([t["slot_name"] for t in view["textures"]], ["SHADERTEX_DIFFUSE", "SHADERTEX_ALPHA"])
            self.assertEqual(view["textures"][0]["texture"], {"group": "tex", "handle": TEX})
            self.assertIsNone(view["textures"][1]["texture"])
            self.assertAlmostEqual(view["textures"][0]["block"]["scroll_per_s"]["min"][0], 1.0, places=5)
            self.assertEqual([link["path"] for link in view["links"]], ["material.shader_map", "textures[0].texture"])

    def test_ps3_colour_intensity(self):
        view = TR.read_trail(trl_file("ps3"), "ps3")
        self.assertEqual(view["material"]["colours"]["specular"]["rgba"], [2.0, 2.0, 2.0, 1.0])

    def test_short_block(self):
        block = TR.read_trail(trl_file("switch", block=20))["textures"][0]["block"]
        self.assertEqual((block["bytes"], block["mode"], block["uv_scale"]), (20, 2, [0.5, 0.25]))
        self.assertAlmostEqual(block["scroll_per_s"][0], -1.0, places=5)

    def test_round_trip(self):
        for build in ORDERS:
            for block in (144, 20, 0):
                data = trl_file(build, block=block)
                document = json.loads(X.dumps(TR.read_trail(data, build)))
                self.assertEqual(TR.write_trail(document), data, (build, block))

    def test_edit_comes_back(self):
        document = json.loads(X.dumps(TR.read_trail(trl_file())))
        document["length"]["samples"] = 40
        document["curves"]["alpha_over_time"]["nodes"][1]["min"] = 0.25
        view = TR.read_trail(TR.write_trail(document))
        self.assertEqual((view["length"]["samples"], view["curves"]["alpha_over_time"]["nodes"][1]["min"]), (40, 0.25))

    def test_node_count_is_checked(self):
        data = bytearray(trl_file())
        struct.pack_into("<I", data, 0x38, 3)
        with self.assertRaises(FormatError):
            TR.read_trail(bytes(data), "switch")


class Export(unittest.TestCase):
    def test_views_beside_the_generic_json(self):
        clt, trl = clt_file(density=0.5), trl_file()
        toc = IW.write_core_toc([TocEntry(group_by_extension("clt").id, CLT, "Cape"),
                                 TocEntry(group_by_extension("trl").id, TRL, "Swing")], "switch")
        root = F.temp_root(self)
        game = F.write_game(root / "game", {"Common": {F.name_of("clt", "Cape"): clt, F.name_of("trl", "Swing"): trl,
                                                       "CoreTOC.dat": toc}})
        result = X.export_game(game, root / "out", created="X", groups=["clt", "trl"])
        self.assertEqual(result.exit_code, 0, result.message)
        for ext, handle, data in (("clt", CLT, clt), ("trl", TRL, trl)):
            generic = json.loads((root / "out" / f"data/{ext}/{handle}.json").read_text(encoding="utf-8"))
            self.assertEqual(generic, json.loads(X.dumps(E.decode(data, ext, "switch"))))
        view = json.loads((root / "out" / f"data/cloth_def/{CLT}.json").read_text(encoding="utf-8"))
        self.assertEqual(view, json.loads(X.dumps(CD.read_cloth_definition(clt, "switch"))))
        view = json.loads((root / "out" / f"data/trail/{TRL}.json").read_text(encoding="utf-8"))
        self.assertEqual(view["handle"], TRL)
        paths = {e["path"] for e in result.manifest["entries"] if e["group"] in ("clt", "trl")}
        self.assertEqual(paths, {f"data/clt/{CLT}.json", f"data/cloth_def/{CLT}.json",
                                 f"data/trl/{TRL}.json", f"data/trail/{TRL}.json"})


if __name__ == "__main__":
    unittest.main()
