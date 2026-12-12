"""Stage 27 (``64_export_select.md``): ``export --select`` (ES1 to ES4) and ``apply --select`` (AS1). Synthetic data
only; every output goes to a temporary folder outside any git working tree."""

import _libpath  # noqa: F401  (python -I: the library folder on sys.path)
import io
import json
import shutil
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

import builders as B
import export_fixture as F
import d3sno
from d3sno import apply as AP
from d3sno import archive as A
from d3sno import cli
from d3sno import export as E
from d3sno import index_write as IW
from d3sno.index import TocEntry
from d3sno.sno import group_by_extension
from test_stage17_writer import switch_skin, with_materials
from test_stage18_export import glb_json
from test_stage15_content import shader_map
from test_stage21 import recolour

ACR_A, ACR_B, APP_A, APP_B, ANS_A, ANS_P, ANI_1, ANI_2, MAT_A = 6001, 6002, 6101, 6102, 6201, 6202, 6301, 6302, 900
TEX_1, TEX_2, TEX_B, MISSING_ANI = 6501, 6502, 6503, 6399
O = "<"
# the appearance builder gives the per-look material the handle 900 (B's appearance links it too)
# ``67`` AP2: an appearance's mesh comes with ``data/app/<h>.json``; stage 38: a material with ``data/material/<h>.json``
A_FILES = {"data/acr/6001.json", "meshes/6101.glb", "data/app/6101.json", "data/ans/6201.json", "data/ans/6202.json", "anims/6301.glb",
           "anims/6302.glb", "data/mat/900.json", "data/material/900.json", "textures/6501.png", "textures/6502.png"}
B_FILES = {"data/acr/6002.json", "meshes/6102.glb", "data/app/6102.json", "textures/6503.png", "data/mat/900.json", "data/material/900.json", "textures/6501.png",
           "textures/6502.png"}


def h(data, handle):
    return F.with_handle(data, handle, O)


def actor(handle, app, anim_set):
    return h(B.build_record("switch", "actor", {
        "self_handle": handle, "appearance_ref": app, "anim_set_ref": anim_set, "physics_mesh_ref": -1,
        "monster_ref": -1, "anim_tree_ref": -1, "actor_kind": 1, "bound_sphere_radius": 0.5}), handle)


def appearance(handle, material, texture):
    data, build = switch_skin()
    return h(with_materials(data, build, looks=(0x61,), entries=[(material, [[(1, texture)]])], assign=(material,)),
             handle)


def animation(handle):
    return h(B.build_ani("switch", [B.simple_permutation("switch")]), handle)


def texture(handle, seed):
    return h(B.build_tex("switch", 0, 4, 4, bytes((seed + i) % 256 for i in range(64))), handle)


def files():
    """Actor A in archive 1; its appearance, anim set (with a parent) and two animations in archive 2; the material
    and two textures in archive 3. Actor B, its appearance and texture, which A does not link. A's anim set also
    names an animation that no archive holds."""
    n = F.name_of
    toc = IW.write_core_toc([TocEntry(group_by_extension(ext).id, handle, stem) for ext, handle, stem in (
        ("acr", ACR_A, "A"), ("acr", ACR_B, "B"), ("app", APP_A, "A"), ("app", APP_B, "B_Model"),
        ("ans", ANS_A, "A_Set"), ("ans", ANS_P, "A_Parent"), ("ani", ANI_1, "A_Idle"), ("ani", ANI_2, "A_Death"),
        ("mat", MAT_A, "A_Skin"), ("tex", TEX_1, "A_Diffuse"), ("tex", TEX_2, "A_Spec"), ("tex", TEX_B, "B_Diffuse"),
        ("shm", 77, "Map77"), ("shm", 78, "Map78"))],
        "switch")
    return {
        "Arc1": {"CoreTOC.dat": toc, n("acr", "A"): actor(ACR_A, APP_A, ANS_A), n("acr", "B"): actor(ACR_B, APP_B, -1)},
        "Arc2": {n("app", "A"): appearance(APP_A, MAT_A, TEX_1), n("app", "B_Model"): appearance(APP_B, 0xAAA, TEX_B),
                 n("ans", "A_Set"): h(B.build_ans("switch", default=[(2, 0x11000, ANI_1), (2, 0x11010, MISSING_ANI)],
                                                  parent=ANS_P), ANS_A),
                 n("ans", "A_Parent"): h(B.build_ans("switch", default=[(2, 0x11020, ANI_2)]), ANS_P),
                 n("ani", "A_Idle"): animation(ANI_1), n("ani", "A_Death"): animation(ANI_2)},
        "Arc3": {n("mat", "A_Skin"): h(B.build_mat("switch", textures=[(1, TEX_1), (3, TEX_2)]), MAT_A),
                 n("tex", "A_Diffuse"): texture(TEX_1, 1), n("tex", "A_Spec"): texture(TEX_2, 2),
                 n("tex", "B_Diffuse"): texture(TEX_B, 3),
                 # the shader map of every block of the builders (77), and one that no file uses
                 n("shm", "Map77"): h(shader_map("switch", [(2, 0x100, 1234)]), 77),
                 n("shm", "Map78"): h(shader_map("switch", [(2, 0x100, 1235)]), 78)},
    }


