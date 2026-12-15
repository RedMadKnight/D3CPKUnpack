"""``70_particles.md``: particle files (``.prt``) as a render view (PA1 to PA9). Every file is synthetic, built
with ``effects.create`` from a JSON; exports go to a temporary folder outside any git working tree."""

import _libpath  # noqa: F401  (python -I: the library folder on sys.path)
import json
import struct
import unittest

import export_fixture as F
from d3sno import effects as E
from d3sno import export as X
from d3sno import index_write as IW
from d3sno import particle as P
from d3sno import records as R
from d3sno.binary import FormatError
from d3sno.index import TocEntry
from d3sno.sno import group_by_extension

PRT, SHM, TEX, ACTOR = 7001, 7002, 7003, 7004
SHM_GROUP = group_by_extension("shm").id


def f32(value):
    return X.plain(float(value))


def curve(nodes, distribution=0):
    return [{"loop": [0.0, 1.0], "distribution": {"value": distribution},
             "scalar": {"function": {"value": 0}, "at_zero": 0.0, "at_one": 1.0}, "nodes": nodes}]


def block(order="<", **words):
    """A 144-byte texture animation block: 36 words, ``w<n>=value`` (floats packed as floats)."""
    values = [0] * 36
    raw = bytearray(144)
    for key, value in words.items():
        values[int(key[1:])] = value
    for k, value in enumerate(values):
        struct.pack_into(order + ("f" if isinstance(value, float) else "i"), raw, 4 * k, value)
    return list(raw)


def switch_doc(**record):
    base = {"eType": 0, "dwFlags": {"value": 1}, "tSystemDuration": 180, "tOutroDuration": 30,
            "tPrepumpDuration": 60, "tUberMaterial.snoShaderMap": {"group": "shm", "handle": SHM}}
    base.update(record)
    return {"build": "switch", "group": "prt", "header": {"handle": PRT}, "record": base}


def switch_file(**record):
    return E.create(switch_doc(**record), "prt")


def word(value: float) -> int:
    return struct.unpack(">I", struct.pack(">f", value))[0]


def ps3_node(*words):
    return {"unnamed": {f"0x{4 * k:04X}": w for k, w in enumerate(words)}}


class Units(unittest.TestCase):
    """PA1: ticks -> seconds, per tick -> per second (x60), per tick squared -> per second squared (x3600)."""

    def test_conversions(self):
        data = switch_file(
            pathParticleDuration=curve([{"min": 45, "max": 90, "time": 0.0}], distribution=1),
            pathSystemSpawnRate=curve([{"min": 0.125, "max": 0.25, "time": 0.0}, {"min": 0.5, "max": 1.0,
                                                                                  "time": 1.0}]),
            pathMotionCartesianAcc=curve([{"min": [0.0, 0.0, 0.0005], "max": [0.0, 0.0, 0.001], "time": 0.0}]),
            pathAngularVelocity=curve([{"min": -0.01, "max": 0.01, "time": 0.0}]),
            pathParticleAlpha=curve([{"min": 1.0, "max": 1.0, "time": 0.0}, {"min": 0.0, "max": 0.0, "time": 1.0}]))
        view = P.read_particle(data)
        self.assertEqual((view["handle"], view["build"], view["kind"], view["kind_name"]), (PRT, "switch", 0, "cards"))
        fields = view["fields"]
        self.assertEqual((fields["duration_s"], fields["outro_s"], fields["prepump_s"]), (3.0, 0.5, 1.0))
        self.assertEqual(fields["stored"], {"duration": 180, "outro": 30, "prepump": 60})
        self.assertTrue(fields["infinite"])
        curves = view["curves"]
        life = curves["particle_duration"]
        self.assertEqual((life["axis"], life["unit"], life["distribution"]), ("system", "seconds",
                                                                              "DISTRIBUTION_FUNCTION_LOW"))
        self.assertEqual(life["nodes"], [{"t": 0.0, "min": 0.75, "max": 1.5, "stored": {"min": 45, "max": 90}}])
        rate = curves["system_spawn_rate"]
        self.assertEqual((rate["axis"], rate["unit"]), ("system", "per_s"))
        self.assertEqual([(n["t"], n["min"], n["max"]) for n in rate["nodes"]], [(0.0, 7.5, 15.0), (1.0, 30.0, 60.0)])
        self.assertEqual(rate["nodes"][0]["stored"], {"min": 0.125, "max": 0.25})
        acc = curves["motion_cartesian_acc"]
        self.assertEqual((acc["axis"], acc["unit"]), ("particle", "per_s2"))
        self.assertEqual(acc["nodes"][0]["min"], [0.0, 0.0, f32(0.0005 * 3600)])
        self.assertEqual(curves["angular_velocity"]["unit"], "radians_per_s")
        self.assertEqual(curves["angular_velocity"]["nodes"][0]["max"], f32(f32(0.01) * 60))
        alpha = curves["particle_alpha"]  # no conversion: no "stored"
        self.assertEqual(alpha["nodes"], [{"t": 0.0, "min": 1.0, "max": 1.0}, {"t": 1.0, "min": 0.0, "max": 0.0}])
        self.assertEqual((alpha["axis"], alpha["unit"], alpha["loop"]), ("particle", "fraction", [0.0, 1.0]))
        self.assertEqual(alpha["scalar"], {"function": 0, "at_zero": 0.0, "at_one": 1.0})
        self.assertNotIn("system_alpha", curves)  # only curves with a curve

    def test_extended_curve(self):
        extended = {"pathMotionSphereRadialVel_Console": curve([{"min": 0.0, "max": 0.05, "time": 0.0}])}
        view = P.read_particle(switch_file(ptExtendedPath_Console=[extended]))
        sphere = view["curves"]["ext_motion_sphere_radial_vel"]
        self.assertEqual((sphere["axis"], sphere["unit"], sphere["nodes"][0]["max"]), ("particle", "per_s", 3.0))


