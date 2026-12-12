"""Stage 37: lore (``.lor``), tutorial (``.tut``) and observer (``.obs``) files as views, on all three builds, and
the views written back (an unedited view gives the stored bytes; an edited one changes only its fields). Every file
is synthetic; exports go to a temporary folder outside any git working tree."""

import _libpath  # noqa: F401  (python -I: the library folder on sys.path)
import json
import math
import struct
import unittest

import export_fixture as F
from d3sno import apply as AP
from d3sno import archive as A
from d3sno import export as X
from d3sno import lore as LO
from d3sno import observer as OB
from d3sno import tutorial as TU
from d3sno import index_write as IW
from d3sno.view_import import ViewRefused
from d3sno.binary import FormatError
from d3sno.index import TocEntry
from d3sno.sno import group_by_extension, hash33

ORDERS = {"switch": "<", "ps3": ">", "x360": ">"}
VERSIONS = {"lor": {"ps3": 17, "x360": 17, "switch": 18}, "tut": {"ps3": 21, "x360": 23, "switch": 24},
            "obs": {"ps3": 53, "x360": 56, "switch": 58}}
LOR, TUT, OBS, CNV = 167322, 211003, 9001, 167323


def header(ext: str, build: str, handle: int, size: int) -> bytearray:
    out = bytearray(size)
    struct.pack_into(ORDERS[build] + "IIIIIII", out, 0, 0xDEADBEEF, VERSIONS[ext][build], 1, 0, handle, 0, 0)
    return out


def lor_file(build="switch", flags=1, category=3, level=25, tier=0, conversation=CNV, signature=0x0BC0827F) -> bytes:
    out = header("lor", build, LOR, 0x34)
    struct.pack_into(ORDERS[build] + "IiiiiI", out, 0x1C, flags, category, level, tier, conversation,
                     signature & 0xFFFFFFFF)
    return bytes(out)


def tut_file(build="switch", flags=0x4, fade=600, recur=5400, learned=3, arrow=19, x=-700, y=350, pad=0) -> bytes:
    size = 0x3C if build == "ps3" else 0x40
    out = header("tut", build, TUT, size)
    struct.pack_into(ORDERS[build] + "IIiiiiii", out, 0x1C, flags, 0xFFFFFFFF, fade, recur, learned, arrow, x, y)
    if size == 0x40:
        struct.pack_into(ORDERS[build] + "I", out, 0x3C, pad)
    return bytes(out)


# The observer layouts as the stage-37 description gives them, written here on their own (Switch offsets, then the
# shifts of the other builds), so that the reader is checked against the description, not against itself.
OBS_SIZE = {"switch": 0xA8, "x360": 0xA4, "ps3": 0xA0}
FOV_AT = {"switch": 0x24, "x360": 0x20, "ps3": 0x20}
YAW_AT = {"switch": 0x34, "x360": 0x30, "ps3": 0x30}
OFFSET_AT = {"switch": 0x40, "x360": 0x3C, "ps3": 0x3C}
MIC_XY_AT = {"switch": 0x5C, "x360": 0x58, "ps3": 0x58}
ROLLOFF_AT = {"switch": 0x64, "x360": 0x60, "ps3": 0x5C}
SHAKE_AT = {"switch": 0x9C, "x360": 0x98, "ps3": 0x94}


