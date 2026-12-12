"""Stage 39: effect groups (``.efg``), lights (``.lit``), weather (``.wth``) and ropes (``.rop``) as views, on all three
builds, and each written back from its view alone. Every file is synthetic (built from a generic JSON by
``effects.create``); exports go to a temporary folder outside any git working tree."""

import _libpath  # noqa: F401  (python -I: the library folder on sys.path)
import json
import math
import shutil
import struct
import unittest

import export_fixture as F
from d3sno import apply as AP
from d3sno import archive as A
from d3sno import effect_group as G
from d3sno import effects as E
from d3sno import export as X
from d3sno import index_write as IW
from d3sno import light as LI
from d3sno import rope as R
from d3sno import weather as W
from d3sno.app_parts import name_hash
from d3sno.binary import FormatError
from d3sno.index import TocEntry
from d3sno.sno import group_by_extension

EFG, LIT, WTH, ROP = 9901, 9902, 9903, 9904
BUILDS = ("switch", "x360", "ps3")
ORDERS = {"switch": "<", "ps3": ">", "x360": ">"}
P = "tMsgTriggeredEvents.tTriggerEvent."
HEAD = name_hash("hp_head")


def through_json(view: dict) -> dict:
    return json.loads(X.dumps(view))


def curve(nodes, loop=(0.0, 1.0)) -> dict:
    return {"loop": list(loop), "distribution": {"value": 0}, "scalar": {"function": {"value": 0}, "at_zero": 0.0,
                                                                        "at_one": 1.0},
            "nodes": [{"min": a, "max": b, "time": t} for a, b, t in nodes]}


def efg_file(build="switch") -> bytes:
    item = {"dwWeight": 100, "tMsgTriggeredEvents.dwMsgKey": 5000, P + "eType": {"value": 25},
            P + "eAttachmentType": 1, P + "snoname": 27, "unnamed": {"0x003C": 87677, "0x0010": 255},
            P + "tConditions.dwDelayMin": 30, P + "tConditions.flImpulseMin": 0.5,
            P + "tHardpointLinks[0].tHash.dwHash": HEAD - (1 << 32) if HEAD >= 1 << 31 else HEAD,
            P + "rgbaColorAdd": [255, 0, 51, 255], P + "dwSpawnedActorLife": 600,
            P + "dwTriggerFlags": {"value": 3}}
    other = {"dwWeight": 50, P + "eType": {"value": 13}, P + "snoname": -1, "unnamed": {"0x003C": 0xFFFFFFFF}}
    document = {"build": build, "group": "efg", "header": {"handle": EFG},
                "record": {"nEffectWeightMethod": {"value": 0}, "snoPower": {"group": "pow", "handle": 1234},
                           "ptEffects": [item, other]}}
    return E.create(document, "efg", build)


def lit_file(build="switch") -> bytes:
    hotspot = curve([(math.pi / 4, math.pi / 4, 0.0)])
    record = {"eType": {"value": 2}, "nSystemDuration": 120, "dwFlags": {"value": 1},
              "tStateA.pathHotspot": hotspot, "tStateA.pathFalloff": json.loads(json.dumps(hotspot)),
              "tStateA.pathColor": curve([([255, 128, 0, 255], [255, 128, 0, 255], 0.0),
                                          ([0, 0, 0, 255], [0, 0, 0, 255], 1.0)]),
              "tStateA.pathRadius": curve([(10.0, 12.0, 0.0)])}
    document = {"build": build, "group": "lit", "header": {"handle": LIT}, "record": record,
                "shared": [["record.tStateA.pathFalloff.nodes", "record.tStateA.pathHotspot.nodes"]]}
    return E.create(document, "lit", build)


def wth_file(build="switch") -> bytes:
    record = {"dwWindDuration": 300, "pathWind": curve([([0.5, 0.0, 0.0], [1.0, 0.0, 0.0], 0.0)]),
              "snoWeatherParticle": {"group": "prt", "handle": 77}, "tParamsNotRaining.flSunAltitude": 45.0,
              "tParamsNotRaining.flSunAzimuth": 180.0, "tParamsNotRaining.rgbaFogColor": [51, 102, 153, 255]}
    if build != "ps3":
        record["arRandomWeatherSNOs"] = [WTH + 1, WTH + 2]
    return E.create({"build": build, "group": "wth", "header": {"handle": WTH}, "record": record}, "wth", build)


