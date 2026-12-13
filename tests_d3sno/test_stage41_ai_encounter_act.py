"""Stage 41: AI behaviours and states (``.aib``, ``.ais``), adventures (``.adv``), quest ranges (``.qsr``), boss
encounters (``.bos``), encounters (``.enc``), acts (``.act``) and accolades (``.aco``) as views on all three builds,
each written back from its view alone, in the export and in ``apply``. Every file is synthetic, laid out here by
hand from the offsets the module docstrings give; exports go to a temporary folder outside any git working tree."""

import _libpath  # noqa: F401  (python -I: the library folder on sys.path)
import json
import math
import shutil
import struct
import unittest

import export_fixture as F
from d3sno import act as ACT
from d3sno import ai as AI
from d3sno import apply as AP
from d3sno import archive as A
from d3sno import effects as E
from d3sno import encounter as ENC
from d3sno import export as X
from d3sno import index_write as IW
from d3sno import record_view as RV
from d3sno.binary import FormatError
from d3sno.index import TocEntry
from d3sno.sno import expected_version, group_by_extension

BUILDS = ("switch", "x360", "ps3")
ORDERS = {"switch": "<", "x360": ">", "ps3": ">"}
ALIGN = {"switch": 8, "x360": 8, "ps3": 4}
TOP = {  # record sizes of the top records
    "aib": {"switch": 48, "x360": 48, "ps3": 44}, "ais": {"switch": 64, "x360": 64, "ps3": 64},
    "adv": {"switch": 36, "x360": 36, "ps3": 36}, "qsr": {"switch": 32, "x360": 32, "ps3": 28},
    "bos": {"switch": 104, "x360": 104, "ps3": 88}, "enc": {"switch": 32, "x360": 32, "ps3": 32},
    "act": {"switch": 4192, "x360": 4200, "ps3": 1040}, "aco": {"switch": 16, "x360": 16, "ps3": 16},
}
HANDLE = 4100
NAMES = {(1, 501): "Zombie_A", (1, 502): "Skeleton_B", (1, 500): "Spawner_Symbol", (4, 6975): "MonsterWander",
         (29, 30592): "Weapon_Melee_Instant", (31, 87700): "FirstQuest", (48, 71150): "Town"}


def sno_file(build: str, ext: str, top: bytearray, arrays=()) -> bytes:
    """A file as the game lays it out: header, top record, then each array (``(pair offset, bytes)``) aligned."""
    o = ORDERS[build]
    out = bytearray(struct.pack(o + "4I", 0xDEADBEEF, expected_version(ext, build), 1, 0x1234))
    struct.pack_into(o + "i", top, 0, HANDLE)
    out += top
    for pair_at, data in arrays:
        if not data:
            continue
        while (len(out) - 0x10) % ALIGN[build]:
            out.append(0)
        struct.pack_into(o + "II", out, 0x10 + pair_at, len(out) - 0x10, len(data))
        out += data
    return bytes(out)


def through_json(view: dict) -> dict:
    return json.loads(X.dumps(view))


def round_trip(case, read, write, data: bytes, build: str, names=None) -> dict:
    view = through_json(read(data, build, names))
    case.assertEqual(write(view), data, build)
    return view


# --- builders --------------------------------------------------------------------------------------------------

def aib_file(build="switch", states=(6975, -1, 6972, -1, -1, -1, -1, 6976)):
    top = bytearray(TOP["aib"][build])
    struct.pack_into(ORDERS[build] + "8i", top, 0x0C, *states)
    return sno_file(build, "aib", top)


def condition(build, kind=-1, target=-1, params=(0.0, 0.0, 0.0, 0.0), power=-1, ps3_word=0):
    o = ORDERS[build]
    if build == "ps3":
        return struct.pack(o + "iii4f", kind, target, ps3_word, *params)
    return struct.pack(o + "ii4fi", kind, target, *params, power)