class Colour(unittest.TestCase):
    """PA3: colour bytes in the order R, G, B, A; given as 0..1 with the bytes kept."""

    def test_switch_bytes(self):
        view = P.read_particle(switch_file(pathParticleColor=curve([
            {"min": [255, 134, 117, 0], "max": [0, 51, 255, 255], "time": 0.0}])))
        colour = view["curves"]["particle_color"]
        self.assertEqual((colour["axis"], colour["unit"]), ("particle", "rgba"))
        node = colour["nodes"][0]
        self.assertEqual(node["min"], [1.0, f32(134 / 255), f32(117 / 255), 0.0])
        self.assertEqual(node["max"], [0.0, 0.2, 1.0, 1.0])
        self.assertEqual(node["stored"], {"min": [255, 134, 117, 0], "max": [0, 51, 255, 255]})


class TextureBlock(unittest.TestCase):
    """PA7: the 144-byte block read as 36 words: scroll, rotation and the flipbook."""

    def test_words(self):
        raw = block(w0=3, w1=0.5, w6=0.25, w17=0.25, w18=1 / 600, w19=-1 / 300, w21=0.25 / 60, w22=0.5 / 60,
                    w23=0.5, w24=0.001745, w26=1, w29=1, w30=2, w31=0.4, w32=0.1, w33=1, w34=3, w35=3)
        entry = {"eShaderTex": {"value": 1}, "tMatTex.snoTex": {"group": "tex", "handle": TEX},
                 "tMatTex.pTexAnimCompParams": raw}
        view = P.read_particle(switch_file(**{"tUberMaterial.ptMatTexList": [entry]}))
        tex = view["textures"][0]
        self.assertEqual((tex["slot"], tex["slot_name"], tex["texture"]), (1, E.enum_names("ShaderTex")[1],
                                                                          {"group": "tex", "handle": TEX}))
        self.assertEqual((tex["mode"], tex["mode_name"], tex["uv_scale"]), (3, "flipbook", [0.5, 0.25]))
        uv, rotation = tex["uv"], tex["rotation"]
        self.assertEqual((uv["start"], uv["random_start"], uv["clamp"]), ([0.25, 0.0], [True, True], True))
        for got, want in zip(uv["speed_per_s"] + uv["speed_random_per_s"] + [rotation["start"],
                             rotation["speed_per_s"], rotation["speed_random_per_s"]],
                             [0.1, 0.25, -0.2, 0.5, 0.5, 0.1047, 0.0]):
            self.assertAlmostEqual(got, want, places=5)
        self.assertEqual((tex["game_clock"], tex["rotate_about_centre"]), (False, False))
        frames = tex["frames"]
        self.assertEqual((frames["start"], frames["start_random"], frames["loop"], frames["frame_scale"]), (1, 3, True, True))
        self.assertAlmostEqual(frames["rate_per_s"], 24.0, places=4)  # 0.4 frames per tick
        self.assertAlmostEqual(frames["rate_random_per_s"], 6.0, places=4)
        self.assertEqual(len(tex["words"]), 36)
        self.assertEqual(tex["words"][34], 3)
        self.assertEqual(tex["block_bytes"], 144)
        self.assertNotIn("textures", view["unknown"])
        named = tex["fields"]  # PA11: the official field names, values as stored
        self.assertEqual(named["eTexAnimType"], {"value": 3, "name": "TEXANIMTYPE_FRAMEBYFRAME"})
        self.assertEqual((named["mTex"][0], named["mTex"][5], len(named["mTex"])), (0.5, 0.25, 16))
        self.assertEqual((named["flUTransInitial"], named["fPinTranslation"], named["fScaleUVsToFrame"]),
                         (0.25, 1, 1))
        self.assertAlmostEqual(named["flUTransVel"], 1 / 600, places=7)
        self.assertEqual((named["fUseObjectValueForU"], named["fUseObjectValueForV"]), (0, 0))
        frame = named["tFrameAnim"]
        self.assertEqual((frame["ePlaybackMode"], frame["dwStartFrameMin"], frame["dwStartFrameDelta"]),
                         ({"value": 2, "name": "PLAYBACKMODE_LOOP"}, 1, 3))
        self.assertAlmostEqual(frame["flFrameRateMin"], 0.4, places=6)
        self.assertEqual(named["dwAnimFlags"], {"value": 3, "names": ["TEXANIMFLAG_U_INIT_RAND",
                                                                      "TEXANIMFLAG_V_INIT_RAND"]})

    def test_big_endian_and_short_blocks(self):
        raw = bytes(block(">", w0=2, w31=0.4, w34=4))
        words = P.texture_block(raw, ">")
        self.assertEqual((words["mode"], words["frames"]["start_random"], words["words"][34]), (2, 4, 4))
        self.assertAlmostEqual(words["frames"]["rate_per_s"], 24.0, places=4)
        short = P.texture_block(bytes(12), "<")
        self.assertEqual(short, {"bytes": 12, "words": [0, 0, 0]})