def obs_file(build="switch", yaw=math.radians(45), pitch=math.radians(42.2), dist=98.0, offset=None,
             ortho_height=3.0) -> bytes:
    o = ORDERS[build]
    out = header("obs", build, OBS, OBS_SIZE[build])
    struct.pack_into(o + "i", out, 0x1C, 0)
    if build == "switch":
        struct.pack_into(o + "f", out, 0x20, ortho_height)
        struct.pack_into(o + "f", out, 0x60, 10.0)  # microphone panning distance
    struct.pack_into(o + "4f", out, FOV_AT[build], math.radians(35), 6000.0, 1.0, 60.0)
    if offset is None:
        offset = (dist * math.cos(pitch) * math.sin(yaw), dist * math.cos(pitch) * math.cos(yaw),
                  dist * math.sin(pitch))
    struct.pack_into(o + "3f", out, YAW_AT[build], yaw, pitch, dist)
    struct.pack_into(o + "3f3f", out, OFFSET_AT[build], *offset, 2.0, 0.0, 0.0)
    struct.pack_into(o + "f", out, MIC_XY_AT[build], 130.0)
    struct.pack_into(o + "f", out, ROLLOFF_AT[build], 0.3)
    struct.pack_into(o + "3f", out, SHAKE_AT[build], 1.0, 1.0, 0.6)
    return bytes(out)


class Lore(unittest.TestCase):
    def test_fields_on_every_build(self):
        for build in ORDERS:
            view = LO.read_lore(lor_file(build), build)
            self.assertEqual((view["build"], view["handle"], view["xp_level"], view["xp_tier"]), (build, LOR, 25, 0))
            self.assertEqual(view["flags"], {"value": 1, "bits": [0]})
            self.assertEqual(view["category"], {"value": 3, "name": "LORECAT_BESTIARY"})
            self.assertEqual(view["conversation"], {"group": "cnv", "handle": CNV})
            self.assertEqual(view["signature_label"], 0x0BC0827F)

    def test_text_keys(self):
        view = LO.read_lore(lor_file(), "switch", "AdriasJournal", "AdriasJournal_Lore")
        self.assertEqual(view["text"], {"title": {"string_list": "Lore", "label": hash33("AdriasJournal")},
                                        "signature": {"string_list": "LoreSignatures", "label": 0x0BC0827F},
                                        "body": {"string_list": "Conv_AdriasJournal_Lore"}})

    def test_empty_conversation_and_signature(self):
        view = LO.read_lore(lor_file(flags=0, category=0, conversation=-1, signature=-1), "switch", None, "X")
        self.assertEqual((view["conversation"], view["signature_label"], view["category"]["name"]),
                         (None, None, "LORECAT_QUEST"))
        self.assertNotIn("text", view)

    def test_short_file(self):
        with self.assertRaises(FormatError):
            LO.read_lore(lor_file()[:0x30], "switch")


class Tutorial(unittest.TestCase):
    def test_fields_on_every_build(self):
        views = {build: TU.read_tutorial(tut_file(build), build) for build in ORDERS}
        for build, view in views.items():
            self.assertEqual((view["build"], view["handle"], view["label"]), (build, TUT, 0xFFFFFFFF))
            self.assertEqual(view["flags"]["names"], ["TUTORIAL_ADD_CLOSE_BUTTON"])
            self.assertEqual(view["time_before_fading"], {"ticks": 600, "seconds": 10.0})
            self.assertEqual(view["recur_time"], {"ticks": 5400, "seconds": 90.0})
            self.assertEqual((view["occurrences_until_learned"], view["arrow_position"], view["offset"]),
                             (3, 19, [-700, 350]))
            self.assertNotIn("unknown", view)
        self.assertEqual({k: v for k, v in views["ps3"].items() if k != "build"},
                         {k: v for k, v in views["switch"].items() if k != "build"})

    def test_flag_bits_and_padding(self):
        view = TU.read_tutorial(tut_file(flags=0x1FF | 0x400, pad=7), "switch")
        self.assertEqual(view["flags"]["names"], [TU.FLAG_BITS[b] for b in range(9)])
        self.assertEqual((view["flags"]["unknown_bits"], view["unknown"]), ([10], {"0x003C": 7}))

    def test_text_keys(self):
        view = TU.read_tutorial(tut_file(), "switch", "FirstMonsterEncountered")
        self.assertEqual(view["text"], {"string_list": "Tutorials", "text": hash33("FirstMonsterEncountered"),
                                        "title": hash33("FirstMonsterEncountered_title"),
                                        "console": hash33("FirstMonsterEncountered_Console")})

    def test_short_file(self):
        with self.assertRaises(FormatError):
            TU.read_tutorial(tut_file("switch")[:0x3C], "switch")