def ai_entry(build, priority=2, weight=100, cool_up=(60, 30), cool_down=(600000, 120), conditions=(),
             power=30592, movement=-1, target_type=17, cool_down_type=-1, state_switch=2):
    o = ORDERS[build]
    count = 3 if build == "ps3" else 5
    conds = list(conditions) + [condition(build)] * (count - len(conditions))
    head = struct.pack(o + "iiii", priority, cool_up[0], cool_up[1], weight)
    tail = struct.pack(o + "iiiiiii", power, movement, target_type, cool_down[0], cool_down[1], cool_down_type,
                       state_switch)
    return head + b"".join(conds) + tail


def ais_file(build="switch", first=None, second=()):
    first = [ai_entry(build)] if first is None else first
    top = bytearray(64)
    o = ORDERS[build]
    struct.pack_into(o + "i", top, 0x10, len(first))
    struct.pack_into(o + "i", top, 0x28, len(second))
    return sno_file(build, "ais", top, [(0x20, b"".join(first)), (0x38, b"".join(second))])


def enc_file(build="switch", options=((501, 70, 10, -1), (502, 30, 1, 440046)), ps3_word=0):
    o = ORDERS[build]
    top = bytearray(32)
    struct.pack_into(o + "i", top, 0x0C, 500)
    rows = b""
    for actor, weight, team, cond in options:
        rows += struct.pack(o + "iii", actor, weight, team)
        if build == "switch":
            rows += struct.pack(o + "i", cond)
        elif build == "ps3":
            rows += struct.pack(o + "i", ps3_word)
    return sno_file(build, "enc", top, [(0x18, rows)])


def bos_file(build="switch"):
    o = ORDERS[build]
    top = bytearray(TOP["bos"][build])
    struct.pack_into(o + "5I4i", top, 0x0C, 0x69D12C7F, 0x39CC489C, 0xCCB7D63D, 0x7212D85C, 0, 1, 0, 1, 0)
    at = 0x30
    if build != "ps3":
        struct.pack_into(o + "ii", top, 0x30, 0, 1)
        at = 0x38
    struct.pack_into(o + "if8i", top, at, 191, 3.0, 80744, 71150, -1, -1, -1, 157943, -1, -1)
    if build != "ps3":
        struct.pack_into(o + "ii", top, 0x60, 19947, 501)
    return sno_file(build, "bos", top)


def adv_file(build="switch"):
    top = bytearray(36)
    struct.pack_into(ORDERS[build] + "if3fi", top, 0x0C, 500, 40.0, -math.pi / 4, math.pi / 4, math.pi / 2, 106020)
    return sno_file(build, "adv", top)


def qsr_file(build="switch", ranges=((87700, 35, -1, -3),)):
    o = ORDERS[build]
    top = bytearray(TOP["qsr"][build])
    if build == "ps3":
        struct.pack_into(o + "4i", top, 0x0C, *ranges[0])
        return sno_file(build, "qsr", top)
    struct.pack_into(o + "i", top, 0x0C, len(ranges))
    return sno_file(build, "qsr", top, [(0x18, b"".join(struct.pack(o + "4i", *r) for r in ranges))])


def waypoint(build, world=71150, area=19947, buttons=(11, 12, 13), quest_range=78918, label=484023336,
             flags=1, place=(665, 465), ps3_words=(0, 0)):
    o = ORDERS[build]
    if build == "ps3":
        return struct.pack(o + "ii3I2iiI", world, area, *buttons, *ps3_words, quest_range, label)
    return struct.pack(o + "Iii3IiIii", flags, world, area, *buttons, quest_range, label, *place)


def empty_waypoint(build):
    if build == "ps3":
        return waypoint(build, -1, -1, (0, 0, 0), -1, 0xFFFFFFFF)
    return waypoint(build, -1, -1, (0, 0, 0), -1, 0xFFFFFFFF, 1, (0, 0))


