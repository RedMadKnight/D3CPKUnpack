"""Stage 40: music (``.mus``), ambient sound (``.ams``) and reverb (``.rev``) files as views, on all three builds,
and each built back from its view alone. Every file is synthetic; exports go to a temporary folder outside any git
working tree."""

import _libpath  # noqa: F401  (python -I: the library folder on sys.path)
import json
import math
import shutil
import struct
import unittest

import export_fixture as F
from d3sno import ambient as AM
from d3sno import apply as AP
from d3sno import archive as A
from d3sno import effects as E
from d3sno import export as X
from d3sno import index_write as IW
from d3sno import music as MU
from d3sno import reverb as RV
from d3sno.binary import FormatError
from d3sno.index import TocEntry
from d3sno.sno import group_by_extension

ORDERS = {"switch": "<", "ps3": ">", "x360": ">"}
VERSIONS = {"mus": {"ps3": 19, "x360": 21, "switch": 22}, "ams": {"ps3": 21, "x360": 21, "switch": 22},
            "rev": {"ps3": 14, "x360": 16, "switch": 17}}
MUS, AMS, REV, SND_A, SND_B, SBK = 427768, 7065, 87437, 290177, 290178, 441683
NAMES = {(40, SND_A): "Thunder_Distant", (41, SBK): "Music_Ruins", (62, MUS): "Ruins_Frost",
         (5, AMS): "Ambience_Forest", (60, REV): "Cave"}

# The layouts as the stage-40 description gives them, written here on their own (file offsets), so that the
# readers are checked against the description, not against themselves.
MUS_RANDOM = {"switch": 0x40, "x360": 0x40, "ps3": 0x3C}
MUS_ENTRIES = {"switch": 0x60, "x360": 0x60, "ps3": 0x5C}
MUS_ENTRY = {"switch": 76, "x360": 76, "ps3": 60}
REV_SIZE = {"switch": 0x78, "x360": 0x78, "ps3": 0x74}


def header(ext: str, build: str, handle: int, size: int) -> bytearray:
    out = bytearray(size)
    struct.pack_into(ORDERS[build] + "IIIII", out, 0, 0xDEADBEEF, VERSIONS[ext][build], 1, 0x1234, handle)
    return out


def playlist_entry(build: str, bank=SBK, sample=0xEAF02666, volume=-3.0, start=(44100, 22050), end=13914848,
                   fade_in=(0, 30, 1), fade_out=(0, 120, 0), accel=(0.2, 0.0)) -> bytes:
    o = ORDERS[build]
    out = struct.pack(o + "iIf6i", bank, sample, volume, *start, end, 1, 100, 200)
    out += struct.pack(o + "4i", fade_in[0], fade_in[1], fade_out[0], fade_out[1])
    out += struct.pack(o + "2i", fade_in[2], fade_out[2])
    if build != "ps3":
        out += struct.pack(o + "2f2i", *accel, 0, 0)
    return out


def mus_file(build="switch", entries=None, flags=3, volume=-14.0, random=SND_A, offset=None, slot=0) -> bytes:
    o = ORDERS[build]
    entries = [playlist_entry(build), playlist_entry(build, sample=0x0FCD449D, start=(22050, 0))] \
        if entries is None else entries
    body = b"".join(entries)
    out = header("mus", build, MUS, MUS_ENTRIES[build])
    pair_offset = (MUS_ENTRIES[build] - 0x10 if entries else 0) if offset is None else offset
    struct.pack_into(o + "Ifii", out, 0x1C, flags, volume, 30, 90)
    struct.pack_into(o + "IIi", out, 0x2C, pair_offset, len(body), len(entries))
    if build != "ps3":
        struct.pack_into(o + "I", out, 0x38, slot)
    struct.pack_into(o + "4i4i", out, MUS_RANDOM[build], random, 480, 720, 300, -1, 180, 120, 0)
    return bytes(out) + body


