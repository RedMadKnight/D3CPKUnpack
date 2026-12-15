"""Stage 49 (``73``): a shader pass's render state by name, the interface names of Switch programs and the
``shader`` command. Synthetic data only; nothing is written outside a temporary folder."""

import _libpath  # noqa: F401  (python -I: the library folder on sys.path)
import json
import struct
import tempfile
import unittest
from pathlib import Path

from test_cli import run
from test_stage15_content import ORDER, PASS_AT, shader_file

from d3sno import FormatError
from d3sno import shader as SH
from d3sno import sno_layout as T

# Render state of the trail shader of ``73`` CH2, as (pass offset, word).
CHARGE_STATE = {0x00: 6, 0x04: 0, 0x08: 1, 0x0C: 0, 0x10: 4, 0x34: 1, 0x38: 5, 0x44: 0, 0x48: 0, 0x4C: 1,
                0x50: 0, 0x54: 1, 0x58: 1, 0x5C: 5, 0x60: 2, 0x64: 0}


def switch_program(names, size=8):
    """A Switch program record whose body carries ``names`` as NUL-separated text after the program."""
    text = b"\x00" + b"\x00".join(n.encode() for n in names) + b"\x00"
    body = bytearray(0x50 + size) + text
    struct.pack_into("<II", body, 0x44, len(body), SH.SWITCH_PROGRAM_MARK)
    return struct.pack("<4I", 0, 0, len(body), 0) + bytes(body)


VERTEX_NAMES = ["CBMain", "in_POSITION0", "in_TEXCOORD0", "in_NORMAL0", "gl_Position", "vs_TEXCOORD0",
                "vs_TEXCOORD1"]
PIXEL_NAMES = ["CBMain", "Time", "_sampler0t", "_sampler1t", "vs_TEXCOORD1", "vs_TEXCOORD0", "SV_Target0"]


def charge_like(build, programs=None):
    """A one-pass shader with the render state of ``73`` CH2 and stages slot 1 and 14."""
    data = shader_file(build, [[1, 14]], [1, 1])
    shader = SH.read_shader(data, build)
    raw = shader.passes[0].record.raw
    raw[0x08:0x68] = bytes(0x60)
    for at, word in CHARGE_STATE.items():
        struct.pack_into(ORDER[build] + "I", raw, at, word)
    struct.pack_into(ORDER[build] + "f", raw, 0x14, -0.25)
    if programs is not None:
        block_at = PASS_AT[build][2]
        shader.tree.top.pairs[block_at] = T.PairValue(T.Block(SH.shader_block(programs, build)))
    return SH.write_shader(shader)


class RenderState(unittest.TestCase):
    def test_fields_by_name(self):
        for build in ("switch", "x360"):
            with self.subTest(build):
                shader = SH.read_shader(charge_like(build), build)
                state = SH.render_state(shader.passes[0], build)
                self.assertEqual(state["render_order"], 6)
                self.assertEqual(state["vertex_preprocess"], {"value": 0, "name": "VPS_NONE"})
                self.assertEqual(state["cull_mode"]["name"], "CULLMODE_NONE")
                self.assertIs(state["z_write"], False)
                self.assertEqual(state["z_func"]["name"], "COMPARE_LESSEQUAL")
                self.assertEqual(state["z_bias"], -0.25)
                self.assertIs(state["alpha_test"], True)
                self.assertEqual(state["alpha_test_func"]["name"], "COMPARE_GREATER")
                self.assertEqual(state["alpha_test_ref"], 0)
                self.assertIs(state["fog"], False)
                self.assertEqual((state["color_write"], state["alpha_write"], state["blend"]), (True, False, True))
                self.assertEqual(state["blend_op"]["name"], "BLENDOP_ADD")
                self.assertEqual(state["src_blend"]["name"], "BLENDFACTOR_SRCALPHA")
                self.assertEqual(state["dst_blend"], {"value": 2, "name": "BLENDFACTOR_ONE"})
                self.assertEqual(state["tex_factor"], 0)
                self.assertEqual(len(state), len(SH.RENDER_STATE_FIELDS) + 2)

    def test_transparent_twin_and_odd_values(self):
        data = bytearray(charge_like("switch"))
        shader = SH.read_shader(bytes(data), "switch")
        raw = shader.passes[0].record.raw
        struct.pack_into("<I", raw, 0x60, 6)
        struct.pack_into("<I", raw, 0x0C, 7)  # not 0 or 1: kept as stored
        struct.pack_into("<I", raw, 0x5C, 99)  # no such BlendFactor
        state = SH.render_state(shader.passes[0], "switch")
        self.assertEqual(state["dst_blend"]["name"], "BLENDFACTOR_INVSRCALPHA")
        self.assertEqual(state["z_write"], 7)
        self.assertEqual(state["src_blend"], {"value": 99, "name": None})

    def test_ps3_refused(self):
        shader = SH.read_shader(shader_file("ps3", [[1]], [1, 1]), "ps3")
        with self.assertRaises(FormatError):
            SH.render_state(shader.passes[0], "ps3")


