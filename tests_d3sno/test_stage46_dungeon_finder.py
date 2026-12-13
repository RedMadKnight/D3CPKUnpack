"""Stage 46: dungeon finders (``.dfn``) as a view and back. Synthetic files only, checked against the generic
JSON of stage 23 (``effects.decode``); the export goes to a temporary folder outside any git working tree."""

import _libpath  # noqa: F401  (python -I: the library folder on sys.path)
import copy
import json
import unittest

import export_fixture as F
from d3sno import dungeon_finder as DF
from d3sno import effects as E
from d3sno import export as X
from d3sno import index_write as IW
from d3sno import record_view as RV
from d3sno.binary import FormatError
from d3sno.index import TocEntry

NAMES = {(48, 100): "X1_LR_Tileset_Aqueducts", (48, 101): "X1_LR_Tileset_Cave", (22, 7): "X1_LR_DungeonFinder",
         (15, 30): "X1_LR_Boss_All"}


def view(build="switch"):
    def world(h):
        return {"group": "wrl", "handle": h}

    area = {"group": "lvl", "handle": 7}
    tables = [
        {"tileset": world(100), "weight": 50.0, "spawn_group_density": 3.0, "elite_spawn_group_density": 3.0,
         "gizmo_density": 2.0, "boss_encounter": {"group": "enc", "handle": 30},
         "transitions": [{"next_world": world(100), "weight": 100.0}, {"next_world": world(101), "weight": 300.0}],
         "populations": [{"level_area": area, "name": "Fallen01", "weight": 100.0},
                         {"level_area": area, "name": "Triune01", "weight": 100.0, "playstation_only": 1}]},
        {"tileset": world(101), "weight": 150.0, "boss_encounter": None,
         "transitions": [{"next_world": world(100), "weight": 100.0}],
         "populations": [{"level_area": area, "name": "Fallen01", "weight": 100.0},
                         {"level_area": area, "name": "Triune01", "weight": 100.0, "playstation_only": 1}]},
    ]
    if build == "switch":
        tables[0]["elite_population"] = {"group": "lvl", "handle": 7}
        tables[0]["exclude_from_tiered_rift"] = 1
        tables[0]["transitions"][1]["exclude_from_tiered_rift"] = 1
    return {"format": DF.DUNGEON_FINDER_FORMAT, "version": DF.FORMAT_VERSION, "build": build, "handle": 349183,
            "header": {"version": 0, "revision": 1, "source_hash": 0}, "tables": tables}


