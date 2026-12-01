"""Corrections 40 (``65_corrections40.md``): float32 NaNs read and written by their stored bits on every supported
Python (AM1 to AM3). Only Python 3.14 is installed where this was written; the behaviour of ``struct`` before 3.14
(a signalling NaN read or written as float32 comes back quiet: fraction bit 22 set) is forced by patching the
``struct`` module for the whole library while a test runs (``Quieting``). Synthetic data only."""

import _libpath  # noqa: F401  (python -I: the library folder on sys.path)
import copy
import pickle
import struct
import unittest
from unittest import mock

import test_stage23 as T
import test_stage25_corrections38 as C
import d3sno
from d3sno import binary as BIN
from d3sno import effects as E
from d3sno import export as X
from d3sno import json_import as J
from d3sno import sno_layout as L
from d3sno.binary import ByteView, F32NaN, build_order, fstruct

SIGNALLING = (0x7F800001, 0xFF800001, 0x7FBFFFFF)
BUILDS = C.BUILDS


_STRUCT = {name: getattr(struct, name) for name in ("unpack", "unpack_from", "iter_unpack", "pack", "pack_into")}


def _quiet_value(value):
    if isinstance(value, float) and value != value:
        bits = _STRUCT["unpack"]("<Q", _STRUCT["pack"]("<d", value))[0] | 1 << 51
        return _STRUCT["unpack"]("<d", _STRUCT["pack"]("<Q", bits))[0]
    return value


def _quiet_values(fmt, values):
    out = list(values)
    for index, _, _ in BIN._f32_places(fmt):
        out[index] = _quiet_value(out[index])
    return tuple(out)


def _quiet_bytes(fmt, data):
    out = bytearray(data)
    for _, offset, big in BIN._f32_places(fmt):
        order = "big" if big else "little"
        bits = int.from_bytes(out[offset:offset + 4], order)
        if bits & 0x7F800000 == 0x7F800000 and bits & 0x7FFFFF:
            out[offset:offset + 4] = (bits | 0x400000).to_bytes(4, order)
    return bytes(out)


def _pre_314():
    """``struct`` as before Python 3.14: every float32 NaN it reads or writes gets fraction bit 22."""
    def unpack(fmt, buffer):
        return _quiet_values(fmt, _STRUCT["unpack"](fmt, buffer))

    def unpack_from(fmt, buffer, offset=0):
        return _quiet_values(fmt, _STRUCT["unpack_from"](fmt, buffer, offset))

    def iter_unpack(fmt, buffer):
        return (_quiet_values(fmt, row) for row in _STRUCT["iter_unpack"](fmt, buffer))

    def pack(fmt, *values):
        return _quiet_bytes(fmt, _STRUCT["pack"](fmt, *values))

    def pack_into(fmt, buffer, offset, *values):
        data = pack(fmt, *values)
        buffer[offset:offset + len(data)] = data

    return mock.patch.multiple(struct, unpack=unpack, unpack_from=unpack_from, iter_unpack=iter_unpack, pack=pack,
                               pack_into=pack_into)


class Quieting:
    """Runs a check twice: as this runtime does, and with ``struct`` as before Python 3.14 (AM3)."""

    def both(self, check):
        for simulate in (False, True):
            with self.subTest(simulate=simulate):
                if simulate:
                    with _pre_314():
                        check()
                else:
                    check()


def float_leaves(build, ext, n=3):
    view = E._view(build, ext, E._top_table_record(build, ext), L.top_record(build, ext))
    return [named for named in view.plain if named.code == "f"][:n]


def ext_of(build):
    """The first effect type whose top record has three plain float leaves on this build (``lit`` when it has)."""
    return next(ext for ext in ("lit", *sorted(E.GROUPS)) if len(float_leaves(build, ext)) == 3)


def file_with(build, bits):
    ext = ext_of(build)
    tree = T.blank(build, ext, 7201)
    for named, value in zip(float_leaves(build, ext, len(bits)), bits):
        struct.pack_into(build_order(build) + "I", tree.top.raw, named.offset, value)
    return L.write_tree(tree, derive=True), ext