def act_file(build="switch", waypoints=None, quests=(87700, 72095), finder=391036):
    o = ORDERS[build]
    top = bytearray(TOP["act"][build])
    size, slots = (36, 25) if build == "ps3" else (40, 100)
    rows = waypoints if waypoints is not None else [waypoint(build), waypoint(build, flags=2, area=332339)]
    for k in range(slots):
        top[0x20 + size * k:0x20 + size * (k + 1)] = rows[k] if k < len(rows) else empty_waypoint(build)
    default = 0x3A4 if build == "ps3" else 0xFC0
    struct.pack_into(o + "iii", top, default, 71150, 0, -1)
    step = 16 if build == "ps3" else 24
    for n in range(6):
        at = default + 12 + step * n
        if build == "ps3":
            struct.pack_into(o + "4i", top, at, -1, 0, -1, -1)
        else:
            struct.pack_into(o + "6i", top, at, -1, 0, -1, -1, -1, 0)
    if build == "ps3":
        struct.pack_into(o + "4i", top, default + 12, 71150, 24, -1, 80744)
    else:
        struct.pack_into(o + "6i", top, default + 12, 71150, 24, 202446, 80744, -1, 1)
    if build == "x360":
        struct.pack_into(o + "i", top, 0x105C, finder)
    return sno_file(build, "act", top, [(0x0C, b"".join(struct.pack(o + "i", q) for q in quests))])


def aco_file(build="switch", icon=0):
    top = bytearray(16)
    struct.pack_into(ORDERS[build] + "I", top, 0x0C, icon)
    return sno_file(build, "aco", top)


# --- tests -----------------------------------------------------------------------------------------------------

class Behavior(unittest.TestCase):
    def test_states_by_name(self):
        for build in BUILDS:
            view = AI.read_ai_behavior(aib_file(build), build, NAMES)
            self.assertEqual((view["format"], view["build"], view["handle"]), ("d3sno-ai-behavior", build, HANDLE))
            self.assertEqual(view["states"][0], {"group": "ais", "handle": 6975, "path": "AIState\\MonsterWander.ais"})
            self.assertEqual(view["states"][2], {"group": "ais", "handle": 6972})  # no index name
            self.assertEqual((view["states"][1], len(view["states"])), (None, 8))
            self.assertNotIn("unknown", view)

    def test_round_trip_and_edit(self):
        for build in BUILDS:
            view = round_trip(self, AI.read_ai_behavior, AI.write_ai_behavior, aib_file(build), build, NAMES)
            view["states"][1] = {"group": "ais", "handle": 7000}
            view["states"] = view["states"][:3]  # missing slots are empty
            again = AI.read_ai_behavior(AI.write_ai_behavior(view), build)
            self.assertEqual([s and s["handle"] for s in again["states"]], [6975, 7000, 6972] + [None] * 5)

    def test_pad_word_is_kept(self):
        data = bytearray(aib_file())
        data[0x3C] = 7
        view = round_trip(self, AI.read_ai_behavior, AI.write_ai_behavior, bytes(data), "switch")
        self.assertEqual(view["unknown"], {"0x002C": "07000000"})


