"""Stage 47 (``72``): the world's scene clusters as typed records, and filling the sub-scene slots from them.
Every file is synthetic (the test builders); nothing is written outside memory."""

import _libpath  # noqa: F401  (python -I: the library folder on sys.path)
import copy
import struct
import tempfile
import unittest
from pathlib import Path

from test_cli import run

import builders as B
from d3sno import FormatError
from d3sno import archive as A
from d3sno import json_import as J
from d3sno import world as W

BUILDS = ("switch", "ps3", "x360")
STORY, ADVENTURE = W.CONDITION_STORY_MODE, W.CONDITION_ADVENTURE_MODE
# (name, cluster id, groups, default): a group is (condition, count, entries of (scene, weight, labels)).
CLUSTERS = [
    ("Fields - 80", 1, [
        (STORY, 1, [(501, 60, []), (502, 30, [(-77, 10)]), (503, 10, [(-78, 10), (-1, 10)])]),
        (-1, 1, [(510, 10, [])]),
        (ADVENTURE, 1, [(520, 10, [])]),
        (-1, 2, [(530, 10, []), (531, 10, [])]),
    ], (-1, 0, [(540, 20, []), (541, 15, [(-79, 10)])])),
    ("Empty default", 2, [(-1, 1, [(600, 10, [])])], (-1, 0, [])),
]


def slot_set(build: str, positions) -> W.MarkerSet:
    return W.parse_marker_set(B.build_mrk(build, [{"position": p, "type": W.TYPE_SUB_SCENE} for p in positions]))


def make(build="switch", chunks=None, clusters=CLUSTERS):
    """A world of scene entries (handle 5, cluster id, position) whose scene holds 2 slot markers."""
    chunks = chunks or [(1, (0.0, 0.0, 0.0)), (1, (240.0, 0.0, 0.0)), (1, (480.0, 0.0, 0.0)),
                        (2, (0.0, 240.0, 0.0)), (-1, (0.0, 480.0, 0.0)), (9, (0.0, 720.0, 0.0))]
    entries = [B.scene_entry(build, 5, position, cluster=cluster) for cluster, position in chunks]
    world = W.parse_world(B.build_wrl(build, [entries], clusters=clusters), build)
    scene = W.parse_scene_info(B.build_scene_info(build, marker_sets=[7]), build)
    layout = W.lay_out_world(world, {5: scene}, {7: slot_set(build, [(20.0, 80.0, 0.0), (140.0, 80.0, 0.0)])})
    return world, layout


class Clusters(unittest.TestCase):
    def test_records_on_every_build(self):
        for build in BUILDS:
            with self.subTest(build):
                world, _ = make(build)
                self.assertEqual(world.warnings, [])
                server = world.server
                self.assertEqual(server.cluster_count, 2)
                self.assertEqual(len(server.clusters_raw), 2 * W.CLUSTER_SIZE)
                first, second = server.clusters
                self.assertEqual((first.name, first.cluster_id), ("Fields - 80", 1))
                self.assertEqual([(g.condition, g.count, len(g.entries)) for g in first.groups],
                                 [(STORY, 1, 3), (-1, 1, 1), (ADVENTURE, 1, 1), (-1, 2, 2)])
                self.assertEqual(first.groups[0].entries[2], W.SubSceneEntry(
                    503, 10, (W.SubSceneLabel(-78, 10), W.SubSceneLabel(-1, 10))))
                self.assertEqual((first.default.condition, first.default.count), (-1, 0))
                self.assertEqual([e.scene for e in first.default.entries], [540, 541])
                self.assertEqual((second.cluster_id, second.default.entries), (2, ()))

    def test_no_clusters(self):
        world, _ = make(clusters=[])
        self.assertEqual((world.server.clusters, world.server.cluster_count, world.warnings), ([], 0, []))

    def test_a_size_not_of_whole_records_is_a_warning(self):
        data = B.build_wrl("switch", [[B.scene_entry("switch", 5)]])  # 4 bytes for one cluster
        world = W.parse_world(data)
        self.assertEqual(world.server.clusters, [])
        self.assertEqual(world.server.clusters_raw, b"clus")
        self.assertIn("scene clusters not read", world.warnings[0])
        with self.assertRaises(FormatError):
            W.parse_world(data, strict=True)

    def test_a_list_size_not_its_count_is_a_warning(self):
        data = bytearray(B.build_wrl("switch", [], clusters=CLUSTERS[1:]))
        at = data.index(b"Empty default") + 0x84
        struct.pack_into("<i", data, at, 3)  # 3 groups, 32 bytes stored
        world = W.parse_world(bytes(data))
        self.assertEqual(world.server.clusters, [])
        self.assertEqual(len(world.server.clusters_raw), W.CLUSTER_SIZE)
        self.assertTrue(world.warnings)