def rop_file(build="switch") -> bytes:
    event = {"dwMsgKey": 4000, "tTriggerEvent.eType": {"value": 0}, "tTriggerEvent.eAttachmentType": 3,
             "tTriggerEvent.snoname": 40, "unnamed": {"0x0034": 555}}
    record = {"dwRopeFlags": {"value": 0x94}, "nWidth": 4, "flMass": 1.0, "tSystemDuration": 18,
              "pathAlpha": curve([(1.0, 1.0, 0.0), (0.0, 0.0, 1.0)]),
              "pathJitterRate": curve([(0.1, 0.2, 0.0)]),
              "tUberMaterial.ptMatTexList": [{"eShaderTex": {"value": 1}}], "ptMsgTriggeredEvents": [event]}
    if build == "ps3":
        # the material words the PS3 table leaves unnamed: shader map, diffuse bytes and intensity, power
        record["unnamed"] = {"0x0030": 34706, "0x003C": 0xFF800040, "0x0040": 0x40000000, "0x0054": 0x3F800000}
        record["tUberMaterial.ptMatTexList"][0]["unnamed"] = {"0x0014": 47564}
    else:
        record.update({"tUberMaterial.snoShaderMap": {"group": "shm", "handle": 34706},
                       "tUberMaterial.mat.rgbavalDiffuse.r": 2.0, "tUberMaterial.mat.flPower": 1.0})
        record["tUberMaterial.ptMatTexList"][0]["tMatTex.snoTex"] = {"group": "tex", "handle": 47564}
    return E.create({"build": build, "group": "rop", "header": {"handle": ROP}, "record": record}, "rop", build)


VIEWS = {"efg": (efg_file, G.read_effect_group, G.write_effect_group),
         "lit": (lit_file, LI.read_light, LI.write_light),
         "wth": (wth_file, W.read_weather, W.write_weather),
         "rop": (rop_file, R.read_rope, R.write_rope)}


class RoundTrip(unittest.TestCase):
    def test_every_view_on_every_build(self):
        for ext, (make, read, write) in VIEWS.items():
            for build in BUILDS:
                with self.subTest(ext=ext, build=build):
                    data = make(build)
                    view = through_json(read(data, build))
                    self.assertEqual(view["build"], build)
                    self.assertEqual(write(view), data)

    def test_wrong_format_is_refused(self):
        view = through_json(G.read_effect_group(efg_file()))
        view["format"] = "d3sno-light"
        with self.assertRaises(FormatError):
            G.write_effect_group(view)


class EffectGroup(unittest.TestCase):
    def test_items_events_and_attach_points(self):
        names = {(27, 87677): "Dust", (29, 1234): "Smash"}
        for build in BUILDS:
            data = efg_file(build)
            view = G.read_effect_group(data, build, names)
            self.assertEqual(view["weight_method"]["name"], "EFFECT_WEIGHT_PICK_ONE")
            self.assertEqual(view["power"]["path"], "Power\\Smash.pow")
            first, second = view["items"]
            event = first["event"]
            self.assertEqual((first["weight"], first["msg_key"]), (100, 5000))
            self.assertEqual(event["type"]["name"], "TRIGGEREDEVENTTYPE_SPAWN_OBJECT")
            self.assertEqual(event["starts"], {"group": "prt", "handle": 87677, "path": "Particle\\Dust.prt"})
            self.assertEqual(event["attach_points"][0]["hardpoint"]["name"], "hp_head")
            self.assertEqual(event["attach_points"][1]["hardpoint"], {"hash": 0, "name": None})
            self.assertEqual(event["conditions"]["delay"]["min"], {"ticks": 30, "s": 0.5})
            self.assertEqual(event["conditions"]["impulse"]["min"], {"per_tick": 0.5, "per_s": 30.0})
            self.assertEqual(event["spawned_actor_life"]["s"], 10.0)
            self.assertEqual(event["hit_flash"]["add"]["colour"]["rgba"], [1.0, 0.0, 0.2, 1.0])
            self.assertEqual(event["trigger_flags"]["names"], ["TRIGGERFLAG_DELETE_ON_ANIMATION_END_BIT",
                                                               "TRIGGERFLAG_DELETE_ON_OWNER_DEATH_BIT"])
            self.assertEqual(first["raw"], {"unnamed": {"0x0010": 255}})
            self.assertIsNone(second["event"]["starts"])
            # the handle of the file started is the word after snoname: item + 0x3C, items from the pair at 0x20
            order = ORDERS[build]
            offset, _ = struct.unpack_from(order + "II", data, 0x20)
            self.assertEqual(struct.unpack_from(order + "iI", data, 0x10 + offset + 0x38), (27, 87677))

    def test_edit(self):
        view = through_json(G.read_effect_group(efg_file("ps3"), "ps3"))
        event = view["items"][0]["event"]
        event["starts"] = {"group": "efg", "handle": 4242, "path": "EffectGroup\\Other.efg"}
        event["conditions"]["delay"]["min"]["ticks"] = 90
        event["attach_points"][1]["hardpoint"]["hash"] = HEAD
        view["items"].append(json.loads(json.dumps(view["items"][1])))
        again = G.read_effect_group(G.write_effect_group(view), "ps3")
        event = again["items"][0]["event"]
        self.assertEqual(event["starts"], {"group": "efg", "handle": 4242})
        self.assertEqual(event["conditions"]["delay"]["min"]["s"], 1.5)
        self.assertEqual(event["attach_points"][1]["hardpoint"]["name"], "hp_head")
        self.assertEqual(len(again["items"]), 3)