class State(unittest.TestCase):
    def entries(self, build):
        near = condition(build, 4, 17, (10.0, 40.0, 0.0, 0.0), 30592, ps3_word=3)
        return [ai_entry(build, conditions=[near]), ai_entry(build, priority=1, state_switch=-1, power=-1)]

    def test_entries_and_conditions(self):
        for build in BUILDS:
            view = AI.read_ai_state(ais_file(build, self.entries(build)), build, NAMES)
            self.assertEqual(view["format"], "d3sno-ai-state")
            first, second = view["decisions"][0]["entries"]
            self.assertEqual(view["decisions"][1], {"entries": []})
            self.assertEqual((first["priority"], first["weight"], first["state_switch"]), (2, 100, 2))
            self.assertEqual(first["cool_up"], {"min": {"ticks": 60, "seconds": 1.0},
                                                "random": {"ticks": 30, "seconds": 0.5}})
            self.assertEqual(first["cool_down"]["min"], {"ticks": 600000, "seconds": 10000.0})
            self.assertEqual(first["power"]["path"], "Power\\Weapon_Melee_Instant.pow")
            self.assertEqual((first["power_target_type"], first["movement_style"]), (17, None))
            self.assertEqual(len(first["conditions"]), 1)  # the empty ones after it are left out
            cond = first["conditions"][0]
            self.assertEqual((cond["condition"], cond["target_type"], cond["params"]), (4, 17, [10.0, 40.0, 0.0, 0.0]))
            if build == "ps3":
                self.assertNotIn("power", cond)
                self.assertEqual(cond["unknown"], {"0x0008": "00000003"})
            else:
                self.assertEqual(cond["power"]["handle"], 30592)
            self.assertEqual((second["conditions"], second["power"], second["state_switch"]), ([], None, -1))

    def test_round_trip(self):
        for build in BUILDS:
            for data in (ais_file(build, self.entries(build)), ais_file(build, [], []),
                         ais_file(build, self.entries(build)[:1], self.entries(build))):
                round_trip(self, AI.read_ai_state, AI.write_ai_state, data, build, NAMES)

    def test_edit_adds_an_entry(self):
        for build in BUILDS:
            view = through_json(AI.read_ai_state(ais_file(build, self.entries(build)), build))
            new = json.loads(json.dumps(view["decisions"][0]["entries"][0]))
            new["weight"], new["state_switch"] = 5, 7
            new["conditions"].append({"condition": 6, "target_type": 3, "params": [1.0, 2.0, 3.0, 4.0]})
            view["decisions"][1]["entries"].append(new)
            data = AI.write_ai_state(view)
            again = AI.read_ai_state(data, build)
            added = again["decisions"][1]["entries"][0]
            self.assertEqual((added["weight"], added["state_switch"], added["conditions"][1]["params"]),
                             (5, 7, [1.0, 2.0, 3.0, 4.0]))
            o = ORDERS[build]
            self.assertEqual(struct.unpack_from(o + "i", data, 0x10 + 0x28)[0], 1)  # the count word
            self.assertEqual(AI.write_ai_state(through_json(again)), data)

    def test_too_many_conditions_are_refused(self):
        view = through_json(AI.read_ai_state(ais_file("ps3", self.entries("ps3")), "ps3"))
        view["decisions"][0]["entries"][0]["conditions"] *= 4
        with self.assertRaises(FormatError):
            AI.write_ai_state(view)


class Encounter(unittest.TestCase):
    def test_spawn_options_with_weights(self):
        for build in BUILDS:
            view = ENC.read_encounter(enc_file(build, ps3_word=13), build, NAMES)
            self.assertEqual(view["symbol"]["path"], "Actor\\Spawner_Symbol.acr")
            options = view["spawn_options"]
            self.assertEqual([(o["actor"]["path"], o["weight"], o["chance_percent"]) for o in options],
                             [("Actor\\Zombie_A.acr", 70, 70.0), ("Actor\\Skeleton_B.acr", 30, 30.0)])
            self.assertEqual(options[0]["team"], {"value": 10, "name": "Monster 0"})
            self.assertEqual(options[1]["team"], {"value": 1, "name": "Neutral"})
            self.assertEqual(view["total_weight"], 100)
            if build == "switch":
                self.assertEqual(options[1]["condition"], {"group": "cnd", "handle": 440046})
            else:
                self.assertNotIn("condition", options[1])
            if build == "ps3":
                self.assertEqual(options[0]["unknown"], {"0x000C": "0000000d"})

    def test_round_trip_and_edit(self):
        for build in BUILDS:
            view = round_trip(self, ENC.read_encounter, ENC.write_encounter, enc_file(build), build, NAMES)
            round_trip(self, ENC.read_encounter, ENC.write_encounter, enc_file(build, ()), build)
            view["spawn_options"].append({"actor": {"group": "acr", "handle": 777}, "weight": 100,
                                          "team": {"value": 11}, "chance_percent": 99})
            again = ENC.read_encounter(ENC.write_encounter(view), build)
            self.assertEqual([o["chance_percent"] for o in again["spawn_options"]], [35.0, 15.0, 50.0])
            self.assertEqual(again["spawn_options"][2]["team"]["name"], "Monster 1")


