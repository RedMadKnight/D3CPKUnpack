"""Stage 36: UI dialogs, fonts and Anim2D files as views (attribute and control-type names per build, links, font
metrics in pixels and glyph textures as PNG, the Anim2D definition), and PS3 font images in Morton order. Every file
is synthetic; exports go to a temporary folder outside any git working tree."""

import _libpath  # noqa: F401  (python -I: the library folder on sys.path)
import json
import struct
import unittest

import export_fixture as F
import test_stage15_ui as S15
import test_ui_font as UF
from d3sno import effects as E
from d3sno import export as X
from d3sno import json_import as J
from d3sno import index_write as IW
from d3sno import png as P
from d3sno import ui_view as V
from d3sno import ui_write as W
from d3sno.binary import FormatError
from d3sno.index import TocEntry
from d3sno.sno import group_by_extension

ORDERS = {"switch": "<", "ps3": ">", "x360": ">"}
AN2_VERSIONS = {"ps3": 16, "x360": 17, "switch": 18}
AN2 = 7701


class Names(unittest.TestCase):
    def test_attribute_ids_per_build(self):
        # Switch id, Xbox 360 id, PS3 id (None where the build has no such attribute)
        rows = {"TYPE": (0, 0, 0), "FONT": (58, 58, 57), "TEXT": (65, 65, 64), "XML_TEMPLATE": (158, 158, 154),
                "OBSERVER": (173, 173, 169), "BLINKER_ROTATION_SPEED": (202, 202, 198),
                "BLINKER_ALPHA_SPEED": (203, None, None), "CENTER_ON_PARENT": (209, 208, 201),
                "ONSTART": (230, 229, 222), "ONTOUCHPADBUTTON": (231, 230, None),
                "LSTICKHANDLER": (233, 232, 223), "RESOLUTION": (272, 271, 260)}
        for name, ids in rows.items():
            for build, expected in zip(("switch", "x360", "ps3"), ids):
                self.assertEqual(V.attribute_id(name, build), expected, (name, build))
                if expected is not None:
                    self.assertEqual(V.attribute_name(expected, build), name, (name, build))
        self.assertEqual(V.attribute_id("ATT_FONT"), 58)
        self.assertIsNone(V.attribute_name(284, "switch"))  # ATT_COUNT is not an attribute
        with self.assertRaises(FormatError):
            V.attribute_name(1, "pc")

    def test_ids_are_unique_per_build(self):
        for build in ("switch", "x360", "ps3"):
            table = V._attribute_table()[build]
            self.assertEqual(len(set(table.values())), len(table), build)
        self.assertEqual(len(V._attribute_table()["switch"]), 284)

    def test_control_types_and_image_handle(self):
        self.assertEqual(len(V.CONTROL_TYPES), 60)
        self.assertEqual((V.control_type_name(2), V.control_type_name(21), V.control_type_name(59)),
                         ("WINDOW", "RACTOR", "SAFEZONESETTER"))
        self.assertIsNone(V.control_type_name(-1))
        self.assertIsNone(V.control_type_name(60))
        self.assertEqual(V.image_handle(""), 0)
        self.assertEqual(V.image_handle("ab"), 97 * 33 + 98)
        self.assertEqual(V.image_handle("Ab"), 65 * 33 + 98)  # case is kept
        self.assertEqual(V.image_handle("x" * 20), V.image_handle(b"x" * 20))
        self.assertLess(V.image_handle("x" * 20), 1 << 32)


def hud_dialog(build: str) -> dict:
    """A root window and a text control with a font, a colour, an image, a handler, a child spec and a binding."""
    a = lambda name: V.attribute_id(name, build)  # noqa: E731
    d = {"machine_time": 1, "controls": [], "styles": []}
    W.append_control(d, "Hud_main", "", 2, {"name": "$anon$Hud_main",
                                             "strings": [{"key": a("ANCHOR_POINT"), "text": "Stretch"}],
                                             "int32s": [{"key": a("WIDTH"), "value": 960},
                                                        {"key": a("HEIGHT"), "value": 720}]})
    text = W.append_control(d, "Name", "Hud_main", 4, {
        "name": "$anon$Name",
        "strings": [{"key": a("FONT"), "text": "SansSerif"}, {"key": a("TEXT"), "text": "Hero:Name"},
                    {"key": a("IMAGEFRAME"), "text": "UI:BlackCube"}, {"key": a("ONCLICK"), "text": "UI_OnName"}],
        "int32s": [{"key": a("FOREGROUND"), "value": struct.unpack("<i", struct.pack("<I", 0xFFFE8900))[0]},
                   {"key": a("CENTER_ON_PARENT"), "value": 3}, {"key": 999, "value": 5}],
        "float32s": [{"key": a("ALPHA"), "value": 0.5}],
        "child_specs": [{"path_to_child": "Local.Icon", "strings": [{"key": a("XML_STYLE"), "text": "Hud:Big"}]}],
    })
    text["anim_floats"] = [{"time": 0.0, "value": 0.0}, {"time": 0.5, "value": 255.0}]
    text["anim_descriptions"] = [{"name": "fade", "type": 1, "node_range": (0, 2)}]
    text["anim_bindings"] = [{"animation_name": "^Hud_main.Name.fade", "property": 6, "scale": 1.0}]
    d["styles"] = [{"name": "Big", "int32s": [{"key": a("FONT_SIZE"), "value": 24}]}]
    W.derive_ui_keys(d)
    return d