class Observer(unittest.TestCase):
    def test_offsets_per_build(self):
        offsets = {build: OB.field_offsets(build) for build in ORDERS}
        self.assertEqual((offsets["x360"]["fov"], offsets["x360"]["console_shake_scalar"]), (0x20, 0x98))
        self.assertEqual((offsets["ps3"]["microphone_xy_offset"], offsets["ps3"]["rolloff_factor"],
                          offsets["ps3"]["console_shake_scalar"]), (0x58, 0x5C, 0x94))
        self.assertNotIn("orthographic_height", offsets["x360"])
        self.assertNotIn("microphone_panning_distance", offsets["ps3"])
        self.assertIn("microphone_panning_distance", offsets["x360"])

    def test_same_camera_on_every_build(self):
        views = {build: OB.read_observer(obs_file(build), build) for build in ORDERS}
        for build, view in views.items():
            self.assertEqual((view["build"], view["handle"], view["orthographic"]), (build, OBS, False))
            self.assertAlmostEqual(view["fov"]["degrees"], 35.0, places=4)
            self.assertAlmostEqual(view["yaw"]["degrees"], 45.0, places=4)
            self.assertEqual((view["z_far"], view["z_near"], view["distance"]), (6000.0, 1.0, 98.0))
            self.assertEqual((view["look_at_offset"], view["microphone_xy_offset"], view["rolloff_factor"]),
                             ([2.0, 0.0, 0.0], 130.0, 0.3))
            self.assertEqual(view["console_shake_scalar"], [1.0, 1.0, 0.6])
            self.assertTrue(view["camera_offset_matches"])
        self.assertEqual((views["switch"]["orthographic_height"], views["switch"]["microphone_panning_distance"]),
                         (3.0, 10.0))
        self.assertEqual(views["x360"]["microphone_panning_distance"], 0.0)
        self.assertNotIn("orthographic_height", views["x360"])
        self.assertNotIn("microphone_panning_distance", views["ps3"])

    def test_offset_that_does_not_match(self):
        view = OB.read_observer(obs_file(offset=(0.0, 0.0, 0.0)), "switch")
        self.assertFalse(view["camera_offset_matches"])
        self.assertAlmostEqual(view["camera_offset_derived"][2], 98.0 * math.sin(math.radians(42.2)), places=3)

    def test_short_file(self):
        with self.assertRaises(FormatError):
            OB.read_observer(obs_file("x360")[:0xA0], "x360")


class Export(unittest.TestCase):
    def export(self, files: dict, toc: list, groups: list):
        root = F.temp_root(self)
        files = dict(files, **{"CoreTOC.dat": IW.write_core_toc(toc, "switch")})
        game = F.write_game(root / "game", {"Common": files})
        result = X.export_game(game, root / "out", created="X", groups=groups)
        self.assertEqual(result.exit_code, 0, result.message)
        return root / "out", result

    def test_lore_view(self):
        data = lor_file()
        toc = [TocEntry(group_by_extension("lor").id, LOR, "AdriasJournal"),
               TocEntry(group_by_extension("cnv").id, CNV, "AdriasJournal_Lore")]
        out, result = self.export({F.name_of("lor", "AdriasJournal"): data}, toc, ["lor"])
        view = json.loads((out / f"data/lore/{LOR}.json").read_text(encoding="utf-8"))
        self.assertEqual(view, json.loads(X.dumps(LO.read_lore(data, "switch", "AdriasJournal",
                                                               "AdriasJournal_Lore"))))
        paths = {e["path"] for e in result.manifest["entries"] if e["group"] == "lor"}
        self.assertEqual(paths, {f"data/lore/{LOR}.json"})

    def test_tutorial_and_observer_views_beside_the_generic_json(self):
        tut, obs = tut_file(), obs_file()
        toc = [TocEntry(group_by_extension("tut").id, TUT, "FirstMonsterEncountered"),
               TocEntry(group_by_extension("obs").id, OBS, "observer")]
        out, result = self.export({F.name_of("tut", "FirstMonsterEncountered"): tut,
                                   F.name_of("obs", "observer"): obs}, toc, ["tut", "obs"])
        tutorial = json.loads((out / f"data/tutorial/{TUT}.json").read_text(encoding="utf-8"))
        self.assertEqual(tutorial, json.loads(X.dumps(TU.read_tutorial(tut, "switch", "FirstMonsterEncountered"))))
        camera = json.loads((out / f"data/observer/{OBS}.json").read_text(encoding="utf-8"))
        self.assertEqual(camera, json.loads(X.dumps(OB.read_observer(obs, "switch"))))
        paths = {e["path"] for e in result.manifest["entries"] if e["group"] in ("tut", "obs")}
        self.assertEqual(paths, {f"data/tut/{TUT}.json", f"data/tutorial/{TUT}.json", f"data/obs/{OBS}.json",
                                 f"data/observer/{OBS}.json"})


