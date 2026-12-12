"""Explosion files (``.xpl``) and camera shake files (``.shk``) as an explosion view and a shake view, on all three
builds. Every file is synthetic; exports go to a temporary folder outside any git working tree."""

import _libpath  # noqa: F401  (python -I: the library folder on sys.path)
import json
import math
import struct
import unittest

import export_fixture as F
from d3sno import effects as E
from d3sno import explosion as XP
from d3sno import export as X
from d3sno import index_write as IW
from d3sno import shake as SH
from d3sno.binary import FormatError
from d3sno.index import TocEntry
from d3sno.sno import group_by_extension

XPL, SHK = 8901, 8902
ORDERS = {"switch": "<", "ps3": ">", "x360": ">"}
XPL_VERSIONS = {"ps3": 28, "x360": 30, "switch": 31}
SHK_VERSIONS = {"ps3": 19, "x360": 20, "switch": 21}
# The layouts as the description gives them, written here on their own so that the readers are checked against
# the description, not against themselves.
XPL_SIZE = {"ps3": 0x4C, "x360": 0x50, "switch": 0x50}
PATH_SIZE = {"ps3": 40, "x360": 48, "switch": 48}
NODE_FLOATS = (7, 7, 3, 3, 3, 3, 3, 3)  # position amplitude and frequency are VectorNode, the rest 12-byte nodes
KINDS = ("vector", "vector", "angle", "float", "angle", "float", "angle", "float")
ALIGN = {"ps3": 4, "x360": 8, "switch": 8}


def header(build: str, version: int, handle: int, size: int) -> bytearray:
    out = bytearray(size)
    struct.pack_into(ORDERS[build] + "IIIIIII", out, 0, 0xDEADBEEF, version, 1, 0x1234, handle, 0, 0)
    return out


def xpl_file(build="switch", kind=0, flags=0, direction=(0.0, 0.0, 0.0), magnitude=0.5, radius=(12.0, 3.0),
             scale=(1.0, 0.5), duration=30, chance=100.0, pad=0) -> bytes:
    o = ORDERS[build]
    out = header(build, XPL_VERSIONS[build], XPL, XPL_SIZE[build])
    struct.pack_into(o + "iI3f5fif", out, 0x1C, kind, flags, *direction, magnitude, *radius, *scale, duration, chance)
    if XPL_SIZE[build] > 0x4C:
        struct.pack_into(o + "I", out, 0x4C, pad)
    return bytes(out)


def shk_file(build="switch", nodes=None, flags=1, duration=150, outro=20, rng=(0.0, 180.0), slot=0,
             size_fix=0, share=True) -> bytes:
    """A shake whose path k has the node list ``nodes[k]`` (each node its floats, time last); one zero node by
    default. The arrays follow the record, each at the next 8-byte boundary (PS3: 4), an array equal to an earlier
    one of the same node type sharing its place (``share``)."""
    o = ORDERS[build]
    nodes = nodes or [[(0.0,) * n] for n in NODE_FLOATS]
    path_size = PATH_SIZE[build]
    end = 0x30 + 8 * path_size
    out = header(build, SHK_VERSIONS[build], SHK, end)
    struct.pack_into(o + "Iiiff", out, 0x1C, flags, duration, outro, *rng)
    placed = {}
    for k, path in enumerate(nodes):
        at = 0x30 + k * path_size
        data = b"".join(struct.pack(o + f"{len(n)}f", *n) for n in path)
        key = (KINDS[k], data)
        if key not in placed or not share:
            while len(out) % ALIGN[build]:
                out.append(0)
            placed[key] = len(out)
            out += data
        struct.pack_into(o + "iffiiffI", out, at, len(path), 0.0, 1.0, k % 9, 0, 0.0, 1.0, 0)
        if path_size == 48:
            struct.pack_into(o + "Q", out, at + 32, slot)
        struct.pack_into(o + "II", out, at + path_size - 8, placed[key] - 0x10, len(data) + size_fix)
    return bytes(out)


