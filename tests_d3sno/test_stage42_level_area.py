"""Stage 42: level areas (``.lvl``) and timed events (``.tme``) as views on all three builds, each written back from
its view alone, in the export and in ``apply``. Every file is synthetic, laid out here by hand from the offsets of
the ``level_area`` docstring (blocks in walk order, aligned from file 0x10, equal blocks pointed at once); exports
go to a temporary folder outside any git working tree."""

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
from d3sno import level_area as LA
from d3sno import record_view as RV
from d3sno import sno_layout as L
from d3sno.binary import FormatError
from d3sno.index import TocEntry
from d3sno.sno import expected_version, group_by_extension

BUILDS = ("switch", "x360", "ps3")
ORDERS = {"switch": "<", "x360": ">", "ps3": ">"}
HANDLE = 4200
NAMES = {(1, 501): "Zombie_A", (1, 502): "Skeleton_B", (1, 600): "Chest_A", (22, 91): "Town_Parent",
         (51, 316384): "GameIsOpenWorld", (47, 700): "Rain", (15, 370797): "Boss_Pack"}


class Node:
    """A record and its arrays, in walk order: ``(pair offset, alignment, list of Node | bytes | Node list to share)``."""

    def __init__(self, raw: bytearray, pairs=()):
        self.raw, self.pairs = raw, list(pairs)


def lay(build: str, ext: str, top: Node) -> bytes:
    o = ORDERS[build]
    out = bytearray(struct.pack(o + "4I", 0xDEADBEEF, expected_version(ext, build), 1, 0x1234))
    struct.pack_into(o + "i", top.raw, 0, HANDLE)
    out += top.raw
    placed = {}

    def walk(node: Node, pos: int):
        for pair_at, align, kids in node.pairs:
            if not kids:
                continue
            if id(kids) in placed:  # an equal block: the pair points at the first one
                struct.pack_into(o + "II", out, pos + pair_at, *placed[id(kids)])
                continue
            while (len(out) - 0x10) % align:
                out.append(0)
            start = len(out)
            data = kids if isinstance(kids, bytes) else b"".join(bytes(k.raw) for k in kids)
            placed[id(kids)] = (start - 0x10, len(data))
            struct.pack_into(o + "II", out, pos + pair_at, start - 0x10, len(data))
            out.extend(data)
            if isinstance(kids, bytes):
                continue
            at = start
            for kid in kids:
                walk(kid, at)
                at += len(kid.raw)

    walk(top, 0x10)
    return bytes(out)


def rec(size: int, build: str, *words) -> bytearray:
    """A record of ``size`` bytes with ``(offset, format, value)`` words."""
    raw = bytearray(size)
    for at, fmt, value in words:
        struct.pack_into(ORDERS[build] + fmt, raw, at, *(value if isinstance(value, tuple) else (value,)))
    return raw


def item(build, handle, rarity, cmin, cmax):
    return Node(rec(32, build, (0, "ii", (1, handle)), (8, "i", rarity), (0x0C, "i", cmin), (0x10, "i", cmax),
                    (0x14, "i", 2), (0x18, "i", 6), (0x1C, "f", 1.0)))