B_NAMES = ("Actor\\B.acr", "Appearance\\B_Model.app", "Textures\\B_Diffuse.tex")


class Base(unittest.TestCase):
    def setUp(self):
        self.root = F.temp_root(self)
        self.game = F.write_game(self.root / "game", files())
        self.out = self.root / "out"

    def export(self, select, out=None, **options):
        return E.export_game(self.game, out or self.out, created="2026-01-01T00:00:00Z", select=select, **options)

    def ok(self, select, out=None, **options):
        result = self.export(select, out, **options)
        self.assertEqual(result.exit_code, 0, result.message)
        return result

    def written(self, out=None):
        out = out or self.out
        return {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()} - {"manifest.json",
                                                                                          "coverage.json"}


class Walk(Base):
    """ES1, ES2."""

    def test_actor_and_what_it_needs(self):
        result = self.ok(["acr:A"])
        self.assertEqual(self.written(), A_FILES)
        self.assertEqual({e["path"] for e in result.manifest["entries"]}, A_FILES)
        self.assertEqual(result.manifest["options"]["groups"], sorted(E.SELECT_GROUPS))
        self.assertEqual(result.manifest["options"]["select"], ["acr:A"])

    def test_animations_take_the_appearance(self):
        self.ok(["acr:A"])
        for ani in (ANI_1, ANI_2):
            extras = glb_json((self.out / f"anims/{ani}.glb").read_bytes())["extras"]["d3sno_export"]
            self.assertEqual(extras["appearance"], APP_A)

    def test_groups(self):
        result = self.ok(["acr:A"], groups="acr,app")
        self.assertEqual(self.written(), {"data/acr/6001.json", "meshes/6101.glb", "data/app/6101.json"})
        self.assertEqual(result.manifest["options"]["groups"], ["acr", "app"])
        # the walk does not go into the other groups: no file of them is reached (none is noted as filtered)
        self.assertFalse([(g, f) for g, c in result.coverage["groups"].items() for f in c["files"]
                          if f["reason"] == "filtered"])

    def test_named_file_outside_the_groups(self):
        self.ok(["sno:mat:900"], groups="tex")
        self.assertEqual(self.written(), {"data/mat/900.json", "data/material/900.json", "textures/6501.png", "textures/6502.png"})

    def test_unresolved(self):
        result = self.ok(["acr:A"])
        rows = [f for f in result.coverage["groups"]["ans"]["files"] if f["reason"] == "link_unresolved"]
        self.assertEqual([(r["handle"], r["link"]) for r in rows], [(ANS_A, {"group": "ani", "handle": MISSING_ANI})])
        # the animation builder also links appearance 4242, which no archive holds (one row per animation)
        others = [(g, f["handle"], f["link"]) for g, c in result.coverage["groups"].items() for f in c["files"]
                  if f["reason"] == "link_unresolved" and g != "ans"]
        self.assertEqual(others, [("ani", ANI_1, {"group": "app", "handle": 4242}),
                                  ("ani", ANI_2, {"group": "app", "handle": 4242})])
        self.assertEqual(result.selected["unresolved"], 3)
        self.assertEqual(self.written(), A_FILES)

    def test_reads(self):
        read = []
        original = A.CpkArchive.read_file

        def counting(cpk, entry, *args, **kwargs):
            read.append(entry.name)
            return original(cpk, entry, *args, **kwargs)

        with mock.patch.object(A.CpkArchive, "read_file", counting):
            self.ok(["acr:A"])
        self.assertTrue(read)
        self.assertFalse([name for name in read if name in B_NAMES], read)
        self.assertIn(F.name_of("shm", "Map77"), read)  # looked up by name for the mesh
        self.assertNotIn(F.name_of("shm", "Map78"), read)  # a read-only group is not read whole
        self.assertEqual(len([name for name in read if name != "CoreTOC.dat"]), len(set(read) - {"CoreTOC.dat"}))

    def test_links_beyond_links_of(self):
        """ES2: an actor's appearance and anim set, an anim set's parent and animations, also when ``links_of``
        gives nothing."""
        with mock.patch("d3sno.links.links_of", lambda *args, **kwargs: []):
            self.ok(["acr:A"])
        self.assertEqual(self.written(), {"data/acr/6001.json", "meshes/6101.glb", "data/app/6101.json",
                                          "data/ans/6201.json", "data/ans/6202.json", "anims/6301.glb",
                                          "anims/6302.glb"})

    def test_companion_from_any_archive(self):
        """ES2: an animation's ``.can`` is read from whichever archive holds it, also one ``--archives`` leaves out."""
        found = F.ps3_files()
        can = found["Common"].pop("Anim\\Hero_walk\\0000.can")
        found["Other"] = {"Anim\\Hero_walk\\0000.can": can}
        game = F.write_game(self.root / "ps3", found, version=6, order=">")
        out = self.root / "ps3_out"
        result = E.export_game(game, out, created="x", select=["acr:Hero"], archives=["Common"])
        self.assertEqual(result.exit_code, 0, result.message)
        self.assertIn(f"anims/{F.ANI}.glb", {e["path"] for e in result.manifest["entries"]})

    def test_name_forms(self):
        for name in ("A_Skin", "900", "mat:A_Skin", "mat:900", "sno:mat:900"):
            with self.subTest(name=name):
                out = self.root / f"forms_{name.replace(':', '_')}"
                self.ok([name], out=out, groups="mat")
                self.assertEqual(self.written(out), {"data/mat/900.json", "data/material/900.json"})

    def test_refused_names(self):
        for name, words in (("No_Such_File", "no file"), ("A", "names 2 files"), ("sno:acr:9999", "no file")):
            with self.subTest(name=name):
                out = self.root / f"refused_{name.replace(':', '_')}"
                result = self.export([name], out=out)
                self.assertEqual(result.exit_code, E.EXIT_REFUSED)
                self.assertIn(words, result.message)
                self.assertFalse(out.exists())
        result = self.export(["A"], out=self.root / "listed")
        self.assertIn("acr:Actor\\A.acr", result.message)
        self.assertIn("app:Appearance\\A.app", result.message)


