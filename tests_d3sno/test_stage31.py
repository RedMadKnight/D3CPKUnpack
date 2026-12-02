"""Stage 31 (``69_fast_open_serve.md``): faster reading of archive tables (FO1), a cache of the opened folder
(FO2) and ``d3sno serve`` (FO3). Every output stays byte-identical. Every file is synthetic, in temporary folders
outside any git working tree."""

import _libpath  # noqa: F401  (python -I: the library folder on sys.path)
import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

import builders as B
import export_fixture as F
import test_stage27 as S27
import d3sno
from d3sno import archive as A
from d3sno import cli
from d3sno import export as E
from d3sno import open_cache as OC
from d3sno import serve as SV
from d3sno.binary import BitReader, FormatError

LIBRARY = Path(d3sno.__file__).resolve().parent.parent


def old_lower(name: str) -> str:
    """The reading before ``69``: one character at a time."""
    return "".join(chr(ord(c) + 32) if "A" <= c <= "Z" else c for c in name)


def old_tables(data, h):
    """The field-by-field reading before ``69`` (``BitReader``)."""
    bits = BitReader(data, h.header_size)
    files = [(bits.read(64), bits.read(h.size_bits), bits.read(h.copies_bits), bits.read(h.first_location_bits))
             for _ in range(h.file_count)]
    bits.align()
    locations = [bits.read(h.location_bits) for _ in range(h.location_count)]
    bits.align()
    offsets, index = [], []
    if h.compressed:
        offsets = [bits.read(h.location_bits) for _ in range(h.comp_sector_count)]
        bits.align()
        index = [bits.read(h.sector_index_bits) for _ in range(h.decomp_sector_count)]
        bits.align()
    return files, locations, offsets, index, bits.bit >> 3


def names(count, start=0):
    return {f"Actor\\Name_{k:05d}_{'ÄÖ' if k % 7 == 0 else 'x'}.acr" + ("|enUS" if k % 5 == 0 else ""):
            bytes([k % 251]) * (k % 13 + 1) for k in range(start, start + count)}


def files_out(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*")
            if p.is_file() and OC.DEFAULT_DIR not in p.relative_to(root).parts}