def exported(view) -> dict:
    """A view as the export writes it and an editor reads it back."""
    return json.loads(X.dumps(view))


class RoundTrip(unittest.TestCase):
    def test_unedited_views_give_the_stored_bytes(self):
        for build in ORDERS:
            for data, read, write in ((lor_file(build), LO.read_lore, LO.import_lore),
                                      (lor_file(build, conversation=-1, signature=-1), LO.read_lore, LO.import_lore),
                                      (tut_file(build), TU.read_tutorial, TU.import_tutorial),
                                      (obs_file(build), OB.read_observer, OB.import_observer),
                                      (obs_file(build, offset=(1.5, float("nan"), -0.0)), OB.read_observer,
                                       OB.import_observer)):
                self.assertEqual(write(data, exported(read(data, build)), build), (data, []))

    def test_lore_edits(self):
        data = lor_file("ps3")
        view = exported(LO.read_lore(data, "ps3"))
        view.update(xp_level=7, conversation=None, signature_label=0x965FB9C9)
        view["category"]["value"] = 2
        new, changes = LO.import_lore(data, view, "ps3")
        self.assertEqual(sorted(c["path"] for c in changes), ["category", "conversation", "signature_label",
                                                              "xp_level"])
        again = LO.read_lore(new, "ps3")
        self.assertEqual((again["xp_level"], again["conversation"], again["signature_label"],
                          again["category"]["name"]), (7, None, 0x965FB9C9, "LORECAT_PEOPLE"))
        self.assertEqual(new[:0x24], data[:0x20] + struct.pack(">i", 2))

    def test_tutorial_edits_by_derived_values(self):
        data = tut_file("switch")
        view = exported(TU.read_tutorial(data, "switch", "FirstMonsterEncountered"))
        view["time_before_fading"]["seconds"] = 9.0
        view["flags"]["names"] = ["TUTORIAL_IS_FREESTANDING_BIT", "TUTORIAL_CANNOT_BE_DISABLED"]
        view["offset"] = [0, 0]
        view["text"]["title"] = 1  # derived: not written
        new, _ = TU.import_tutorial(data, view, "switch")
        again = TU.read_tutorial(new, "switch")
        self.assertEqual((again["time_before_fading"]["ticks"], again["flags"]["value"], again["offset"]),
                         (540, 0x11, [0, 0]))
        self.assertEqual(new[0x28:0x34], data[0x28:0x34])

    def test_observer_edits(self):
        for build in ORDERS:
            data = obs_file(build)
            view = exported(OB.read_observer(data, build))
            view["pitch"]["degrees"] = 38.2
            view["distance"] = 80.0
            view["console_shake_scalar"] = [0.0, 0.0, 0.0]
            view["camera_offset_derived"] = [0.0, 0.0, 0.0]  # derived: not written
            new, changes = OB.import_observer(data, view, build)
            self.assertEqual(sorted(c["path"] for c in changes), ["console_shake_scalar", "distance", "pitch"])
            again = OB.read_observer(new, build)
            self.assertAlmostEqual(again["pitch"]["degrees"], 38.2, places=4)
            self.assertEqual((again["distance"], again["console_shake_scalar"]), (80.0, [0.0, 0.0, 0.0]))
            self.assertEqual(len(new), len(data))

    def test_refusals(self):
        data = obs_file("switch")
        view = exported(OB.read_observer(data, "switch"))
        for key, value in (("handle", 1), ("build", "ps3"), ("format", "d3sno-lore"), ("distance", "far"),
                           ("look_at_offset", [1.0, 2.0]), ("orthographic", 1)):
            edited = dict(view, **{key: value})
            with self.assertRaises(ViewRefused, msg=key):
                OB.import_observer(data, edited, "switch")
        tut = exported(TU.read_tutorial(tut_file(), "switch"))
        tut["flags"]["names"] = ["NOT_A_FLAG"]
        with self.assertRaises(ViewRefused):
            TU.import_tutorial(tut_file(), tut, "switch")
        lore = exported(LO.read_lore(lor_file(), "switch"))
        with self.assertRaises(ViewRefused):
            LO.import_lore(lor_file(), dict(lore, xp_level=1 << 40), "switch")