class Light(unittest.TestCase):
    def test_curves_units_and_shared_nodes(self):
        for build in BUILDS:
            view = LI.read_light(lit_file(build), build)
            state = view["states"]["a"]
            self.assertEqual(view["type"]["name"], "LIGHTTYPE_SPOTLIGHT")
            self.assertEqual(view["duration"], {"ticks": 120, "s": 2.0})
            self.assertEqual((state["hotspot"]["axis"], state["hotspot"]["of"]), ("life", "duration"))
            self.assertAlmostEqual(state["hotspot"]["nodes"][0]["min"]["deg"], 45.0, places=4)
            self.assertEqual(state["colour"]["nodes"][0]["max"]["rgba"], [1.0, 0.501961, 0.0, 1.0])
            self.assertEqual([n["t"] for n in state["colour"]["nodes"]], [0.0, 1.0])
            self.assertEqual(state["radius"]["nodes"][0]["max"], 12.0)
            self.assertIn(["states.a.falloff.nodes", "states.a.hotspot.nodes"], view["layout"]["shared"])

    def test_edited_shared_curve_is_stored_on_its_own(self):
        data = lit_file("switch")
        view = through_json(LI.read_light(data, "switch"))
        view["states"]["a"]["falloff"]["nodes"][0]["min"]["rad"] = 1.0
        written = LI.write_light(view)
        self.assertGreater(len(written), len(data))
        again = LI.read_light(written, "switch")
        self.assertEqual(again["states"]["a"]["falloff"]["nodes"][0]["min"]["rad"], 1.0)
        self.assertNotIn(["states.a.falloff.nodes", "states.a.hotspot.nodes"], again.get("layout", {}).get("shared", []))


class Weather(unittest.TestCase):
    def test_wind_sun_and_links(self):
        for build in BUILDS:
            view = W.read_weather(wth_file(build), build, {(27, 77): "Rain"})
            self.assertEqual(view["wind"]["duration"]["s"], 5.0)
            node = view["wind"]["world"]["nodes"][0]
            self.assertEqual(node["max"], {"per_tick": [1.0, 0.0, 0.0], "per_s": [60.0, 0.0, 0.0]})
            self.assertEqual(view["particles"]["weather"]["path"], "Particle\\Rain.prt")
            sun = view["not_raining"]["sun"]
            self.assertEqual(sun["altitude"]["deg"], 45.0)
            self.assertAlmostEqual(sun["azimuth"]["rad"], math.pi, places=5)
            self.assertEqual(view["not_raining"]["fog_colour"]["bytes"], [51, 102, 153, 255])
            if build != "ps3":
                self.assertEqual(view["random_weathers"], [{"group": "wth", "handle": WTH + 1},
                                                           {"group": "wth", "handle": WTH + 2}])

    def test_edit_sun_in_degrees(self):
        view = through_json(W.read_weather(wth_file("x360"), "x360"))
        view["not_raining"]["sun"]["azimuth"]["deg"] = 90.0
        again = W.read_weather(W.write_weather(view), "x360")
        self.assertEqual(again["not_raining"]["sun"]["azimuth"]["deg"], 90.0)