def ams_file(build="switch", flags=1, background=SND_B, fixed=-1, semitones=-2.0) -> bytes:
    o = ORDERS[build]
    out = header("ams", build, AMS, 0x70)
    struct.pack_into(o + "Ii", out, 0x1C, flags, background)
    struct.pack_into(o + "iffii", out, 0x24, SND_A, 100.0, 50.0, 600, 1200)
    struct.pack_into(o + "iffii", out, 0x38, -1, 0.0, 0.0, 180, 120)
    struct.pack_into(o + "iiiI", out, 0x4C, fixed, 30, 300, 0xFC0D0209)
    struct.pack_into(o + "5f", out, 0x5C, 0.1, 0.5, 0.9, 0.2, semitones)
    return bytes(out)


def rev_file(build="switch", flags=0x3F, pad=0) -> bytes:
    o = ORDERS[build]
    out = header("rev", build, REV, REV_SIZE[build])
    struct.pack_into(o + "iffiiifffififffffffffI", out, 0x1C, 17, 17.5, 1.0, -641, -100, 0, 1.49, 0.83, 1.0,
                     -2602, 0.011, -2648, 0.011, 0.25, 0.0, 0.25, 0.0, -5.0, 5000.0, 250.0, 0.0, flags)
    if build != "ps3":
        struct.pack_into(o + "I", out, 0x74, pad)
    return bytes(out)


def through_json(view: dict) -> dict:
    return json.loads(X.dumps(view))


class Music(unittest.TestCase):
    def test_fields_on_every_build(self):
        for build in ORDERS:
            view = MU.read_music(mus_file(build), build, NAMES)
            self.assertEqual((view["build"], view["handle"], view["playlist_offset"]),
                             (build, MUS, MUS_ENTRIES[build] - 0x10))
            self.assertEqual(view["flags"], {"value": 3, "names": ["MUSIC_LOOPS_BIT", "MUSIC_SHUFFLE_BIT"]})
            self.assertEqual(view["volume"]["db"], -14.0)
            self.assertAlmostEqual(view["volume"]["gain"], 10 ** (-14 / 20), places=6)
            self.assertEqual(view["delay_between_entries"], {"min": {"ticks": 30, "seconds": 0.5},
                                                             "random": {"ticks": 90, "seconds": 1.5}})
            first, second = view["random_sounds"]
            self.assertEqual(first["sound"], {"group": "snd", "handle": SND_A, "path": "Sound\\Thunder_Distant.snd"})
            self.assertEqual((first["period"]["min"]["seconds"], first["period"]["random"]["seconds"],
                              first["offset"]["seconds"]), (8.0, 12.0, 5.0))
            self.assertIsNone(second["sound"])
            entry = view["playlist"][0]
            self.assertEqual(entry["sound_bank"]["path"], "SoundBank\\Music_Ruins.sbk")
            self.assertEqual((entry["sample_hash"], entry["start"], entry["end_samples"]),
                             (0xEAF02666, {"min_samples": 44100, "random_samples": 22050}, 13914848))
            self.assertEqual(entry["loop"], {"count": 1, "start_samples": 100, "end_samples": 200})
            self.assertEqual(entry["fade_in"]["time"], {"ticks": 30, "seconds": 0.5})
            self.assertEqual(entry["fade_in"]["shape"], {"value": 1, "name": "FADE_SHAPE_LOGARITHMIC"})
            self.assertEqual(entry["fade_out"]["shape"]["name"], "FADE_SHAPE_LINEAR")
            self.assertEqual(len(view["playlist"]), 2)
            self.assertEqual([link["at"] for link in view["links"]],
                             ["random_sounds[0].sound", "playlist[0].sound_bank", "playlist[1].sound_bank"])
            if build == "ps3":
                self.assertNotIn("accel", entry["fade_in"])
                self.assertNotIn("validated_sound_bank", entry)
            else:
                self.assertAlmostEqual(entry["fade_in"]["accel"], 0.2, places=6)
                self.assertIsNone(entry["validated_sound_bank"])
            self.assertNotIn("unknown", view)

    def test_without_names(self):
        view = MU.read_music(mus_file(), "switch")
        self.assertEqual(view["random_sounds"][0]["sound"], {"group": "snd", "handle": SND_A, "path": None})

    def test_round_trip(self):
        for build in ORDERS:
            for data in (mus_file(build), mus_file(build, entries=[], flags=0x10), mus_file(build, slot=7),
                         mus_file(build, entries=[playlist_entry(build, volume=float("nan"))])):
                view = through_json(MU.read_music(data, build, NAMES))
                self.assertEqual(MU.write_music(view), data, build)
        self.assertEqual(MU.read_music(mus_file(slot=7), "switch")["unknown"], {"0x0038": 7})
        self.assertEqual(MU.read_music(mus_file(flags=0x10), "switch")["flags"]["unknown_bits"], [4])

    def test_edits(self):
        view = through_json(MU.read_music(mus_file("ps3"), "ps3", NAMES))
        view["playlist"][1]["fade_out"]["time"]["seconds"] = 3.0
        view["volume"]["gain"] = 0.5
        view["flags"]["names"] = ["MUSIC_DONT_DUCK_BIT"]
        view["random_sounds"][1]["sound"] = {"group": "snd", "handle": SND_B}
        view["playlist"].append(view["playlist"][0])
        again = MU.read_music(MU.write_music(view), "ps3")
        self.assertEqual(again["playlist"][1]["fade_out"]["time"]["ticks"], 180)
        self.assertAlmostEqual(again["volume"]["db"], 20 * math.log10(0.5), places=5)
        self.assertEqual(again["flags"]["value"], 4)
        self.assertEqual(again["random_sounds"][1]["sound"]["handle"], SND_B)
        self.assertEqual(len(again["playlist"]), 3)

    def test_bad_files(self):
        with self.assertRaises(FormatError):
            MU.read_music(mus_file()[:0x50], "switch")
        with self.assertRaises(FormatError):
            MU.read_music(mus_file() + b"\0" * 4, "switch")
        data = bytearray(mus_file())
        struct.pack_into("<i", data, 0x34, 3)  # count disagrees with the pair size
        with self.assertRaises(FormatError):
            MU.read_music(bytes(data), "switch")