def lvl_file(build="switch"):
    ps3 = build == "ps3"
    items = [item(build, 501, 0, 1, 3), item(build, 502, 2, 2, 4)]
    shared = [item(build, 501, 1, 1, 1)]
    same = shared  # the same bytes: written once, both pairs point at it
    groups = []
    for k, its in enumerate((items, shared, same)):
        words = [(0, "i", k % 2), (4, "f", 0.5), (8, "f", 1.0), (0x0C, "i", 0), (0x10, "i", len(its)),
                 (0x28, "i", 10), (0x2C, "i", 1)]
        if not ps3:
            words.append((0x30, "i", 316384 if k == 0 else -1))
        groups.append(Node(rec(48 if ps3 else 56, build, *words), [(0x20, 4 if ps3 else 8, its)]))
    name = b"Population 1"
    pwords = [(0, f"{len(name)}s", name), (0x40, "i", 100), (0x44, "f", 1.5), (0x48, "f", 1.0),
              (0x4C, "4i", (1, 0, -1, 2)), (0x5C, "4i", (1, 1, -1, 2)), (0x6C, "i", len(groups))]
    if ps3:
        pop = Node(rec(128, build, *pwords, (0x70, "i", 9)), [(0x78, 4, groups)])
    else:
        pwords.append((0x90, "i", 370797))
        weathers = struct.pack(ORDERS[build] + "i", 700)
        pop = Node(rec(152, build, *pwords), [(0x88, 8, weathers), (0x78, 8, groups)])
    if ps3:
        entry = Node(rec(20, build, (0, "i", 1), (4, "i", 2), (8, "ii", (1, 600)), (0x10, "i", 1)))
        server = Node(rec(9200, build, (0x10, "i", 91), (0x20 + 0x160 * 2 + 12, "i", 7), (0x23D8, "i", 1)),
                      [(0x20 + 0x160 * k, 4 if k == 0 else 8, [entry] if k == 2 else []) for k in range(26)]
                      + [(0x23E8, 8, [pop])])
        top = Node(rec(32, build, (0x0C, "I", 0x40)), [(0x18, 4, [server])])
    else:
        choices = [Node(rec(20, build, (0, "ii", (1, 600)), (8, "i", 1), (0x0C, "f", 10.0), (0x10, "i", -1)))]
        entry = Node(rec(40, build, (0, "i", 1), (4, "i", 2), (8, "i", -1), (0x0C, "I", 0), (0x10, "f", 0.25),
                         (0x14, "i", 316384)), [(0x20, 8, choices)])
        server = Node(rec(864, build, (0, "i", -1), (0x348, "i", 91), (0x34C, "i", 1)),
                      [(0x10 + 16 * k, 8, [entry] if k == 2 else []) for k in range(52)] + [(0x358, 8, [pop])])
        top = Node(rec(40, build, (0x0C, "I", 0x40), (0x10, "i", 91), (0x14, "i", -1)), [(0x20, 8, [server])])
    return lay(build, "lvl", top)


def tme_file(build="switch", ticks=1800):
    return lay(build, "tme", Node(rec(16, build, (0x0C, "i", ticks))))


def through_json(view: dict) -> dict:
    return json.loads(X.dumps(view))


def round_trip(case, read, write, data: bytes, build: str, names=None) -> dict:
    view = through_json(read(data, build, names))
    case.assertEqual(write(view), data, build)
    return view