class Rope(unittest.TestCase):
    def test_material_curves_and_events(self):
        for build in BUILDS:
            view = R.read_rope(rop_file(build), build)
            self.assertEqual(view["flags"]["names"], ["ROPEDEF_DELETE_AT_ANIMATION_END_BIT",
                                                      "ROPEDEF_TEXTURE_REPEAT_COUNT_IS_PER_FOOT",
                                                      "ROPEDEF_SCALE_JITTER_BY_ROPE_LENGTH_BIT"])
            self.assertEqual(view["mass"]["start"], {"stored": 1.0, "authored_weight": 32.2})
            self.assertEqual(view["duration"]["min"]["ticks"], 18)
            self.assertEqual(view["curves"]["alpha"]["over_time"]["axis"], "life")
            self.assertEqual(view["curves"]["jitter"]["rate"]["nodes"][0]["max"], {"per_tick": 0.2, "per_s": 12.0})
            material = view["material"]
            self.assertEqual(material["shader_map"], {"group": "shm", "handle": 34706})
            self.assertEqual(material["textures"][0]["texture"], {"group": "tex", "handle": 47564})
            self.assertEqual(material["textures"][0]["slot"]["name"], "SHADERTEX_DIFFUSE")
            self.assertEqual(material["colours"]["diffuse"]["rgba"][0], 2.0)
            self.assertEqual(material["power"], 1.0)
            event = view["events"][0]
            self.assertEqual((event["msg_key"], event["event"]["attachment_type"]), (4000, 3))
            self.assertEqual(event["event"]["starts"], {"group": "snd", "handle": 555})

    def test_ps3_material_bytes_and_intensity(self):
        view = through_json(R.read_rope(rop_file("ps3"), "ps3"))
        diffuse = view["material"]["colours"]["diffuse"]
        self.assertEqual(diffuse["stored"], {"bytes": [255, 128, 0, 64], "intensity": 2.0})
        self.assertAlmostEqual(diffuse["rgba"][1], 128 / 255 * 2, places=5)
        diffuse["stored"]["bytes"] = [0, 0, 255, 255]
        again = R.read_rope(R.write_rope(view), "ps3")
        self.assertEqual(again["material"]["colours"]["diffuse"]["rgba"], [0.0, 0.0, 2.0, 1.0])


def _game(root, files):
    toc = IW.write_core_toc([TocEntry(group_by_extension(ext).id, handle, f"Fx{ext}")
                             for ext, handle in (("efg", EFG), ("lit", LIT), ("wth", WTH), ("rop", ROP))], "switch")
    names = {ext: F.name_of(ext, f"Fx{ext}") for ext in files}
    return F.write_game(root / "game", {"Common": {**{names[e]: d for e, d in files.items()}, "CoreTOC.dat": toc}}), names


class Export(unittest.TestCase):
    FOLDERS = {"efg": "effect_group", "lit": "light", "wth": "weather", "rop": "rope"}
    HANDLES = {"efg": EFG, "lit": LIT, "wth": WTH, "rop": ROP}

    def test_views_beside_the_generic_json(self):
        files = {ext: make("switch") for ext, (make, _, _) in VIEWS.items()}
        root = F.temp_root(self)
        game, _ = _game(root, files)
        result = X.export_game(game, root / "out", created="X", groups=list(VIEWS))
        self.assertEqual(result.exit_code, 0, result.message)
        index = {(group_by_extension(e).id, h): f"Fx{e}" for e, h in self.HANDLES.items()}
        for ext, (_, read, _) in VIEWS.items():
            handle, folder = self.HANDLES[ext], self.FOLDERS[ext]
            text = (root / "out" / f"data/{folder}/{handle}.json").read_text(encoding="utf-8")
            self.assertEqual(json.loads(text), through_json(read(files[ext], "switch", index)))
            self.assertTrue((root / "out" / f"data/{ext}/{handle}.json").is_file())
        paths = {e["path"] for e in result.manifest["entries"] if e["group"] in VIEWS}
        self.assertEqual(paths, {p for ext in VIEWS for p in (f"data/{ext}/{self.HANDLES[ext]}.json",
                                                              f"data/{self.FOLDERS[ext]}/{self.HANDLES[ext]}.json")})

    def test_apply_writes_edited_views_back(self):
        files = {"efg": efg_file("switch"), "wth": wth_file("switch")}
        root = F.temp_root(self)
        game, names = _game(root, files)
        self.assertEqual(X.export_game(game, root / "export", created="X", groups=["efg", "wth"]).exit_code, 0)
        shutil.copytree(root / "export", root / "edit")
        path = root / "edit" / f"data/effect_group/{EFG}.json"
        view = json.loads(path.read_text(encoding="utf-8"))
        view["items"][0]["event"]["conditions"]["delay"]["min"]["ticks"] = 45
        path.write_text(json.dumps(view), encoding="utf-8")
        result = AP.apply_export(game, root / "edit", root / "out")
        self.assertEqual(result.exit_code, 0, result.message)
        rows = {r["path"]: r for r in result.report["changed"]}
        self.assertEqual(rows[f"data/effect_group/{EFG}.json"]["fields"],
                         [{"path": "items/0/event/conditions/delay/min/ticks"}])
        self.assertNotIn(f"data/weather/{WTH}.json", rows)
        cpk = A.read_archive((root / "out" / "Common.cpk").read_bytes())
        written = cpk.read_file(cpk.find(names["efg"]), 0)
        self.assertEqual(G.read_effect_group(written, "switch")["items"][0]["event"]["conditions"]["delay"]["min"],
                         {"ticks": 45, "s": 0.75})


if __name__ == "__main__":
    unittest.main()