class OfficialNames(unittest.TestCase):
    """PA11: official names next to the numbers: emitter, flags, facing, quads, curves."""

    def test_names(self):
        quad = {"flShrinkMinX": 0.5, "flShrinkMaxX": 1.0, "flShrinkMinY": 0.25, "flShrinkMaxY": 0.75}
        view = P.read_particle(switch_file(**{
            "tEmitterParams.eType": 4, "nFacing": {"value": 12, "name": "PARTICLE_FACING_FRISBEE"}, "dwFlags": {"value": 1 | 1 << 7 | 1 << 10, "names": [
                "PARTICLE_DEF_INFINITE_DURATION_BIT", "PARTICLE_DEF_BOTTOM_ALIGNED_BIT",
                "PARTICLE_DEF_DELETE_PARTICLE_AT_DURATION_END_BIT"]},
            "ptParticleQuadStructure": [quad],
            "tEmitterParams.pathRadius": curve([{"min": 1.0, "max": 2.0, "time": 0.0}])}))
        fields = view["fields"]
        self.assertEqual(fields["emitter"]["type_name"], "EMIT_SPHERE_SHELL")
        self.assertEqual(fields["facing"], {"value": 12, "name": "PARTICLE_FACING_FRISBEE"})
        self.assertEqual(fields["flags"]["names"][1], "PARTICLE_DEF_BOTTOM_ALIGNED_BIT")
        self.assertEqual(view["curves"]["emitter_radius"]["distribution"], "DISTRIBUTION_FUNCTION_UNIFORM")
        self.assertEqual(view["quads"], [{"min_x": 0.5, "max_x": 1.0, "min_y": 0.25, "max_y": 0.75, **quad}])
        self.assertEqual(view["curves"]["emitter_radius"]["official"], "tEmitterParams.pathRadius")

    def test_curve_names(self):
        self.assertEqual(P.OFFICIAL_CURVE_NAMES["ext_particle_alpha_aux"], "pathParticleAlphaAux")
        self.assertEqual(P.OFFICIAL_CURVE_NAMES["particle_scale"], "pathParticleScale")
        ext = [k for k in P.OFFICIAL_CURVE_NAMES if k.startswith("ext_")]
        self.assertEqual(len(ext), 12)