class LevelArea(unittest.TestCase):
    def test_fields_and_round_trip(self):
        for build in BUILDS:
            view = round_trip(self, LA.read_level_area, LA.write_level_area, lvl_file(build), build, NAMES)
            self.assertEqual((view["format"], view["handle"], view["flags"]), (LA.LEVEL_AREA_FORMAT, HANDLE, 0x40))
            server = view["server_data"][0]
            self.assertEqual(list(server["gizmo_spawns"]), ["2"])
            entry = server["gizmo_spawns"]["2"][0]
            self.assertEqual((entry["spawn_min"], entry["spawn_max"]), (1, 2))
            pop = server["populations"][0]
            self.assertEqual((pop["name"], pop["weight"], pop["farming_density_mult"]), ("Population 1", 100, 1.5))
            self.assertEqual(pop["spawn_group_pick_counts"], [1, 0, -1, 2])
            self.assertEqual(len(pop["spawn_groups"]), 3)
            group = pop["spawn_groups"][0]
            self.assertEqual(group["distribution"], {"value": 0, "name": "DISTRIBUTION_DENSITY"})
            self.assertEqual(group["team"]["value"], 10)
            item0, item1 = group["items"]
            self.assertEqual(item0["actor"], {"group": "acr", "handle": 501, "path": "Actor\\Zombie_A.acr"})
            self.assertEqual(item1["rarity"], {"value": 2, "name": "Rare"})
            self.assertEqual((item1["count_min"], item1["count_max"]), (2, 4))
            if build == "ps3":
                self.assertEqual(server["gizmo_override_level_area"]["path"], "LevelArea\\Town_Parent.lvl")
                self.assertNotIn("parent_level_area", view)
                self.assertEqual(entry["actor"], {"group": "acr", "handle": 600, "path": "Actor\\Chest_A.acr"})
                self.assertEqual(entry["unknown"], {"0x0010": "00000001"})
                self.assertEqual(pop["unknown"], {"0x0070": "00000009"})
                self.assertEqual(server["unknown"], {"0x02EC": "00000007"})
                self.assertNotIn("condition", group)
            else:
                self.assertEqual(view["parent_level_area"]["path"], "LevelArea\\Town_Parent.lvl")
                self.assertIsNone(view["open_world_display_level_area"])
                self.assertEqual(server["spawn_override_level_area"]["handle"], 91)
                self.assertEqual(entry["no_spawn_chance"], 0.25)
                self.assertEqual(entry["condition"]["path"], "Condition\\GameIsOpenWorld.cnd")
                self.assertEqual(entry["choices"], [{"actor": {"group": "acr", "handle": 600,
                                                               "path": "Actor\\Chest_A.acr"},
                                                     "force_random_facing": True, "weight": 10.0,
                                                     "max_times_picked": -1}])
                self.assertEqual(pop["dungeon_finder_weathers"], [{"group": "wth", "handle": 700,
                                                                   "path": "Weather\\Rain.wth"}])
                self.assertEqual(pop["dungeon_finder_override_boss_encounter"]["path"], "Encounter\\Boss_Pack.enc")
                self.assertEqual(group["condition"]["handle"], 316384)

    def test_counts_follow_the_lists_and_equal_blocks_are_shared(self):
        for build in BUILDS:
            view = through_json(LA.read_level_area(lvl_file(build), build))
            pop = view["server_data"][0]["populations"][0]
            pop["spawn_groups"][0]["items"].append(dict(pop["spawn_groups"][0]["items"][0]))
            del pop["spawn_groups"][2]
            again = LA.read_level_area(LA.write_level_area(view), build)
            groups = again["server_data"][0]["populations"][0]["spawn_groups"]
            self.assertEqual([len(g["items"]) for g in groups], [3, 1])
            data = LA.write_level_area(view)
            order = ORDERS[build]
            tree = L.parse_tree(data, "lvl", build)
            server = tree.top.pairs[0x18 if build == "ps3" else 0x20].block.elements[0]
            population = server.pairs[0x23E8 if build == "ps3" else 0x358].block.elements[0]
            self.assertEqual(struct.unpack_from(order + "i", population.raw, 0x6C)[0], 2)
            first = population.pairs[0x78].block.elements[0]
            self.assertEqual(struct.unpack_from(order + "i", first.raw, 0x10)[0], 3)

        view = through_json(LA.read_level_area(lvl_file(), "switch"))
        groups = view["server_data"][0]["populations"][0]["spawn_groups"]
        self.assertEqual(groups[1]["items"], groups[2]["items"])
        self.assertEqual(sum(1 for _, _, _, v in L.iter_pairs(L.parse_tree(LA.write_level_area(view), "lvl", "switch"))
                             if v is not None and v.shared), 1)

    def test_refusals(self):
        view = through_json(LA.read_level_area(lvl_file(), "switch"))
        for change in (lambda v: v["server_data"][0]["gizmo_spawns"].update({"52": []}),
                       lambda v: v["server_data"][0]["populations"][0].update(name="x" * 65),
                       lambda v: v["server_data"][0]["populations"][0].update(spawn_group_pick_counts=[1, 2]),
                       lambda v: v["server_data"][0]["populations"][0]["spawn_groups"][0]["items"][0].update(
                           actor={"group": "nope", "handle": 1}),
                       lambda v: v.update(format="d3sno-timed-event")):
            bad = json.loads(json.dumps(view))
            change(bad)
            with self.assertRaises(FormatError):
                LA.write_level_area(bad)
        with self.assertRaises(FormatError):
            LA.read_level_area(lvl_file()[:0x30], "switch")


class TimedEvent(unittest.TestCase):
    def test_duration(self):
        for build in BUILDS:
            view = round_trip(self, LA.read_timed_event, LA.write_timed_event, tme_file(build), build)
            self.assertEqual(view["duration"], {"ticks": 1800, "seconds": 30})
            view["duration"]["ticks"] = 90
            self.assertEqual(LA.write_timed_event(view), tme_file(build, 90))