class View(unittest.TestCase):
    def test_places_from_the_generic_json(self):
        for build in DF.BUILDS:
            with self.subTest(build=build):
                data = DF.write_dungeon_finder(view(build))
                record = json.loads(X.dumps(E.decode(data, "dfn", build)))["record"]
                table = record["arDungeonFinderLevelTables"][0]
                self.assertEqual((table["snoWorldTileset"]["handle"], table["flWeight"]), (100, 50.0))
                self.assertEqual(table["flGizmoDensityMultiplier"], 2.0)
                self.assertEqual(table["snoBossEncounter"]["handle"], 30)
                self.assertEqual([t["flWeight"] for t in table["arTransitions"]], [100.0, 300.0])
                self.assertEqual([p["szPopulationName"] for p in table["arPopulations"]], ["Fallen01", "Triune01"])
                self.assertEqual(table["arPopulations"][1]["PlaystationOnly"], 1)
                self.assertEqual((table["flTotalTransitionWeights"], table["flTotalPopulationWeights"]), (0.0, 0.0))
                self.assertEqual(record["flTotalDungeonFinderLevelWeights"], 0.0)
                if build == "switch":
                    self.assertEqual(table["snoElitePopulation"]["handle"], 7)
                    self.assertEqual(table["bExcludeFromTieredRift"], 1)
                    self.assertEqual(table["arTransitions"][1]["bExcludeFromTieredRift"], 1)
                # the two tables share their equal population lists, as the stored files do
                self.assertEqual(data.count(b"Triune01"), 1)

    def test_read_names_shares_and_round_trip(self):
        for build in DF.BUILDS:
            with self.subTest(build=build):
                data = DF.write_dungeon_finder(view(build))
                read = json.loads(X.dumps(DF.read_dungeon_finder(data, build, NAMES)))
                self.assertEqual(DF.write_dungeon_finder(read), data)
                self.assertEqual(read["total_weight"], 200.0)
                first, second = read["tables"]
                self.assertEqual((first["share_percent"], second["share_percent"]), (25.0, 75.0))
                self.assertEqual(first["tileset"]["path"], "Worlds\\X1_LR_Tileset_Aqueducts.wrl")
                self.assertEqual(first["boss_encounter"]["path"], "Encounter\\X1_LR_Boss_All.enc")
                self.assertIsNone(second["boss_encounter"])
                self.assertEqual(first["transitions_total_weight"], 400.0)
                self.assertEqual([t["share_percent"] for t in first["transitions"]], [25.0, 75.0])
                self.assertEqual([t["next_table"] for t in first["transitions"]], [0, 1])
                self.assertEqual(first["populations"][0]["level_area"]["path"], "LevelArea\\X1_LR_DungeonFinder.lvl")
                self.assertEqual(first["populations"][1]["share_percent"], 50.0)
                self.assertNotIn("unknown", read)

    def test_edits(self):
        source = view()
        source["tables"].append(copy.deepcopy(source["tables"][0]))
        source["tables"][2]["weight"] = 300.0
        source["tables"][2]["transitions"].pop()
        source["tables"][0]["populations"].append({"level_area": None, "name": "Goatman01", "weight": 50.0})
        del source["tables"][1]
        read = DF.read_dungeon_finder(DF.write_dungeon_finder(source))
        self.assertEqual([t["weight"] for t in read["tables"]], [50.0, 300.0])
        self.assertEqual(read["total_weight"], 350.0)
        self.assertEqual([p["name"] for p in read["tables"][0]["populations"]], ["Fallen01", "Triune01", "Goatman01"])
        self.assertEqual(len(read["tables"][1]["transitions"]), 1)
        self.assertEqual(read["tables"][0]["transitions"][1]["next_table"], None)  # its world has no table now

    def test_stored_words_kept(self):
        source = view()
        source["stored_total"] = 200.0
        source["tables"][0]["stored_totals"] = [400.0, 200.0]
        source["tables"][0]["transitions"][0]["stored_table_index"] = 0x55
        read = DF.read_dungeon_finder(DF.write_dungeon_finder(source))
        self.assertEqual(read["stored_total"], 200.0)
        self.assertEqual(read["tables"][0]["stored_totals"], [400.0, 200.0])
        self.assertEqual(read["tables"][0]["transitions"][0]["stored_table_index"], 0x55)

    def test_refusals(self):
        for change in (lambda v: v["tables"][0]["populations"][0].update(name="x" * 64),
                       lambda v: v["tables"][0]["populations"][0].update(name=5),
                       lambda v: v["tables"][0].update(weight="heavy"),
                       lambda v: v["tables"][0].update(transitions={}),
                       lambda v: v["tables"][0].update(stored_totals=[1.0]),
                       lambda v: v.update(build="ps3")):
            bad = view()
            change(bad)
            with self.assertRaises(FormatError):
                DF.write_dungeon_finder(bad)


class Export(unittest.TestCase):
    def test_view_beside_the_generic_json(self):
        self.assertEqual(RV.view_of("dfn")[0], "dungeon_finder")
        root = F.temp_root(self)
        data = DF.write_dungeon_finder(view())
        files = {F.name_of("dfn", "X1_DungeonFinderEngine"): data,
                 "CoreTOC.dat": IW.write_core_toc([TocEntry(69, 349183, "X1_DungeonFinderEngine")]
                                                  + [TocEntry(g, h, n) for (g, h), n in NAMES.items()], "switch")}
        game = F.write_game(root / "game", {"Common": files})
        result = X.export_game(game, root / "out", created="X", groups=["dfn"])
        self.assertEqual(result.exit_code, 0, result.message)
        read = json.loads((root / "out" / "data/dungeon_finder/349183.json").read_text(encoding="utf-8"))
        self.assertEqual(read["tables"][0]["tileset"]["path"], "Worlds\\X1_LR_Tileset_Aqueducts.wrl")
        self.assertEqual(DF.write_dungeon_finder(read), data)


if __name__ == "__main__":
    unittest.main()