class Blend(unittest.TestCase):
    """PA6: the blend tokens of a shader map's name."""

    def test_names(self):
        cases = {
            "particle_additive_am4x": ("additive", 4, 1, False),
            "softparticle_additive": ("additive", 1, 1, True),
            "particle_transparent": ("alpha", 1, 1, False),
            "billboard_transparent": ("alpha", 1, 1, False),
            "particle_pma_cm2x": ("premultiplied", 1, 2, False),
            "particle_subtractive": ("subtractive", 1, 1, False),
            "particle_distortion": ("distortion", 1, 1, False),
            "particle_blendAdd_alphaMult2x": ("additive", 2, 1, False),
            "particle_additive2x": ("additive", 1, 1, False),
            "billboard_soulHarvest_subtract": ("subtractive", 1, 1, False),
            "particle_something_new": ("unknown", 1, 1, False),
        }
        for name, (blend, am, cm, soft) in cases.items():
            tokens = P.blend_tokens(name)
            self.assertEqual((tokens["blend"], tokens["alpha_multiplier"], tokens["colour_multiplier"],
                              tokens["soft"]), (blend, am, cm, soft), name)
        self.assertTrue(P.blend_tokens("particle_lit_alphaTest_noFog")["lit"])
        self.assertTrue(P.blend_tokens("particle_lit_alphaTest_noFog")["alpha_test"])
        self.assertFalse(P.blend_tokens("particle_lit_alphaTest_noFog")["fog"])
        self.assertFalse(P.blend_tokens("actor_additive_unlit")["lit"])  # "unlit" is not "lit"
        self.assertEqual(P.blend_tokens(None)["blend"], "unknown")

    def test_name_from_the_index_names(self):
        data = switch_file()
        view = P.read_particle(data, names={(SHM_GROUP, SHM): "particle_additive_am4x"})
        material = view["material"]
        self.assertEqual(material["shader_map"], {"group": "shm", "handle": SHM})
        self.assertEqual((material["shader_map_name"], material["blend"], material["alpha_multiplier"]),
                         ("particle_additive_am4x", "additive", 4))
        bare = P.read_particle(data)["material"]
        self.assertEqual((bare["shader_map_name"], bare["blend"]), (None, "unknown"))