def through_json(document: dict) -> dict:
    """A view as the export writes it and an import reads it."""
    return json.loads(X.dumps(document))


class Explosion(unittest.TestCase):
    def test_fields_on_every_build(self):
        for build in ORDERS:
            view = XP.read_explosion(xpl_file(build, kind=2, flags=1, direction=(0.0, 1.0, 0.0), duration=90), build)
            self.assertEqual(view["build"], build)
            self.assertEqual(view["handle"], XPL)
            self.assertEqual(view["type"], {"value": 2, "name": "EXPLOSION_TYPE_WORLD_DIRECTION"})
            self.assertEqual(view["flags"], {"value": 1, "melee": True, "unknown_bits": []})
            self.assertEqual(view["direction"], [0.0, 1.0, 0.0])
            self.assertEqual(view["magnitude"], {"per_tick": 0.5, "per_s": 30.0})
            self.assertEqual(view["radius"], {"min": 12.0, "delta": 3.0, "max": 15.0})
            self.assertEqual(view["scale"], {"min": 1.0, "delta": 0.5, "max": 1.5})
            self.assertEqual(view["duration"], {"ticks": 90, "seconds": 1.5})
            self.assertEqual(view["chance_percent"], 100.0)
            self.assertNotIn("unknown", view)

    def test_build_from_the_header(self):
        for build in ORDERS:
            self.assertEqual(XP.read_explosion(xpl_file(build))["build"], build)

    def test_pull_and_unknown_bits(self):
        view = XP.read_explosion(xpl_file(magnitude=-1.0, flags=0x5, pad=7), "switch")
        self.assertEqual(view["magnitude"], {"per_tick": -1.0, "per_s": -60.0})
        self.assertEqual(view["flags"]["unknown_bits"], [2])
        self.assertEqual(view["unknown"], {"0x004C": 7})

    def test_short_file(self):
        with self.assertRaises(FormatError):
            XP.read_explosion(xpl_file("switch")[:0x4C], "switch")
        XP.read_explosion(xpl_file("ps3"), "ps3")  # 76 bytes is the whole PS3 file


class ExplosionWrite(unittest.TestCase):
    def test_round_trip_on_every_build(self):
        for build in ORDERS:
            for data in (xpl_file(build), xpl_file(build, kind=1, flags=1, direction=(1.0, -2.0, 0.5), magnitude=-0.25,
                                                   duration=0, chance=37.5, pad=0)):
                self.assertEqual(XP.write_explosion(through_json(XP.read_explosion(data, build))), data)

    def test_edit_changes_only_its_bytes(self):
        data = xpl_file()
        view = through_json(XP.read_explosion(data, "switch"))
        view["magnitude"]["per_tick"] = 2.0
        view["magnitude"]["per_s"] = 999.0  # derived: not read
        out = XP.write_explosion(view)
        self.assertEqual(struct.unpack_from("<f", out, 0x30)[0], 2.0)
        self.assertEqual(out[:0x30] + out[0x34:], data[:0x30] + data[0x34:])

    def test_unknown_words_and_nan_come_back(self):
        out = bytearray(xpl_file(pad=9))
        struct.pack_into("<II", out, 0x14, 5, 6)
        struct.pack_into("<I", out, 0x48, 0x7FC00001)  # a NaN with its own bits
        view = through_json(XP.read_explosion(bytes(out), "switch"))
        self.assertEqual(view["unknown"], {"0x0014": [5, 6], "0x004C": 9})
        self.assertEqual(XP.write_explosion(view), bytes(out))

    def test_bad_views(self):
        view = through_json(XP.read_explosion(xpl_file(), "switch"))
        with self.assertRaises(FormatError):
            XP.write_explosion({**view, "format": "d3sno-shake"})
        with self.assertRaises(FormatError):
            XP.write_explosion({**view, "direction": [0.0, 1.0]})
        del view["radius"]
        with self.assertRaises(FormatError):
            XP.write_explosion(view)