class Ambient(unittest.TestCase):
    def test_fields_on_every_build(self):
        views = {build: AM.read_ambient(ams_file(build), build, NAMES) for build in ORDERS}
        for build, view in views.items():
            self.assertEqual((view["build"], view["handle"]), (build, AMS))
            self.assertEqual(view["flags"]["names"], ["AMBIENTSOUND_CONTROLLED_BY_JOINT_VELOCITY_BIT"])
            self.assertEqual(view["background"], {"group": "snd", "handle": SND_B, "path": None})
            first = view["random_sounds"][0]
            self.assertEqual(first["sound"]["path"], "Sound\\Thunder_Distant.snd")
            self.assertEqual(first["radius"], {"min": 100.0, "random": 50.0})
            self.assertEqual(first["period"], {"min": {"ticks": 600, "seconds": 10.0},
                                               "random": {"ticks": 1200, "seconds": 20.0}})
            self.assertIsNone(view["random_sounds"][1]["sound"])
            self.assertEqual(view["fixed_interval"], {"sound": None, "offset": {"ticks": 30, "seconds": 0.5},
                                                      "length": {"ticks": 300, "seconds": 5.0}})
            self.assertEqual((view["constraint_hash"], view["pitch_semitones"]), (0xFC0D0209, -2.0))
            self.assertEqual(view["joint_velocity"]["pitch"]["min"], 0.9)
            self.assertEqual([link["at"] for link in view["links"]], ["background", "random_sounds[0].sound"])
        self.assertEqual({k: v for k, v in views["ps3"].items() if k not in ("build", "header")},
                         {k: v for k, v in views["switch"].items() if k not in ("build", "header")})

    def test_round_trip_and_edit(self):
        for build in ORDERS:
            for data in (ams_file(build), ams_file(build, flags=0, background=-1, fixed=SND_A)):
                self.assertEqual(AM.write_ambient(through_json(AM.read_ambient(data, build, NAMES))), data)
        view = through_json(AM.read_ambient(ams_file(), "switch"))
        view["random_sounds"][1]["sound"] = {"group": "snd", "handle": SND_B}
        view["random_sounds"][1]["period"]["min"]["seconds"] = 2.5
        view["background"] = None
        again = AM.read_ambient(AM.write_ambient(view), "switch")
        self.assertEqual((again["random_sounds"][1]["sound"]["handle"], again["random_sounds"][1]["period"]["min"],
                          again["background"]), (SND_B, {"ticks": 150, "seconds": 2.5}, None))

    def test_short_file(self):
        with self.assertRaises(FormatError):
            AM.read_ambient(ams_file()[:0x6C], "switch")


