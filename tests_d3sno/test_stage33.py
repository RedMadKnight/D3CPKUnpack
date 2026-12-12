"""Stage 33: physics files (``.phy``) as a physics view and the ragdoll data of appearances (``.app``) as a ragdoll
view, on all three builds. Every file is synthetic; exports go to a temporary folder outside any git working tree."""

import _libpath  # noqa: F401  (python -I: the library folder on sys.path)
import json
import struct
import unittest

import export_fixture as F
from d3sno import effects as E
from d3sno import export as X
from d3sno import index_write as IW
from d3sno import physics as PH
from d3sno import ragdoll as RG
from d3sno.binary import FormatError
from d3sno.index import TocEntry
from d3sno.sno import group_by_extension

PHY, APP_HANDLE = 8801, 8802
ORDERS = {"switch": "<", "ps3": ">", "x360": ">"}
PHY_VERSIONS = {"ps3": 36, "x360": 37, "switch": 38}
APP_VERSIONS = {"ps3": 295, "x360": 306, "switch": 306}


def header(build: str, version: int, handle: int) -> bytearray:
    out = bytearray(0x1C)
    struct.pack_into(ORDERS[build] + "IIIIIII", out, 0, 0xDEADBEEF, version, 1, 0x1234, handle, 0, 0)
    return out


def phy_file(build="switch", flags=0x20014, mask=0xFFFE, **floats) -> bytes:
    """An 84-byte ``.phy``; ``floats`` by view key (``friction=0.3``)."""
    o = ORDERS[build]
    out = header(build, PHY_VERSIONS[build], PHY) + bytearray(0x54 - 0x1C)
    struct.pack_into(o + "Ii", out, 0x1C, flags, 3)
    struct.pack_into(o + "H", out, 0x38, mask)
    for key, value in floats.items():
        struct.pack_into(o + "f", out, PH.FIELDS[key][0], value)
    return bytes(out)


# The ragdoll layouts as the stage-33 description gives them (file and record offsets), written here on their own
# so that the reader is checked against the description, not against itself.
BONE = {"ps3": (0xB0, 0x04, 0x90, 0x94, 0xA0, 0xAC), "switch": (0x100, 0x08, 0xD4, 0xD8, 0xE8, 0xF8)}
SHAPE = {"ps3": (0x44, 0x28, 0x34, 0x40), "switch": (0x50, 0x30, 0x3C, 0x48)}
CONSTRAINT = {"ps3": (0xE4, 0x9C, 0xA0, 0xA4), "switch": (0xEC, 0xA4, 0xA8, 0xAC)}


class Image:
    """A file built by appending blocks; pairs point at them (data offset = file offset - 0x10)."""

    def __init__(self, build: str, size: int):
        self.o = ORDERS[build]
        self.b = header(build, APP_VERSIONS[build], APP_HANDLE) + bytearray(size - 0x1C)

    def put(self, pos, fmt, *values):
        struct.pack_into(self.o + fmt, self.b, pos, *values)

    def block(self, data: bytes) -> int:
        while len(self.b) % 16:
            self.b.append(0)
        at = len(self.b)
        self.b += data
        return at

    def pair(self, pos: int, at: int, size: int):
        self.put(pos, "II", at - 0x10 if size else 0, size)