class Reading(Quieting, unittest.TestCase):
    """AM1."""

    def test_simulation_quiets(self):
        """The forced path behaves as Python before 3.14: a plain read of 7F800001 gives 7FC00001, and so does a
        plain write."""
        data = _STRUCT["pack"]("<I", 0x7F800001)
        with _pre_314():
            plain = struct.unpack("<f", data)[0]
            written = struct.pack("<f", _STRUCT["unpack"]("<f", data)[0])
        self.assertEqual(BIN.f32_bits(plain), 0x7FC00001)
        self.assertEqual(written, _STRUCT["pack"]("<I", 0x7FC00001))

    def test_reader_keeps_bits(self):
        def check():
            for order in "<>":
                for bits in SIGNALLING + (0x7FFFFFFF, 0xFFC00000):
                    value = ByteView(struct.pack(order + "I", bits), order).f32(0)
                    self.assertIsInstance(value, F32NaN)
                    self.assertEqual(value.bits, bits)
                    self.assertEqual(X.plain(value), f"nan:{bits:08X}")
                quiet = ByteView(struct.pack(order + "I", 0x7FC00000), order).f32(0)
                self.assertEqual(X.plain(quiet), "nan")
        self.both(check)

    def test_other_values_stay_floats(self):
        def check():
            for bits, text in ((0x3F800000, 1.0), (0x7F800000, "inf"), (0xFF800000, "-inf"), (0x80000000, -0.0)):
                value = ByteView(struct.pack(">I", bits), ">").f32(0)
                self.assertIs(type(value), float)
                self.assertEqual(X.plain(value), text)
        self.both(check)

    def test_formats(self):
        def check():
            data = struct.pack("<I3I", 5, 0x3F800000, 0x7F800001, 0xFF800001)
            values = fstruct.unpack_from("<I3f", data, 0)
            self.assertEqual(values[:2], (5, 1.0))
            self.assertEqual([v.bits for v in values[2:]], [0x7F800001, 0xFF800001])
            self.assertEqual(fstruct.unpack("<I3f", data)[3].bits, 0xFF800001)
            rows = list(fstruct.iter_unpack(">2f", struct.pack(">4I", 0x7F800001, 0, 0, 0x7FBFFFFF)))
            self.assertEqual((rows[0][0].bits, rows[1][1].bits), (0x7F800001, 0x7FBFFFFF))
            self.assertEqual([v.bits for v in ByteView(data, "<").f32s(8, 2)], [0x7F800001, 0xFF800001])
            self.assertEqual(fstruct.unpack_from("<5I", data + bytes(4), 0)[0], 5)  # no f: as struct
            mixed = struct.pack("<2HI", 1, 2, 0x7F800001) + struct.pack(">2sI", b"ab", 0xFF800001)
            self.assertEqual(fstruct.unpack_from("<2Hf", mixed, 0)[2].bits, 0x7F800001)  # offset 4 after two H
            self.assertEqual(fstruct.unpack_from(">2sf", mixed, 8)[1].bits, 0xFF800001)
        self.both(check)

    def test_copies_keep_bits(self):
        value = F32NaN(0x7F800001)
        self.assertEqual(copy.deepcopy(value).bits, 0x7F800001)
        self.assertEqual(pickle.loads(pickle.dumps(value)).bits, 0x7F800001)
        self.assertTrue(value != value)


class Writing(Quieting, unittest.TestCase):
    """AM2."""

    def test_pack(self):
        def check():
            for order in "<>":
                for bits in SIGNALLING:
                    value = ByteView(struct.pack(order + "I", bits), order).f32(0)
                    self.assertEqual(fstruct.pack(order + "f", value), struct.pack(order + "I", bits))
                    buffer = bytearray(8)
                    fstruct.pack_into(order + "If", buffer, 0, 1, value)
                    self.assertEqual(bytes(buffer[4:]), struct.pack(order + "I", bits))
            self.assertEqual(fstruct.pack("<f", float("nan")), struct.pack("<I", 0x7FC00000))
            self.assertEqual(fstruct.pack("<2f", 1.5, -2.0), struct.pack("<2f", 1.5, -2.0))
        self.both(check)

    def test_texts(self):
        for text, bits in (("nan", 0x7FC00000), ("nan:7F800001", 0x7F800001), ("nan:FF800001", 0xFF800001)):
            for order in "<>":
                self.assertEqual(J._pack("f", text, ("x",), order), struct.pack(order + "I", bits))


class RoundTrip(Quieting, unittest.TestCase):
    """AM3: a record holding 7F800001, FF800001 and 7FBFFFFF is exported, imported back and gives its bytes."""

    def test_create_and_encode(self):
        def check():
            for build in BUILDS:
                data, ext = file_with(build, SIGNALLING)
                document = C.doc(data, ext, build)
                names = [named.name for named in float_leaves(build, ext)]
                self.assertEqual([document["record"][n] for n in names],
                                 ["nan:7F800001", "nan:FF800001", "nan:7FBFFFFF"])
                self.assertEqual(E.create(document, ext, build), data)
                self.assertEqual(E.encode(data, ext, build, document), data)
                quiet, _ = file_with(build, (0, 0, 0))
                self.assertEqual(E.encode(quiet, ext, build, document), data)  # written as the texts say
        self.both(check)

    def test_tree_rewrite(self):
        """The generic tree keeps a record's bytes when it is written again."""
        def check():
            for build in BUILDS:
                data, ext = file_with(build, SIGNALLING)
                self.assertEqual(L.write_tree(L.parse_tree(data, ext, build)), data)
        self.both(check)


class Version(unittest.TestCase):
    def test_version(self):
        self.assertGreaterEqual(tuple(int(p) for p in d3sno.__version__.split(".")), (0, 27, 1))
        self.assertGreaterEqual(d3sno.STAGE, 27)


if __name__ == "__main__":
    unittest.main()