class Reverb(unittest.TestCase):
    def test_fields_on_every_build(self):
        for build in ORDERS:
            view = RV.read_reverb(rev_file(build), build)
            self.assertEqual((view["build"], view["handle"], view["environment"]), (build, REV, 17))
            self.assertEqual(view["room"], {"mb": -641, "db": -6.41})
            self.assertEqual(view["reflections"], {"mb": -2602, "db": -26.02})
            self.assertEqual(view["decay_time"], {"seconds": 1.49})
            self.assertEqual(view["hf_reference"], {"hz": 5000.0})
            self.assertEqual(view["air_absorption_hf"], {"mb": -5.0, "db": -0.05})
            self.assertEqual(view["flags"]["names"], [RV.FLAG_BITS[b] for b in range(6)])
            self.assertEqual("pad" in view, build != "ps3")

    def test_round_trip_and_edit(self):
        for build in ORDERS:
            for data in (rev_file(build), rev_file(build, flags=0x100, pad=0 if build == "ps3" else 9)):
                self.assertEqual(RV.write_reverb(through_json(RV.read_reverb(data, build))), data)
        view = through_json(RV.read_reverb(rev_file(), "switch"))
        view["room"]["db"] = -10.0
        view["decay_time"]["seconds"] = 2.5
        view["flags"]["names"] = ["REVERB_FLAGS_ECHOTIMESCALE"]
        again = RV.read_reverb(RV.write_reverb(view), "switch")
        self.assertEqual((again["room"]["mb"], again["decay_time"]["seconds"], again["flags"]["value"]),
                         (-1000, 2.5, 0x40))

    def test_size_is_checked(self):
        with self.assertRaises(FormatError):
            RV.read_reverb(rev_file("ps3"), "switch")


def game_with_sounds(root, files):
    names = {"mus": F.name_of("mus", "Ruins_Frost"), "ams": F.name_of("ams", "Ambience_Forest"),
             "rev": F.name_of("rev", "Cave")}
    toc = IW.write_core_toc([TocEntry(group_by_extension(ext).id, handle, name)
                             for ext, handle, name in (("mus", MUS, "Ruins_Frost"), ("ams", AMS, "Ambience_Forest"),
                                                       ("rev", REV, "Cave"), ("snd", SND_A, "Thunder_Distant"),
                                                       ("sbk", SBK, "Music_Ruins"))], "switch")
    game = F.write_game(root / "game", {"Common": {**{names[ext]: data for ext, data in files.items()},
                                                   "CoreTOC.dat": toc}})
    return game, names