class Dialog(unittest.TestCase):
    def test_switch_and_x360_views(self):
        for build in ("switch", "x360"):
            view = V.read_dialog(W.write_ui(hud_dialog(build), build), build)
            self.assertEqual((view["format"], view["build"], view["root"], view["problems"]),
                             ("d3sno-dialog", build, "Hud_main", []), build)
            root, text = view["controls"]
            self.assertEqual((root["type"], root["children"], root["attributes"]),
                             ("WINDOW", ["Name"], {"ANCHOR_POINT": "Stretch", "WIDTH": 960, "HEIGHT": 720}))
            self.assertEqual((text["path"], text["parent"], text["type"], text["type_id"]),
                             ("Hud_main.Name", "Hud_main", "TEXT", 4))
            self.assertEqual(text["key"], f"0x{W.ui_key('hud_main.name'):016X}")
            self.assertEqual(text["attributes"], {
                "FONT": "SansSerif", "TEXT": "Hero:Name", "IMAGEFRAME": "UI:BlackCube", "ONCLICK": "UI_OnName",
                "FOREGROUND": "0xFFFE8900", "CENTER_ON_PARENT": 3, "#999": 5, "ALPHA": 0.5})
            self.assertEqual(text["child_specs"], [{"path": "Local.Icon", "attributes": {"XML_STYLE": "Hud:Big"}}])
            self.assertEqual(text["animations"], [{"name": "fade", "type": "float", "keys": [[0.0, 0.0], [0.5, 255.0]]}])
            self.assertEqual(text["bindings"], [{"animation": "^Hud_main.Name.fade", "property": "ALPHA", "scale": 1.0}])
            self.assertEqual(view["styles"], [{"name": "Big", "attributes": {"FONT_SIZE": 24}, "child_specs": []}])
            self.assertEqual(view["links"], {
                "fonts": ["SansSerif"], "handlers": ["UI_OnName"], "strings": ["Hero:Name"], "styles": ["Hud:Big"],
                "images": [{"name": "UI:BlackCube", "handle": V.image_handle("BlackCube")}]})

    def test_wrong_key_is_a_problem(self):
        d = hud_dialog("switch")
        d["controls"][1]["key"] ^= 1
        view = V.read_dialog(W.write_ui(d, "switch", keep_layout=False), "switch")
        self.assertEqual(view["problems"], ["control 'Hud_main.Name': key is not the hash of its path"])

    def test_ps3_dialog(self):
        view = V.read_dialog(UF.dialog().done(), "ps3")
        self.assertEqual(view["build"], "ps3")
        self.assertTrue(view["controls"])
        for control in view["controls"]:
            self.assertNotIn("scale", json.dumps(control.get("bindings", [])))


