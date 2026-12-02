"""CPK archives, versions 6 and 7: reader, verifier, writer, rebuild and overlay lookup."""

from __future__ import annotations

import bisect
import hashlib
import io
import os
import struct
from .binary import fstruct  # ``65`` AM1, AM2: float32 NaNs by their stored bits
import tempfile
import threading
import time
import zlib
from collections import OrderedDict, deque
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Iterable, Mapping, Sequence

from .binary import BitReader, BitWriter, ByteView, FormatError

CPK_MAGIC = 0xA1B2C3D4
FLAG_COMPRESSED = 0x02
FLAG_COMPACT = 0x08
FLAG_RUNTIME_MASK = 0x35
V6_READ_SECTOR = 0x10000
V6_COMP_SECTOR = 0x4000
MAX_READ_SECTOR = 0x10000
MAX_COMP_SECTOR = 0x4000
MAX_PACKET_PLAIN = 0x10000
ZLIB_LEVEL = 9
_BIT_14 = 0x4000
CIPHER_SEED = 0x873AE8E53C11D761
_MASK64 = 0xFFFFFFFFFFFFFFFF
_MIN_SLOT_ROOM = 64
COPY_CHUNK = 16 * 1024 * 1024  # ``47`` Y1: at most this many bytes per read when copying
VIEW_WINDOW = 1024 * 1024  # Y1: bytes of a source stream read ahead for the packer
FEED_CHUNK = 0x1000  # ``48`` Z4: input fed to an incremental compressor per step
SEGMENT_SIZE = 8 * 1024 * 1024  # ``51`` AB7: plain bytes of a segment of the segmented layout
LAYOUTS = ("default", "segmented")  # ``51`` AB7
_SEED_BYTES = CIPHER_SEED.to_bytes(8, "little")

# Archive priorities on switch, for callers that overlay archives.
SWITCH_PRIORITIES = {
    "hotfix": 12,
    "CoreCommon": 8,
    "CoreCommon.locale": 9,
    "Common": 6,
    "Common.locale": 7,
    "ClientCommon": -4,
    "ServerCommon": -4,
    "act": -4,
    "ClientCommon.locale": -3,
    "ServerCommon.locale": -3,
    "act.locale": -3,
    "cutscene": -6,
}


def fnv1a64(data: bytes) -> int:
    """FNV-1a 64. ``69`` FO1: four bytes per step, masked once a step (an XOR with a byte and a multiplication
    give the same value modulo 2**64 whether the bits above are kept or not)."""
    value = 0xCBF29CE484222325
    prime, mask = 0x100000001B3, _MASK64
    it = iter(data)
    for a, b, c, d in zip(it, it, it, it):
        value = ((((((((value ^ a) * prime) ^ b) * prime) ^ c) * prime) ^ d) * prime) & mask
    for byte in data[len(data) - len(data) % 4:]:
        value = ((value ^ byte) * prime) & mask
    return value


# ``69`` FO1: A..Z lowered in one call; every other character (non-ASCII too) stays as it is
_LOWER_ASCII = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def _lower_ascii(name: str) -> str:
    return name.translate(_LOWER_ASCII)


@lru_cache(maxsize=1 << 21)
def name_hash(name: str) -> int:
    """FNV-1a 64 of the lower-cased name, ``|locale`` suffix included. ``69`` FO1: each name is hashed once per
    run (cached)."""
    return fnv1a64(_lower_ascii(name).encode("latin-1"))


def decrypt_packet(stored: bytes) -> bytes:
    """The packet cipher: byte i is XORed with the low byte of a 64-bit state that starts at
    ``CIPHER_SEED`` and shifts each stored byte in from the top. So the key byte is byte i of the
    seed for i < 8 and stored byte i - 8 after (``48`` Z4: computed on whole integers, not byte by
    byte; the result is the same)."""
    n = len(stored)
    if not n:
        return b""
    stored = bytes(stored)
    key = (_SEED_BYTES + stored[:-8])[:n]
    return (int.from_bytes(stored, "little") ^ int.from_bytes(key, "little")).to_bytes(n, "little")