class Export(unittest.TestCase):
    def test_views_beside_the_generic_json(self):
        files = {"mus": mus_file(), "ams": ams_file(), "rev": rev_file()}
        root = F.temp_root(self)
        game, _ = game_with_sounds(root, files)
        result = X.export_game(game, root / "out", created="X", groups=["mus", "ams", "rev"])
        self.assertEqual(result.exit_code, 0, result.message)

        def read(path):
            return json.loads((root / "out" / path).read_text(encoding="utf-8"))

        for ext, handle in (("mus", MUS), ("ams", AMS), ("rev", REV)):
            self.assertEqual(read(f"data/{ext}/{handle}.json"), json.loads(X.dumps(E.decode(files[ext], ext, "switch"))))
        music = read(f"data/music/{MUS}.json")
        self.assertEqual(music["random_sounds"][0]["sound"]["path"], "Sound\\Thunder_Distant.snd")
        self.assertEqual(music["playlist"][0]["sound_bank"]["path"], "SoundBank\\Music_Ruins.sbk")
        self.assertEqual(read(f"data/ambient/{AMS}.json")["random_sounds"][0]["sound"]["path"],
                         "Sound\\Thunder_Distant.snd")
        self.assertEqual(read(f"data/reverb/{REV}.json"), through_json(RV.read_reverb(files["rev"], "switch")))
        paths = {e["path"] for e in result.manifest["entries"] if e["group"] in ("mus", "ams", "rev")}
        self.assertEqual(paths, {f"data/mus/{MUS}.json", f"data/music/{MUS}.json", f"data/ams/{AMS}.json",
                                 f"data/ambient/{AMS}.json", f"data/rev/{REV}.json", f"data/reverb/{REV}.json"})

    def test_apply_writes_edited_views_back(self):
        files = {"mus": mus_file(), "ams": ams_file(), "rev": rev_file()}
        root = F.temp_root(self)
        game, names = game_with_sounds(root, files)
        self.assertEqual(X.export_game(game, root / "export", created="X", groups=["mus", "ams", "rev"]).exit_code, 0)
        shutil.copytree(root / "export", root / "edit")

        def edit(path, change):
            target = root / "edit" / path
            view = json.loads(target.read_text(encoding="utf-8"))
            change(view)
            target.write_text(json.dumps(view), encoding="utf-8")

        edit(f"data/music/{MUS}.json", lambda v: v["playlist"][0]["fade_in"]["time"].update(seconds=2.0))
        edit(f"data/ambient/{AMS}.json", lambda v: v.update(pitch_semitones=1.5))
        edit(f"data/reverb/{REV}.json", lambda v: v["room"].update(db=-3.0))
        result = AP.apply_export(game, root / "edit", root / "out")
        self.assertEqual(result.exit_code, 0, result.message)
        rows = {r["path"]: r for r in result.report["changed"]}
        self.assertEqual(rows[f"data/music/{MUS}.json"]["fields"], [{"path": "playlist/0/fade_in/time/seconds"}])
        self.assertEqual(rows[f"data/ambient/{AMS}.json"]["fields"], [{"path": "pitch_semitones"}])
        self.assertEqual(rows[f"data/reverb/{REV}.json"]["fields"], [{"path": "room/db"}])
        cpk = A.read_archive((root / "out" / "Common.cpk").read_bytes())
        written = {ext: cpk.read_file(cpk.find(name), 0) for ext, name in names.items()}
        self.assertEqual(MU.read_music(written["mus"], "switch")["playlist"][0]["fade_in"]["time"]["ticks"], 120)
        self.assertEqual(AM.read_ambient(written["ams"], "switch")["pitch_semitones"], 1.5)
        self.assertEqual(RV.read_reverb(written["rev"], "switch")["room"]["mb"], -300)
        at = 0x60 + 0x28
        self.assertEqual(written["mus"][:at] + written["mus"][at + 4:], files["mus"][:at] + files["mus"][at + 4:])

    def test_unedited_views_change_nothing(self):
        files = {"mus": mus_file(), "ams": ams_file(), "rev": rev_file()}
        root = F.temp_root(self)
        game, _ = game_with_sounds(root, files)
        self.assertEqual(X.export_game(game, root / "export", created="X", groups=["mus", "ams", "rev"]).exit_code, 0)
        result = AP.apply_export(game, root / "export", root / "out")
        self.assertEqual(result.exit_code, 0, result.message)
        self.assertEqual(result.report["changed"], [])

    def test_bad_view_is_refused(self):
        files = {"mus": mus_file(), "ams": ams_file(), "rev": rev_file()}
        root = F.temp_root(self)
        game, _ = game_with_sounds(root, files)
        self.assertEqual(X.export_game(game, root / "export", created="X", groups=["rev"]).exit_code, 0)
        shutil.copytree(root / "export", root / "edit")
        target = root / "edit" / f"data/reverb/{REV}.json"
        view = json.loads(target.read_text(encoding="utf-8"))
        view["flags"]["names"] = ["NO_SUCH_FLAG"]
        target.write_text(json.dumps(view), encoding="utf-8")
        result = AP.apply_export(game, root / "edit", root / "out")
        rows = [r for r in result.report["changed"] if r["path"] == f"data/reverb/{REV}.json"]
        self.assertEqual([(r["result"], r["reason"]) for r in rows], [("refused", "bad_value")])
        self.assertIn("NO_SUCH_FLAG", rows[0]["message"])


if __name__ == "__main__":
    unittest.main()