def ragdoll_app(build="switch", loop=False, polytope=True) -> bytes:
    """Two bones: bone 0 (root) with a capsule and, optionally, a polytope; bone 1 with a sphere and a breakable
    constraint to bone 0."""
    layout = "ps3" if build == "ps3" else "switch"
    bone_size, parent_at, count_at, shapes_at, cons_at, particle_at = BONE[layout]
    shape_size, wp1_at, wp2_at, radius_at = SHAPE[layout]
    con_size, motor_at, strength_at, name_at = CONSTRAINT[layout]
    img = Image(build, 0x200)
    o = img.o
    img.put(0x20, "Ii", 0x12, 2)  # can ragdoll, has breakable ragdoll; two bones
    img.put(0x168, "i", 1)  # ragdoll degrade

    def shape(kind, material, wp1, wp2, radius, poly_at=None, poly_size=0):
        raw = bytearray(shape_size)
        struct.pack_into(o + "Iiiifff", raw, 0, 0, kind, material, 0, 1.0, 0.5, 2.0)
        if poly_size:
            struct.pack_into(o + "II", raw, 0x1C, poly_at - 0x10, poly_size)
        struct.pack_into(o + "3f", raw, wp1_at, *wp1)
        struct.pack_into(o + "3f", raw, wp2_at, *wp2)
        struct.pack_into(o + "f", raw, radius_at, radius)
        return raw

    def constraint(kind, bone1, bone2, name=b"Breakable_Dust"):
        raw = bytearray(con_size)
        struct.pack_into(o + "IIIiii", raw, 0, 0xABCD, 0, 14, kind, bone1, bone2)
        struct.pack_into(o + "7f", raw, 0x18, 0.0, 0.0, 0.0, 1.0, 1.0, 2.0, 3.0)
        struct.pack_into(o + "3f", raw, 0x34, 0.0, 1.0, 0.0)
        struct.pack_into(o + "7f", raw, 0x40, 0.0, 0.0, 0.0, 1.0, 0.5, 0.5, 0.5)
        struct.pack_into(o + "7f", raw, 0x5C, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0)
        struct.pack_into(o + "7f", raw, 0x78, -0.7854, 0.7854, 1.2217, -0.6981, 0.6981, 2.5, 1.0)
        struct.pack_into(o + "ff", raw, motor_at, 50.0, 20.0)
        struct.pack_into(f"{len(name)}s", raw, name_at, name)
        return raw

    # a tetrahedron: 4 vertices, 4 faces, 12 half-edges (E = 2 (V + F - 2))
    vertices = img.block(struct.pack(o + "12f", 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1))
    planes = img.block(struct.pack(o + "16f", *([0.0, 0.0, -1.0, 0.0] * 4)))
    edges = img.block(bytes(range(48)))
    faces = img.block(bytes([0, 3, 6, 9]))
    poly = bytearray(RG.POLYTOPE_SIZE)
    struct.pack_into(o + "3fiiiff", poly, 0x20, 0.25, 0.25, 0.25, 4, 4, 12, 1 / 6, 2.37)
    for k, (at, size) in enumerate(((vertices, 48), (planes, 64), (edges, 48), (faces, 4))):
        struct.pack_into(o + "II", poly, 0x40 + 8 * k, at - 0x10, size)
    poly_at = img.block(bytes(poly))
    root_shapes = [shape(1, 4, (0.0, 0.0, -0.5), (0.0, 0.0, 0.5), 0.25)]
    if polytope:
        root_shapes.append(shape(2, 2, (0, 0, 0), (0, 0, 0), 0.0, poly_at, RG.POLYTOPE_SIZE))
    root_at = img.block(b"".join(root_shapes))
    child_at = img.block(bytes(shape(0, 6, (1.0, 0.0, 0.0), (1.0, 0.0, 0.0), 0.5)))
    con_at = img.block(bytes(constraint(4, 0, 1)))
    bones = bytearray(2 * bone_size)
    for index, (parent, count, at, size, cat, csize, particle) in enumerate((
            (-1, len(root_shapes), root_at, len(root_shapes) * shape_size, 0, 0, -1),
            (0, 1, child_at, shape_size, con_at, con_size, 29827))):
        base = index * bone_size
        struct.pack_into(o + "I", bones, base, 0x1000 + index)
        struct.pack_into(o + "i", bones, base + parent_at, parent)
        struct.pack_into(o + "i", bones, base + count_at, count)
        struct.pack_into(o + "II", bones, base + shapes_at, at - 0x10, size)
        if csize:
            struct.pack_into(o + "II", bones, base + cons_at, cat - 0x10, csize)
        struct.pack_into(o + "i", bones, base + particle_at, particle)
    img.pair(0x28, img.block(bytes(bones)), len(bones))
    if loop:
        img.put(0x150, "i", 1)
        img.pair(0x154, img.block(bytes(constraint(3, 0, 1, b""))), con_size)
    return bytes(img.b)