class Shake(unittest.TestCase):
    NODES = [
        [(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0), (0.05, 0.08, 0.1, 0.06, 0.08, 0.12, 0.5), (0.0,) * 6 + (1.0,)],
        [(10.0, 10.0, 12.0, 10.0, 10.5, 13.0, 0.0)],
        [(0.0, math.radians(0.05), 0.0), (0.0, 0.0, 1.0)],
        [(8.0, 8.5, 0.0)],
        [(0.0, 0.0, 0.0)], [(0.0, 0.0, 0.0)], [(0.0, 0.0, 0.0)], [(0.0, 0.0, 0.0)],
    ]

    def test_header_and_paths_on_every_build(self):
        for build in ORDERS:
            view = SH.read_shake(shk_file(build, self.NODES), build)
            self.assertEqual(view["build"], build)
            self.assertEqual(view["flags"], {"value": 1, "bits": [0]})
            self.assertEqual(view["duration"], {"ticks": 150, "seconds": 2.5})
            self.assertEqual(view["outro"]["ticks"], 20)
            self.assertEqual(view["range"], {"min": 0.0, "max": 180.0})
            self.assertEqual([p["kind"] for p in view["paths"].values()],
                             ["vector", "vector", "angle", "float", "angle", "float", "angle", "float"])
            amp = view["paths"]["position_amplitude"]
            self.assertEqual(len(amp["nodes"]), 3)
            middle = amp["nodes"][1]
            self.assertEqual((middle["time"], middle["tick"], middle["seconds"]), (0.5, 75.0, 1.25))
            self.assertEqual(middle["max"], json.loads(X.dumps([0.06, 0.08, 0.12])))
            self.assertEqual(amp["loop"]["end_seconds"], 2.5)
            self.assertEqual(amp["distribution"]["name"], "DISTRIBUTION_FUNCTION_UNIFORM")
            self.assertEqual(view["paths"]["position_frequency"]["distribution"]["value"], 1)
            self.assertEqual(view["paths"]["roll_amplitude"]["nodes"][0]["max_degrees"], 0.05)
            self.assertEqual(view["paths"]["roll_frequency"]["nodes"][0]["min"], 8.0)

    def test_same_view_on_every_build(self):
        views = [SH.read_shake(shk_file(b, self.NODES), b) for b in ORDERS]
        for view in views:
            view.pop("build")
            view.pop("header")  # the file versions differ
        self.assertEqual(views[0], views[1])
        self.assertEqual(views[0], views[2])

    def test_pointer_slot_and_sizes_are_checked(self):
        with self.assertRaises(FormatError):
            SH.read_shake(shk_file("switch", slot=1), "switch")
        with self.assertRaises(FormatError):
            SH.read_shake(shk_file("x360", size_fix=4), "x360")
        with self.assertRaises(FormatError):
            SH.read_shake(shk_file("ps3")[:0x100], "ps3")

    def test_nodes_agree_with_the_generic_json(self):
        data = shk_file("switch", self.NODES)
        view = json.loads(X.dumps(SH.read_shake(data, "switch")))
        generic = json.loads(X.dumps(E.decode(data, "shk", "switch")))["record"]
        for key, name, _kind in SH.PATHS:
            self.assertEqual([(n["time"], n["min"], n["max"]) for n in view["paths"][key]["nodes"]],
                             [(n["time"], n["min"], n["max"]) for n in generic[name]["nodes"]])


