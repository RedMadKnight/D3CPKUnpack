"""Stage 43: globals (``.glo``) are exported as named JSON and edited back by ``apply``, with their derived values
set: each actor group's and script variable's name hash (``hash33_ci`` of the name, word 0) and each asset-list
entry's index (word 4). Files are built from their JSON alone or laid out by hand (PS3, from ``test_stage12``);
exports go to a temporary folder outside any git working tree."""

import _libpath  # noqa: F401  (python -I: the library folder on sys.path)
import json
import shutil
import unittest

import export_fixture as F
from d3sno import apply as AP
from d3sno import archive as A
from d3sno import effects as E
from d3sno import export as X
from d3sno import index_write as IW
from d3sno import sno_layout as L
from d3sno.index import TocEntry
from d3sno.json_import import Refused

HANDLE = 9300


def hash_ci(text: str) -> int:
    """The case-folding times-33 string hash, written out here."""
    value = 0
    for ch in text.encode("latin-1"):
        if 0x41 <= ch <= 0x5A:
            ch += 32
        value = (value * 33 + ch) & 0xFFFFFFFF
    return value


def signed(value: int) -> int:
    return value - (1 << 32) if value & 0x80000000 else value


def document(groups=("Town_Guards", "ShackAttackGroup1"), assets=(1103, 17693, 83331)):
    return {"header": {"handle": HANDLE}, "record": {
        "ptServerData": [{"arActorGroups": [{"szName": n} for n in groups],
                          "arScriptGlobalVars": [{"szName": "a3_test_var", "flDefaultValue": 1.5}]}],
        "tAssetLists[1].arEntries": [{"nID": i} for i in assets]}}


def decoded(data: bytes, build: str) -> dict:
    return json.loads(X.dumps(E.decode(data, "glo", build)))


class Create(unittest.TestCase):
    def test_hashes_and_indices_are_set(self):
        for build in ("switch", "x360"):
            data, warnings = E.create_result(document(), "glo", build)
            self.assertEqual(warnings, [])
            record = decoded(data, build)["record"]
            groups = record["ptServerData"][0]["arActorGroups"]
            self.assertEqual([g["uHash"] for g in groups], [signed(hash_ci("Town_Guards")),
                                                            signed(hash_ci("ShackAttackGroup1"))])
            self.assertEqual(record["ptServerData"][0]["arScriptGlobalVars"][0]["uHash"], signed(hash_ci("a3_test_var")))
            self.assertEqual([e["nIndex"] for e in record["tAssetLists[1].arEntries"]], [0, 1, 2])
            self.assertEqual(E.derive_globals(L.parse_tree(data, "glo", build)), 0)

    def test_a_stated_hash_that_differs_is_a_warning(self):
        doc = document()
        doc["record"]["ptServerData"][0]["arActorGroups"][1]["uHash"] = 7
        data, warnings = E.create_result(doc, "glo", "switch")
        self.assertEqual(warnings, [f"derived: record.ptServerData[0].arActorGroups[1].uHash is "
                                    f"{signed(hash_ci('ShackAttackGroup1'))}"])
        self.assertEqual(data, E.create(document(), "glo", "switch"))

    def test_other_leaves_are_still_checked(self):
        doc = document()
        doc["record"]["ptServerData"][0]["arActorGroups"][0]["szName"] = "x" * 80
        with self.assertRaises(Refused):
            E.create(doc, "glo", "switch")


class Edit(unittest.TestCase):
    def test_rename_add_and_remove(self):
        for build in ("switch", "x360"):
            template = E.create(document(), "glo", build)
            self.assertEqual(E.encode(template, "glo", build, decoded(template, build)), template)
            edited = decoded(template, build)
            record = edited["record"]
            record["ptServerData"][0]["arActorGroups"][0]["szName"] = "Renamed"
            record["ptServerData"][0]["arActorGroups"].append({"szName": "Added", "uHash": 0})
            del record["tAssetLists[1].arEntries"][0]
            data, rows, warnings = E.encode_result(template, "glo", build, edited)
            again = decoded(data, build)["record"]
            self.assertEqual([g["uHash"] for g in again["ptServerData"][0]["arActorGroups"]],
                             [signed(hash_ci(n)) for n in ("Renamed", "ShackAttackGroup1", "Added")])
            self.assertEqual(again["tAssetLists[1].arEntries"], [{"nID": 17693, "nIndex": 0}, {"nID": 83331, "nIndex": 1}])
            self.assertIn(f"derived: record.ptServerData[0].arActorGroups[2].uHash is {signed(hash_ci('Added'))}",
                          warnings)
            self.assertEqual(data, E.create(document(("Renamed", "ShackAttackGroup1", "Added"), (17693, 83331)),
                                            "glo", build))

    def test_ps3_hand_laid_file(self):
        from test_stage12 import ps3_globals

        data, _ = ps3_globals()  # two actor groups and a script variable whose words are not hashes
        tree = L.parse_tree(data, "glo", "ps3")
        self.assertEqual(E.derive_globals(tree), 3)
        self.assertEqual(E.derive_globals(tree), 0)
        found = {s.field.element: v.block.elements for _, _, s, v in L.iter_pairs(tree) if v and v.block
                 and s.field.element in ("ActorGroup", "GlobalScriptVariable")}
        for element, size in (("ActorGroup", 64), ("GlobalScriptVariable", 32)):
            for record in found[element]:
                name = bytes(record.raw[4:4 + size]).split(b"\0")[0].decode("latin-1")
                self.assertEqual(int.from_bytes(record.raw[0:4], "big"), hash_ci(name))
        self.assertEqual(len(L.write_tree(tree)), len(data))


class Export(unittest.TestCase):
    def game(self, root):
        data = E.create(document(), "glo", "switch")
        files = {F.name_of("glo", "globals"): data,
                 "CoreTOC.dat": IW.write_core_toc([TocEntry(21, HANDLE, "globals")], "switch")}
        return F.write_game(root / "game", {"Common": files}), data

    def test_exported_and_applied_with_derived_values(self):
        self.assertIn("glo", E.GROUPS)
        self.assertIn("glo", X.EXPORT_GROUPS)
        root = F.temp_root(self)
        game, data = self.game(root)
        self.assertEqual(X.export_game(game, root / "export", created="X", groups=["glo"]).exit_code, 0)
        path = root / "export" / f"data/glo/{HANDLE}.json"
        self.assertEqual(E.encode(data, "glo", "switch", json.loads(path.read_text(encoding="utf-8"))), data)
        shutil.copytree(root / "export", root / "edit")
        path = root / "edit" / f"data/glo/{HANDLE}.json"
        doc = json.loads(path.read_text(encoding="utf-8"))
        doc["record"]["ptServerData"][0]["arActorGroups"][1]["szName"] = "Shack_Renamed"
        path.write_text(json.dumps(doc), encoding="utf-8")
        result = AP.apply_export(game, root / "edit", root / "out")
        self.assertEqual(result.exit_code, 0, result.message)
        cpk = A.read_archive((root / "out" / "Common.cpk").read_bytes())
        out = cpk.read_file(cpk.find(F.name_of("glo", "globals")), 0)
        group = decoded(out, "switch")["record"]["ptServerData"][0]["arActorGroups"][1]
        self.assertEqual(group, {"szName": "Shack_Renamed", "uHash": signed(hash_ci("Shack_Renamed"))})


if __name__ == "__main__":
    unittest.main()