class Boss(unittest.TestCase):
    def test_fields(self):
        for build in BUILDS:
            view = ENC.read_boss_encounter(bos_file(build), build, NAMES)
            self.assertEqual(view["labels"]["name"], 0x69D12C7F)
            self.assertEqual((view["reset_on_fail"], view["work_as_portal_before_quest_range"],
                              view["cleanup_monsters_and_powers"], view["reset_quest_step"]), (True, False, True, False))
            self.assertEqual((view["entrance_guid"], view["fade_in_time"]), (191, 3.0))
            self.assertEqual(view["quest_range"], {"group": "qsr", "handle": 80744})
            self.assertEqual(view["worlds"], [{"group": "wrl", "handle": 71150, "path": "Worlds\\Town.wrl"}, None, None,
                                              None])
            self.assertEqual(view["scripts"], [{"group": "scr", "handle": 157943}, None, None])
            if build == "ps3":
                self.assertNotIn("actor", view)
                self.assertNotIn("show_ui_in_single_player", view)
            else:
                self.assertEqual((view["show_ui_in_single_player"], view["actor"]["handle"]), (True, 501))
            round_trip(self, ENC.read_boss_encounter, ENC.write_boss_encounter, bos_file(build), build, NAMES)


class Adventure(unittest.TestCase):
    def test_angles_and_round_trip(self):
        for build in BUILDS:
            view = round_trip(self, ENC.read_adventure, ENC.write_adventure, adv_file(build), build, NAMES)
            self.assertEqual(view["no_spawn_radius"], 40.0)
            self.assertAlmostEqual(view["rotation_min"]["degrees"], -45.0, places=4)
            self.assertAlmostEqual(view["rotation_step"]["degrees"], 90.0, places=4)
            self.assertEqual(view["marker_set"], {"group": "mrk", "handle": 106020})
            view["rotation_max"] = {"radians": 1.0, "degrees": 0.0}  # the writer reads radians only
            self.assertEqual(ENC.read_adventure(ENC.write_adventure(view), build)["rotation_max"]["radians"], 1.0)


class QuestRange(unittest.TestCase):
    def test_ranges(self):
        for build in BUILDS:
            view = round_trip(self, ACT.read_quest_range, ACT.write_quest_range, qsr_file(build), build, NAMES)
            self.assertEqual(view["ranges"], [{"start": {"quest": {"group": "qst", "handle": 87700,
                                                                   "path": "Quest\\FirstQuest.qst"}, "step": 35},
                                               "end": {"quest": None, "step": -3}}])
        two = ((87700, 1, 87700, 5), (72095, -1, 72095, -1))
        for build in ("switch", "x360"):
            view = round_trip(self, ACT.read_quest_range, ACT.write_quest_range, qsr_file(build, two), build)
            self.assertNotIn("count", view)
            view["ranges"].pop()
            self.assertEqual(ACT.write_quest_range(view), qsr_file(build, two[:1]))
        view = through_json(ACT.read_quest_range(qsr_file("ps3"), "ps3"))
        view["ranges"].append(view["ranges"][0])
        with self.assertRaises(FormatError):
            ACT.write_quest_range(view)