class Tables(unittest.TestCase):
    """FO1."""

    def test_same_tables_as_field_by_field(self):
        for flags in (0, 2):
            for order, version in (("<", 7), (">", 7), (">", 6)):
                with self.subTest(flags=flags, order=order, version=version):
                    data = A.write_archive(names(300), version=version, order=order, flags=flags)
                    cpk = A.read_archive(data)
                    files, locations, offsets, index, end = old_tables(data, cpk.header)
                    self.assertEqual([(e.hash, e.size, e.count, e.first) for e in cpk.files], files)
                    self.assertEqual((cpk.locations, cpk.sector_offsets, cpk.sector_index), (locations, offsets, index))
                    self.assertEqual(cpk.tables_end, end + 4 * cpk.header.file_count)
                    self.assertTrue(all(e.name is not None for e in cpk.files))
                    for name, content in list(names(300).items())[:40]:
                        self.assertEqual(cpk.read_file(name), content)

    def test_lower_ascii_and_hash(self):
        for name in ("Actor\\Ghoul_A.acr", "ÄÖü\\Ñame|enUS", "[Z@`{", "", "ABCXYZ abcxyz 0123"):
            self.assertEqual(A._lower_ascii(name), old_lower(name))
            self.assertEqual(A.name_hash(name), A.fnv1a64(old_lower(name).encode("latin-1")))
        self.assertEqual(A._lower_ascii("ÀÉ"), "ÀÉ")  # non-ASCII letters stay as they are

    def test_fnv_four_bytes_a_step(self):
        def old_fnv(data):
            value = 0xCBF29CE484222325
            for byte in data:
                value = ((value ^ byte) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
            return value

        for data in (b"", b"a", b"ab", b"abc", b"abcd", b"abcde", bytes(range(256)), b"\xff" * 9):
            self.assertEqual(A.fnv1a64(data), old_fnv(data), data[:9])

    def test_hash_once(self):
        A.name_hash.cache_clear()
        with mock.patch.object(A, "fnv1a64", wraps=A.fnv1a64) as counted:
            A.name_hash("Actor\\Once.acr")
            A.name_hash("Actor\\Once.acr")
            A.name_hash("ACTOR\\ONCE.acr")  # another string: hashed once more
        self.assertEqual(counted.call_count, 2)

    def test_damaged_tables_raise_the_same_error(self):
        data = A.write_archive(names(50), version=7, order="<", flags=2)
        h = A.read_header(data)
        end = old_tables(data, h)[4]
        for cut in (h.header_size + 3, h.header_size + 200, end - 1):
            with self.subTest(cut=cut):
                short = data[:cut]
                with self.assertRaises(FormatError) as new:
                    A._read_tables(short, h)
                with self.assertRaises(FormatError) as old:
                    old_tables(short, h)
                self.assertEqual((new.exception.message, new.exception.offset),
                                 (old.exception.message, old.exception.offset))
        bad = bytearray(data)
        start = A.read_archive(data).tables_end - 4 * h.file_count
        bad[start:start + 4] = b"\xff\xff\xff\x7f"  # a name offset past the names
        with self.assertRaisesRegex(FormatError, "has no name"):
            A.read_archive(bytes(bad))

    def test_bit_records(self):
        data = bytes(range(256)) * 4
        reader = BitReader(data, 0)
        reader.bit = 5
        want = [(reader.read(3), reader.read(17), reader.read(0), reader.read(9)) for _ in range(40)]
        self.assertEqual(A._bit_records(data, 5, 40, (3, 17, 0, 9)), want)
        self.assertIsNone(A._bit_records(data, 8 * len(data) - 8, 1, (9,)))
        self.assertEqual(A._bit_records(data, 0, 3, (0,)), [(0,)] * 3)
        self.assertEqual(A._bit_records(data, 0, 0, (8,)), [])


class Base(unittest.TestCase):
    def setUp(self):
        self.root = F.temp_root(self)
        self.game = F.write_game(self.root / "game", S27.files())

    def export(self, out, **options):
        return E.export_game(self.game, self.root / out, created="X", select=["acr:A"], **options)


class Cache(Base):
    """FO2."""

    def test_same_output_and_no_table_read(self):
        plain = self.export("plain")
        self.assertEqual(plain.exit_code, 0, plain.message)
        cache = self.root / "cache"
        cold = self.export("cold", cache=cache)
        stored = sorted(p.name for p in cache.iterdir())
        self.assertEqual(len(stored), 3)  # one per archive (the index file is inside archive 1)
        with mock.patch.object(A, "read_archive", wraps=A.read_archive) as reads, \
                mock.patch.object(E.index, "parse_core_toc", wraps=E.index.parse_core_toc) as tocs:
            warm = self.export("warm", cache=cache)
        self.assertEqual(reads.call_count, 0)
        self.assertEqual(tocs.call_count, 0)
        for result in (cold, warm):
            self.assertEqual((result.exit_code, result.selected), (plain.exit_code, plain.selected))
        expected = files_out(self.root / "plain")
        self.assertEqual(files_out(self.root / "cold"), expected)
        self.assertEqual(files_out(self.root / "warm"), expected)
        for name in stored:  # JSON, never pickle
            document = json.loads((cache / name).read_bytes())
            self.assertEqual(document["format"], OC.FORMAT)
            self.assertNotIn(b"pickle", (cache / name).read_bytes())

    def test_touched_archive_is_read_again(self):
        cache = self.root / "cache"
        self.export("one", cache=cache)
        target = self.game / "Arc2.cpk"
        stat = target.stat()
        os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
        sizes = []
        original = A.read_archive

        def counting(data, *args, **kwargs):
            sizes.append(len(data))
            return original(data, *args, **kwargs)

        with mock.patch.object(A, "read_archive", counting):
            result = self.export("two", cache=cache)
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(sizes, [target.stat().st_size])  # only the touched archive
        self.assertEqual(files_out(self.root / "two"), files_out(self.root / "one"))
        with mock.patch.object(A, "read_archive", wraps=A.read_archive) as reads:
            self.export("three", cache=cache)
        self.assertEqual(reads.call_count, 0)  # the replaced entry is used again

    def test_other_version_is_read_again(self):
        cache = self.root / "cache"
        self.export("one", cache=cache)
        with mock.patch.object(OC, "__version__", "0.0.1"), \
                mock.patch.object(A, "read_archive", wraps=A.read_archive) as reads:
            self.export("two", cache=cache)
        self.assertEqual(reads.call_count, 3)

    def test_damaged_file(self):
        cache = self.root / "cache"
        self.export("one", cache=cache)
        target = OC.OpenCache(cache).file_of(self.game / "Arc3.cpk")
        good = json.loads(target.read_bytes())

        def changed(change) -> bytes:
            document = json.loads(json.dumps(good))
            change(document["payload"]["tables"])
            return json.dumps(document).encode()

        notes = []
        for n, damage in enumerate((
                b"{not json",
                changed(lambda t: t.__setitem__("header", {})),
                changed(lambda t: t["header"].__setitem__("crc", t["header"]["crc"] ^ 1)),  # another header
                changed(lambda t: t["files"][1].__setitem__(0, "12")),  # a size that is not an integer
                changed(lambda t: t["files"][4].__setitem__(0, 7)),  # a name that is not a string
        )):
            with self.subTest(damage=damage[:10]):
                target.write_bytes(damage)
                notes.clear()
                with mock.patch.object(A, "read_archive", wraps=A.read_archive) as reads:
                    result = self.export(f"two_{n}", cache=cache, note=notes.append)
                self.assertEqual(result.exit_code, 0)
                self.assertEqual(reads.call_count, 1)
                self.assertEqual(len(notes), 1)
                self.assertIn("ignored", notes[0])
                self.assertEqual(json.loads(target.read_bytes())["format"], OC.FORMAT)  # written again
                self.assertEqual(files_out(self.root / f"two_{n}"), files_out(self.root / "one"))

    def test_git_tree_refused(self):
        repo = self.root / "repo"
        (repo / ".git").mkdir(parents=True)
        result = self.export("out", cache=repo / "cache")
        self.assertEqual(result.exit_code, E.EXIT_REFUSED)
        self.assertIn("git working tree", result.message)
        self.assertFalse((repo / "cache").exists())
        self.assertFalse((self.root / "out").exists())
        self.assertEqual(self.export("out", cache=repo / "cache", force=True).exit_code, 0)

    def test_refusal_writes_nothing(self):
        result = E.export_game(self.game, self.root / "out", select=["acr:Nope"], cache=self.root / "out" / "c")
        self.assertEqual(result.exit_code, E.EXIT_REFUSED)
        self.assertFalse((self.root / "out").exists())

    def test_cli_default_and_apply(self):
        out = self.root / "cli"
        with mock.patch("sys.stdout", io.StringIO()), mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(cli.main(["export", str(self.game), "--out", str(out), "--select", "acr:A"]), 0)
        self.assertTrue(any((out / OC.DEFAULT_DIR).iterdir()))
        self.assertEqual(files_out(out), {**files_out(out)})
        from d3sno import apply as AP
        result = AP.apply_export(self.game, out, self.root / "applied")
        self.assertEqual(result.exit_code, 0, result.message)
        self.assertEqual(result.report["unmanaged"], [])  # the cache is not part of the export

    def test_links_and_list(self):
        from d3sno import links
        cache = OC.OpenCache(self.root / "lc")
        first = links.build_index(self.game, cache=cache).to_json()
        with mock.patch.object(A, "read_archive", wraps=A.read_archive) as reads:
            again = links.build_index(self.game, cache=OC.OpenCache(self.root / "lc")).to_json()
        self.assertEqual((reads.call_count, again), (0, first))
        outputs = []
        for _ in range(2):
            stream = io.StringIO()
            with mock.patch("sys.stdout", stream):
                self.assertEqual(cli.main(["list", str(self.game / "Arc2.cpk"), "--cache", str(self.root / "lc2")]), 0)
            outputs.append(stream.getvalue())
        stream = io.StringIO()
        with mock.patch("sys.stdout", stream):
            cli.main(["list", str(self.game / "Arc2.cpk")])
        self.assertEqual(outputs, [stream.getvalue()] * 2)


def run_serve(game: Path, lines, *extra) -> tuple[int, list, str]:
    """``d3sno serve`` through pipes."""
    env = {**os.environ, "PYTHONPATH": str(LIBRARY), "PYTHONIOENCODING": "utf-8"}
    done = subprocess.run([sys.executable, "-B", "-m", "d3sno", "serve", str(game), "--build", "switch", *extra],
                          input="".join(line + "\n" for line in lines), capture_output=True, text=True, env=env,
                          timeout=300, cwd=str(LIBRARY))
    return done.returncode, [json.loads(line) for line in done.stdout.splitlines()], done.stderr


class Serve(Base):
    """FO3."""

    def test_requests(self):
        out_a, out_b = self.root / "sa", self.root / "sb"
        code, answers, err = run_serve(self.game, [
            json.dumps({"id": 1, "cmd": "export", "out": str(out_a), "select": ["acr:A"]}),
            "{not json",
            json.dumps({"id": 2, "cmd": "nope"}),
            json.dumps({"id": "x", "cmd": "export", "out": str(out_b), "select": ["acr:B"], "skip_existing": True}),
            json.dumps({"cmd": "export", "out": str(self.root / "sc"), "select": ["acr:Nope"]}),
            json.dumps({"id": 4, "cmd": "list", "pattern": "*.ACR"}),
            json.dumps({"id": 5, "cmd": "quit"}),
            json.dumps({"id": 6, "cmd": "list"}),  # after quit: not read
        ], "--cache", str(self.root / "cache"))
        self.assertEqual(code, 0, err)
        self.assertEqual(answers[0], {"ready": True, "archives": 3, "build": "switch", "version": d3sno.__version__})
        self.assertEqual([(a["id"], a["ok"]) for a in answers[1:]],
                         [(1, True), (None, False), (2, False), ("x", True), (None, False), (4, True), (5, True)])
        self.assertIn("unknown cmd", answers[3]["error"])
        self.assertIn("acr:Nope", answers[5]["error"])
        self.assertEqual(answers[6]["result"], {"names": ["Actor\\A.acr", "Actor\\B.acr"]})
        for out, name, answer in ((out_a, "acr:A", answers[1]), (out_b, "acr:B", answers[4])):
            # the same as one ``export --select`` run
            alone = E.export_game(self.game, self.root / f"alone_{name[-1]}", created="X", select=[name])
            self.assertEqual(answer["result"], alone.selected)
            got, want = files_out(out), files_out(self.root / f"alone_{name[-1]}")
            self.assertEqual(sorted(got), sorted(want))
            for path in got:
                if path != "manifest.json":  # ``created`` differs
                    self.assertEqual(got[path], want[path], path)
        self.assertFalse((self.root / "sc").exists())

    def test_end_of_input(self):
        code, answers, _ = run_serve(self.game, [json.dumps({"id": 1, "cmd": "list", "pattern": "*.tex"})])
        self.assertEqual(code, 0)
        self.assertTrue(answers[0]["ready"])
        self.assertEqual(len(answers[1]["result"]["names"]), 3)

    def test_open_folder_stays_open(self):
        """An export with an open folder leaves it open for the next one, and ``list`` answers sorted."""
        folder = E.OpenFolder(self.game).open()
        self.addCleanup(folder.close)
        for n in range(2):
            result = E.export_game(self.game, self.root / f"f{n}", created="X", select=["acr:A"], folder=folder)
            self.assertEqual(result.exit_code, 0, result.message)
        self.assertEqual(files_out(self.root / "f0"), files_out(self.root / "f1"))
        self.assertEqual(len(folder.handles), 3)  # the runs did not close the folder's archives
        every = SV._names(folder, None, "*")
        self.assertEqual(every, sorted({e.name for c in folder.all_archives.values() for e in c.files}))
        self.assertGreater(len(every), 10)

    def test_in_process_and_refusal(self):
        stdout, stderr = io.StringIO(), io.StringIO()
        code = SV.serve(self.game, build="ps3", stdin=io.StringIO(""), stdout=stdout, stderr=stderr)
        self.assertEqual((code, stdout.getvalue()), (2, ""))
        self.assertIn("--build ps3", stderr.getvalue())
        stdout = io.StringIO()
        code = SV.serve(self.game, stdin=io.StringIO('[1]\n\n{"id": 9, "cmd": "export", "out": ""}\n'), stdout=stdout,
                        stderr=io.StringIO())
        lines = [json.loads(l) for l in stdout.getvalue().splitlines()]
        self.assertEqual(code, 0)
        self.assertEqual([(l.get("id"), l.get("ok")) for l in lines[1:]], [(None, False), (9, False)])


class Version(unittest.TestCase):
    def test_version(self):
        self.assertGreaterEqual(tuple(int(p) for p in d3sno.__version__.split(".")), (0, 31, 0))
        self.assertGreaterEqual(d3sno.STAGE, 31)


if __name__ == "__main__":
    unittest.main()