def encrypt_packet(plain: bytes) -> bytes:
    """The inverse of ``decrypt_packet``: stored byte i is plain byte i XOR stored byte i - 8 (the
    seed byte for i < 8), so it is the XOR of every eighth plain byte up to i and of one seed byte
    (``48`` Z4: a prefix XOR in strides of 64 bits)."""
    n = len(plain)
    if not n:
        return b""
    value = int.from_bytes(bytes(plain), "little")
    shift = 64
    while shift < 8 * n:
        value ^= value << shift
        shift *= 2
    value &= (1 << (8 * n)) - 1
    seed = int.from_bytes((_SEED_BYTES * (n // 8 + 1))[:n], "little")
    return (value ^ seed).to_bytes(n, "little")


# --- Z4: worker threads -----------------------------------------------------------------------

def default_jobs() -> int:
    """``48`` Z4: the default number of workers, the number of processors."""
    return os.cpu_count() or 1


class Workers:
    """``48`` Z4: a pool of ``jobs`` threads for compression and inflation (zlib releases the
    interpreter lock while it works). At most ``2 × jobs`` pieces of work are in flight: submitted
    and not yet taken or dropped. ``jobs`` 1 has no pool (the single-thread path). Use it as a
    context manager: leaving it cancels what has not started and waits for the rest; an exception
    raised in a worker is raised again by ``take``, ``drop`` (when the work has finished) or on
    leaving (when nothing else is being raised)."""

    def __init__(self, jobs: int | None = 1) -> None:
        self.jobs = max(1, int(jobs or 1))
        self.limit = 2 * self.jobs
        self.pool = ThreadPoolExecutor(self.jobs, thread_name_prefix="d3sno") if self.jobs > 1 else None
        self.flight: set = set()
        self.dropped: list = []
        # ``51`` AB7: the use of the workers (``--profile``)
        self.submitted = self.taken = self.drop_count = self.refused = 0
        self.waited = 0.0
        self._lock = threading.Lock()
        self.per_thread: dict[str, list] = {}  # ``52`` AC5: thread name -> [pieces done, seconds busy]
        self.files_ahead = self.files_self = 0  # ``53`` AD3: source files read ahead / by the packer itself
        # ``57`` AG3: work cancelled before it ran (dropped, or still queued at ``close``): after ``close`` the
        # pieces done by the workers plus these equal the pieces submitted
        self.cancelled = 0

    def __bool__(self) -> bool:
        return self.pool is not None

    def submit(self, fn, *args):
        """The future of ``fn(*args)``, or None when there is no pool or ``2 × jobs`` are in flight. ``52``
        AC5: dropped work that is still running counts as in flight (its memory is held until it ends)."""
        if self.pool is None:
            return None
        self._prune()
        if len(self.flight) + len(self.dropped) >= self.limit:
            self.refused += 1
            return None
        future = self.pool.submit(self._timed, fn, args)
        self.flight.add(future)
        self.submitted += 1
        return future

    def take(self, future):
        """The result of submitted work (waits for it; the wait is counted)."""
        self.flight.discard(future)
        self.taken += 1
        if future.done():
            return future.result()
        started = time.perf_counter()
        try:
            return future.result()
        finally:
            self.waited += time.perf_counter() - started

    def _timed(self, fn, args):
        started = time.perf_counter()
        try:
            return fn(*args)
        finally:
            name = threading.current_thread().name
            with self._lock:
                row = self.per_thread.setdefault(name, [0, 0.0])
                row[0] += 1
                row[1] += time.perf_counter() - started

    def stats(self) -> dict:
        """``51`` AB7: work submitted, taken, dropped and refused (no room in flight), and the seconds
        the packer waited for work it took; ``52`` AC5: per worker thread (by start order) the pieces of
        work it did and the seconds it was busy; ``53`` AD3: the source files read ahead by the workers and
        those the packer read itself; ``57`` AG3: the work cancelled before it ran. After ``close`` the counts
        are final: every worker has finished, and ``submitted`` = the ``done`` of every worker + ``cancelled``."""
        with self._lock:
            threads = [{"done": row[0], "busy_seconds": round(row[1], 3)}
                       for _, row in sorted(self.per_thread.items(), key=lambda kv: _thread_order(kv[0]))]
        return {"jobs": self.jobs, "submitted": self.submitted, "taken": self.taken, "dropped": self.drop_count,
                "no_room": self.refused, "waited_seconds": round(self.waited, 3), "per_worker": threads,
                "files_read_ahead": self.files_ahead, "files_read_by_packer": self.files_self,
                "cancelled": self.cancelled}

    def drop(self, future) -> None:
        """Work whose result is not needed."""
        self.flight.discard(future)
        self.drop_count += 1
        if future.cancel():
            self.cancelled += 1
        else:
            if future.done():
                future.result()  # raises the worker's exception
            else:
                self.dropped.append(future)
        self._prune()

    def _prune(self) -> None:
        """``52`` AC5: dropped work that has ended is let go (with its result: no memory is held for it);
        its exception is raised."""
        if not self.dropped:
            return
        running = []
        for future in self.dropped:
            if not future.done():
                running.append(future)
            elif not future.cancelled() and future.exception() is not None:
                self.dropped = [f for f in self.dropped if f is not future]
                raise future.exception()
        self.dropped = running

    def close(self, raising: bool = False) -> None:
        if self.pool is None:
            return
        self.pool.shutdown(wait=True, cancel_futures=True)
        left = [*self.flight, *self.dropped]
        self.flight, self.dropped = set(), []
        self.cancelled += sum(1 for future in left if future.cancelled())  # ``57`` AG3
        if not raising:
            for future in left:
                if not future.cancelled() and future.exception() is not None:
                    raise future.exception()

    def __enter__(self) -> "Workers":
        return self

    def __exit__(self, kind, value, trace) -> None:
        self.close(raising=kind is not None)


def _thread_order(name: str):
    """Worker threads by start order (``d3sno_0``, ``d3sno_1``, ...)."""
    tail = name.rsplit("_", 1)[-1]
    return (0, int(tail), name) if tail.isdigit() else (1, 0, name)


def workers_text(stats: dict) -> str:
    """``51`` AB7, ``52`` AC5: the ``--profile`` statistics of the workers on one line (per worker: pieces
    of work done and seconds busy)."""
    parts = [f"{k} {v}" for k, v in stats.items() if k != "per_worker"]
    for i, row in enumerate(stats.get("per_worker") or []):
        parts.append(f"worker {i} done {row.get('done')} busy {row.get('busy_seconds')} s")
    return ", ".join(parts)


def as_workers(jobs) -> Workers:
    """A ``Workers`` as it is; a number of jobs (None: 1) as a new one."""
    return jobs if isinstance(jobs, Workers) else Workers(jobs)


SECTOR_BATCH = 8  # ``48`` Z4: source sectors inflated by one piece of work
# ``53`` AD3: a source file of fewer plain bytes is read and inflated by the packer itself, never ahead
AHEAD_MIN_FILE = 256 * 1024


class _SectorsAhead:
    """``48`` Z4: source sectors inflated (and decrypted) by the workers ahead of the reader, in
    batches of ``SECTOR_BATCH`` slots (one piece of work each: fewer hand-overs between threads). The
    reader asks for slot ``k``; the batches after its batch are submitted while there is room in flight."""

    def __init__(self, archive: "CpkArchive", workers: Workers) -> None:
        self.archive = archive
        self.workers = workers
        self.futures: dict[int, object] = {}  # batch -> future of its SectorData list
        self.done: dict[int, SectorData] = {}  # slots of the last batch taken
        self.count = len(archive.sector_offsets)
        # ``53`` AD3: the source file being read (its stream offset) and the last slot work ahead may reach
        # (None: no file named, every slot, as the counting pass; -1: a small file, no work ahead)
        self.current: int | None = None
        self.until: int | None = None
        self.seen: set[int] = set()
        self.files_ahead = self.files_self = 0

    def file(self, offset: int, size: int) -> None:
        """``53`` AD3: the packer reads the source file at stream ``offset`` of ``size`` plain bytes: a large
        one is inflated ahead by the workers (its own sectors only), a small one by the packer itself."""
        if offset == self.current:
            return
        self.current = offset
        large = size >= AHEAD_MIN_FILE
        if offset not in self.seen:
            self.seen.add(offset)
            if large:
                self.files_ahead += 1
            else:
                self.files_self += 1
        if not large:
            self.until = -1
            return
        offsets = self.archive.sector_offsets
        self.until = bisect.bisect_right(offsets, offset + size - 1) - 1

    def _batch(self, batch: int) -> list:
        decode = self.archive._decode_sector
        return [decode(s) for s in range(batch * SECTOR_BATCH, min((batch + 1) * SECTOR_BATCH, self.count))]

    def take(self, slot: int):
        if slot in self.done:
            return self.done.pop(slot)
        batch = slot // SECTOR_BATCH
        future = self.futures.pop(batch, None)
        if future is None:
            return None
        self.done = dict(enumerate(self.workers.take(future), batch * SECTOR_BATCH))
        return self.done.pop(slot, None)

    def plan(self, slot: int) -> None:
        batch = slot // SECTOR_BATCH
        for stale in [b for b in self.futures if b <= batch]:
            self.workers.drop(self.futures.pop(stale))
        if self.until is not None and self.until < 0:
            return  # ``53`` AD3: a small file: the packer reads it itself
        last = (self.count - 1) // SECTOR_BATCH
        if self.until is not None:
            last = min(last, self.until // SECTOR_BATCH)
        for following in range(batch + 1, min(batch + 1 + self.workers.limit, last + 1)):
            if following in self.futures:
                continue
            future = self.workers.submit(self._batch, following)
            if future is None:
                break
            self.futures[following] = future

    def close(self) -> None:
        for future in self.futures.values():
            self.workers.drop(future)
        self.futures.clear()
        self.done.clear()


class reading_ahead:
    """``48`` Z4: while in this block, ``archive`` inflates its sectors ahead in ``workers``."""

    def __init__(self, archive: "CpkArchive", workers: Workers) -> None:
        self.archive, self.workers = archive, workers

    def __enter__(self):
        if self.workers and self.archive.header.compressed:
            self.archive._ahead = _SectorsAhead(self.archive, self.workers)
        return self

    def __exit__(self, kind, value, trace) -> None:
        ahead = self.archive._ahead
        self.archive._ahead = None
        if ahead is not None:
            self.workers.files_ahead += ahead.files_ahead  # ``53`` AD3
            self.workers.files_self += ahead.files_self
            try:
                ahead.close()
            except Exception:
                if kind is None:
                    raise


def _ceil_div(a: int, b: int) -> int:
    return (a + b - 1) // b


@dataclass
class CpkHeader:
    order: str
    version: int
    stream_size: int
    flags: int
    file_count: int
    location_count: int
    header_sector: int
    size_bits: int
    copies_bits: int
    first_location_bits: int
    location_bits: int
    sector_offset_bits: int
    sector_index_bits: int
    crc: int
    read_sector: int
    comp_sector: int
    reserved: int
    # v6 only: the word at 0x3C. Its meaning is not settled; see QUESTIONS.md.
    word_3c: int
    file_size: int

    @property
    def header_size(self) -> int:
        return 64 if self.version == 6 else 72

    @property
    def build(self) -> str:
        """Version 6 is ps3; version 7 is Switch little-endian and x360 big-endian (X2, X12)."""
        if self.version == 6:
            return "ps3"
        return "x360" if self.order == ">" else "switch"

    @property
    def compressed(self) -> bool:
        return bool(self.flags & FLAG_COMPRESSED)

    @property
    def start(self) -> int:
        """File position of the sector region."""
        if self.flags & FLAG_COMPACT:
            return self.header_sector
        return self.header_sector * self.read_sector

    @property
    def comp_sector_count(self) -> int:
        return _ceil_div(max(self.file_size - self.start, 0), self.comp_sector)

    @property
    def decomp_sector_count(self) -> int:
        return _ceil_div(self.stream_size, self.comp_sector)


@dataclass
class CpkFile:
    hash: int
    size: int
    count: int
    first: int
    name: str | None = None


@dataclass
class Packet:
    slot: int
    offset: int
    declared: int
    stored: int
    encrypted: bool
    inflated: int
    cut: bool
    padded: int  # zero bytes added because a cut packet stopped short
    excess: int  # bytes inflated past the declared size and dropped
    underrun: int  # a finished stream gave this many bytes fewer than declared


@dataclass
class SectorData:
    data: bytes
    packets: list[Packet]
    expected: int

    @property
    def length_ok(self) -> bool:
        return len(self.data) == self.expected


def read_header(data: bytes) -> CpkHeader:
    head = bytes(data[:4])
    if head == b"\xA1\xB2\xC3\xD4":
        order = ">"
    elif head == b"\xD4\xC3\xB2\xA1":
        order = "<"
    else:
        raise FormatError("bad CPK magic", 0)
    view = ByteView(data, order)
    version = view.u32(4, "version")
    if version not in (6, 7):
        raise FormatError(f"unknown CPK version {version}", 4)
    view.need(0, 64 if version == 6 else 72, "CPK header")
    fields = view.unpack("11I", 0x10, "CPK header")
    word_3c = view.u32(0x3C)
    if version == 6:
        read_sector, comp_sector, reserved = V6_READ_SECTOR, V6_COMP_SECTOR, 0
    else:
        read_sector, comp_sector, reserved = word_3c, view.u32(0x40), view.u32(0x44)
        if read_sector == 0:
            raise FormatError("read sector size is zero", 0x3C)
        if comp_sector == 0:
            raise FormatError("comp sector size is zero", 0x40)
    return CpkHeader(
        order, version, view.u64(8), fields[0], fields[1], fields[2], fields[3], fields[4],
        fields[5], fields[6], fields[7], fields[8], fields[9], fields[10],
        read_sector, comp_sector, reserved, word_3c, len(data),
    )


def header_problems(h: CpkHeader) -> list[str]:
    """Header sanity checks that do not depend on the tables."""
    problems = []
    if h.flags & FLAG_RUNTIME_MASK:
        problems.append(f"runtime flag bits set on disk: 0x{h.flags:X}")
    if h.flags not in (0, 2, 10):
        problems.append(f"unexpected flags value {h.flags}")
    if (h.version, h.order) not in ((6, ">"), (7, "<"), (7, ">")):  # x360: version 7 big-endian (X12)
        problems.append(f"version {h.version} with byte order {h.order!r}")
    if h.read_sector > MAX_READ_SECTOR:
        problems.append(f"read sector 0x{h.read_sector:X} above 0x10000")
    if h.comp_sector > MAX_COMP_SECTOR:
        problems.append(f"comp sector 0x{h.comp_sector:X} above 0x4000")
    if h.reserved:
        problems.append(f"reserved word is 0x{h.reserved:X}")
    return problems


def width_problems(h: CpkHeader) -> list[str]:
    problems = []
    if h.compressed:
        if h.sector_offset_bits != h.location_bits:
            problems.append(
                f"sectorOffsetBits {h.sector_offset_bits} != locationBits {h.location_bits}"
            )
        want = h.comp_sector_count.bit_length()
        if h.sector_index_bits != want:
            problems.append(f"sectorIndexBits {h.sector_index_bits} != bit_length {want}")
    return problems


@dataclass
class CpkArchive:
    data: bytes
    header: CpkHeader
    files: list[CpkFile]
    locations: list[int]
    sector_offsets: list[int]
    sector_index: list[int]
    name_offsets: list[int]
    names: list[str]
    tables_end: int
    by_hash: dict[int, CpkFile] = field(default_factory=dict)
    _cache: OrderedDict = field(default_factory=OrderedDict, repr=False)
    _ahead: object = field(default=None, repr=False, compare=False)  # Z4: a ``_SectorsAhead``

    def find(self, name: str | int) -> CpkFile | None:
        return self.by_hash.get(name if isinstance(name, int) else name_hash(name))

    def read_file(self, file: str | int | CpkFile, copy: int = 0, strict: bool = True) -> bytes:
        entry = file if isinstance(file, CpkFile) else self.find(file)
        if entry is None:
            raise FormatError(f"no such file: {file!r}")
        if not 0 <= copy < entry.count:
            raise FormatError(f"file has no copy {copy}")
        index = entry.first + copy
        if index >= len(self.locations):
            raise FormatError(f"location {index} past the location table")
        return self.read_stream(self.locations[index], entry.size, strict)

    def read_stream(self, offset: int, size: int, strict: bool = True) -> bytes:
        h = self.header
        if offset < 0 or size < 0 or offset + size > h.stream_size:
            raise FormatError(f"stream range 0x{offset:X}+0x{size:X} outside stream", offset)
        if size == 0:
            return b""
        if not h.compressed:
            pos = h.start + offset
            if pos + size > len(self.data):
                raise FormatError("raw payload runs past the end", pos)
            return bytes(self.data[pos:pos + size])
        k = bisect.bisect_right(self.sector_offsets, offset) - 1
        if k < 0:
            raise FormatError("no sector holds this stream offset", offset)
        parts = []
        remaining = size
        cursor = offset
        while remaining:
            if k >= len(self.sector_offsets):
                raise FormatError("stream range past the last sector", cursor)
            sector = self.sector(k)
            if strict and not sector.length_ok:
                raise FormatError(
                    f"sector {k} inflated to {len(sector.data)} bytes, "
                    f"its offset gap is {sector.expected}",
                    self.slot_position(k),
                )
            inner = cursor - self.sector_offsets[k]
            part = sector.data[inner:inner + remaining]
            if inner >= 0 and part:
                parts.append(part)
                cursor += len(part)
                remaining -= len(part)
            k += 1
        return b"".join(parts)

    def slot_position(self, slot: int) -> int:
        return self.header.start + slot * self.header.comp_sector

    def sector_length(self, slot: int) -> int:
        """Expected inflated length: the gap to the next sector offset."""
        offsets = self.sector_offsets
        stop = offsets[slot + 1] if slot + 1 < len(offsets) else self.header.stream_size
        return stop - offsets[slot]

    def sector(self, slot: int) -> SectorData:
        cached = self._cache.get(slot)
        if cached is not None:
            self._cache.move_to_end(slot)
            return cached
        ahead = self._ahead
        result = ahead.take(slot) if ahead is not None else None
        if ahead is not None:
            ahead.plan(slot)
        if result is None:
            result = self._decode_sector(slot)
        self._cache[slot] = result
        if len(self._cache) > 8:
            self._cache.popitem(last=False)
        return result

    def _decode_sector(self, slot: int) -> SectorData:
        h = self.header
        data = self.data
        pos = self.slot_position(slot)
        end = min(pos + h.comp_sector, len(data))
        parts: list[bytes] = []
        packets: list[Packet] = []
        while end - pos >= 7:
            low, high, word = fstruct.unpack_from(h.order + "HHH", data, pos)
            stored = word & 0x7FFF
            if stored == 0:
                if low or high or packets:
                    break
                pos += 6  # an empty header before any real data is hopped
                continue
            encrypted = bool(word & 0x8000)
            declared = low | (high << 16)
            payload = pos + 6
            if encrypted:
                stored_end = min(payload + stored, end)
                feed = decrypt_packet(bytes(data[payload:stored_end]))
            else:
                stored_end = end
                feed = bytes(data[payload:end])
            inflater = zlib.decompressobj()
            try:
                out = inflater.decompress(feed)
            except zlib.error as exc:
                raise FormatError(f"packet does not inflate: {exc}", pos) from None
            cut = not inflater.eof
            if cut:
                next_pos = stored_end if encrypted else end
            else:
                next_pos = payload + len(feed) - len(inflater.unused_data)
            excess = max(len(out) - declared, 0)
            if excess:
                out = out[:declared]
            padded = underrun = 0
            if len(out) < declared:
                if cut:
                    padded = declared - len(out)
                    out += bytes(padded)
                else:
                    underrun = declared - len(out)
            parts.append(out)
            packets.append(Packet(
                slot, pos, declared, stored, encrypted, len(out) - padded,
                cut, padded, excess, underrun,
            ))
            pos = next_pos
        joined = b"".join(parts)
        expected = self.sector_length(slot)
        padded_total = sum(p.padded for p in packets)
        if padded_total and len(joined) != expected and len(joined) - padded_total == expected:
            joined = joined[:expected]
        return SectorData(joined, packets, expected)


def _bit_records(data, bit: int, count: int, widths: tuple) -> list | None:
    """``69`` FO1: ``count`` MSB-first records of the field ``widths`` from bit ``bit``, as tuples: the values one
    ``BitReader.read`` per field gives. None when the records run past the end of ``data`` (the caller then reads
    field by field, which raises the error it always raised)."""
    total = sum(widths)
    if not count:
        return []
    if not total:
        return [(0,) * len(widths)] * count
    end = bit + count * total
    if (end + 7) >> 3 > len(data):
        return None
    shifts = []
    left = total
    for width in widths:
        left -= width
        shifts.append((left, (1 << width) - 1))
    span = (total + 7) // 8 + 1
    from_bytes = int.from_bytes
    rows = []
    append = rows.append
    if len(widths) == 1:
        mask = shifts[0][1]
        for p in range(bit, end, total):
            start = p >> 3
            chunk = data[start:start + span]
            append((from_bytes(chunk, "big") >> (len(chunk) * 8 - (p & 7) - total)) & mask)
        return rows
    if len(widths) == 4:  # the file table: unrolled
        (s0, m0), (s1, m1), (s2, m2), (s3, m3) = shifts
        for p in range(bit, end, total):
            start = p >> 3
            chunk = data[start:start + span]
            value = from_bytes(chunk, "big") >> (len(chunk) * 8 - (p & 7) - total)
            append((value >> s0 & m0, value >> s1 & m1, value >> s2 & m2, value >> s3 & m3))
        return rows
    for p in range(bit, end, total):
        start = p >> 3
        chunk = data[start:start + span]
        value = from_bytes(chunk, "big") >> (len(chunk) * 8 - (p & 7) - total)
        append(tuple((value >> shift) & mask for shift, mask in shifts))
    return rows


def _read_tables(data, h: CpkHeader):
    """The file, location and sector tables: (files, locations, sector offsets, sector index, byte position after
    them). ``69`` FO1: each table in one pass (``_bit_records``); a table that runs past the end is read again
    field by field (``BitReader``), which raises the same error as before."""
    bit = h.header_size * 8
    rows = _bit_records(data, bit, h.file_count, (64, h.size_bits, h.copies_bits, h.first_location_bits))
    if rows is not None:
        files = [CpkFile(a, b, c, d) for a, b, c, d in rows]
        bit = (bit + h.file_count * (64 + h.size_bits + h.copies_bits + h.first_location_bits) + 7) & ~7
        tables = [(h.location_count, h.location_bits)]
        if h.compressed:
            tables += [(h.comp_sector_count, h.location_bits), (h.decomp_sector_count, h.sector_index_bits)]
        lists = []
        for count, width in tables:
            values = _bit_records(data, bit, count, (width,))
            if values is None:
                break
            lists.append([v[0] for v in values] if values and isinstance(values[0], tuple) else values)
            bit = (bit + count * width + 7) & ~7
        else:
            locations = lists[0]
            sector_offsets, sector_index = (lists[1], lists[2]) if h.compressed else ([], [])
            return files, locations, sector_offsets, sector_index, bit >> 3
    bits = BitReader(data, h.header_size)
    files = []
    for _ in range(h.file_count):
        file_hash = bits.read(64)
        size = bits.read(h.size_bits)
        count = bits.read(h.copies_bits)
        first = bits.read(h.first_location_bits)
        files.append(CpkFile(file_hash, size, count, first))
    bits.align()
    locations = [bits.read(h.location_bits) for _ in range(h.location_count)]
    bits.align()
    sector_offsets: list[int] = []
    sector_index: list[int] = []
    if h.compressed:
        sector_offsets = [bits.read(h.location_bits) for _ in range(h.comp_sector_count)]
        bits.align()
        sector_index = [bits.read(h.sector_index_bits) for _ in range(h.decomp_sector_count)]
        bits.align()
    return files, locations, sector_offsets, sector_index, bits.bit >> 3


def read_archive(data: bytes, strict: bool = True) -> CpkArchive:
    """Parse the tables. With ``strict`` a bad header or width raises FormatError."""
    h = read_header(data)
    if strict:
        problems = header_problems(h) + width_problems(h)
        if problems:
            raise FormatError(problems[0], 0x10)
    if h.start > len(data):
        raise FormatError(f"sector region 0x{h.start:X} past the end of the file", 0x1C)
    if h.location_count and h.location_bits == 0:
        raise FormatError("locations declared with width 0", 0x2C)
    if h.compressed and h.decomp_sector_count and h.sector_index_bits == 0:
        raise FormatError("sector index declared with width 0", 0x34)

    files, locations, sector_offsets, sector_index, pos = _read_tables(data, h)
    view = ByteView(data, h.order)
    view.need(pos, h.file_count * 4, "name offsets")
    name_offsets = list(view.unpack(f"{h.file_count}I", pos, "name offsets"))
    blob_start = pos + h.file_count * 4
    if blob_start > h.start:
        raise FormatError("tables run into the sector region", blob_start)
    blob = bytes(data[blob_start:h.start])
    names = []
    for offset in name_offsets:
        end = blob.find(b"\0", offset)
        if offset >= len(blob) or end < 0:
            raise FormatError(f"name offset {offset} has no name", blob_start + offset)
        names.append(blob[offset:end].decode("latin-1"))
    by_hash: dict[int, CpkFile] = {}
    for entry in files:
        by_hash.setdefault(entry.hash, entry)
    for name in names:
        entry = by_hash.get(name_hash(name))
        if entry is not None:
            entry.name = name
    return CpkArchive(
        data, h, files, locations, sector_offsets, sector_index, name_offsets, names,
        blob_start, by_hash,
    )


# --- Verification ---------------------------------------------------------------------

CHECK_NAMES = (
    "header", "widths", "order", "names", "crc", "sector_tables", "packets",
    "sector_lengths", "stream", "locations", "copies",
)


@dataclass
class CheckResult:
    name: str
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    skipped: bool = False

    @property
    def ok(self) -> bool:
        return not self.problems


@dataclass
class VerifyReport:
    checks: dict[str, CheckResult]
    packets: int = 0
    encrypted_packets: int = 0
    cut_packets: int = 0
    padded_bytes: int = 0

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.checks.values())

    def format(self, limit: int = 10) -> str:
        lines = []
        for check in self.checks.values():
            state = "SKIP" if check.skipped else "OK" if check.ok else "FAIL"
            lines.append(f"{state:4} {check.name}")
            lines.extend(f"     ! {p}" for p in check.problems[:limit])
            if len(check.problems) > limit:
                lines.append(f"     ! ... {len(check.problems) - limit} more")
            lines.extend(f"     - {n}" for n in check.notes[:limit])
        lines.append(
            f"packets {self.packets}, encrypted {self.encrypted_packets}, "
            f"cut {self.cut_packets}, zero-padded bytes {self.padded_bytes}"
        )
        return "\n".join(lines)


def verify_archive(data: bytes, allow_gaps: bool = False) -> VerifyReport:
    """Run every check separately. Stream gaps become notes with ``allow_gaps``."""
    report = VerifyReport({name: CheckResult(name) for name in CHECK_NAMES})
    checks = report.checks
    try:
        archive = read_archive(data, strict=False)
    except FormatError as exc:
        checks["header"].problems.append(str(exc))
        for name in CHECK_NAMES[1:]:
            checks[name].skipped = True
        return report
    h = archive.header
    checks["header"].problems.extend(header_problems(h))
    excess = (h.file_size - h.start) % h.comp_sector
    if excess:
        checks["header"].notes.append(
            f"file does not end on a slot boundary ({excess} bytes into the last slot)"
        )
    checks["widths"].problems.extend(width_problems(h))
    _check_order(archive, checks["order"])
    _check_names(archive, checks["names"])
    crc = zlib.crc32(memoryview(data)[h.start:], 0) & 0xFFFFFFFF
    if crc != h.crc:
        checks["crc"].problems.append(f"crc 0x{crc:08X}, header says 0x{h.crc:08X}")
    _check_sector_tables(archive, checks["sector_tables"])
    sectors_ok = _check_sectors(archive, report)
    _check_stream(archive, checks["stream"], allow_gaps)
    locations_ok = _check_locations(archive, checks["locations"])
    if sectors_ok and locations_ok:
        _check_copies(archive, checks["copies"])
    else:
        checks["copies"].skipped = True
    return report


def _check_order(archive: CpkArchive, check: CheckResult) -> None:
    previous = None
    for index, entry in enumerate(archive.files):
        if previous is not None and entry.hash <= previous:
            kind = "duplicate" if entry.hash == previous else "out of order"
            check.problems.append(f"entry {index}: hash 0x{entry.hash:016X} {kind}")
        previous = entry.hash


def _check_names(archive: CpkArchive, check: CheckResult) -> None:
    for name in archive.names:
        if name_hash(name) not in archive.by_hash:
            check.problems.append(f"name {name!r} matches no file entry")
    for entry in archive.files:
        if entry.name is None:
            check.problems.append(f"file 0x{entry.hash:016X} has no name")


def _check_sector_tables(archive: CpkArchive, check: CheckResult) -> None:
    h = archive.header
    if not h.compressed:
        check.skipped = True
        return
    offsets = archive.sector_offsets
    if offsets and offsets[0] != 0:
        check.problems.append(f"first sector offset is {offsets[0]}")
    if len(offsets) >= 2 and offsets[0] == offsets[1] == 0:
        check.notes.append("slot 0 is an empty stub")
    for k in range(1, len(offsets)):
        if offsets[k] < offsets[k - 1]:
            check.problems.append(f"sector offset {k} goes backwards")
        elif offsets[k] == offsets[k - 1] and k > 1:
            check.problems.append(f"sector offset {k} repeats")
        if offsets[k] > h.stream_size:
            check.problems.append(f"sector offset {k} past the stream")
    for k, value in enumerate(archive.sector_index):
        true_sector = bisect.bisect_right(offsets, k * h.comp_sector) - 1
        if value > true_sector:
            check.problems.append(f"sector index {k}: {value} is past true sector {true_sector}")


def _check_sectors(archive: CpkArchive, report: VerifyReport) -> bool:
    packets_check = report.checks["packets"]
    lengths_check = report.checks["sector_lengths"]
    if not archive.header.compressed:
        packets_check.skipped = lengths_check.skipped = True
        return True
    good = True
    for slot in range(len(archive.sector_offsets)):
        try:
            sector = archive._decode_sector(slot)
        except FormatError as exc:
            packets_check.problems.append(f"slot {slot}: {exc}")
            good = False
            continue
        for number, packet in enumerate(sector.packets):
            if number and packet.stored & _BIT_14:
                packets_check.problems.append(
                    f"slot {slot}: packet at 0x{packet.offset:X} after the first has bit 14 set"
                )
            report.packets += 1
            report.encrypted_packets += packet.encrypted
            report.cut_packets += packet.cut
            report.padded_bytes += packet.padded
            if packet.padded:
                packets_check.notes.append(
                    f"slot {slot}: cut packet zero-padded by {packet.padded} bytes"
                )
            if packet.underrun:
                packets_check.problems.append(
                    f"slot {slot}: packet at 0x{packet.offset:X} is {packet.underrun} "
                    "bytes short of its declared size"
                )
                good = False
        if not sector.length_ok:
            lengths_check.problems.append(
                f"slot {slot}: inflated {len(sector.data)}, offset gap {sector.expected}"
            )
            good = False
    return good


def _check_stream(archive: CpkArchive, check: CheckResult, allow_gaps: bool) -> None:
    h = archive.header
    report = check.notes if allow_gaps else check.problems
    total = sum(entry.size * entry.count for entry in archive.files)
    if total != h.stream_size:
        report.append(f"sum of size * count is {total}, streamSize is {h.stream_size}")
    spans = []
    for entry in archive.files:
        for index in range(entry.first, min(entry.first + entry.count, len(archive.locations))):
            spans.append((archive.locations[index], entry.size))
    spans.sort()
    cursor = 0
    for location, size in spans:
        if location > cursor:
            report.append(f"gap in the stream at 0x{cursor:X}")
        elif location < cursor and size:
            report.append(f"overlap in the stream at 0x{location:X}")
        cursor = max(cursor, location + size)
    if cursor < h.stream_size:
        report.append(f"gap at the end of the stream, from 0x{cursor:X}")


def _check_locations(archive: CpkArchive, check: CheckResult) -> bool:
    h = archive.header
    count = len(archive.locations)
    for entry in archive.files:
        if entry.first + entry.count > count:
            check.problems.append(f"file 0x{entry.hash:016X}: locations past the table")
            continue
        for index in range(entry.first, entry.first + entry.count):
            location = archive.locations[index]
            if location + entry.size > h.stream_size:
                check.problems.append(
                    f"file 0x{entry.hash:016X}: location 0x{location:X} outside the stream"
                )
    return check.ok


def _check_copies(archive: CpkArchive, check: CheckResult) -> None:
    # Copies: ps3 (version 6) and x360 (version 7 big-endian) cache archives (X12).
    single_only = archive.header.version == 7 and archive.header.order == "<"
    for entry in archive.files:
        if entry.count == 1:
            continue
        if single_only:
            check.problems.append(f"file 0x{entry.hash:016X} has {entry.count} locations on v7")
        first = archive.read_file(entry, 0, strict=False)
        masked = first[:8] + first[16:]
        for copy in range(1, entry.count):
            other = archive.read_file(entry, copy, strict=False)
            if other[:8] + other[16:] != masked:
                check.problems.append(
                    f"file 0x{entry.hash:016X}: copy {copy} differs outside bytes 8 to 15"
                )


# --- Y1: streaming output -------------------------------------------------------------------

@dataclass(frozen=True)
class Written:
    """``47`` Y1: what a streaming writer wrote: its size and SHA-256. ``51`` AB7: the layout used and,
    when known, the use of the workers (not compared)."""

    size: int
    sha256: str
    layout: str = "default"
    workers: dict | None = field(default=None, compare=False)


class Output:
    """Y1: a binary sink that counts and hashes what passes through. ``handle`` None keeps nothing
    (the dry run). ``spool_dir``: where a writer puts its temporary region file (None: the system
    temporary folder); ``memory``: the writer keeps its region in memory (the byte-returning calls)."""

    def __init__(self, handle=None, spool_dir=None, memory: bool = False) -> None:
        self.handle = handle
        self.spool_dir = spool_dir
        self.memory = memory
        self.size = 0
        self._sha = hashlib.sha256()

    def write(self, data) -> int:
        if self.handle is not None:
            self.handle.write(data)
        self.size += len(data)
        self._sha.update(data)
        return len(data)

    def result(self) -> Written:
        return Written(self.size, self._sha.hexdigest())


def as_output(out) -> Output:
    """A file object (or None) as an ``Output``; an ``Output`` as it is."""
    if isinstance(out, Output):
        return out
    return Output(out, memory=isinstance(out, io.BytesIO))


def part_name(target) -> str:
    """The temporary name a file is written under before it is renamed (as the export, W18-2)."""
    folder, name = os.path.split(os.fspath(target))
    return os.path.join(folder, f".{name}.{os.getpid()}.part")


def stream_to(target, produce) -> Written:
    """Y1: run ``produce(output)``. ``target``: None (count and hash only), a binary file object, or
    a path (written under a temporary name in its folder and renamed when complete)."""
    if target is None or hasattr(target, "write"):
        out = as_output(target)
        produce(out)
        return out.result()
    temporary = part_name(target)
    try:
        with open(temporary, "wb") as handle:
            out = Output(handle, spool_dir=os.path.dirname(os.path.abspath(temporary)))
            produce(out)
        os.replace(temporary, target)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    return out.result()


def _spool(out: Output):
    """The temporary file a writer lays out the sector region in (Y1: the tables before it need
    the region's slot count and checksum)."""
    if out.memory:
        return io.BytesIO()
    return tempfile.TemporaryFile(dir=out.spool_dir)


class _Region:
    """The sector region as it is written: its length and CRC-32, the bytes into the spool."""

    def __init__(self, spool) -> None:
        self.spool = spool
        self.size = 0
        self.crc = 0

    def write(self, data) -> None:
        if data:
            self.spool.write(data)
            self.size += len(data)
            self.crc = zlib.crc32(data, self.crc)

    def copy_to(self, out: Output) -> None:
        self.spool.seek(0)
        while True:
            chunk = self.spool.read(min(COPY_CHUNK, 4 * VIEW_WINDOW))
            if not chunk:
                break
            out.write(chunk)


class Span:
    """Y1: ``size`` bytes at ``offset`` of a source archive's stream, read only when needed (in
    pieces); it stands for the bytes ``read_stream(offset, size)`` gives."""

    __slots__ = ("archive", "offset", "size")

    def __init__(self, archive: "CpkArchive", offset: int, size: int) -> None:
        if offset < 0 or size < 0 or offset + size > archive.header.stream_size:
            raise FormatError(f"stream range 0x{offset:X}+0x{size:X} outside stream", offset)
        self.archive, self.offset, self.size = archive, offset, size

    def __len__(self) -> int:
        return self.size

    def read(self, start: int, stop: int) -> bytes:
        stop = min(stop, self.size)
        if stop <= start:
            return b""
        ahead = self.archive._ahead
        if ahead is not None:  # ``53`` AD3
            ahead.file(self.offset, self.size)
        return self.archive.read_stream(self.offset + start, stop - start)


def file_span(archive: "CpkArchive", entry: CpkFile, copy: int = 0) -> Span:
    """Y1: copy ``copy`` of ``entry`` as a span (the checks of ``read_file``)."""
    if not 0 <= copy < entry.count:
        raise FormatError(f"file has no copy {copy}")
    index = entry.first + copy
    if index >= len(archive.locations):
        raise FormatError(f"location {index} past the location table")
    return Span(archive, archive.locations[index], entry.size)


class StreamView:
    """Y1: the concatenation of byte strings and spans, sliced on demand through a window of
    ``VIEW_WINDOW`` bytes (more only when one slice asks for more)."""

    def __init__(self, items) -> None:
        self.items = list(items)
        self.starts = []
        total = 0
        for item in self.items:
            self.starts.append(total)
            total += len(item)
        self.size = total
        self._at = 0
        self._buffer = b""

    def __len__(self) -> int:
        return self.size

    def __getitem__(self, key) -> bytes:
        if not isinstance(key, slice):
            raise TypeError("a stream view takes slices only")
        start, stop, step = key.indices(self.size)
        if step != 1:
            raise ValueError("a stream view takes contiguous slices only")
        if stop <= start:
            return b""
        if len(self.items) == 1 and not isinstance(self.items[0], Span):
            return bytes(self.items[0][start:stop])
        if not (self._at <= start and stop <= self._at + len(self._buffer)):
            self._buffer = b""
            self._buffer = self.read(start, max(stop, min(start + VIEW_WINDOW, self.size)))
            self._at = start
        return self._buffer[start - self._at:stop - self._at]

    def release(self) -> None:
        """Drop the window."""
        self._buffer = b""
        self._at = 0

    def read(self, start: int, stop: int) -> bytes:
        """The bytes from ``start`` to ``stop``, not kept."""
        parts = []
        k = max(bisect.bisect_right(self.starts, start) - 1, 0)
        while start < stop and k < len(self.items):
            item, first = self.items[k], self.starts[k]
            low, high = start - first, min(stop - first, len(item))
            if high > low:
                parts.append(item.read(low, high) if isinstance(item, Span) else bytes(item[low:high]))
                start = first + high
            k += 1
        return b"".join(parts)

    def copy_to(self, sink) -> None:
        """Every byte into ``sink.write``, at most ``COPY_CHUNK`` bytes at a time."""
        at = 0
        while at < self.size:
            stop = min(at + COPY_CHUNK, self.size)
            sink.write(self.read(at, stop))
            at = stop


# --- Writing ------------------------------------------------------------------------------

@dataclass
class InputFile:
    name: str
    copies: list[bytes]


@dataclass
class Widths:
    size: int = 0
    copies: int = 0
    first: int = 0
    location: int = 0


def _make_packet(plain: bytes, order: str, encrypted: bool, level: int = ZLIB_LEVEL) -> bytes:
    stored = zlib.compress(plain, level)
    if encrypted:
        stored = encrypt_packet(stored)
    word = len(stored) | (0x8000 if encrypted else 0)
    size = len(plain)
    return fstruct.pack(order + "HHH", size & 0xFFFF, size >> 16, word) + stored


def _cut_to_room(stored: bytes, room: int) -> tuple[bytes, int]:
    """Cut a zlib stream to ``room`` bytes. Returns them and the plain bytes they give."""
    kept = stored[:room]
    return kept, len(zlib.decompressobj().decompress(kept))


def _pack_stream(
    stream: bytes, comp_sector: int, order: str, empty_first: bool, encrypt,
    level: int = ZLIB_LEVEL, run_past_slot: bool = True, max_packet: int = MAX_PACKET_PLAIN,
) -> tuple[list[int], bytes]:
    """Split the stream into packets.

    With ``run_past_slot`` a slot's last packet is cut at the slot end, and declares what the
    cut stream gives. The next slot goes on from there. Otherwise every packet is complete.
    """
    region = io.BytesIO()
    offsets = _pack_stream_into(stream, region, comp_sector, order, empty_first, encrypt, level,
                                run_past_slot, max_packet)
    return offsets, region.getvalue()


def deflate_head(data, room: int, level: int = ZLIB_LEVEL) -> tuple[bytes, bool]:
    """``48`` Z4: the level-``level`` stream of ``data``, or only its start once it passes ``room``
    bytes (at a ``FEED_CHUNK`` boundary of the input). Returns (bytes, complete). An incremental
    compressor fed in chunks gives the bytes of ``zlib.compress`` (the tests check this), so the
    start is a prefix of the whole stream: a packet cut to ``room`` keeps the same bytes."""
    view = memoryview(data)
    packer = zlib.compressobj(level)
    out = bytearray()
    for at in range(0, len(view), FEED_CHUNK):
        out += packer.compress(view[at:at + FEED_CHUNK])
        if len(out) > room:
            return bytes(out), False
    out += packer.flush()
    return bytes(out), True


def _ahead_key(position):
    """``48`` Z4: the key work done ahead is kept under (the x360 piece starts; the tests replace it to
    force misses)."""
    return position


def _pack_stream_into(
    stream, sink, comp_sector: int, order: str, empty_first: bool, encrypt,
    level: int = ZLIB_LEVEL, run_past_slot: bool = True, max_packet: int = MAX_PACKET_PLAIN,
    workers: Workers | None = None,
) -> list[int]:
    """Y1: ``_pack_stream`` slot by slot into ``sink.write``; ``stream`` is bytes or a
    ``StreamView``. Returns the sector offsets.

    ``48`` Z4: with ``run_past_slot`` a packet is compressed only until it passes the room of its
    slot (``deflate_head``). ``51`` AB7: the layout is serial by nature (each packet starts where the cut
    of the one before fell), so no packet is compressed ahead: ``workers`` is not used here."""
    offsets: list[int] = []
    slot = bytearray()
    open_slot = False
    pos = 0
    number = 0
    if empty_first:
        offsets.append(0)
        slot += _make_packet(b"", order, False, level)
        open_slot = True
    while pos < len(stream):
        if not open_slot:
            offsets.append(pos)
            open_slot = True
        room = comp_sector - len(slot) - 6
        size = min(max_packet, len(stream) - pos)
        stored = None
        if room >= _MIN_SLOT_ROOM and run_past_slot:  # Z4: no compression past the cut
            stored, complete = deflate_head(stream[pos:pos + size], room, level)
            if not complete or len(stored) > room:
                stored, size = _cut_to_room(stored, room)
                if size == 0:
                    stored = None
        elif room >= _MIN_SLOT_ROOM:
            while True:
                stored = zlib.compress(stream[pos:pos + size], level)
                if len(stored) <= room:
                    break
                if run_past_slot:
                    stored, size = _cut_to_room(stored, room)
                    if size == 0:
                        stored = None
                    break
                if size == 1:
                    stored = None
                    break
                size = max(1, min(size - 1, int(size * room / len(stored) * 0.95)))
        if stored is None:
            sink.write(bytes(slot).ljust(comp_sector, b"\0"))
            slot = bytearray()
            open_slot = False
            continue
        encrypted = bool(encrypt and encrypt(number))
        if encrypted:
            stored = encrypt_packet(stored)
        word = len(stored) | (0x8000 if encrypted else 0)
        slot += fstruct.pack(order + "HHH", size & 0xFFFF, size >> 16, word) + stored
        pos += size
        number += 1
    if open_slot:
        sink.write(bytes(slot).ljust(comp_sector, b"\0"))
    return offsets


def _pack_segment(index: int, data: bytes, comp_sector: int, order: str, empty_first: bool, level: int,
                  run_past_slot: bool, max_packet: int) -> tuple[list[int], bytes]:
    """``51`` AB7: one segment packed as a stream of its own (its offsets from its start, its slots)."""
    buffer = io.BytesIO()
    offsets = _pack_stream_into(data, buffer, comp_sector, order, empty_first and index == 0, None, level,
                                run_past_slot, max_packet)
    return offsets, buffer.getvalue()


def _pack_segments(stream, sink, comp_sector, order, empty_first, encrypt, level, run_past_slot, max_packet,
                   workers: Workers | None) -> list[int]:
    """``51`` AB7, the segmented layout: the plain stream is cut into segments of ``SEGMENT_SIZE`` bytes
    (plus the rest); each starts in a new slot and is packed as ``_pack_stream_into`` packs a stream, so
    the slot before a segment ends early (with zeros: a stored size of 0, or fewer than 7 bytes of room).
    The segments are packed by the workers and written in order, at most ``2 × jobs`` in flight (read by
    this thread). The bytes depend on the layout only, never on the workers."""
    if encrypt is not None:
        raise FormatError("the segmented layout writes no encrypted packets")
    total = len(stream)
    if not total:
        return _pack_stream_into(stream, sink, comp_sector, order, empty_first, None, level, run_past_slot,
                                 max_packet)
    size = SEGMENT_SIZE
    bounds = [(start, min(start + size, total)) for start in range(0, total, size)]
    limit = workers.limit if workers else 1
    queue: deque = deque()
    offsets: list[int] = []
    following = 0
    while following < len(bounds) or queue:
        while following < len(bounds) and len(queue) < limit:
            start, stop = bounds[following]
            data = stream.read(start, stop) if isinstance(stream, StreamView) else bytes(stream[start:stop])
            future = workers.submit(_pack_segment, following, data, comp_sector, order, empty_first, level,
                                    run_past_slot, max_packet) if workers else None
            queue.append((following, start, future, None if future is not None else data))
            following += 1
        index, start, future, data = queue.popleft()
        if future is not None:
            found, region = workers.take(future)
        else:
            found, region = _pack_segment(index, data, comp_sector, order, empty_first, level, run_past_slot,
                                          max_packet)
        offsets.extend(start + at for at in found)
        sink.write(region)
    if isinstance(stream, StreamView):
        stream.release()
    return offsets


def write_archive(
    files: Iterable[InputFile] | Mapping[str, bytes],
    *,
    version: int = 7,
    order: str | None = None,
    flags: int = 2,
    read_sector: int | None = None,
    comp_sector: int | None = None,
    empty_first_packet: bool | None = None,
    widths: Widths | None = None,
    name_order: Sequence[str] | None = None,
    encrypt=None,
    word_3c: int | None = None,
    level: int = ZLIB_LEVEL,
    run_past_slot: bool = True,
    max_packet: int = MAX_PACKET_PLAIN,
) -> bytes:
    """Build an archive. ``encrypt(n)`` picks data packets to encrypt, for tests and parity."""
    buffer = io.BytesIO()
    write_archive_to(
        buffer, files, version=version, order=order, flags=flags, read_sector=read_sector,
        comp_sector=comp_sector, empty_first_packet=empty_first_packet, widths=widths,
        name_order=name_order, encrypt=encrypt, word_3c=word_3c, level=level,
        run_past_slot=run_past_slot, max_packet=max_packet,
    )
    return buffer.getvalue()


def write_archive_to(
    out,
    files: Iterable[InputFile] | Mapping[str, bytes],
    *,
    version: int = 7,
    order: str | None = None,
    flags: int = 2,
    read_sector: int | None = None,
    comp_sector: int | None = None,
    empty_first_packet: bool | None = None,
    widths: Widths | None = None,
    name_order: Sequence[str] | None = None,
    encrypt=None,
    word_3c: int | None = None,
    level: int = ZLIB_LEVEL,
    run_past_slot: bool = True,
    max_packet: int = MAX_PACKET_PLAIN,
    jobs: "int | Workers | None" = 1,
    segment: bool = False,
) -> Written:
    """``47`` Y1: ``write_archive`` into ``out`` (a binary file object or an ``Output``). A copy may
    be a ``Span`` of a source archive; it is read in pieces while the region is packed. The region
    goes to a temporary file first (the tables before it need its slot count and checksum), then
    header, tables and region are written in order. ``51`` AB7: ``segment`` gives the segmented layout,
    whose segments ``jobs`` workers (or a ``Workers``) pack in parallel; the bytes are the same for any
    number of workers."""
    out = as_output(out)
    if version not in (6, 7):
        raise FormatError(f"cannot write CPK version {version}")
    if flags not in (0, 2, 10):
        raise FormatError(f"cannot write flags {flags}")
    order = order or (">" if version == 6 else "<")
    if version == 6:
        if read_sector not in (None, V6_READ_SECTOR) or comp_sector not in (None, V6_COMP_SECTOR):
            raise FormatError("v6 sector sizes are fixed")
    read_sector = read_sector or V6_READ_SECTOR
    comp_sector = comp_sector or V6_COMP_SECTOR
    if read_sector > MAX_READ_SECTOR:
        raise FormatError(f"read sector 0x{read_sector:X} above 0x10000")
    if comp_sector > MAX_COMP_SECTOR:
        raise FormatError(f"comp sector 0x{comp_sector:X} above 0x4000")
    if comp_sector < 0x100:
        raise FormatError(f"comp sector 0x{comp_sector:X} too small to hold a packet")
    if empty_first_packet is None:
        empty_first_packet = version == 6

    if isinstance(files, Mapping):
        inputs = [InputFile(name, [content]) for name, content in files.items()]
    else:
        inputs = list(files)

    # The stream and the location table follow the input order.
    stream_parts: list[bytes] = []
    locations: list[int] = []
    entries: list[CpkFile] = []
    cursor = 0
    seen: set[int] = set()
    for item in inputs:
        if "\0" in item.name:
            raise FormatError(f"NUL in name {item.name!r}")
        try:
            file_hash = name_hash(item.name)
        except UnicodeEncodeError:
            raise FormatError(f"name {item.name!r} is not latin-1") from None
        if file_hash in seen:
            raise FormatError(f"duplicate name or hash: {item.name!r}")
        seen.add(file_hash)
        if not item.copies:
            raise FormatError(f"file {item.name!r} has no copies")
        size = len(item.copies[0])
        if any(len(copy) != size for copy in item.copies):
            raise FormatError(f"copies of {item.name!r} differ in size")
        entries.append(CpkFile(file_hash, size, len(item.copies), len(locations), item.name))
        for copy in item.copies:
            locations.append(cursor)
            stream_parts.append(copy)
            cursor += size
    stream = StreamView(stream_parts)
    entries.sort(key=lambda e: e.hash)

    with _spool(out) as spool, (jobs if isinstance(jobs, Workers) else Workers(jobs)) as workers:
        region = _Region(spool)
        sector_offsets: list[int] = []
        if flags & FLAG_COMPRESSED and segment:
            sector_offsets = _pack_segments(stream, region, comp_sector, order, empty_first_packet, encrypt, level,
                                            run_past_slot, max_packet, workers)
        elif flags & FLAG_COMPRESSED:
            sector_offsets = _pack_stream_into(
                stream, region, comp_sector, order, empty_first_packet, encrypt, level, run_past_slot,
                max_packet, workers,
            )
        else:
            stream.copy_to(region)
            region.write(bytes(_ceil_div(len(stream), comp_sector) * comp_sector - len(stream)))
        stream.release()
        _write_tables(out, region, version, order, flags, read_sector, comp_sector, widths, word_3c,
                      entries, locations, len(stream), sector_offsets, name_order, inputs)
        region.copy_to(out)
    found = out.result()
    return Written(found.size, found.sha256, "segmented" if segment else "default")


def _write_tables(out, region, version, order, flags, read_sector, comp_sector, widths, word_3c,
                  entries, locations, stream_size, sector_offsets, name_order, inputs) -> None:
    """The header and tables of ``write_archive``, from the laid-out region."""
    comp_count = region.size // comp_sector
    decomp_count = _ceil_div(stream_size, comp_sector)
    index_bits = comp_count.bit_length()

    w = widths or Widths()
    size_bits = max(w.size, max((e.size for e in entries), default=0).bit_length(), 1)
    copies_bits = max(w.copies, max((e.count for e in entries), default=0).bit_length(), 1)
    first_bits = max(w.first, max((e.first for e in entries), default=0).bit_length(), 1)
    location_bits = max(w.location, stream_size.bit_length(), 1)

    bits = BitWriter()
    for entry in entries:
        bits.write(entry.hash, 64)
        bits.write(entry.size, size_bits)
        bits.write(entry.count, copies_bits)
        bits.write(entry.first, first_bits)
    tables = bytearray(bits.finish())
    bits = BitWriter()
    for location in locations:
        bits.write(location, location_bits)
    tables += bits.finish()
    if flags & FLAG_COMPRESSED:
        bits = BitWriter()
        for offset in sector_offsets:
            bits.write(offset, location_bits)
        tables += bits.finish()
        bits = BitWriter()
        for k in range(decomp_count):
            sector = max(bisect.bisect_right(sector_offsets, k * comp_sector) - 1, 0)
            bits.write(sector, index_bits)
        tables += bits.finish()

    ordered_names = list(name_order) if name_order is not None else [i.name for i in inputs]
    if sorted(map(name_hash, ordered_names)) != [e.hash for e in entries]:
        raise FormatError("name order does not match the file list")
    blob = bytearray()
    for name in ordered_names:
        tables += fstruct.pack(order + "I", len(blob))
        blob += name.encode("latin-1") + b"\0"
    tables += blob

    header_size = 64 if version == 6 else 72
    tables_end = header_size + len(tables)
    if flags & FLAG_COMPACT:
        header_sector = tables_end
        start = tables_end
    else:
        header_sector = _ceil_div(tables_end, read_sector)
        start = header_sector * read_sector

    crc = region.crc & 0xFFFFFFFF
    header = fstruct.pack(
        order + "IIQ12I",
        CPK_MAGIC, version, stream_size, flags, len(entries), len(locations), header_sector,
        size_bits, copies_bits, first_bits, location_bits, location_bits, index_bits, crc,
        read_sector if version == 7 else (word_3c or 0),
    )
    if version == 7:
        header += fstruct.pack(order + "II", comp_sector, 0)
    out.write(header + bytes(tables).ljust(start - header_size, b"\0"))


@dataclass
class RebuildResult:
    data: bytes | None
    encrypted_packets_dropped: int = 0
    notes: list[str] = field(default_factory=list)
    written: Written | None = None  # Y1: size and SHA-256 of what was written


def rebuild(
    source: bytes | CpkArchive,
    replace: Mapping[str, bytes] | None = None,
    remove: Iterable[str] = (),
    add: Mapping[str, bytes] | None = None,
    single_copy: bool = False,
    level: int = ZLIB_LEVEL,
    run_past_slot: bool = True,
) -> RebuildResult:
    """Rewrite an archive with the source's format. A replacement updates every copy."""
    buffer = io.BytesIO()
    result = rebuild_to(buffer, source, replace, remove, add, single_copy, level, run_past_slot)
    result.data = buffer.getvalue()
    return result


def rebuild_to(
    out,
    source: bytes | CpkArchive,
    replace: Mapping[str, bytes] | None = None,
    remove: Iterable[str] = (),
    add: Mapping[str, bytes] | None = None,
    single_copy: bool = False,
    level: int = ZLIB_LEVEL,
    run_past_slot: bool = True,
    jobs: "int | Workers | None" = 1,
    segment: bool = False,
) -> RebuildResult:
    """``47`` Y1: ``rebuild`` into ``out`` (a binary file object or an ``Output``). A file that is
    not replaced is read from the source in pieces while the new region is packed (ps3 and switch
    packets hold bytes of several files, so the stream is packed again as ``rebuild`` does);
    nothing of the archive is kept. ``data`` of the result is None. ``48`` Z4, ``51`` AB7: ``jobs``
    workers read and inflate source sectors ahead; with ``segment`` (the segmented layout) they also pack
    the segments. The bytes are the same for any number."""
    archive = source if isinstance(source, CpkArchive) else read_archive(source)
    h = archive.header
    replacements = {name_hash(name): data for name, data in (replace or {}).items()}
    removals = {name_hash(name) for name in remove}
    for file_hash in list(replacements) + list(removals):
        if file_hash not in archive.by_hash:
            raise FormatError(f"no file with hash 0x{file_hash:016X} in the source")

    inputs: list[InputFile] = []
    for entry in sorted(archive.files, key=lambda e: e.first):
        if entry.hash in removals:
            continue
        if entry.name is None:
            raise FormatError(f"file 0x{entry.hash:016X} has no name, cannot rebuild it")
        count = 1 if single_copy else entry.count
        if entry.hash in replacements:
            copies = [replacements[entry.hash]] * count
        else:
            copies = [file_span(archive, entry, copy) for copy in range(count)]
        inputs.append(InputFile(entry.name, copies))
    names = [n for n in archive.names if name_hash(n) not in removals]
    for name, content in (add or {}).items():
        inputs.append(InputFile(name, [content]))
        names.append(name)

    with as_workers(jobs) as workers:
        return _rebuild_inputs(out, archive, inputs, names, level, run_past_slot, workers, segment)


def _rebuild_inputs(out, archive, inputs, names, level, run_past_slot, workers, segment=False) -> RebuildResult:
    h = archive.header
    encrypted = 0
    empty_first = h.version == 6
    if h.compressed:
        # ``48`` Z4: this pass only counts, so its sectors are inflated ahead by the workers
        with reading_ahead(archive, workers):
            for slot in range(len(archive.sector_offsets)):
                packets = archive.sector(slot).packets
                encrypted += sum(p.encrypted for p in packets)
                if slot == 0 and packets and packets[0].declared == 0:
                    empty_first = True
        archive._cache.clear()
    # ``51`` AB7: while packing too, the source is read and inflated ahead by the workers (default layout;
    # with ``segment`` the workers pack the segments, and the source work would take their room in flight)
    with reading_ahead(archive, workers if not segment else Workers(1)):
        written = write_archive_to(
            out,
            inputs,
            version=h.version,
            order=h.order,
            flags=h.flags,
            read_sector=h.read_sector,
            comp_sector=h.comp_sector,
            empty_first_packet=empty_first,
            widths=Widths(h.size_bits, h.copies_bits, h.first_location_bits, h.location_bits),
            name_order=names,
            word_3c=h.word_3c,
            level=level,
            run_past_slot=run_past_slot,
            jobs=workers,
            segment=segment,
        )
    archive._cache.clear()
    result = RebuildResult(None, encrypted, written=written)
    if encrypted:
        result.notes.append(f"{encrypted} encrypted packets were written unencrypted")
    return result


# --- Overlay lookup ----------------------------------------------------------------------

class ArchiveOverlay:
    """Game lookup order over several archives."""

    def __init__(self) -> None:
        self._entries: list[tuple[int, int, CpkArchive]] = []

    def add(self, archive: CpkArchive, priority: int) -> None:
        self._entries.append((priority, len(self._entries), archive))

    def _best(self, name: str) -> tuple[CpkArchive, CpkFile] | None:
        file_hash = name_hash(name)
        hits = [e for e in self._entries if file_hash in e[2].by_hash]
        if not hits:
            return None
        archive = max(hits, key=lambda e: (e[0], e[1]))[2]
        return archive, archive.by_hash[file_hash]

    def resolve(
        self, name: str, display_locale: str | None = None, audio_locale: str | None = None,
    ) -> tuple[CpkArchive, CpkFile] | None:
        attempts = []
        if display_locale:
            attempts.append(f"{name}|{display_locale}")
        if audio_locale and audio_locale != display_locale:
            attempts.append(f"{name}|{audio_locale}")
        attempts.append(name)
        for attempt in attempts:
            hit = self._best(attempt)
            if hit is not None:
                return hit
        return None


def file_build(archive_header: CpkHeader, data: bytes, extension: str) -> str:
    """X2 for a file read from an archive: the signature and version decide; a big-endian
    version shared by ps3 and x360 (``.aco``, ``.adv`` ...) takes the archive's build."""
    from .sno import detect_build, parse_header

    found = detect_build(extension, parse_header(data), archive_header.build)
    return found or archive_header.build