class Physics(unittest.TestCase):
    def test_fields_on_every_build(self):
        for build in ORDERS:
            view = PH.read_physics(phy_file(build, friction=0.3, angular_damping=0.1, air_buoyancy=25 / 3600,
                                            drag=5.45), build)
            self.assertEqual((view["build"], view["handle"], view["max_iterations"]), (build, PHY, 3))
            self.assertAlmostEqual(view["friction"], 0.3, places=6)
            self.assertAlmostEqual(view["angular_damping"], 0.1, places=6)
            self.assertAlmostEqual(view["drag"], 5.45, places=5)
            self.assertAlmostEqual(view["air_buoyancy"]["per_s2"], 25.0, places=3)
            self.assertEqual(view["flags"]["names"], ["PHYSICSDEF_AFFECTED_BY_GRAVITY_BIT",
                                                      "PHYSICSDEF_AFFECTED_BY_EXPLOSIONS_BIT",
                                                      "PHYSICSDEF_COLLIDE_WITH_SAME_ACTOR_BIT"])

    def test_mask_is_a_16_bit_word(self):
        """``FFE0`` is stored as ``E0 FF 00 00`` on Switch and ``FF E0 00 00`` on PS3: the same 16-bit mask."""
        switch, ps3 = phy_file("switch", mask=0xFFE0), phy_file("ps3", mask=0xFFE0)
        self.assertEqual((switch[0x38:0x3C], ps3[0x38:0x3C]), (b"\xE0\xFF\x00\x00", b"\xFF\xE0\x00\x00"))
        for data, build in ((switch, "switch"), (ps3, "ps3")):
            mask = PH.read_physics(data, build)["collision_mask"]
            self.assertEqual((mask["value"], mask["cleared_bits"], mask["collides_with_scene"]),
                             (0xFFE0, [0, 1, 2, 3, 4], False))
        self.assertTrue(PH.read_physics(phy_file(mask=0xFFFF))["collision_mask"]["collides_with_scene"])

    def test_gated_values(self):
        view = PH.read_physics(phy_file(flags=0x4000 | 0x200, speed_max=0.2, random_accel_min=-40 / 3600,
                                        random_accel_delta=80 / 3600))
        self.assertEqual((view["speed_max"]["active"], view["acceleration_max"]["active"],
                          view["random_accel"]["active"]), (True, False, True))
        self.assertAlmostEqual(view["speed_max"]["per_s"], 12.0, places=4)
        self.assertAlmostEqual(view["random_accel"]["min"]["per_s2"], -40.0, places=3)
        self.assertAlmostEqual(view["random_accel"]["delta"]["per_s2"], 80.0, places=3)
        self.assertNotIn("unknown", view)

    def test_short_file(self):
        with self.assertRaises(FormatError):
            PH.read_physics(phy_file()[:0x50])