class Apply(unittest.TestCase):
    def test_edited_views_are_applied(self):
        root = F.temp_root(self)
        names = {"lor": "AdriasJournal", "tut": "FirstMonsterEncountered", "obs": "observer"}
        files = {F.name_of("lor", names["lor"]): lor_file(), F.name_of("tut", names["tut"]): tut_file(),
                 F.name_of("obs", names["obs"]): obs_file()}
        toc = [TocEntry(group_by_extension(ext).id, handle, names[ext])
               for ext, handle in (("lor", LOR), ("tut", TUT), ("obs", OBS))]
        files["CoreTOC.dat"] = IW.write_core_toc(toc, "switch")
        game = F.write_game(root / "game", {"Common": files})
        edit = root / "edit"
        result = X.export_game(game, edit, created="X", groups=["lor", "tut", "obs"])
        self.assertEqual(result.exit_code, 0, result.message)
        unedited = AP.apply_export(game, edit, root / "same")
        self.assertEqual(unedited.exit_code, 0, unedited.message)
        self.assertFalse((root / "same" / "Common.cpk").exists())

        def edit_view(path, change):
            target = edit / path
            view = json.loads(target.read_text(encoding="utf-8"))
            change(view)
            target.write_bytes(X.dumps(view))

        edit_view(f"data/lore/{LOR}.json", lambda v: v.update(xp_level=7))
        edit_view(f"data/tutorial/{TUT}.json", lambda v: v.update(arrow_position=21))
        edit_view(f"data/observer/{OBS}.json", lambda v: v.update(z_far=1000.0))
        applied = AP.apply_export(game, edit, root / "out")
        self.assertEqual(applied.exit_code, 0, applied.message)
        rows = {r["path"]: r["result"] for r in applied.report["changed"]}
        self.assertEqual(rows, {f"data/lore/{LOR}.json": "applied", f"data/tutorial/{TUT}.json": "applied",
                                f"data/observer/{OBS}.json": "applied"})
        cpk = A.read_archive((root / "out" / "Common.cpk").read_bytes())

        def stored(ext):
            return cpk.read_file(cpk.find(F.name_of(ext, names[ext])), 0)

        self.assertEqual(LO.read_lore(stored("lor"), "switch")["xp_level"], 7)
        self.assertEqual(TU.read_tutorial(stored("tut"), "switch")["arrow_position"], 21)
        self.assertEqual(OB.read_observer(stored("obs"), "switch")["z_far"], 1000.0)
        self.assertEqual(stored("obs")[:0x28] + stored("obs")[0x2C:], obs_file()[:0x28] + obs_file()[0x2C:])


if __name__ == "__main__":
    unittest.main()