class ProgramInterface(unittest.TestCase):
    def test_switch_names(self):
        data = charge_like("switch", [switch_program(VERTEX_NAMES), switch_program(PIXEL_NAMES)])
        shader = SH.read_shader(data, "switch")
        self.assertEqual(shader.problems, [])
        vertex, pixel = shader.programs
        self.assertEqual(SH.program_interface(vertex), {
            "inputs": ["in_NORMAL0", "in_POSITION0", "in_TEXCOORD0"],
            "outputs": ["gl_Position", "vs_TEXCOORD0", "vs_TEXCOORD1"], "samplers": []})
        self.assertEqual(SH.program_interface(pixel), {
            "inputs": ["vs_TEXCOORD0", "vs_TEXCOORD1"], "outputs": ["SV_Target0"],
            "samplers": ["_sampler0t", "_sampler1t"]})

    def test_no_names(self):
        for build in ("ps3", "x360"):
            with self.subTest(build):
                shader = SH.read_shader(shader_file(build, [[1]], [2, 3]), build)
                for program in shader.programs:
                    self.assertEqual(SH.program_interface(program),
                                     {"inputs": [], "outputs": [], "samplers": []})

    def test_summary(self):
        data = charge_like("switch", [switch_program(VERTEX_NAMES), switch_program(PIXEL_NAMES)])
        view = SH.shader_summary(SH.read_shader(data, "switch"))
        self.assertEqual((view["build"], view["pass_count"], view["problems"]), ("switch", 1, []))
        stages = view["passes"][0]["stages"]
        self.assertEqual([s["slot_name"] for s in stages], ["SHADERTEX_DIFFUSE", "SHADERTEX_ALPHA_LAYER_2"])
        self.assertEqual(stages[0]["address"], ["TEXTUREADDRESSMODE_CLAMP", "TEXTUREADDRESSMODE_WRAP",
                                                "TEXTUREADDRESSMODE_MIRROR"])
        self.assertEqual(stages[0]["filter"], "FILTERMODE_TRILINEAR")  # stored 4
        self.assertEqual(view["passes"][0]["programs"]["pixel"]["samplers"], ["_sampler0t", "_sampler1t"])
        self.assertNotIn("render_state", SH.shader_summary(
            SH.read_shader(shader_file("ps3", [[1]], [1, 1]), "ps3"))["passes"][0])


class LookTextures(unittest.TestCase):
    def test_animation_block_read(self):
        from types import SimpleNamespace

        from d3sno import parts_looks as PL

        for order in "<>":
            with self.subTest(order=order):
                words = [0] * 36
                words[0], words[26] = 2, 1
                raw = bytearray(struct.pack(order + "36I", *words))
                for k, value in ((1, 0.5), (6, 1.0), (11, 1.0), (16, 1.0), (21, 1 / 30)):
                    struct.pack_into(order + "f", raw, 4 * k, value)
                slot = SimpleNamespace(type=14, handle=37807, animation_raw=bytes(raw))
                entry = PL._texture_json(slot, order)
                self.assertEqual((entry["type"], entry["texture"]), (14, {"group": "tex", "handle": 37807}))
                block = entry["animation"]
                self.assertEqual((block["mode"], block["uv_scale"]), (2, [0.5, 1.0]))
                self.assertAlmostEqual(block["uv"]["speed_per_s"][1], 2.0, places=5)
                self.assertEqual(block["uv"]["speed_per_s"][0], 0.0)
                self.assertIs(block["uv"]["clamp"], True)
                self.assertNotIn("animation", PL._texture_json(
                    SimpleNamespace(type=1, handle=5, animation_raw=b""), order))


class Command(unittest.TestCase):
    def test_shader_command(self):
        data = charge_like("switch", [switch_program(VERTEX_NAMES), switch_program(PIXEL_NAMES)])
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            path = Path(folder) / "fx.shd"
            path.write_bytes(data)
            code, out, _ = run("shader", path)
            self.assertEqual(code, 0)
            self.assertIn("dst_blend BLENDFACTOR_ONE", out)
            self.assertIn("stage 1: slot 14 SHADERTEX_ALPHA_LAYER_2", out)
            self.assertIn("pixel: in vs_TEXCOORD0 vs_TEXCOORD1; out SV_Target0; samplers _sampler0t _sampler1t", out)
            code, out, _ = run("shader", path, "--json")
            self.assertEqual(code, 0)
            view = json.loads(out)
            self.assertEqual(view["passes"][0]["render_state"]["cull_mode"]["name"], "CULLMODE_NONE")


if __name__ == "__main__":
    unittest.main()