class Random(unittest.TestCase):
    def test_pinned_sequence(self):
        # Our own xorshift32; another reader of ``72`` (the engine) checks these numbers.
        rng = W.FillRandom(0, 0)
        self.assertEqual(rng.state, 0x9E3779B9)
        self.assertEqual([rng.next() for _ in range(3)], [_xorshift(0x9E3779B9, n) for n in (1, 2, 3)])
        self.assertEqual(W.FillRandom(32, 1).state, (32 ^ (2 * 0x9E3779B9)) & 0xFFFFFFFF)

    def test_zero_state_is_replaced(self):
        self.assertNotEqual(W.FillRandom(0x9E3779B9, 0).state, 0)

    def test_weighted(self):
        rng = W.FillRandom(5, 0)
        picks = [rng.weighted([0, 3, 0, 1]) for _ in range(400)]
        self.assertEqual(set(picks), {1, 3})
        self.assertGreater(picks.count(1), picks.count(3))
        self.assertEqual({rng.weighted([0, 0]) for _ in range(50)}, {0, 1})


def _xorshift(x: int, n: int) -> int:
    for _ in range(n):
        x ^= (x << 13) & 0xFFFFFFFF
        x ^= x >> 17
        x ^= (x << 5) & 0xFFFFFFFF
    return x


class Fill(unittest.TestCase):
    def test_every_slot_in_order(self):
        world, layout = make()
        fills = W.fill_sub_scenes(world, layout, seed=1)
        self.assertEqual(len(fills), 12)
        self.assertEqual([f.slot for f in fills], layout.sub_scene_slots)
        self.assertEqual([f.cluster_id for f in fills], [1] * 6 + [2, 2, -1, -1, 9, 9])

    def test_reasons(self):
        world, layout = make()
        fills = W.fill_sub_scenes(world, layout, seed=1)
        self.assertTrue(all(f.scene is not None and f.reason is None for f in fills[:6]))
        cluster_2 = {(f.scene, f.reason) for f in fills[6:8]}
        self.assertEqual(cluster_2, {(600, None), (None, W.FILL_NO_ENTRIES)})
        self.assertEqual({f.reason for f in fills[8:10]}, {W.FILL_NO_CLUSTER})
        self.assertEqual({f.reason for f in fills[10:]}, {W.FILL_NO_RECORD})

    def test_counts_conditions_and_default(self):
        world, layout = make()
        for seed in range(40):
            for mode, own, other in (("story", 0, 2), ("adventure", 2, 0)):
                fills = W.fill_sub_scenes(world, layout, seed, W.MODE_CONDITIONS[mode])[:6]
                groups = sorted(f.group for f in fills)
                self.assertEqual(groups, sorted([own, 1, 3, 3, -1, -1]))
                self.assertNotIn(other, groups)
                two = [f.scene for f in fills if f.group == 3]
                self.assertEqual(sorted(two), [530, 531])  # not the same entry twice while one is left
                for f in fills:
                    self.assertIn(f.scene, [e.scene for e in _group(world, f.group).entries])

    def test_no_condition_holds(self):
        world, layout = make()
        groups = sorted(f.group for f in W.fill_sub_scenes(world, layout, 3, ())[:6])
        self.assertEqual(groups, [-1, -1, -1, 1, 3, 3])

    def test_more_picks_than_slots_are_dropped(self):
        world, layout = make(chunks=[(1, (0.0, 0.0, 0.0))])
        fills = W.fill_sub_scenes(world, layout, 0)
        self.assertEqual(len(fills), 2)
        self.assertTrue(all(f.group in (0, 1) for f in fills))

    def test_labels(self):
        world, layout = make()
        seen = set()
        for seed in range(60):
            for f in W.fill_sub_scenes(world, layout, seed)[:6]:
                entry = next(e for e in _group(world, f.group).entries if e.scene == f.scene)
                allowed = {l.label for l in entry.labels} or {-1}
                self.assertIn(f.label, allowed)
                seen.add((f.scene, f.label))
        self.assertTrue({(503, -78), (503, -1), (502, -77)} <= seen)

    def test_transform_is_the_slot(self):
        world, layout = make()
        for fill in W.fill_sub_scenes(world, layout, 1):
            self.assertEqual((fill.position, fill.rotation), (fill.slot.position, fill.slot.rotation))
        self.assertEqual(layout.sub_scene_slots[3].position, (380.0, 80.0, 0.0))

    def test_same_seed_same_fill_and_the_default_seed(self):
        world, layout = make()
        a = [(f.scene, f.label) for f in W.fill_sub_scenes(world, layout, 7)]
        self.assertEqual(a, [(f.scene, f.label) for f in W.fill_sub_scenes(world, layout, 7)])
        runs = {tuple((f.scene, f.label) for f in W.fill_sub_scenes(world, layout, s)) for s in range(20)}
        self.assertGreater(len(runs), 1)
        stored = [(f.scene, f.label) for f in W.fill_sub_scenes(world, layout, world.server.seed)]
        self.assertEqual(stored, [(f.scene, f.label) for f in W.fill_sub_scenes(world, layout)])

    def test_same_fill_on_every_build(self):
        made = {b: [(f.scene, f.label) for f in W.fill_sub_scenes(*make(b), seed=11)] for b in BUILDS}
        self.assertEqual(made["switch"], made["ps3"])
        self.assertEqual(made["switch"], made["x360"])