class Ragdoll(unittest.TestCase):
    def test_same_view_on_every_build(self):
        views = {build: RG.read_ragdoll(ragdoll_app(build), build) for build in ORDERS}
        for build, view in views.items():
            self.assertEqual(view["build"], build)
            self.assertEqual(view["structure_flags"]["names"], ["STRUCTURE_CAN_RAGDOLL_BIT",
                                                                "STRUCTURE_HAS_BREAKABLE_RAGDOLL_BIT"])
            self.assertEqual((view["ragdoll_degrade"], view["bone_count"], len(view["bones"])), (1, 2, 2))
        switch, ps3 = views["switch"], views["ps3"]
        switch_constraint = switch["bones"][1]["constraints"][0]
        ps3_constraint = ps3["bones"][1]["constraints"][0]
        self.assertEqual({k: v for k, v in switch_constraint.items() if not k.endswith(("_hz", "_ratio"))},
                         {k: v for k, v in ps3_constraint.items() if k != "unnamed"})
        self.assertEqual(ps3_constraint["unnamed"], {"0x0094": 0, "0x0098": 0})
        self.assertEqual(switch["bones"], views["x360"]["bones"])
        self.assertEqual(json.loads(X.dumps(switch["bones"][0])), json.loads(X.dumps(ps3["bones"][0])))

    def test_shapes(self):
        bones = RG.read_ragdoll(ragdoll_app("ps3"), "ps3")["bones"]
        capsule, polytope = bones[0]["shapes"]
        sphere = bones[1]["shapes"][0]
        self.assertEqual((capsule["type"], capsule["material"]), ({"value": 1, "name": "CAPSULE"},
                                                                 {"value": 4, "name": "FLESH_MATERIAL"}))
        self.assertEqual((capsule["wp1"], capsule["wp2"], capsule["radius"]), ([0.0, 0.0, -0.5], [0.0, 0.0, 0.5], 0.25))
        self.assertEqual((capsule["density_factor"], capsule["explosion_factor"], capsule["velocity_factor"]),
                         (1.0, 0.5, 2.0))
        self.assertEqual((sphere["type"]["name"], sphere["material"]["name"], sphere["radius"]),
                         ("SPHERE", "STONE_MATERIAL", 0.5))
        self.assertEqual((capsule["polytopes"], polytope["type"]["name"]), ([], "POLYTOPE"))
        hull = polytope["polytopes"][0]
        self.assertEqual((len(hull["vertices"]), len(hull["planes"]), len(hull["sub_edges"])), (4, 4, 12))
        self.assertEqual((hull["vertices"][1], hull["sub_edges"][1], hull["face_sub_edges"]),
                         ([1.0, 0.0, 0.0], [4, 5, 6, 7], [0, 3, 6, 9]))
        self.assertEqual(hull["centroid"], [0.25, 0.25, 0.25])
        self.assertEqual((bones[0]["parent"], bones[1]["parent"], bones[0]["particle"], bones[1]["particle"]),
                         (-1, 0, None, {"group": "prt", "handle": 29827}))

    def test_constraint(self):
        constraint = RG.read_ragdoll(ragdoll_app("switch"), "switch")["bones"][1]["constraints"][0]
        self.assertEqual((constraint["type"], constraint["bone1"], constraint["bone2"]),
                         ({"value": 4, "name": "CONSTRAINT_TYPE_BREAKABLE"}, 0, 1))
        self.assertEqual(constraint["frame"], {"rotation": [0.0, 0.0, 0.0, 1.0], "position": [1.0, 2.0, 3.0]})
        self.assertEqual((constraint["twist_axis"], constraint["local_frame1"]["position"]),
                         ([0.0, 1.0, 0.0], [0.5, 0.5, 0.5]))
        self.assertAlmostEqual(constraint["cone_angle"], 1.2217, places=4)
        self.assertEqual((constraint["friction"], constraint["compliance"], constraint["motor_strength"],
                          constraint["strength"], constraint["particle_system"]), (2.5, 1.0, 50.0, 20.0,
                                                                                  "Breakable_Dust"))
        self.assertEqual((constraint["angular_frequency_hz"], constraint["linear_damping_ratio"]), (0.0, 0.0))

    def test_loop_constraints(self):
        for build in ORDERS:
            loops = RG.read_ragdoll(ragdoll_app(build, loop=True), build)["loop_constraints"]
            self.assertEqual([(c["type"]["name"], c["particle_system"]) for c in loops],
                             [("CONSTRAINT_TYPE_WELD", "")])

    def test_sizes_are_checked(self):
        data = bytearray(ragdoll_app("switch"))
        struct.pack_into("<i", data, 0x24, 3)  # three bones in an array of two
        with self.assertRaises(FormatError):
            RG.read_ragdoll(bytes(data), "switch")

    def test_no_ragdoll(self):
        img = Image("switch", 0x200)
        view = RG.read_ragdoll(bytes(img.b), "switch")
        self.assertEqual((view["bones"], view["loop_constraints"], RG.has_ragdoll(view)), ([], [], False))


class Export(unittest.TestCase):
    def test_physics_view_beside_the_generic_json(self):
        data = phy_file(friction=0.6)
        toc = IW.write_core_toc([TocEntry(group_by_extension("phy").id, PHY, "Ragdoll")], "switch")
        root = F.temp_root(self)
        game = F.write_game(root / "game", {"Common": {F.name_of("phy", "Ragdoll"): data, "CoreTOC.dat": toc}})
        result = X.export_game(game, root / "out", created="X", groups=["phy"])
        self.assertEqual(result.exit_code, 0, result.message)
        generic = json.loads((root / "out" / f"data/phy/{PHY}.json").read_text(encoding="utf-8"))
        self.assertEqual(generic, json.loads(X.dumps(E.decode(data, "phy", "switch"))))
        view = json.loads((root / "out" / f"data/physics/{PHY}.json").read_text(encoding="utf-8"))
        self.assertEqual(view, json.loads(X.dumps(PH.read_physics(data, "switch"))))
        paths = {e["path"] for e in result.manifest["entries"] if e["group"] == "phy"}
        self.assertEqual(paths, {f"data/phy/{PHY}.json", f"data/physics/{PHY}.json"})

    def test_ragdoll_outputs(self):
        run = X._Run.__new__(X._Run)
        item = type("Item", (), {"data": ragdoll_app("switch"), "build": "switch", "handle": APP_HANDLE})()
        [(path, write, extra)] = run.ragdoll_outputs(item)
        self.assertEqual((path, extra), (f"data/ragdoll/{APP_HANDLE}.json", {}))
        self.assertEqual(json.loads(write()), json.loads(X.dumps(RG.read_ragdoll(item.data, "switch"))))
        item.data = bytes(Image("switch", 0x200).b)
        self.assertEqual(run.ragdoll_outputs(item), [])


if __name__ == "__main__":
    unittest.main()