class Act(unittest.TestCase):
    def test_waypoints_and_starts(self):
        for build in BUILDS:
            view = ACT.read_act(act_file(build), build, NAMES)
            self.assertEqual([q["quest"]["handle"] for q in view["quests"]], [87700, 72095])
            self.assertEqual(len(view["waypoints"]), 2)  # the empty slots after them are left out
            first = view["waypoints"][0]
            self.assertEqual(first["world"]["path"], "Worlds\\Town.wrl")
            self.assertEqual((first["buttons"], first["zone_label"]),
                             ({"normal": 11, "mouse_over": 12, "pushed": 13}, 484023336))
            if build == "ps3":
                self.assertNotIn("flags", first)
                self.assertNotIn("hub_world", view["start_location_overrides"][0])
            else:
                self.assertEqual((first["flags"], first["map_location"]), ({"value": 1, "bits": [0]}, [665, 465]))
                self.assertEqual(view["waypoints"][1]["flags"], {"value": 2, "bits": [1]})
                self.assertTrue(view["start_location_overrides"][0]["disallow_return_to_town"])
            self.assertEqual(view["start_location"]["world"]["handle"], 71150)
            self.assertEqual(view["start_location_overrides"][0]["quest_range"]["handle"], 80744)
            self.assertEqual(len(view["start_location_overrides"]), 6)
            self.assertEqual(view.get("dungeon_finder"), {"group": "dfn", "handle": 391036} if build == "x360" else None)

    def test_round_trip_and_edit(self):
        for build in BUILDS:
            words = (5, 0) if build == "ps3" else (0, 0)
            data = act_file(build, [waypoint(build), empty_waypoint(build), waypoint(build, ps3_words=words)])
            view = round_trip(self, ACT.read_act, ACT.write_act, data, build, NAMES)
            self.assertEqual(len(view["waypoints"]), 3)
            if build == "ps3":
                self.assertEqual(view["waypoints"][2]["unknown"], {"0x0014": "00000005"})
            view["waypoints"] = view["waypoints"][:1]
            view["quests"].append({"quest": {"group": "qst", "handle": 99}})
            again = ACT.read_act(ACT.write_act(view), build)
            self.assertEqual((len(again["waypoints"]), again["quests"][-1]["quest"]["handle"]), (1, 99))


class Accolade(unittest.TestCase):
    def test_icon(self):
        for build in BUILDS:
            view = round_trip(self, ACT.read_accolade, ACT.write_accolade, aco_file(build, 0xABCD), build)
            self.assertEqual(view["icon"], 0xABCD)


class Refusals(unittest.TestCase):
    def test_bad_views(self):
        view = through_json(ENC.read_encounter(enc_file(), "switch"))
        with self.assertRaises(FormatError):
            ACT.write_act(view)  # another format
        bad = json.loads(json.dumps(view))
        bad["spawn_options"][0]["actor"] = {"group": "acr"}
        with self.assertRaises(FormatError):
            ENC.write_encounter(bad)
        bad = json.loads(json.dumps(view))
        bad["unknown"] = {"0x0100": "ff"}
        with self.assertRaises(FormatError):
            ENC.write_encounter(bad)
        bad = json.loads(json.dumps(view))
        bad["build"] = "pc"
        with self.assertRaises(FormatError):
            ENC.write_encounter(bad)

    def test_short_file_is_refused(self):
        with self.assertRaises(FormatError):
            AI.read_ai_state(ais_file()[:0x30], "switch")

    def test_every_view_is_registered(self):
        for ext, (folder, read, write) in ((e, RV.view_of(e)) for e in RV.VIEWS):
            self.assertIn(ext, X.EXPORT_GROUPS)  # stage 42: ``lvl`` is exported, not one of ``E.GROUPS``
            self.assertEqual(AP.VIEW_IMPORTS[ext], folder)
            self.assertNotEqual(folder, ext)  # never the folder of the generic JSON