class ShakeWrite(unittest.TestCase):
    NODES = Shake.NODES

    def test_round_trip_on_every_build(self):
        for build in ORDERS:
            for data in (shk_file(build), shk_file(build, self.NODES)):
                view = through_json(SH.read_shake(data, build))
                self.assertNotIn("unknown", view)
                self.assertEqual(SH.write_shake(view), data)

    def test_equal_arrays_of_one_node_type_share_a_place(self):
        data = shk_file("switch")  # every path one zero node
        o = [struct.unpack_from("<I", data, 0x30 + k * 48 + 40)[0] for k in range(8)]
        self.assertEqual((o[2], o[3]), (o[4], o[5]))  # angle with angle, float with float
        self.assertNotEqual(o[2], o[3])  # an angle array and a float array of equal bytes do not share
        self.assertEqual(o[0], o[1])  # two equal vector arrays

    def test_alignment(self):
        nodes = [list(p) for p in self.NODES]
        nodes[1] = [(1.0,) * 7]  # 28 bytes: the next array would start 4 bytes past an 8-byte boundary
        for build, step in (("switch", 8), ("ps3", 4)):
            data = shk_file(build, nodes)
            pos = PATH_SIZE[build] - 8
            offsets = [struct.unpack_from(ORDERS[build] + "I", data, 0x30 + k * PATH_SIZE[build] + pos)[0] + 0x10
                       for k in range(8)]
            self.assertTrue(all(at % step == 0 for at in offsets))
            self.assertEqual(SH.write_shake(through_json(SH.read_shake(data, build))), data)

    def test_edit_a_node(self):
        data = shk_file("x360", self.NODES)
        view = through_json(SH.read_shake(data, "x360"))
        view["paths"]["roll_frequency"]["nodes"].append({"time": 1.0, "min": 4.0, "max": 5.0})
        out = SH.write_shake(view)
        again = SH.read_shake(out, "x360")
        self.assertEqual(len(again["paths"]["roll_frequency"]["nodes"]), 2)
        self.assertNotIn("unknown", again)
        self.assertEqual(SH.write_shake(through_json(again)), out)

    def test_a_moved_layout_is_reported(self):
        data = shk_file("switch", share=False)
        view = through_json(SH.read_shake(data, "switch"))
        self.assertIn("layout", view["unknown"])
        self.assertEqual(SH.write_shake(view), shk_file("switch"))

    def test_bad_views(self):
        view = through_json(SH.read_shake(shk_file("ps3"), "ps3"))
        bad = json.loads(json.dumps(view))
        bad["paths"]["position_amplitude"]["nodes"][0]["min"] = [0.0, 0.0]
        with self.assertRaises(FormatError):
            SH.write_shake(bad)
        bad = json.loads(json.dumps(view))
        bad["paths"]["yaw_frequency"]["kind"] = "angle"
        with self.assertRaises(FormatError):
            SH.write_shake(bad)
        with self.assertRaises(FormatError):
            SH.write_shake({**view, "build": "pc"})


class Export(unittest.TestCase):
    def test_views_beside_the_generic_json(self):
        xpl, shk = xpl_file(), shk_file()
        toc = IW.write_core_toc([TocEntry(group_by_extension("xpl").id, XPL, "Boom"),
                                 TocEntry(group_by_extension("shk").id, SHK, "Rumble")], "switch")
        root = F.temp_root(self)
        game = F.write_game(root / "game", {"Common": {F.name_of("xpl", "Boom"): xpl, F.name_of("shk", "Rumble"): shk,
                                                       "CoreTOC.dat": toc}})
        result = X.export_game(game, root / "out", created="X", groups=["xpl", "shk"])
        self.assertEqual(result.exit_code, 0, result.message)
        for group, handle, folder, read, data in (("xpl", XPL, "explosion", XP.read_explosion, xpl),
                                                  ("shk", SHK, "shake", SH.read_shake, shk)):
            view = json.loads((root / "out" / f"data/{folder}/{handle}.json").read_text(encoding="utf-8"))
            self.assertEqual(view, json.loads(X.dumps(read(data, "switch"))))
            paths = {e["path"] for e in result.manifest["entries"] if e["group"] == group}
            self.assertEqual(paths, {f"data/{group}/{handle}.json", f"data/{folder}/{handle}.json"})


if __name__ == "__main__":
    unittest.main()