class Font(unittest.TestCase):
    def test_switch_and_x360_views(self):
        for build in ("switch", "x360"):
            data = W.write_font(S15.sample_font(build), build)
            view = V.read_font(data, build)
            self.assertEqual((view["format"], view["build"], view["problems"]), ("d3sno-font", build, []), build)
            self.assertEqual((view["font_face"], view["original_font_file"], view["hinting_mode"]),
                             ("0000.ttf", "face.ttf", "NATIVE"))
            [texture] = view["textures"]
            self.assertEqual((texture["resolution"], texture["format"], texture["width"], texture["frame_count"]),
                             (["SD"], "A8", 32, 2))
            [size] = view["point_sizes"]
            self.assertEqual((size["point_size"], size["metrics_px"]["height"], size["metrics_px"]["ascender"],
                              size["metrics_px"]["descender"]), (12.0, 10.0, 8.0, -2.0))
            chars = [g["char"] for g in size["glyphs"]]
            self.assertEqual(chars, sorted(chars))
            self.assertTrue(any(g.get("line_break") for g in size["glyphs"]))
            self.assertEqual({(k["previous_char"], k["char"], k["x_px"]) for k in size["kernings"]},
                             {(66, 65, -1 / 64), (65, 86, -2 / 64)})
            self.assertNotIn("glyphs", V.read_font(data, build, glyphs=False)["point_sizes"][0])

    def test_ps3_glyphs_in_pixels(self):
        view = V.read_font(UF.font().done(), "ps3")
        [size] = view["point_sizes"]
        glyph = size["glyphs"][0]
        self.assertEqual((glyph["char"], glyph["height"], glyph["advance"]), (65, 10.0, 9.0))  # 640 / 64, 576 / 64
        self.assertEqual(size["kernings"], [{"previous_char": 65, "char": 86, "x_px": -1.0, "y_px": 0.0}])

    def test_atlas_png(self):
        for build in ("switch", "x360", "ps3"):
            pixels = bytes((x * 7 + y * 3) & 0xFF for y in range(32) for x in range(32))
            font = S15.sample_font(build if build != "ps3" else "switch")
            if build == "ps3":
                data = UF.font(image=W.font_image_bytes(pixels[:8], 4, 2, "ps3")).done()
                pixels, width = pixels[:8], 4
            else:
                data = W.write_font(font, build)
                width = 32
            image = P.read_png(V.font_atlas_png(data, 0, build))
            self.assertEqual(image.width, width, build)
            self.assertEqual(bytes(image.rgba[3::4]), pixels, build)
            self.assertEqual(set(image.rgba[0::4]), {255})
            self.assertEqual(V.font_atlas_png(data, None, build), [V.font_atlas_png(data, 0, build)])


def an2_file(build="switch", frames=(("Anim_00", b"\xFF\xFF\xFF\xFF"), ("Anim_01", b"\x00\x00\x00\xC0")),
             rate=0.5, extra=0) -> bytes:
    o = ORDERS[build]
    record = 0x3C if build == "ps3" else 0x40
    out = bytearray(0x10 + record)
    struct.pack_into(o + "IIIIIII", out, 0, 0xDEADBEEF, AN2_VERSIONS[build], 1, 0, AN2, 0, 0)
    struct.pack_into(o + "IiiffIIiI", out, 0x1C, 0, 2, 2, rate, 0.0, 0, 0, -1, len(frames))
    blob = b"".join(name.encode().ljust(64, b"\0") + rgba for name, rgba in frames) + bytes(extra)
    struct.pack_into(o + "II", out, 0x40, len(out) - 0x10, len(blob))
    return bytes(out + blob)


class Anim2D(unittest.TestCase):
    def test_views(self):
        for build in ("switch", "x360", "ps3"):
            view = V.read_anim2d(an2_file(build), build)
            self.assertEqual((view["format"], view["build"], view["handle"], view["problems"]),
                             ("d3sno-anim2d", build, AN2, []), build)
            self.assertEqual((view["collection"], view["playback"], view["sound"]), ("UI", "LOOP", -1))
            self.assertEqual(view["frame_rate"]["min_per_s"], 30.0)
            self.assertEqual(view["frames"], [
                {"name": "Anim_00", "image_handle": V.image_handle("Anim_00"), "rgba": "FFFFFFFF"},
                {"name": "Anim_01", "image_handle": V.image_handle("Anim_01"), "rgba": "000000C0"}])

    def test_written_back_from_the_view(self):
        for build in ("switch", "x360", "ps3"):
            data = an2_file(build)
            view = json.loads(X.dumps(V.read_anim2d(data, build)))
            self.assertEqual(V.write_anim2d(view), data, build)
            view["frames"].append({"name": "Anim_02", "rgba": "11223344"})
            view["frame_rate"]["min_per_tick"] = 0.25
            view["playback"] = "NORMAL"
            again = V.read_anim2d(V.write_anim2d(view), build)
            self.assertEqual((len(again["frames"]), again["frames"][2]["rgba"], again["frame_rate"]["min_per_s"],
                              again["playback"], again["problems"]), (3, "11223344", 15.0, "NORMAL", []))
        with self.assertRaises(FormatError):
            V.write_anim2d({"format": "d3sno-physics"})
        bad = V.read_anim2d(an2_file(), "switch")
        bad["frames"][0]["name"] = "x" * 64
        with self.assertRaises(FormatError):
            V.write_anim2d(bad)

    def test_frame_bytes_must_match_the_count(self):
        view = V.read_anim2d(an2_file(extra=4), "switch")
        self.assertEqual(view["problems"], ["140 frame bytes for 2 frames of 68"])
        with self.assertRaises(FormatError):
            V.read_anim2d(an2_file()[:0x30], "switch")


def generic(data, ext, build):
    return json.loads(X.dumps(E.decode(data, ext, build)))