class Export(unittest.TestCase):
    FILES = {"aib": aib_file, "ais": ais_file, "adv": adv_file, "qsr": qsr_file, "bos": bos_file, "enc": enc_file,
             "act": act_file, "aco": aco_file}

    def game(self, root):
        handles = {ext: 9000 + k for k, ext in enumerate(self.FILES)}
        files, entries = {}, []
        for ext, make in self.FILES.items():
            files[F.name_of(ext, f"Test_{ext}")] = F.with_handle(make(), handles[ext], "<")
            entries.append(TocEntry(group_by_extension(ext).id, handles[ext], f"Test_{ext}"))
        entries += [TocEntry(1, 501, "Zombie_A"), TocEntry(1, 502, "Skeleton_B")]
        files["CoreTOC.dat"] = IW.write_core_toc(entries, "switch")
        return F.write_game(root / "game", {"Common": files}), handles, files

    def test_views_beside_the_generic_json(self):
        root = F.temp_root(self)
        game, handles, files = self.game(root)
        result = X.export_game(game, root / "out", created="X", groups=list(self.FILES))
        self.assertEqual(result.exit_code, 0, result.message)

        def read(path):
            return json.loads((root / "out" / path).read_text(encoding="utf-8"))

        for ext in self.FILES:
            folder, read_view, write = RV.view_of(ext)
            handle = handles[ext]
            data = files[F.name_of(ext, f"Test_{ext}")]
            self.assertEqual(read(f"data/{ext}/{handle}.json"), json.loads(X.dumps(E.decode(data, ext, "switch"))))
            view = read(f"data/{folder}/{handle}.json")
            self.assertEqual(write(view), data, ext)
            paths = {e["path"] for e in result.manifest["entries"] if e["group"] == ext}
            self.assertEqual(paths, {f"data/{ext}/{handle}.json", f"data/{folder}/{handle}.json"})
        enc = read(f"data/encounter/{handles['enc']}.json")
        self.assertEqual(enc["spawn_options"][0]["actor"]["path"], "Actor\\Zombie_A.acr")

    def test_apply_writes_an_edited_view_back(self):
        root = F.temp_root(self)
        game, handles, files = self.game(root)
        self.assertEqual(X.export_game(game, root / "export", created="X", groups=["enc", "ais"]).exit_code, 0)
        shutil.copytree(root / "export", root / "edit")
        path = root / "edit" / f"data/encounter/{handles['enc']}.json"
        view = json.loads(path.read_text(encoding="utf-8"))
        view["spawn_options"][1]["weight"] = 70
        path.write_text(json.dumps(view), encoding="utf-8")
        path = root / "edit" / f"data/ai_state/{handles['ais']}.json"
        view = json.loads(path.read_text(encoding="utf-8"))
        view["decisions"][0]["entries"][0]["cool_down"]["min"]["ticks"] = 90
        path.write_text(json.dumps(view), encoding="utf-8")
        result = AP.apply_export(game, root / "edit", root / "out")
        self.assertEqual(result.exit_code, 0, result.message)
        rows = {r["path"]: r for r in result.report["changed"]}
        self.assertEqual(rows[f"data/encounter/{handles['enc']}.json"]["fields"], [{"path": "spawn_options/1/weight"}])
        self.assertEqual(rows[f"data/ai_state/{handles['ais']}.json"]["fields"],
                         [{"path": "decisions/0/entries/0/cool_down/min/ticks"}])
        cpk = A.read_archive((root / "out" / "Common.cpk").read_bytes())
        enc = cpk.read_file(cpk.find(F.name_of("enc", "Test_enc")), 0)
        self.assertEqual([o["weight"] for o in ENC.read_encounter(enc, "switch")["spawn_options"]], [70, 70])
        ais = cpk.read_file(cpk.find(F.name_of("ais", "Test_ais")), 0)
        self.assertEqual(AI.read_ai_state(ais, "switch")["decisions"][0]["entries"][0]["cool_down"]["min"]["ticks"], 90)


if __name__ == "__main__":
    unittest.main()