class Ps3(unittest.TestCase):
    """PA8: PS3 nodes from their words (min, max, time); the shader map from the unnamed word 0x30."""

    def document(self):
        return {"build": "ps3", "group": "prt", "header": {"handle": PRT}, "record": {
            "tSystemDuration": 120, "unnamed": {"0x0030": SHM},
            "pathParticleDuration": curve([ps3_node(30, 90, 0)]),
            "pathSystemSpawnRate": curve([ps3_node(word(0.5), word(1.0), 0),
                                          ps3_node(word(0.25), word(0.75), word(1.0))]),
            "pathParticleColor": curve([ps3_node(0xFF867500, 0x00FF00FF, 0)]),
            "pathMotionCartesianVel": curve([ps3_node(0, 0, word(0.1), 0, 0, word(0.2), word(0.5))]),
            "slot@238": [{"unnamed": {"0x0000": 1, "0x0008": word(1.0)},
                          "slot@20": list(struct.pack(">3f", -0.5, 0.5, 0.0))}],
        }}

    def test_nodes_and_shader_map(self):
        data = E.create(self.document(), "prt")
        view = P.read_particle(data, None, {(SHM_GROUP, SHM): "billboard_transparent"})
        self.assertEqual(view["build"], "ps3")
        curves = view["curves"]
        self.assertEqual(curves["particle_duration"]["nodes"],
                         [{"t": 0.0, "min": 0.5, "max": 1.5, "stored": {"min": 30, "max": 90}}])
        self.assertEqual([(n["t"], n["min"], n["max"]) for n in curves["system_spawn_rate"]["nodes"]],
                         [(0.0, 30.0, 60.0), (1.0, 15.0, 45.0)])
        colour = curves["particle_color"]["nodes"][0]
        self.assertEqual(colour["stored"], {"min": [255, 134, 117, 0], "max": [0, 255, 0, 255]})
        vel = curves["motion_cartesian_vel"]["nodes"][0]
        self.assertEqual((vel["t"], vel["min"], vel["max"]), (0.5, [0.0, 0.0, 6.0], [0.0, 0.0, 12.0]))
        self.assertEqual(curves["ext_orientation_velocity"]["nodes"][0]["min"], -30.0)
        material = view["material"]
        self.assertEqual((material["shader_map"], material["blend"]), ({"group": "shm", "handle": SHM}, "alpha"))
        self.assertIn({"path": "material.shader_map", "group": "shm", "handle": SHM}, view["links"])
        self.assertNotIn("0x0030", view["unknown"].get("unnamed", {}))

    def test_material_words(self):
        document = self.document()
        document["record"]["unnamed"].update({
            "0x0034": 0xFFFFFFFF, "0x0038": word(1.0), "0x003C": 0x80FF0000, "0x0040": word(0.5),
            "0x0044": 0x000000FF, "0x0048": word(1.0), "0x004C": 0, "0x0050": word(1.0), "0x0054": word(2.0)})
        view = P.read_particle(E.create(document, "prt"))
        mat = view["material"]["mat"]
        self.assertEqual(mat["ambient"], [1.0, 1.0, 1.0, 1.0])
        self.assertEqual([round(v, 6) for v in mat["diffuse"]], [round(128 / 255 * 0.5, 6), 0.5, 0.0, 0.0])
        self.assertEqual(mat["specular"], [0.0, 0.0, 0.0, 1.0])
        self.assertEqual((mat["emissive"], mat["power"]), ([0.0, 0.0, 0.0, 0.0], 2.0))
        self.assertNotIn("ps3_material_words", view["unknown"])

    def test_no_shader_map(self):
        document = self.document()
        document["record"]["unnamed"] = {"0x0030": 0xFFFFFFFF}
        view = P.read_particle(E.create(document, "prt"))
        self.assertIsNone(view["material"]["shader_map"])
        self.assertEqual(view["links"], [])

    def test_node_words(self):
        self.assertEqual(P._ps3_node([word(0.5), word(1.0), word(0.25)], "float", ">"),
                         {"min": 0.5, "max": 1.0, "time": 0.25})
        self.assertEqual(P._ps3_node([0xFF000080, 0x01020304, 0], "colour", ">")["max"], [1, 2, 3, 4])
        with self.assertRaises(FormatError):  # a vector node has 7 words
            P._ps3_node([0, 0, 0], "vector", ">")


class Plain(unittest.TestCase):
    """A file with no curves and no textures; a file that is not a particle file."""

    def test_empty(self):
        data = E.create({"build": "switch", "group": "prt", "header": {"handle": PRT}, "record": {}}, "prt")
        view = P.read_particle(data)
        self.assertEqual((view["curves"], view["textures"], view["quads"], view["links"], view["events"]),
                         ({}, [], [], [], []))
        self.assertEqual(view["fields"]["emitter"], {"type": 0, "type_name": "EMIT_UNDEFINED", "sub_object_hash": 0,
                                                    "shapes": []})
        self.assertIsNone(view["material"]["shader_map"])
        self.assertEqual(view["fields"]["duration_s"], 0.0)
        self.assertFalse(view["fields"]["infinite"])
        json.dumps(view, allow_nan=False)

    def test_links_and_unknown_kind(self):
        view = P.read_particle(switch_file(eType=7, snoActor={"group": "acr", "handle": ACTOR},
                                           **{"tEmitterParams.pathRadius": curve([{"min": 1.0, "max": 2.0,
                                                                                   "time": 0.0}])}))
        self.assertEqual((view["kind"], view["kind_name"]), (7, None))
        self.assertNotIn("kind", view["unknown"])  # PA10.6: a plain integer the engine handles
        self.assertEqual(P.read_particle(switch_file(eType=11))["unknown"]["kind"], 11)
        self.assertEqual(view["fields"]["actor"], {"group": "acr", "handle": ACTOR})
        self.assertEqual(view["fields"]["emitter"]["shapes"], ["radius"])
        self.assertEqual(view["curves"]["emitter_radius"]["axis"], "system")
        self.assertEqual(view["links"], [{"path": "material.shader_map", "group": "shm", "handle": SHM},
                                         {"path": "fields.actor", "group": "acr", "handle": ACTOR}])

    def test_not_a_particle_file(self):
        with self.assertRaises(FormatError):
            P.read_particle(b"\0" * 8)