class Adding(Base):
    """ES3."""

    def test_two_runs(self):
        self.ok(["acr:A"])
        result = self.ok(["acr:B"])
        manifest = json.loads((self.out / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest, json.loads(json.dumps(result.manifest)))
        self.assertEqual({e["path"] for e in manifest["entries"]}, A_FILES | B_FILES)
        self.assertEqual(manifest["options"]["select"], ["acr:A", "acr:B"])
        entries = manifest["entries"]
        self.assertEqual(entries, sorted(entries, key=lambda e: (e["group"], e["handle"], e["path"])))
        coverage = json.loads((self.out / "coverage.json").read_text(encoding="utf-8"))
        groups = coverage["groups"]
        self.assertEqual((groups["acr"]["exported"], groups["app"]["exported"], groups["tex"]["exported"]), (2, 2, 3))
        self.assertEqual(coverage["totals"]["exported"], len({(e["group"], e["handle"]) for e in entries}))
        self.assertEqual(coverage["totals"]["found"], coverage["totals"]["exported"] + coverage["totals"]["skipped"])
        # an entry of a later run replaces the earlier one
        again = self.ok(["acr:A"])
        self.assertEqual({e["path"] for e in again.manifest["entries"]}, A_FILES | B_FILES)
        self.assertEqual(again.manifest["options"]["select"], ["acr:A", "acr:B", "acr:A"])
        self.assertEqual(len(again.manifest["entries"]), len(A_FILES | B_FILES))
        # the rows of a file this run touched replace the earlier rows of that file
        rows = [f for f in again.coverage["groups"]["ans"]["files"] if f["reason"] == "link_unresolved"]
        self.assertEqual(len(rows), 1)

    def test_merged_counts(self):
        """ES3: a file with a manifest entry counts as exported, whatever older rows say about it."""
        old = {"groups": {"tex": {"files": [{"handle": 1, "archive": "a", "reason": "parse_error", "exported": False},
                                            {"handle": 2, "archive": "a", "reason": "parse_error", "exported": False}]}},
               "archives": []}
        new = {"groups": {"tex": {"found": 0, "unique": 0, "exported": 0, "skipped": 0, "files": []}},
               "archives": [], "totals": {}}
        manifest = {"entries": [{"group": "tex", "handle": 1, "path": "textures/1.png"}]}
        merged = E._merge_coverage(old, new, [], manifest)["groups"]["tex"]
        self.assertEqual((merged["exported"], merged["skipped"], merged["found"]), (1, 1, 2))
        self.assertEqual(len(merged["files"]), 2)

    def test_skip_existing(self):
        self.ok(["acr:A"])
        result = self.ok(["acr:A"], skip_existing=True)
        self.assertEqual({s["state"] for s in result.selected["files"]}, {"kept"})
        self.assertEqual({s["path"] for s in result.selected["files"]}, A_FILES)

    def test_other_build_refused(self):
        self.ok(["acr:A"])
        path = self.out / "manifest.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        manifest["build"] = "ps3"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        before = {p: p.read_bytes() for p in self.out.rglob("*") if p.is_file()}
        result = self.export(["acr:B"])
        self.assertEqual(result.exit_code, E.EXIT_REFUSED)
        self.assertIn("build", result.message)
        self.assertEqual({p: p.read_bytes() for p in self.out.rglob("*") if p.is_file()}, before)
        manifest["build"], manifest["format_version"] = "switch", 3
        path.write_text(json.dumps(manifest), encoding="utf-8")
        self.assertEqual(self.export(["acr:B"]).exit_code, E.EXIT_REFUSED)
        manifest["format_version"], manifest["options"]["travel"] = E.FORMAT_VERSION, True
        path.write_text(json.dumps(manifest), encoding="utf-8")
        self.assertEqual(self.export(["acr:B"]).exit_code, E.EXIT_REFUSED)

    def test_without_select_as_before(self):
        self.ok(["acr:A"])
        result = E.export_game(self.game, self.out, created="2026-01-01T00:00:00Z", groups="acr")
        self.assertEqual(result.exit_code, 0)
        self.assertNotIn("select", result.manifest["options"])
        self.assertEqual({e["path"] for e in result.manifest["entries"]}, {"data/acr/6001.json", "data/acr/6002.json"})

    def test_two_runs_are_equal(self):
        first, second = self.root / "one", self.root / "two"
        for out in (first, second):
            self.ok(["acr:A"], out=out)
            self.ok(["acr:B"], out=out)
        one = {p.relative_to(first).as_posix(): p.read_bytes() for p in first.rglob("*") if p.is_file()}
        two = {p.relative_to(second).as_posix(): p.read_bytes() for p in second.rglob("*") if p.is_file()}
        self.assertEqual(one, two)  # ``created`` is given


class Printed(Base):
    """ES4."""

    def run_cli(self, *argv):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = cli.main(["export", str(self.game), "--out", str(self.out), *argv])
        return code, stdout.getvalue(), stderr.getvalue()

    def test_lines(self):
        code, out, err = self.run_cli("--select", "acr:A")
        self.assertEqual(code, 0, err)
        lines = [l for l in out.splitlines() if l.startswith("select: ")]
        self.assertIn("select: acr 6001 data/acr/6001.json written", lines)
        self.assertEqual(len(lines), len(A_FILES))
        self.assertTrue(out.index("total: ") < out.index("select: "))

    def test_json(self):
        code, out, err = self.run_cli("--select", "acr:A", "--json")
        self.assertEqual(code, 0, err)
        document = json.loads(out)
        self.assertEqual(set(document), {"selected", "files", "unresolved", "skipped"})
        self.assertEqual(document["selected"], ["acr:A"])
        self.assertEqual({f["path"] for f in document["files"]}, A_FILES)
        self.assertEqual(set(document["files"][0]), {"group", "handle", "path", "state"})
        self.assertEqual({f["state"] for f in document["files"]}, {"written"})
        self.assertEqual((document["unresolved"], document["skipped"]), (3, 0))

    def test_refused_name(self):
        code, out, err = self.run_cli("--select", "No_Such_File")
        self.assertEqual(code, 2)
        self.assertIn("no file", err)


class ApplySelect(Base):
    """AS1."""

    def setUp(self):
        super().setUp()
        self.ok(["acr:A"])
        self.ok(["acr:B"])  # a manifest of two runs (ES3)
        self.edit = self.root / "edit"
        shutil.copytree(self.out, self.edit)
        recolour(self.edit / f"textures/{TEX_1}.png")
        recolour(self.edit / f"textures/{TEX_2}.png")

    def test_only_the_named(self):
        result = AP.apply_export(self.game, self.edit, self.root / "applied", select=["tex:A_Diffuse", "acr:A"])
        self.assertEqual(result.exit_code, 0, result.message)
        rows = {r["path"]: r for r in result.report["changed"]}
        self.assertEqual(set(rows), {f"textures/{TEX_1}.png", "data/acr/6001.json"})
        self.assertEqual(rows[f"textures/{TEX_1}.png"]["result"], "applied")
        self.assertEqual(rows["data/acr/6001.json"]["result"], "unchanged")
        self.assertEqual(result.report["archives_written"], ["Arc3.cpk"])
        self.assertEqual(result.report["options"]["select"], ["tex:A_Diffuse", "acr:A"])

    def test_without_select(self):
        result = AP.apply_export(self.game, self.edit, self.root / "all")
        self.assertEqual(result.exit_code, 0, result.message)
        rows = {r["path"]: r["result"] for r in result.report["changed"]}
        self.assertEqual(rows, {f"textures/{TEX_1}.png": "applied", f"textures/{TEX_2}.png": "applied"})

    def test_refused_names(self):
        for name in ("No_Such_File", "A"):
            with self.subTest(name=name):
                out = self.root / f"refused_{name}"
                result = AP.apply_export(self.game, self.edit, out, select=[name])
                self.assertEqual(result.exit_code, AP.EXIT_REFUSED)
                self.assertFalse(out.exists())

    def test_cli(self):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = cli.main(["apply", str(self.game), str(self.edit), "--out", str(self.root / "c"),
                             "--select", "sno:tex:6502"])
        self.assertEqual(code, 0, stderr.getvalue())
        report = json.loads((self.root / "c" / "apply_report.json").read_text(encoding="utf-8"))
        self.assertEqual([r["path"] for r in report["changed"]], [f"textures/{TEX_2}.png"])


class Version(unittest.TestCase):
    def test_version(self):
        self.assertGreaterEqual(tuple(int(p) for p in d3sno.__version__.split(".")), (0, 27, 0))
        self.assertGreaterEqual(d3sno.STAGE, 27)


if __name__ == "__main__":
    unittest.main()