class Export(unittest.TestCase):
    FILES = {"lvl": lvl_file, "tme": tme_file}

    def game(self, root):
        handles = {ext: 9100 + k for k, ext in enumerate(self.FILES)}
        files, entries = {}, []
        for ext, make in self.FILES.items():
            files[F.name_of(ext, f"Test_{ext}")] = F.with_handle(make(), handles[ext], "<")
            entries.append(TocEntry(group_by_extension(ext).id, handles[ext], f"Test_{ext}"))
        entries += [TocEntry(1, 501, "Zombie_A"), TocEntry(1, 502, "Skeleton_B")]
        files["CoreTOC.dat"] = IW.write_core_toc(entries, "switch")
        return F.write_game(root / "game", {"Common": files}), handles, files

    def test_registered(self):
        self.assertIn("tme", E.GROUPS)
        for ext in self.FILES:
            self.assertIn(ext, X.EXPORT_GROUPS)
            self.assertEqual(AP.VIEW_IMPORTS[ext], RV.view_of(ext)[0])

    def test_views_beside_the_generic_json(self):
        root = F.temp_root(self)
        game, handles, files = self.game(root)
        result = X.export_game(game, root / "out", created="X", groups=list(self.FILES))
        self.assertEqual(result.exit_code, 0, result.message)
        for ext in self.FILES:
            folder, _, write = RV.view_of(ext)
            handle = handles[ext]
            view = json.loads((root / "out" / f"data/{folder}/{handle}.json").read_text(encoding="utf-8"))
            self.assertEqual(write(view), files[F.name_of(ext, f"Test_{ext}")], ext)
            paths = {e["path"] for e in result.manifest["entries"] if e["group"] == ext}
            self.assertEqual(paths, {f"data/{ext}/{handle}.json", f"data/{folder}/{handle}.json"})
        view = json.loads((root / "out" / f"data/level_area/{handles['lvl']}.json").read_text(encoding="utf-8"))
        items = view["server_data"][0]["populations"][0]["spawn_groups"][0]["items"]
        self.assertEqual(items[1]["actor"]["path"], "Actor\\Skeleton_B.acr")

    def test_apply_writes_an_edited_view_back(self):
        root = F.temp_root(self)
        game, handles, _ = self.game(root)
        self.assertEqual(X.export_game(game, root / "export", created="X", groups=list(self.FILES)).exit_code, 0)
        shutil.copytree(root / "export", root / "edit")
        path = root / "edit" / f"data/level_area/{handles['lvl']}.json"
        view = json.loads(path.read_text(encoding="utf-8"))
        view["server_data"][0]["populations"][0]["spawn_groups"][0]["items"][1]["count_max"] = 9
        path.write_text(json.dumps(view), encoding="utf-8")
        path = root / "edit" / f"data/timed_event/{handles['tme']}.json"
        view = json.loads(path.read_text(encoding="utf-8"))
        view["duration"]["ticks"] = 600
        path.write_text(json.dumps(view), encoding="utf-8")
        result = AP.apply_export(game, root / "edit", root / "out")
        self.assertEqual(result.exit_code, 0, result.message)
        rows = {r["path"]: r for r in result.report["changed"]}
        self.assertEqual(rows[f"data/level_area/{handles['lvl']}.json"]["fields"],
                         [{"path": "server_data/0/populations/0/spawn_groups/0/items/1/count_max"}])
        cpk = A.read_archive((root / "out" / "Common.cpk").read_bytes())
        lvl = cpk.read_file(cpk.find(F.name_of("lvl", "Test_lvl")), 0)
        items = LA.read_level_area(lvl, "switch")["server_data"][0]["populations"][0]["spawn_groups"][0]["items"]
        self.assertEqual(items[1]["count_max"], 9)
        tme = cpk.read_file(cpk.find(F.name_of("tme", "Test_tme")), 0)
        self.assertEqual(LA.read_timed_event(tme, "switch")["duration"]["ticks"], 600)


if __name__ == "__main__":
    unittest.main()
