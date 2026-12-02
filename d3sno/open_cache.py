"""A cache of an opened game folder (``69_fast_open_serve.md`` FO2).

For each archive and each loose index file, one JSON file in the cache folder holds what opening it gives: an
archive's tables (header, file table with the names the reader gave each entry, location and sector tables, name
offsets, names) and the parsed index files it holds; a loose index file's parsed entries. The key is the file's
absolute path, size, modification time (ns) and the library version; when any part differs, the file is read again
and its entry replaced. JSON only, never ``pickle``: a cache file cannot run code. A cache file that does not read,
or whose content does not fit, is ignored, noted (``note``, stderr by default) and written again.

The cache holds game file names, so it is game-derived content: it stays on the user's computer (the callers refuse a
cache folder inside a git working tree without ``--force``).
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import sys
from pathlib import Path

from . import __version__
from . import archive as A

FORMAT = "d3sno-open-cache"
FORMAT_VERSION = 1
DEFAULT_DIR = ".d3sno_cache"  # the export's cache inside OUT_DIR


def _stderr(message: str) -> None:
    print(message, file=sys.stderr)


class OpenCache:
    """One cache folder. ``loads`` counts the entries taken from it, ``stores`` the entries written."""

    def __init__(self, root, note=None) -> None:
        self.root = Path(os.path.abspath(root))
        self.note = note or _stderr
        self.loads = 0
        self.stores = 0

    def file_of(self, path: Path) -> Path:
        digest = hashlib.sha256(str(Path(os.path.abspath(path))).encode("utf-8")).hexdigest()[:40]
        return self.root / f"{digest}.json"

    @staticmethod
    def key(path: Path) -> dict:
        st = os.stat(path)
        return {"path": str(Path(os.path.abspath(path))), "size": st.st_size, "mtime_ns": st.st_mtime_ns,
                "version": __version__}

    def load(self, path: Path, kind: str) -> dict | None:
        """The cached payload of ``path`` when its key matches, else None. A damaged file is noted."""
        target = self.file_of(path)
        if not target.is_file():
            return None
        try:
            stored = json.loads(target.read_bytes())
            if not isinstance(stored, dict) or stored.get("format") != FORMAT:
                raise ValueError("not a d3sno open cache file")
            if stored.get("format_version") != FORMAT_VERSION or stored.get("kind") != kind:
                raise ValueError("another format version or kind")
            payload = stored.get("payload")
            if not isinstance(payload, dict):
                raise ValueError("no payload")
        except (OSError, ValueError) as exc:
            self.note(f"cache: {target}: ignored ({exc}); it is written again")
            return None
        if stored.get("key") != self.key(path):
            return None  # the file changed (or another version): read again, entry replaced
        self.loads += 1
        return payload

    def damaged(self, path: Path, reason: str) -> None:
        self.note(f"cache: {self.file_of(path)}: ignored ({reason}); it is written again")

    def store(self, path: Path, kind: str, payload: dict) -> None:
        target = self.file_of(path)
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            data = json.dumps({"format": FORMAT, "format_version": FORMAT_VERSION, "kind": kind,
                               "key": self.key(path), "payload": payload}, separators=(",", ":")).encode("utf-8")
            temporary = target.with_name(target.name + ".part")
            temporary.write_bytes(data)
            os.replace(temporary, target)
            self.stores += 1
        except OSError as exc:  # a cache that cannot be written leaves the run as it is
            self.note(f"cache: {target}: not written ({exc})")


# --- archive tables -----------------------------------------------------------------------------------

_INT, _STR, _NAME = {int}, {str}, {str, type(None)}


def archive_tables(cpk: A.CpkArchive) -> dict:
    """Everything ``read_archive`` gives besides the data itself."""
    return {
        "header": dataclasses.asdict(cpk.header),
        # the file table by column: hash, size, copy count, first location, the name the reader gave the entry
        "files": [[e.hash for e in cpk.files], [e.size for e in cpk.files], [e.count for e in cpk.files],
                  [e.first for e in cpk.files], [e.name for e in cpk.files]],
        "locations": cpk.locations, "sector_offsets": cpk.sector_offsets, "sector_index": cpk.sector_index,
        "name_offsets": cpk.name_offsets, "names": cpk.names, "tables_end": cpk.tables_end,
    }


def archive_from_tables(data, tables: dict) -> A.CpkArchive:
    """The ``CpkArchive`` of ``data`` from its cached tables. Raises ``ValueError`` when they do not fit the data
    (another header) or are not in the cached form."""
    try:
        header = A.CpkHeader(**tables["header"])
        if A.read_header(data) != header:
            raise ValueError("the header differs from the archive's")
        hashes, sizes, counts, firsts, entry_names = tables["files"]
        lists = [tables[k] for k in ("locations", "sector_offsets", "sector_index", "name_offsets")]
        columns = [hashes, sizes, counts, firsts, *lists]
        if not all(type(c) is list and set(map(type, c)) <= _INT for c in columns):
            raise ValueError("a table is not a list of integers")
        names = tables["names"]
        if type(names) is not list or not set(map(type, names)) <= _STR \
                or type(entry_names) is not list or not set(map(type, entry_names)) <= _NAME:
            raise ValueError("the names are not strings")
        tables_end = tables["tables_end"]
        if type(tables_end) is not int or not header.file_count == len(hashes) == len(sizes) == len(counts) \
                == len(firsts) == len(entry_names):
            raise ValueError("the counts differ")
        files = list(map(A.CpkFile, hashes, sizes, counts, firsts, entry_names))
    except (KeyError, TypeError) as exc:
        raise ValueError(f"not in the cached form ({type(exc).__name__}: {exc})") from None
    by_hash: dict[int, A.CpkFile] = {}
    for entry in files:
        by_hash.setdefault(entry.hash, entry)
    return A.CpkArchive(data, header, files, *lists, names, tables_end, by_hash)


def read_archive_cached(path: Path, data, cache: OpenCache | None, strict: bool = False) -> A.CpkArchive:
    """``read_archive(data, strict)`` of the archive file ``path``, through ``cache`` (the ``list`` command)."""
    if cache is None:
        return A.read_archive(data, strict)
    payload = cache.load(path, "archive")
    if payload is not None and payload.get("strict") == strict:
        try:
            return archive_from_tables(data, payload["tables"])
        except (ValueError, KeyError) as exc:
            cache.damaged(path, str(exc))
    cpk = A.read_archive(data, strict)
    cache.store(path, "archive", {"strict": strict, "tables": archive_tables(cpk), "indexes": {}})
    return cpk


__all__ = ["DEFAULT_DIR", "FORMAT", "OpenCache", "archive_from_tables", "archive_tables", "read_archive_cached"]