class Import(unittest.TestCase):
    """The generic JSON of ``.ui`` and ``.fnt`` (stage 23 form) imports back on all three builds."""

    def files(self):
        yield "switch", "ui", W.write_ui(hud_dialog("switch"), "switch")
        yield "x360", "ui", W.write_ui(hud_dialog("x360"), "x360")
        yield "ps3", "ui", UF.dialog().done()
        yield "switch", "fnt", W.write_font(S15.sample_font("switch"), "switch")
        yield "x360", "fnt", W.write_font(S15.sample_font("x360"), "x360")
        yield "ps3", "fnt", UF.font().done()

    def test_unedited_json_gives_the_stored_bytes(self):
        self.assertIn("ui", E.GROUPS)
        self.assertIn("fnt", E.GROUPS)
        for build, ext, data in self.files():
            with self.subTest(build=build, ext=ext):
                result = J.import_json(ext, data, build, generic(data, ext, build))
                self.assertEqual(result.data, data)
                self.assertEqual(result.changes, [])

    def test_edited_value_is_written(self):
        data = W.write_ui(hud_dialog("switch"), "switch")
        doc = generic(data, "ui", "switch")
        root = doc["record"]["ptControlList"][0]
        width = root["tInlineStyle.tAttributes.ptInt32Elements"][0]
        self.assertEqual((width["nKey"], width["nValue"]), (V.attribute_id("WIDTH"), 960))
        width["nValue"] = 1024
        result = J.import_json("ui", data, "switch", doc)
        self.assertEqual(len(result.data), len(data))
        self.assertEqual(V.read_dialog(result.data, "switch")["controls"][0]["attributes"]["WIDTH"], 1024)
        font = W.write_font(S15.sample_font("switch"), "switch")
        doc = generic(font, "fnt", "switch")
        doc["record"]["flSpaceScalar"] = 0.75
        self.assertEqual(V.read_font(J.import_json("fnt", font, "switch", doc).data, "switch")["space_scalar"], 0.75)


class Export(unittest.TestCase):
    def game(self, files: dict, entries: list):
        toc = IW.write_core_toc(entries, "switch")
        root = F.temp_root(self)
        return root, F.write_game(root / "game", {"Common": {**files, "CoreTOC.dat": toc}})

    def test_views_are_exported(self):
        dialog = W.write_ui(hud_dialog("switch"), "switch")
        font = W.write_font(S15.sample_font("switch"), "switch")
        ui_handle = struct.unpack_from("<I", dialog, 0x10)[0]
        font_handle = struct.unpack_from("<I", font, 0x10)[0]
        entries = [TocEntry(group_by_extension("an2").id, AN2, "Globe"),
                   TocEntry(group_by_extension("ui").id, ui_handle, "Hud"),
                   TocEntry(group_by_extension("fnt").id, font_handle, "Serif")]
        files = {F.name_of("an2", "Globe"): an2_file(), F.name_of("ui", "Hud"): dialog,
                 F.name_of("fnt", "Serif"): font}
        root, game = self.game(files, entries)
        result = X.export_game(game, root / "out", created="X", groups=["an2", "ui", "fnt"])
        self.assertEqual(result.exit_code, 0, result.message)
        read = lambda path: json.loads((root / "out" / path).read_text(encoding="utf-8"))  # noqa: E731
        self.assertEqual(read(f"data/anim2d/{AN2}.json"), json.loads(X.dumps(V.read_anim2d(an2_file(), "switch"))))
        self.assertEqual(read(f"data/dialog/{ui_handle}.json"), json.loads(X.dumps(V.read_dialog(dialog, "switch"))))
        self.assertEqual(read(f"data/font/{font_handle}.json"), json.loads(X.dumps(V.read_font(font, "switch"))))
        png = (root / "out" / f"textures/font/{font_handle}_0.png").read_bytes()
        self.assertEqual(png, V.font_atlas_png(font, 0, "switch"))
        paths = {e["path"] for e in result.manifest["entries"]}
        self.assertTrue({f"data/an2/{AN2}.json", f"data/anim2d/{AN2}.json", f"data/dialog/{ui_handle}.json",
                         f"data/ui/{ui_handle}.json", f"data/fnt/{font_handle}.json",
                         f"data/font/{font_handle}.json", f"textures/font/{font_handle}_0.png"} <= paths)
        self.assertEqual(read(f"data/ui/{ui_handle}.json"), generic(dialog, "ui", "switch"))
        self.assertIn("ui", X.EXPORT_GROUPS)
        self.assertIn("fnt", X.EXPORT_GROUPS)


if __name__ == "__main__":
    unittest.main()