def _group(world, index):
    cluster = world.server.clusters[0]
    return cluster.default if index == -1 else cluster.groups[index]


class Json(unittest.TestCase):
    def data(self, build="switch"):
        return B.build_wrl(build, [[B.scene_entry(build, 5, cluster=1)]], clusters=CLUSTERS)

    def document(self, data, build="switch"):
        return J._json_round(J.template_json("wrl", data, build))

    def test_export(self):
        clusters = self.document(self.data())["server"]["clusters"]
        self.assertEqual(clusters[0]["name"], "Fields - 80")
        group = clusters[0]["groups"][0]
        self.assertEqual(group["condition"], {"group": "cnd", "handle": STORY})
        self.assertEqual(group["entries"][2], {"scene": {"group": "scn", "handle": 503}, "weight": 10,
                                               "labels": [{"label": -78, "weight": 10}, {"label": -1, "weight": 10}]})
        self.assertIsNone(clusters[0]["groups"][1]["condition"])
        self.assertEqual(clusters[1]["default"], {"condition": None, "count": 0, "entries": []})

    def test_unedited_import_keeps_the_bytes(self):
        for build in BUILDS:
            with self.subTest(build):
                data = self.data(build)
                result = J.import_json("wrl", data, build, self.document(data, build))
                self.assertEqual(result.data, data)

    def test_edits(self):
        data = self.data()
        document = copy.deepcopy(self.document(data))
        cluster = document["server"]["clusters"][0]
        cluster["groups"][3]["count"] = 1
        cluster["groups"][0]["entries"][1]["weight"] = 99
        cluster["groups"][0]["entries"][2]["labels"][0]["label"] = -5
        cluster["default"]["entries"][0]["scene"]["handle"] = 777
        cluster["name"] = "Renamed"
        result = J.import_json("wrl", data, "switch", document)
        read = W.parse_world(result.data).server.clusters[0]
        self.assertEqual(read.name, "Renamed")
        self.assertEqual(read.groups[3].count, 1)
        self.assertEqual(read.groups[0].entries[1].weight, 99)
        self.assertEqual(read.groups[0].entries[2].labels[0].label, -5)
        self.assertEqual(read.default.entries[0].scene, 777)

    def test_places_point_at_the_fields(self):
        data = self.data()
        places = J.places("wrl", data, "switch")
        at = places[("server", "clusters", 0, "groups", 3, "count")].at
        self.assertEqual(struct.unpack_from("<i", data, at)[0], 2)
        at = places[("server", "clusters", 0, "default", "entries", 1, "labels", 0, "label")].at
        self.assertEqual(struct.unpack_from("<i", data, at)[0], -79)


class Cli(unittest.TestCase):
    def test_level_prints_clusters_and_fills(self):
        scn = B.build_scene_info("switch", marker_sets=[7])
        mrk = B.build_mrk("switch", [{"position": (20.0, 80.0, 0.0), "type": W.TYPE_SUB_SCENE}])
        toc = struct.pack(">I", 2)
        for group, handle, name in ((33, 5, b"S"), (24, 7, b"M")):
            toc += struct.pack(">II", group, handle) + name.ljust(128, b"\0")
        wrl = B.build_wrl("switch", [[B.scene_entry("switch", 5, (100.0, 0.0, 0.0), cluster=2)]], clusters=CLUSTERS)
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            files = {"w.wrl": wrl, "t.dat": toc, "a.cpk": A.write_archive({"Scene\\S.scn": scn, "MarkerSet\\M.mrk": mrk})}
            for name, data in files.items():
                (folder / name).write_bytes(data)
            code, out, _ = run("level", folder / "w.wrl")
            self.assertEqual(code, 0)
            self.assertIn("cluster 1 'Fields - 80': groups [1x3 if 337758, 1x1, 1x1 if 316384, 2x2], default 2", out)
            code, out, _ = run("level", folder / "w.wrl", "--archive", folder / "a.cpk", "--toc", folder / "t.dat",
                               "--seed", "4", "--mode", "adventure")
            self.assertEqual(code, 0)
            self.assertIn("sub-scene slot cluster 2 at (120.0, 80.0, 0.0): scene 600 label -1", out)


if __name__ == "__main__":
    unittest.main()
