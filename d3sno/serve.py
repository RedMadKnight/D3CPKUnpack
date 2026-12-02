"""``d3sno serve`` (``69_fast_open_serve.md`` FO3): open a game folder once, then answer JSON requests.

One request per line on stdin, one answer per line on stdout (``{"id", "ok", "result"}`` or ``{"id", "ok": false,
"error"}``), in order, one at a time; messages for a person go to stderr. Before the first request one line
``{"ready": true, "archives": n, "build": ..., "version": ...}`` is printed once the folder is open.

Requests:
- ``export``: as ``export --select ... --json`` (``64`` ES1 to ES4) into ``out``, with the folder already open:
  ``select`` (a NAME or a list), optional ``groups`` (the ``--select`` default when left out), ``skip_existing``,
  ``all_levels``, ``travel`` and ``force`` (booleans); the result is the ES4 object.
- ``list``: ``{"names": [...]}``, every file name of the open archives that matches ``pattern`` (case folded, as
  ``list``), each once, sorted.
- ``quit``, or the end of stdin: close and exit with code 0.

A line that is not JSON (or not an object), an unknown ``cmd`` or a bad field gets ``ok: false`` and the loop goes
on; so does an export that is refused or stops (files written before the stop stay, W18-1). Blank lines are
skipped. Files of the game folder that change while ``serve`` runs are not noticed.
"""

from __future__ import annotations

import fnmatch
import json
import os
import sys
from pathlib import Path

from . import __version__
from . import export as X
from . import open_cache


def _answer(stream, ident, ok: bool, **body) -> None:
    stream.write(json.dumps({"id": ident, "ok": ok, **body}, sort_keys=True) + "\n")
    stream.flush()


def _names(folder: X.OpenFolder, patterns, pattern: str) -> list[str]:
    found = set()
    wanted = pattern.lower()
    for stem, cpk in folder.all_archives.items():
        if patterns is not None and not any(
                fnmatch.fnmatch(stem.lower(), p.lower()) or fnmatch.fnmatch(f"{stem}.cpk".lower(), p.lower())
                for p in patterns):
            continue
        for entry in cpk.files:
            if entry.name is not None and fnmatch.fnmatch(entry.name.lower(), wanted):
                found.add(entry.name)
    return sorted(found)


def _flag(request: dict, name: str) -> bool:
    value = request.get(name, False)
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be true or false")
    return value


def _export(folder: X.OpenFolder, patterns, request: dict, note) -> dict:
    out = request.get("out")
    if not isinstance(out, str) or not out:
        raise ValueError("export needs \"out\", the output folder")
    select = request.get("select")
    if isinstance(select, str):
        select = [select]
    if not isinstance(select, list) or not select or not all(isinstance(s, str) and s for s in select):
        raise ValueError("export needs \"select\", one NAME or a list of NAMEs")
    groups = request.get("groups")
    if groups is not None and not (isinstance(groups, str) or (isinstance(groups, list)
                                                               and all(isinstance(g, str) for g in groups))):
        raise ValueError("groups must be a comma-separated string or a list of groups")
    result = X.export_game(folder.game, out, build=folder.build, archives=patterns, groups=groups,
                           all_levels=_flag(request, "all_levels"), skip_existing=_flag(request, "skip_existing"),
                           force=_flag(request, "force"), travel=_flag(request, "travel"), select=select,
                           folder=folder, note=note)
    if result.exit_code != X.EXIT_OK:
        raise ValueError(result.message or f"export ended with exit code {result.exit_code}")
    return result.selected


def serve(game_dir, *, build=None, cache=None, archives=None, force=False, stdin=None, stdout=None,
          stderr=None) -> int:
    """Run the loop. Returns the exit code: 0 after ``quit`` or the end of stdin, 2 when the folder is refused."""
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    stderr = stderr or sys.stderr

    def note(message: str) -> None:
        print(message, file=stderr, flush=True)

    game = Path(os.path.abspath(game_dir))
    if not game.is_dir():
        note(f"error: {game_dir}: not a directory")
        return 2
    opened_cache = None
    if cache is not None:
        if X.in_git_tree(Path(os.path.abspath(cache))) is not None and not force:
            note("error: the cache folder is inside a git working tree; it holds game file names, and game content "
                 "is never put into a repository (pass --force to use it anyway)")
            return 2
        opened_cache = open_cache.OpenCache(cache, note)
    patterns = list(archives) if archives else None
    folder = X.OpenFolder(game, build, opened_cache)
    try:
        folder.open()
    except X.ExportRefused as exc:
        note(f"error: {exc}")
        return 2
    try:
        stdout.write(json.dumps({"ready": True, "archives": len(folder.all_archives), "build": folder.build,
                                 "version": __version__}, sort_keys=True) + "\n")
        stdout.flush()
        for line in stdin:
            if not line.strip():
                continue
            try:
                request = json.loads(line)
            except ValueError as exc:
                _answer(stdout, None, False, error=f"not a JSON object: {exc}")
                continue
            if not isinstance(request, dict):
                _answer(stdout, None, False, error="not a JSON object")
                continue
            ident = request.get("id")
            cmd = request.get("cmd")
            try:
                if cmd == "quit":
                    _answer(stdout, ident, True, result={})
                    return 0
                if cmd == "export":
                    _answer(stdout, ident, True, result=_export(folder, patterns, request, note))
                elif cmd == "list":
                    pattern = request.get("pattern", "*")
                    if not isinstance(pattern, str):
                        raise ValueError("pattern must be a string")
                    _answer(stdout, ident, True, result={"names": _names(folder, patterns, pattern)})
                else:
                    raise ValueError(f"unknown cmd {cmd!r} (export, list or quit)")
            except Exception as exc:  # one request fails, the loop goes on
                _answer(stdout, ident, False, error=str(exc) or type(exc).__name__)
        return 0
    finally:
        folder.close()


__all__ = ["serve"]