class Layouts(unittest.TestCase):
    """PA9: ``layouts.tsv`` rows for the record ``particle``."""

    def test_rows(self):
        for build, size in (("switch", 704), ("ps3", 728)):
            layout = R.layout(build, "particle")
            self.assertEqual(layout.size, size)
            names = {f.name: f for f in layout.fields}
            for name in ("kind", "flags", "duration_s", "shader_map", "textures", "system_spawn_rate",
                         "particle_color", "facing", "events"):
                self.assertIn(name, names, (build, name))
            self.assertEqual(names["system_spawn_rate"].type, "pair:curve")
            self.assertIn("per second", names["system_spawn_rate"].meaning)
        self.assertEqual(R.layout("ps3", "particle").fields[[f.name for f in R.layout("ps3", "particle").fields]
                                                            .index("shader_map")].offset, 0x30)


class Export(unittest.TestCase):
    """PA9: the export writes ``data/particle/<handle>.json`` beside the generic JSON."""

    def test_export(self):
        entry = {"eShaderTex": {"value": 1}, "tMatTex.snoTex": {"group": "tex", "handle": TEX},
                 "tMatTex.pTexAnimCompParams": block(w0=3, w34=3)}
        data = switch_file(pathParticleAlpha=curve([{"min": 1.0, "max": 1.0, "time": 0.0}]),
                           **{"tUberMaterial.ptMatTexList": [entry]})
        toc = IW.write_core_toc([TocEntry(group_by_extension("prt").id, PRT, "Flames"),
                                 TocEntry(SHM_GROUP, SHM, "particle_additive_am4x")], "switch")
        root = F.temp_root(self)
        game = F.write_game(root / "game", {"Common": {F.name_of("prt", "Flames"): data, "CoreTOC.dat": toc}})
        result = X.export_game(game, root / "out", created="X", groups=["prt"])
        self.assertEqual(result.exit_code, 0, result.message)
        generic = json.loads((root / "out" / f"data/prt/{PRT}.json").read_text(encoding="utf-8"))
        self.assertEqual(generic, json.loads(X.dumps(E.decode(data, "prt", "switch"))))  # unchanged
        view = json.loads((root / "out" / f"data/particle/{PRT}.json").read_text(encoding="utf-8"))
        self.assertEqual(view, json.loads(X.dumps(P.read_particle(data, "switch", {(SHM_GROUP, SHM):
                                                                                   "particle_additive_am4x"}))))
        self.assertEqual(view["links"], [{"path": "material.shader_map", "group": "shm", "handle": SHM},
                                         {"path": "textures[0].texture", "group": "tex", "handle": TEX}])
        self.assertEqual((view["material"]["shader_map_name"], view["material"]["blend"]),
                         ("particle_additive_am4x", "additive"))
        self.assertEqual(view["textures"][0]["frames"]["start_random"], 3)
        paths = {e["path"] for e in result.manifest["entries"] if e["group"] == "prt"}
        self.assertEqual(paths, {f"data/prt/{PRT}.json", f"data/particle/{PRT}.json"})

    def test_other_groups_have_no_view(self):
        toc = IW.write_core_toc([TocEntry(group_by_extension("prt").id, PRT, "Flames")], "switch")
        root = F.temp_root(self)
        game = F.write_game(root / "game", {"Common": {F.name_of("prt", "Flames"): switch_file(),
                                                       "CoreTOC.dat": toc}})
        result = X.export_game(game, root / "out", created="X", groups=["vib"])
        self.assertEqual(result.exit_code, 0, result.message)
        self.assertFalse((root / "out" / "data" / "particle").exists())


if __name__ == "__main__":
    unittest.main()
