# Diablo III — SNO Asset System and CPK Archive Format

## A file-format reference for interoperability

---

### Disclaimer and scope

This document is a specification of the on-disk file formats and data-layout
conventions used by the console release of Diablo III.

All structures, constants, layouts, and algorithms described here were derived
exclusively from:

- binary inspection of shipped archive and asset files (archives,
  `CoreTOC.dat`, `Prefetch.dat`, and samples extracted from them);
- black-box behavioural testing of the game when presented with valid,
  modified, or truncated inputs;
- correlation across multiple sample datasets;
- cross-reference against publicly available open-source projects describing
  related Blizzard formats (see §19.2).

No executable binaries, symbol tables, debug information, assertion strings,
source paths, or disassembly artefacts were used in preparing this
specification. Every internal runtime structure discussed below is either
(a) directly visible in the data files, or (b) a plausible working model
named by this document's author for descriptive purposes — flagged as such
where it appears. Community-established terms ("SNO", "CPK", "CoreTOC",
"Prefetch") are retained because they have entered public vocabulary
independently of any official source.

This document is intended solely to support interoperability — specifically,
writing one's own parsers for the data files — as permitted by Directive
2009/24/EC Article 6 (Polish implementation: UoPA Art. 75 §2–3). Users are
expected to possess a lawful copy of the game.

---

## Supported formats

The goal is full support for every file format of the three console builds: read
every file, write it back byte for byte, decode its content, edit it with every
dependent value recomputed, and create new files. The table shows where the
tools stand today. **V** means implemented and checked on every file of the three
builds; **X** means not implemented yet. A *view* is a JSON file of one
type written for people and programs: fields by name, units stated (seconds,
per-second values, degrees), links by path, and written back to the file by `apply`.

| Column | Meaning |
|---|---|
| Read | Every file parses in strict mode, and its fields are named |
| Write 1:1 | Every file is rebuilt byte for byte from what was read |
| Decode | The content is understood, not only laid out. Examples: a mesh exported to OBJ or glTF, a texture to PNG, text, formulas, Lua source, named records |
| Edit | After a change, the dependent values are recomputed. Examples: counts, sizes, bounds, trees, index entries |
| Create | A new file can be built from source data (an image, a mesh, triangles) or from its JSON alone, with no stored file as a template (`d3sno create`, stage 25) |

**Archives and index files**

| Format | Read | Write 1:1 | Decode | Edit | Create | Notes |
|---|:-:|:-:|:-:|:-:|:-:|---|
| `.cpk` archive (v6, v7) | V | V | V | V | V | Add, replace and delete files; build a new archive from a directory |
| `.cpk` cutscene archive | V | X | V | X | X | Read and extract to `.ogv` (Ogg Theora / Vorbis) |
| `CoreTOC.dat` (all forms, 6 Xbox 360 TOC files) | V | V | V | V | V | New entries with a free handle |
| `Prefetch.dat` | V | V | V | V | V | The dependency list of a new file is supplied by the caller |
| Manifests, sprite tables, descriptor sizes, `.slo` | V | V | V | V | V | |

**SNO files**

| Format | Content | Read | Write 1:1 | Decode | Edit | Create | Notes |
|---|---|:-:|:-:|:-:|:-:|:-:|---|
| `.app` | Appearance (mesh) | V | V | V | V | X | OBJ and glTF export with skin and animation; octree and every mesh value recomputed. Import from glTF / GLB / OBJ onto the original mesh: vertices, triangles, UVs, colours and skin weights. Sub-objects, draws and skinning records can be added and removed, and sub-objects moved in from a mesh with the same skeleton. Cloth parts can only be kept or removed whole |
| `.tex` | Texture | V | V | V | V | V | PNG export and import onto the original texture (every level, face and slice); encoder for all three builds, Xbox 360 tiling included |
| `.phm` | Collision mesh | V | V | V | V | V | OBJ export; tree, bounds and neighbours built from triangles |
| `.stl` | String list | V | V | V | V | X | |
| `.gam` | Game balance tables | V | V | V | V | X | |
| `.pow` | Power | V | V | V | V | X | Formulas disassembled, evaluated, compiled from text and decompiled; Lua scripts recovered; script handlers, enabled buff events with their flags and the template's dispatcher (`power --events`, `data/pow/` in the export, stage 50) |
| `.scr`, `.con` | Script, conductor | V | V | V | V | X | Lua source recovered; Lua chunks written and ported to another build |
| `.ani` | Animation | V | V | V | V | V | Sampling and glTF export; curves encoded from key frames, new permutations |
| `.can` | Animation codec data (PS3, Xbox 360) | V | V | V | V | X | |
| `.nav` | Navigation (PS3, Xbox 360) | V | V | V | V | X | |
| `.scn` | Scene | V | V | V | V | V | Navigation cells and neighbours derived |
| `.wrl`, `.mrk`, `.lvl` | World, marker set, level area | V | V | V | V | V | Cluster counter and marker list derived; generator commands of generated worlds (stage 32); level-area view (stage 42): parent and open-world areas, gizmo spawns by location with weighted choices, spawn populations with their groups and monsters (rarity, counts, spread); scene clusters of fixed worlds and a seeded fill of sub-scene slots (stage 47) |
| `.acr`, `.mon` | Actor, monster | V | V | V | V | V | Actor bounds derived from the appearance |
| `.qst`, `.cnv`, `.cnl`, `.trs`, `.cnd`, `.rcp`, `.lor`, `.skl`, `.tme` | Gameplay records | V | V | V | V | V | List counts derived. Lore view of `.lor` (stage 37): category, reward, string-list keys of title, signature and body; timed-event view of `.tme` (stage 42): duration in ticks and seconds |
| `.snd`, `.sbk` | Sound, sound bank | V | V | V | V | V | Bank rows derived from the sample files |
| `.fsb` | FSB5 sample bank | V | V | V | V | V | Headers and sample names; audio is not decoded. New banks from Ogg Vorbis or frames, with seek tables |
| `.mat` | Material | V | V | V | V | V | New materials; texture links set, added and checked. Material view (stage 38): shader map, colours, texture slots by name with tiling and scroll, the five ground layers, walkable flag, tags by name |
| `.shd`, `.shm` | Shader, shader map | V | V | V | V | V | Programs replaced from a donor shader; shader map links set and checked; render state, texture stages and the Switch programs' interface names by name (`shader` command, stage 49). Compiling GPU programs is not planned |
| `.ui`, `.fnt` | UI layout, font | V | V | V | V | V | Decoded on all three builds; controls can be added, UI keys and font values derived; named JSON export and import, a dialog view with attributes by name and a font view with glyph textures as PNG (stage 36) |
| `.ans` | Anim set | V | V | V | V | V | Animation tags can be added; exported with every tag and its animation (stage 26) |
| `.glo` | Globals | V | V | V | V | V | Named JSON, exported and applied (stage 43); name hashes of actor groups and script variables and asset-list indices derived |
| `.prt` | Particles | V | V | V | V | V | Render view (70): seconds and per-second values, curves with their time axis and unit, RGBA colours, flipbook frames, blend from the shader map |
| `.phy` | Physics | V | V | V | V | V | Physics view (stage 33): friction, restitution, damping, collision mask, drag, buoyancy, caps; the ragdoll of each appearance (shapes, hulls, constraints) |
| `.clt` | Cloth settings | V | V | V | V | V | Cloth view (stage 34): stiffness, damping, friction, wind, collision planes |
| `.trl` | Trail | V | V | V | V | V | Trail view (stage 34): length, emission and fade times, colour and alpha curves, material with textures and scroll |
| `.xpl` | Explosion | V | V | V | V | V | Explosion view (stage 35): push type, magnitude per tick and per second, radius, duration |
| `.shk` | Camera shake | V | V | V | V | V | Shake view (stage 35): duration, fade, range, eight key-frame curves with times in ticks and seconds |
| `.an2` | Anim2D | V | V | V | V | V | Anim2D view (stage 36): frames with texture frame and colour, frame rate |
| `.tut` | Tutorial tip | V | V | V | V | V | Tutorial view (stage 37): display flags by name, fade and recur times, text keys |
| `.obs` | Observer (camera) | V | V | V | V | V | Camera view (stage 37): projection, field of view, clip planes, yaw, pitch, distance and offset, follow speeds |
| `.srf` | Surface | V | V | V | V | V | Surface view (stage 38): surface type, splash, ripple and footstep particles, footstep sound tags |
| `.efg` | Effect group | V | V | V | V | V | Effect group view (stage 39): pick rule, items with weight and hash, each item's event by type with the file it starts, its two attach points (hardpoint names where known), delays in ticks and seconds, hit-flash colours |
| `.lit` | Light | V | V | V | V | V | Light view (stage 39): type, flags, duration, projected texture, states A and B of thirteen curves (radius, attenuation, hotspot and falloff in degrees and radians, colours, intensities) |
| `.wth` | Weather | V | V | V | V | V | Weather view (stage 39): wind and intensity curves, particles, sound, lightning and thunder, fog, shadow and sun (degrees) when raining and not, colour correction, random weathers |
| `.rop` | Rope | V | V | V | V | V | Rope view (stage 39): flags, width, mass, material with textures (PS3 colours as bytes and intensity), nineteen curves over time or length, events with the files they start |
| `.mus` | Music | V | V | V | V | V | Music view (stage 40): loop, shuffle and ducking flags by name, volume in decibels and as gain, pause between pieces and random sounds in ticks and seconds, the playlist with each piece's sound bank by path, sample, start, end and loop in samples, fades with shape names |
| `.ams` | Ambient sound | V | V | V | V | V | Ambient sound view (stage 40): background loop, two random sounds with radius and period, fixed-interval sound, joint-speed volume and pitch, pitch in semitones, sounds by path |
| `.rev` | Reverb | V | V | V | V | V | Reverb view (stage 40): levels in millibels and decibels, delays and decay in seconds, reference frequencies in hertz, scale flags by name |
| `.aib`, `.ais` | AI behaviour, AI state | V | V | V | V | V | AI views (stage 41): a behaviour's eight states by path; a state's two decisions with their entries: power, target type, movement style, conditions with their parameters, weight, priority, cool-up and cool-down in ticks and seconds, and the state slot it switches to |
| `.enc`, `.bos`, `.adv` | Encounter, boss encounter, adventure | V | V | V | V | V | Encounter view (stage 41): spawn options with actor, weight, chance and team by name; boss view: labels, reset and portal flags, quest range, worlds, scripts; adventure view: marker actor and set, spawn-free radius, rotation in degrees, and (stage 45) its marker set resolved |
| `.act`, `.qsr`, `.aco` | Act, quest range, accolade | V | V | V | V | V | Act view (stage 41): quests in order, waypoints with world, level area, buttons, quest range and map place, start locations; quest-range view: start and end quest steps; accolade view: icon |
| `.scg`, `.flg`, `.ctr`, `.ant`, `.vib`, `.dfn` | Scene groups, flag sets, control schemes, anim trees, vibrations and dungeon finders | V | V | V | V | V | `.dfn`: dungeon-finder view (stage 46): level tables with weights and shares, transitions and populations, links by name, on Switch and Xbox 360 (PS3 has no `.dfn` file). The others: named JSON only, no view yet (stage 23): every field named from the type information, curves as node lists, enum values, flag bits and links by name, units stated (time in ticks of 1/60 s, speeds per tick, angles in radians). PS3 is an older revision of these formats: fields without a known PS3 place stay as raw words |

**Not done yet:** names for the AI condition, target and cool-down numbers; names for the PS3 `.glo` fields; creating
`.stl`, `.gam`, `.pow`, `.scr`, `.can` and `.nav` files; writing cutscene archives;
decoding audio; hero and account save files are not read.

---

## Quickstart

The repository ships self-contained Python files (stdlib only — no external
dependencies; Python 3.10+):

```
cpklib.py       — reader + writer library (CPKArchive + CPKWriter,
                  byte-identical round-trip, same-size in-place replace)
cpkrebuild.py   — extension layer: replace_file / delete_file / add_file /
                  set_zlib_level / CPKWriter.create_new(version=6|7, endian=…)
cpk_tool.py     — command-line front-end: info / list / extract / verify /
                  replace / delete / add / create
d3cpk_extractor.py
                — extract everything, with a report and dumps of unreadable
                  chunks (d3cpk_extractor_v7.py is the same tool)
d3cutscene.py   — reader for the raw cutscene CPK variant
d3cutscene_tool.py
                — command-line front-end for cutscene info / list / validate /
                  extract
coretoc_parser.py
                — parse CoreTOC.dat into CSV / JSON (§4)
prefetch_parser.py
                — parse Prefetch.dat into a dependency graph (§5)
lua_tool.py     — recover embedded Lua scripts as pseudo-Lua (§14)
lua51.py, luadec.py
                — Lua 5.1 chunk reader / disassembler, and decompiler
relua.py        — Lua decompiler to source that recompiles to the same
                  instructions (lua_tool.py --exact)
d3sno/          — library and command line for the files inside the
                  archives, for all three builds (PS3, Switch, Xbox 360);
                  see "Supported formats" below and §19.1
```

The files work as they are, or `pip install .` adds the commands `cpk-tool`,
`d3cutscene-tool`, `d3cpk-extractor`, `lua-tool` and `d3sno`.

Common operations:

```bash
# inspect an archive
python3 cpk_tool.py info Act3.cpk

# check it: CRC, tables, and that every chunk really inflates
python3 cpk_tool.py verify Act3.cpk

# list contents — filter by extension, sort by uncompressed size
python3 cpk_tool.py list Act3.cpk --ext stl --sort size --reverse

# extract every texture file to a directory
python3 cpk_tool.py extract Common.cpk --ext tex --out ./textures

# replace a single asset (same size — fast, no rebuild)
python3 cpk_tool.py replace Act3.cpk 'AnimSet\Goblin.ans' new.ans --out modded.cpk

# resize-replace, delete, or add a file (forces full rebuild; --level 0..9)
python3 cpk_tool.py add Act3.cpk 'Test\Note.txt' note.txt --out modded.cpk --level 9
python3 cpk_tool.py delete Act3.cpk 'Some\Old.tex' --out modded.cpk
python3 cpk_tool.py replace Act3.cpk 'Anim\bigger.ans' bigger.ans --out modded.cpk --resize --level 6

# build a fresh archive from a directory tree
python3 cpk_tool.py create ./assets --out fresh.cpk --version 6 --endian big

# extract everything, with a report and dumps of unreadable chunks
python3 d3cpk_extractor.py Act3.cpk ./output

# parse the two index files
python3 coretoc_parser.py CoreTOC.dat ./toc
python3 prefetch_parser.py Prefetch.dat CoreTOC.dat ./prefetch

# recover the embedded Lua scripts, with listings and the original chunks
# (add --exact for source that recompiles to the same instructions)
python3 lua_tool.py extract Common.cpk CacheAct1.cpk --out ./scripts --asm --raw

# inspect the raw Ogg cutscene archive
python3 d3cutscene_tool.py info enUS_Cutscene.cpk --scan-ogg

# list class creation and Act 1 wizard interstitial movies
python3 d3cutscene_tool.py list enUS_Cutscene.cpk --long --groups \
  --iname 'Hero_Create|Interstitial_Act1_00_Wiz_M'

# validate every declared cutscene as a complete Ogg stream
python3 d3cutscene_tool.py validate enUS_Cutscene.cpk --progress

# extract the full Data_D3/Locale/... tree
python3 d3cutscene_tool.py extract enUS_Cutscene.cpk --out ./cutscenes \
  --validate --progress

# or extract only basenames, useful for quick media inspection
python3 d3cutscene_tool.py extract enUS_Cutscene.cpk --out ./hero --flat \
  --iname Hero_Create --validate

# d3sno: files inside the archives (--build ps3|switch|x360 where the
# build cannot be detected from the bytes; Xbox 360 textures also need
# --x360-pixels to be written as PNG)
python3 -m d3sno info Common.cpk
python3 -m d3sno mesh Barbarian_Male.app -o barbarian.gltf --format gltf
python3 -m d3sno texture Icon.tex -o icon.png
python3 -m d3sno strings Items.stl
python3 -m d3sno runes AttributeDescriptions.stl --toc CoreTOC.dat --power Barbarian_Bash
python3 -m d3sno shader actor_additive_alphaMult_charge.shd --json
python3 -m d3sno power Barbarian_Bash.pow --disasm
python3 -m d3sno level Act1.wrl --archive Act1.cpk --toc CoreTOC.dat
python3 -m d3sno collision Tile.phm -o tile.obj

# modding: edit a texture or mesh in other tools and import it onto the original
python3 -m d3sno texture-import Icon.tex icon_edited.png -o Icon_new.tex
python3 -m d3sno mesh-import Barbarian_Male.app barbarian_edited.gltf -o Barbarian_new.app
python3 -m d3sno mesh-import Barbarian_Male.app barbarian_parts.gltf -o Barbarian_new.app --missing remove
python3 -m d3sno mesh-transplant Barbarian_Male.app Barbarian_Male_B.app --sub-object 0:3 -o Barbarian_new.app
python3 -m d3sno replace Common.cpk 'Appearance\Barbarian_Male.app' Barbarian_new.app -o Common_mod.cpk
python3 -m d3sno add Act1.cpk 'Appearance\My_Prop.app' my_prop.app -o Act1_mod.cpk \
    --toc CoreTOC.dat --prefetch Prefetch.dat --index-out ./index_mod

# export your own copy of the game to glTF, PNG and JSON for other programs
# (the output is game content: keep it on your computer, never in a repository)
python3 -m d3sno export path/to/game --out ~/d3_export --archives 'Act1*' 'Common*'

# after editing meshes (.glb), textures (.png), text, records, worlds,
# navigation, collision (.json) or animations (.glb) in that export,
# write new archives with only the changed files
python3 -m d3sno apply path/to/game ~/d3_export --out ~/d3_mod
# replace, add and apply read ahead on all processors (--jobs; 1 uses one
# thread); --segment packs the archive in parallel segments, several times
# faster, in a layout not yet tested in the game. The written archive does
# not depend on --jobs; --profile prints the use of the threads
python3 -m d3sno apply path/to/game ~/d3_export --out ~/d3_mod --segment --jobs 12

# the graph of links between the game's files: what a file uses, what uses it,
# everything it needs (the output names your game files: keep it local)
python3 -m d3sno links path/to/game --needs WitchDoctor_Female --depth 3
python3 -m d3sno links path/to/game --out ~/d3_links.json

# write a file of the 59 table types from its JSON alone (no template), or add
# it to an archive as a new SNO file with its CoreTOC and Prefetch entries
python3 -m d3sno create lit my_light.json --out my_light.lit
python3 -m d3sno create lit my_light.json --archive path/to/game/Act1.cpk \
    --name 'Light\my_light.lit' --toc path/to/game/CoreTOC.dat --out-dir ~/d3_new
```

`d3sno` has these subcommands: `info`, `verify`, `list`, `extract`, `toc`,
`prefetch`, `power`, `mesh`, `texture`, `anim`, `strings`, `balance`, `level`,
`collision`, `texture-import`, `mesh-import`, `mesh-transplant`, `replace`, `add`,
`export`, `apply`, `links` and `create`. Its writers are used from Python (`d3sno.write`,
`d3sno.index_write`, `d3sno.texture_write`, `d3sno.collision_write`,
`d3sno.derived`, `d3sno.formula_write`, `d3sno.lua_write`, `d3sno.anim_write`,
`d3sno.sound_write`, `d3sno.material_write`, `d3sno.shader`, `d3sno.ui_write`
and others).

`cpk_tool.py replace` patches same-size replacements in-place and falls back to a full
rebuild via the extension layer when the new data no longer fits in its sector
slots. A replacement of a different size needs `--resize`, which always
rebuilds. Write commands produce a new file: `--out` cannot be the source
archive.

An in-place `replace` updates every stored copy of a file (§3.5). A full
rebuild writes each file once, in plain chunks, so the output differs from the
source even where the content is identical; rebuilding a 600 MB archive takes
one to three minutes.

`d3sno` `replace`, `add` and `apply` always write a new archive. They stream it
from the source archive, so memory stays near 60–120 MB whatever the archive
size: one edit in the 2.56 GB Switch `Common.cpk` was written with 118 MB.
With the default layout, the archive is packed in one stream, so extra threads
(`--jobs`) only read and inflate the source ahead: they cost up to 1.5 times
the memory and save no time. `--segment` cuts the stream into segments of
8 MiB, each starting a new sector slot, and packs them in parallel: with 12
threads the largest archive of each build is written in 10 to 38 % of the
one-thread time (Switch `Common.cpk`: 42 s instead of 332 s, 456 MB), and
the archive grows by 0.1 to 0.3 %. Whether the game reads that layout is not
known, so it is off by default. In both layouts the written bytes do not depend
on the number of threads.

`extract` and `read()` memory-map the archive and inflate only the sectors a
file overlaps, located with a binary search of `cs2do`. A chunk that will not
inflate is zero-filled so that offsets stay aligned, which looks like success
in the output; `verify` is the check for that. It exits with status 1 and
names the affected files.

`info`, `list`, `extract` and `verify` in `cpk_tool.py` recognise raw cutscene
archives and hand them to `d3cutscene.py`, where `verify` validates each Ogg
stream. `d3cutscene_tool.py` offers the Ogg-specific options.

Tests use synthetic data only (no game data). CI runs both suites on Ubuntu
and Windows with Python 3.10 and 3.14:

```
python3 -m unittest discover -s tests
python3 -m unittest discover -s tests_d3sno
```

The cutscene tool targets the raw cutscene CPK layout observed in localized
`*_Cutscene.cpk` archives. These archives reuse the normal CPK header, bit-packed
file table, Locations table, and filename table, but the payload region is a raw
concatenation of complete Ogg/Theora/Vorbis files rather than encrypted zlib
sectors. The extractor derives byte ranges from the table data, preserves the
stored `Data_D3\Locale\...\Cutscenes\*.ogv` paths by default, and can validate
each range as an Ogg stream before writing it.

---

## Stages

What each stage added, in order (the tables are under
[Supported formats](#supported-formats)).

**Status:** every file of the three builds is read and written back byte for byte.
Decoding, editing with recomputed values and creating new files are done for the
formats marked V. Stage 15 added content creation: formulas, Lua chunks,
animation, sound, materials, shaders, UI and fonts. Stage 16 added modding
tools: texture import from PNG, mesh import from glTF and OBJ, and adding or
replacing files in archives from the command line. Stage 17 added new mesh
parts: sub-objects, draws, skinning records and material entries can be added,
removed and moved between meshes. Stage 18 added `export`: the user's own copy of
the game is written to glTF 2.0 (meshes, skeletons, animation), PNG (textures)
and JSON (records, scenes, worlds, markers, navigation, collision, text), with a
manifest and a coverage report, so that a viewer or other program needs no
knowledge of the console formats. Stage 19 replaced the export's open-question
flags with settled answers: UV orientation, lightmap UV2, root motion (animations
are in place, with their average velocity), tangents (none stored) and
handedness (right-handed, z up). Stage 20 named the texture each second-layer
shader samples with the second UV set, per build, and fixed the quaternion
convention (as glTF). Stage 21 added `apply`: an edited export folder (meshes,
textures, text) is written back into new archives, and everything unchanged stays
byte for byte. Version 0.21.1 writes archives by streaming, so memory no longer
grows with the archive. Version 0.21.2 gives the Switch build its own shader
table, writes the passes that read the second UV set at 1/512 with a ×16
`KHR_texture_transform`, takes glTF sampler wrap modes from the shader stages,
and compresses archives on several threads (`--jobs`). Stage 22 extends
`apply` to the JSON records, worlds, navigation and collision of the export and
to its animations: each edited value is written back into its stored field, and
a value the export computes rather than reads must agree with the value the
edited JSON gives, or it is refused with a reason. Versions 0.22.1 to 0.22.5
make an edit reversible: applying the original JSON again restores the stored
bytes of every actor, material, monster, level, world, scene, marker set,
collision mesh and animation. The export keeps the stored form of collision
vertices for this. Tag maps of markers are laid out as each build stores them:
PS3 gives every marker its own, Switch and Xbox 360 share one among markers with
equal tags. They also add the segmented archive layout (`--segment`). Stage 23
exports and imports the 31 remaining SNO types (particles, effect groups, lights,
sound, AI, camera, physics and others) as named JSON, with curves, enums, flag
bits, links and units; version 0.23.1 lays an edited file of these types out as
written from scratch, so writing the original JSON back restores its stored
bytes, and version 0.23.2 corrects the Xbox 360 layouts of five of them and
names the record header. Nothing has been tested in the game (§21.3). Stage 24 adds the graph of links
between the game's files: SNO fields, arrays, tags and balance ids of 59 types,
resolved against CoreTOC and the balance tables, with queries for what a file
uses, what uses it and everything it needs (`d3sno links`). Stage 25 writes a
file of these 59 types from its JSON alone, with no stored file as a template,
and adds it to an archive as a new SNO file (`d3sno create`); version 0.25.1
reads 64-bit fields whole, keeps negative zero, places the PS3 curve counts and
lets PS3 particle blocks be shared across element types; version 0.25.2 keeps
the bits of a NaN and links PS3 materials to their textures. Stage 26 adds
the animation sets to `export` (`data/ans/<handle>.json`: the parent set, the
default and weapon tag maps, each tag's name and its animation link), so that a
viewer reading only the export can list every animation of an actor. Stage 27
exports on demand: `export --select` takes named files and only what a model
needs (actor, appearance, anim sets, animations, materials, textures), from
whichever archive holds each, and adds them to an export folder;
`apply --select` writes back only the named edited files. Version 0.27.1
reads and writes float32 NaNs by their stored bits on Python before 3.14. Stage 28
skins cloth sub-objects in the export from their own influences, so they move
with the body, and writes each cloth record (vertices, faces, pins and
constraints) into the node extras for a later simulation. Stage 29 writes how
an appearance's variants fit together: each part's body slot, armour component
and hair style (`extras.d3sno_part`), each look, and per material and look
whether it is drawn and with which textures (`data/app/<handle>.json`), and the
actor's weighted looks, so that a viewer can show one outfit instead of every
variant at once. Stage 30 writes each appearance's hardpoints (the named points
where a helmet, shoulder pads, weapons or a shield attach, with their bone and bind-pose
transform) and names the bones they use. Stage 31 opens a game folder faster (bulk reads of
the archive tables, and a cache of opened tables and index files, `--cache`) and adds
`d3sno serve`, which opens the folder once and then answers export and list requests, one JSON
object per line on stdin and stdout, so a viewer can export one actor after another in seconds.
Stage 32 reads what a generated world (a dungeon laid out at play) stores for its generator: the
commands by name, type and tags (a group, an entrance, a hub, spokes, rooms, an exit and the rest),
each command's parent, the generator's own tags, and each tile's tags, cluster and custom cells; a
scene entry's DRLG words are read too. All of them are in the JSON export and can be edited.
Stage 33 reads physics: each `.phy` file (the profile an actor, particle system or rope links to:
flags, friction, rolling resistance, restitution, damping, the 16-bit collision mask, drag, air
buoyancy, speed and acceleration caps and random acceleration, with per-second values) is written to
`data/physics/<handle>.json`, and each appearance's ragdoll (per bone its collision spheres, capsules
and convex hulls with material and density, explosion and velocity factors, and the constraint to
another bone with its type, frames, angle limits, friction, motor, break strength and particle) to
`data/ragdoll/<handle>.json`, on all three builds; the PS3 records are shorter (bones 176 bytes,
shapes 68, constraints 228).
Stage 34 reads cloth and trail files: each `.clt` file (the simulation settings an appearance's cloth
sub-object links to: collision flags, pre-steps, density, velocity taken from the owner, stretching,
horizontal and bending stiffness, explosion and wind factors, air buoyancy per second², stability,
damping, friction, collision planes and the local wind) is written to `data/cloth_def/<handle>.json`, and
each `.trl` file (a ribbon behind a weapon, actor or projectile: length in samples, emission and fade-out
times in seconds, type, segments, colour and alpha curves over its life and along its length, and its
material with shader map, blend tokens, colours and textures with their scroll and flipbook blocks) to
`data/trail/<handle>.json`, on all three builds; the PS3 cloth record has no wind type, and the PS3 trail
record (280 bytes) has 40-byte curves and a 72-byte material. `write_cloth_definition` and `write_trail`
build each file back from its view (with `apply` importing the generic `data/clt` and `data/trl` JSON as
before).
Stage 35 reads explosions and camera shakes on all three builds. Each `.xpl` file (the push an event gives
the physics objects around it: radial, along the parent's direction or along a world direction, with
its magnitude per tick and per second, radius and scale ranges, duration in ticks and seconds, chance
and melee bit) is written to `data/explosion/<handle>.json`; the PS3 file is 76 bytes, without the last
padding word. Each `.shk` file (duration, fade-out, range and eight key-frame curves: position
amplitude and frequency, roll, pitch and yaw amplitude and frequency) is written to
`data/shake/<handle>.json`, with node times as a fraction of the duration, in ticks and in seconds, and
angles in degrees beside radians; a PS3 curve header is 40 bytes, without the pointer slot.
`d3sno.explosion.write_explosion` and `d3sno.shake.write_shake` build the file back from either view
(only the stored values are read; per-second values, seconds and degrees are for reading); the node
arrays follow the record at 8-byte boundaries (4 on PS3), and equal arrays of one node type are stored
once. Every `.xpl` and `.shk` file of the three builds (553 and 350 Switch, 503 and 390 Xbox 360, 375
and 312 PS3) comes back byte for byte from its view written as JSON text. The generic
`data/xpl/<handle>.json` and `data/shk/<handle>.json` are applied by `apply` as before.
Stage 36 names the UI: each dialog is written to `data/dialog/<handle>.json` (controls by path
and type name, attributes by name with the per-build attribute numbering mapped, colours as
`0xAARRGGBB`, child specs, animations and bindings, and its links to fonts, Anim2D files, texture
frames, string-list entries, templates, styles, actors, observers, sounds and script handlers), each
font to `data/font/<handle>.json` (metrics and glyphs in pixels, kerning, texture resolutions) with
its glyph textures as `textures/font/<handle>_<index>.png`, and each Anim2D file to
`data/anim2d/<handle>.json` (frames with their texture frame handle and colour, frame rate per tick
and per second), which `d3sno.ui_view.write_anim2d` builds back byte for byte. `.ui` and `.fnt` files
are now also exported as generic named JSON (`data/ui`, `data/fnt`) that `apply` imports back. PS3
font images are read in Morton order.
Stage 37 reads lore, tutorials and cameras: each `.lor` file (a journal, book or bestiary entry:
category, the level and tier of its experience reward, its conversation and signature label, and the
string-list keys of its title, signature and body) is written to `data/lore/<handle>.json`, each `.tut`
file (a tip: display flags by name, fade and recur times in ticks and seconds, showings until learned,
arrow position, offset, and the `Tutorials.stl` keys of its text, title and console text) to
`data/tutorial/<handle>.json`, and each `.obs` file (a camera: projection, field of view, clip planes,
yaw, pitch and distance with the camera offset they give, look-at offset, microphone, follow speeds,
spring, orbit and console shake scale) to `data/observer/<handle>.json`, on all three builds; the PS3
tutorial has no padding word, and the Xbox 360 and PS3 cameras lack the orthographic height (PS3 also
the microphone panning distance), so their later fields sit 4 or 8 bytes earlier. `apply` writes an
edited view back onto its file, changing only the fields that differ (degrees, seconds and flag names
are taken when only they changed).
Stage 38 reads materials and surfaces: each `.mat` file is written to `data/material/<handle>.json`
as a material view (shader map, the four colours as floats with the PS3 stored bytes and intensity beside
them, texture slots by name with their animation block's form, tiling and scroll, the five ground layers
with each layer's diffuse texture, surface and clutter particles, whether it may be walked on, and the
other appearance tags by name), and each `.srf` file to `data/surface/<handle>.json` as a surface view
(surface type, splash, ripple, footstep and footprint particles, and the actor footstep sound tags the type
selects), on all three builds. Both views are importers too: `apply` writes an edited
`data/material/<handle>.json` or `data/surface/<handle>.json` back as its whole file
(`write_material_view`, `write_surface`), and an unedited view gives the stored bytes.
Stage 39 reads effect groups, lights, weather and ropes as views: each `.efg` file is written to
`data/effect_group/<handle>.json`, each `.lit` to `data/light/<handle>.json`, each `.wth` to
`data/weather/<handle>.json` and each `.rop` to `data/rope/<handle>.json`, beside the generic JSON. An effect
group view gives the pick rule and each item's weight, hash and event: its type, the file it starts (by path),
its two attach points with hardpoint names where known, delays in ticks and seconds, and hit-flash colours as
0..1 RGBA. A light view gives the type, flags, duration and the thirteen curves of states A and B (hotspot and
falloff in radians and degrees). A weather view gives wind and intensity curves, particles, lightning, thunder,
fog and the sun in degrees, when raining and when not. A rope view gives mass, material, nineteen curves over
time or over length, and the events it fires. Each view is read from the stage 23 named JSON and written back
through it (`write_effect_group`, `write_light`, `write_weather`, `write_rope`); what a view does not name stays
under `raw`. PS3 rope materials are read as bytes and intensity. `apply` writes an edited view back as its whole
file. Every `.efg` (6,222 Switch, 3,412 PS3, 4,742 Xbox 360), `.lit` (1,486, 690, 1,178), `.wth` (636, 131,
494) and `.rop` file (280, 136, 210) reads as a view, and each view, written as JSON text and built back, gives
its stored bytes.
Stage 40 reads music, ambient sound and reverb. Each `.mus` file is written to `data/music/<handle>.json`
as a music view: its flags by name (loops, shuffle, no ducking), volume in decibels and as gain, the pause
between pieces and two random sounds with their period and offset in ticks and seconds, and the playlist.
Each piece names its sound bank by path and its sample by hash, with volume, start, end and loop in
samples, and fade-in and fade-out times with their shape. Each `.ams` file goes to
`data/ambient/<handle>.json`: the background loop, two random sounds with radius and period, a sound at a
fixed interval, volume and pitch from a joint's speed, and the pitch in semitones. Each `.rev` file goes to
`data/reverb/<handle>.json`: levels in millibels and decibels, decay and delays in seconds, reference
frequencies in hertz and the scale flags by name. Sounds and banks are links with their path
(`Sound\Name.snd`) when the index names them. PS3 music has no 8-byte slot after the playlist count and a
60-byte playlist entry (no fade acceleration, sample index or validated bank); PS3 reverb has no padding
word. `write_music`, `write_ambient` and `write_reverb` build each file from its view alone, and `apply`
writes an edited view back as its whole file (seconds, gain or decibels are taken when only they changed).
Stage 41 reads AI, encounters and acts: each `.aib` file is written to `data/ai_behavior/<handle>.json`
(its eight state slots, each a link by path), each `.ais` file to `data/ai_state/<handle>.json` (two
decisions, each a list of entries: power, power target type, movement style, up to five conditions with
four parameters each, weight, priority, cool-up and cool-down in ticks and seconds, and `state_switch`, the
behaviour's state slot the monster goes to), each `.enc` file to `data/encounter/<handle>.json` (the marker
actor and its spawn options: actor, weight, chance in percent, team by name, condition), each `.bos` file to
`data/boss_encounter/<handle>.json`, each `.adv` file to `data/adventure/<handle>.json`, each `.act` file to
`data/act_info/<handle>.json` (quests in order, waypoints, default and override start locations), each `.qsr`
file to `data/quest_range/<handle>.json` and each `.aco` file to `data/accolade/<handle>.json`, on all three
builds. Links carry their path (`Actor\Name.acr`) when the index names the file. The AI times are whole
32-bit words of ticks, not the 16 bits the type table gives. PS3 has three conditions per AI entry and no
condition power, 25 waypoints of 36 bytes, 16-byte start overrides and no condition in a spawn option; Xbox
360 spawn options have no condition, and an Xbox 360 act links its DungeonFinder file. Words without a
known name (a PS3 condition word, a PS3 spawn-option word, two PS3 waypoint words) stay under `unknown`.
`apply` writes an edited view back as its whole file (`write_ai_behavior`, `write_ai_state`,
`write_encounter`, `write_boss_encounter`, `write_adventure`, `write_act`, `write_quest_range`,
`write_accolade`); counts are set from the lists, and empty conditions and waypoints after the last used one
are filled in. Every file of these types (Switch 758 `.aib`, 1,120 `.ais`, 701 `.adv`, 1,336 `.qsr`, 41 `.bos`,
419 `.enc`, 9 `.act`, 1 `.aco`; Xbox 360 560, 855, 573, 1,334, 35, 371, 7, 1; PS3 336, 529, 319, 1,061, 25,
275, 5, 1, with differing copies of one name counted apiece) reads as a view, and the view written as JSON
text builds its stored bytes.

Stage 42 reads level areas and timed events: each `.lvl` file is also written to
`data/level_area/<handle>.json` (until now its JSON held only the header) and each `.tme` file to
`data/tme/<handle>.json` and `data/timed_event/<handle>.json`. A level-area view gives the flags, the parent
and open-world display areas and the server data: the gizmo spawns by gizmo location index (spawn minimum
and maximum, required quest, flags, no-spawn chance, condition and the weighted choices, each an actor with
its random facing and pick limit) and the spawn populations (name, weight, farming multipliers, pick counts,
dungeon-finder weathers and boss encounter, and the spawn groups: distribution by name, density, chance,
exact count, team by name, type, condition, and the monsters with rarity by name, count and spread). A
timed-event view gives the duration in ticks and seconds. PS3 holds an older revision: 26 gizmo locations of
352 bytes whose last 344 bytes stay under `unknown`, one actor in each gizmo entry instead of a list of
choices, no parent or open-world area, no spawn-override area, no weathers, boss encounter or group
condition. `apply` writes an edited view back as its whole file (`write_level_area`, `write_timed_event`):
the count words follow the lists, and equal blocks are pointed at once, as in every stored file. Every file
of these types (Switch 709 `.lvl` and 71 `.tme`, Xbox 360 463 and 27, PS3 260 and 9) reads as a view, and the
view written as JSON text builds its stored bytes.

Stage 43 edits globals: the `.glo` file is exported to `data/glo/<handle>.json` (every field named from the
type information) and `apply` writes an edited JSON back. Its derived values are set when the file is written:
each actor group's and script variable's `uHash` is the case-folding string hash (§12.5) of its `szName`, and
each asset-list entry's `nIndex` is its place in the list; a stated value that differs is replaced and reported
as a `derived:` warning, and list counts follow the lists. The rule holds for every entry of the three builds
(Switch 1,102 actor groups, one script variable, 3,506 asset-list entries; Xbox 360 743, 1, 1,946; PS3 424 and
1, no asset lists). `uStartingLocationGUID` is authored, not derived. The PS3 file is an older revision whose
fields are not yet named; its hashes are set all the same. The stored file of each build is exported, built back
from its JSON and from its JSON alone byte for byte. Three Xbox 360 rows of the layout table described fields
that file does not have and overlapped others (`tAssetLists[7]`, `tAssetLists[8]`: it has seven asset lists;
`tBannerParams.nLastAllocatedRewardId`: its banner block is 8 bytes shorter, and the values after it equal the
Switch values 8 bytes later), and seven rows of its server data (`arLegendaryChanceMultiplier[10]` to `[16]`:
it has ten multipliers, and the words after them hold the Switch values of `flHirelingTargetedItemChance` and on);
they are removed.

Stage 44 reads and writes achievement tables: `d3sno achievements FILE.achu -o FILE.json` writes the view of an
`.achu` file (format `d3sno-achievements`: categories, achievements, criteria and file attributes, each message's
fields by name; a field the message leaves out is no key, a stored 0 stays a key; flag words carry their bit
names, event and modifier-condition ids their names), and `d3sno achievements FILE.json -o FILE.achu` writes it
back, fields in field-number order with the shortest varints, and warns about links that point at nothing (a
criterion's achievement, an achievement's category, superseding achievement and the achievement whose criteria it
shares, a category's parent). Every stored file of the three builds (Switch 1,357,843 bytes, Xbox 360 605,165,
PS3 457,987) is read and written back byte for byte. The output is refused inside a git working tree without
`--force`.

Stage 45 resolves an adventure's marker set. When the export can read the `.mrk` file an adventure names, its view
(`data/adventure/<handle>.json`) also holds `placement`: the rotation choices (`fixed`, `steps` with every angle in
degrees, or a `range`), the no-spawn radius and circles, the set's bounds, label and flags, and every marker with its
type, link, position and turn relative to the adventure's origin (with its yaw in degrees when it only turns about
the vertical axis), its tags by name, its links and whether it is one of the set's special markers; `rule` says how
the markers are placed. `placement` is not read back: `apply` writes the `.adv` file from the other keys. Of the
adventures (Switch 701, Xbox 360 573, PS3 319), all but one per build name a marker set, every one of which reads.
Their markers (3,020, 2,488 and 1,590) are actors (2,555, 2,074, 1,342), encounters (380, 332, 248), events (61,
59, 0), map markers (23, 23, 0) and one script marker on Switch; all but 49, 44 and 2 only turn about the vertical
axis, and every marker set's label is -1 (always active). The rotation is fixed in 691, 565 and 318 adventures,
picked in steps (0 to 270 by 90, or 0 to 330 by 30) in 7, 7 and 0, and from -30 to 30 degrees in 2 on Switch; the
no-spawn radius is 0 in 676, 570 and 319. The order of the turns in `rule` is the one d3sno uses for a scene's
markers in a world; for adventures it is not checked against the game.

Stage 46 reads and writes dungeon finders: each `.dfn` file is exported to `data/dungeon_finder/<handle>.json`
(format `d3sno-dungeon-finder`) beside its generic JSON, and `apply` writes an edited view back. The view is the
list of level tables, each with its world tileset, weight, density multipliers, boss encounter (and on Switch its
elite population and tiered-rift exclusion), its transitions (next world, weight) and its populations (level area,
population name, weight, PlayStation-only flag); worlds, level areas and encounters are links with their index
names. The three weight totals and the transitions' table index are 0 in every stored file, so the game fills them
in: the view gives each list's total and each entry's share in percent, and each transition's `next_table` (the
first table whose tileset is its next world); these are not read back, and the stored words are written as 0
unless the view states `stored_total`, `stored_totals` or `stored_table_index`. Tables, transitions and populations
may be edited, added and removed; equal lists are stored once, as the game's files hold them. In every record an
array field is 8 bytes of its own (0 in every file) followed by its pair: the level tables at 0x10 with the pair
at 0x18, a table's transitions at 0x08 (pair 0x10) and populations at 0x18 (pair 0x20). A Switch table is 72
bytes (transition 16, population 80); an Xbox 360 table is 64 bytes, without the elite population and the
exclusion words, with its totals at 0x38 (transition 8 bytes, population 76). Every `.dfn` file (Switch 4, Xbox 360
5; the largest, Switch `X1_DungeonFinderEngine`, has 150 tables) is read and written back byte for byte, and every
link has an index name.
Stage 47 reads a fixed world's scene clusters (`72_scene_clusters.md`): per cluster its name, id, groups
(a game-mode condition, how many sub-scene slots the group fills, and weighted scenes, each with weighted
labels that switch on one of the scene's labelled marker sets) and a default group for the slots left over.
`world.fill_sub_scenes` gives each sub-scene slot (marker type 16) of a world a scene and its world
transform, deterministic per seed; the picking order and the random source are d3sno's own, not the
game's. The clusters are in the JSON export and can be edited, and `d3sno level` prints them and the fills.

---

## 1. Build under observation

| Field | Value | Source of identification |
|---|---|---|
| Game | Diablo III | Packaging |
| Target platform | Console release (7th generation), and a later handheld release | File naming, packaging, archive variant |
| Archive variants examined | CPK v6 (big-endian), CPK v7 (little-endian and big-endian) | Magic + version field in the archive header |

The observations in this document apply to the big-endian console CPK v6
data distribution unless a section says otherwise. The v7 variants are also
supported by the reference reader (see §3.3.1).

Three builds are covered:

- **Build A** (PS3) is the big-endian v6 build: 28 CPK archives, 217,396 files.
- **Build B** (Switch) is a later little-endian v7 build with Act 5: 23 archives,
  347,833 files.
- **Build C** (Xbox 360) is a big-endian v7 build: 24 archives with 239,882
  distinct files, six CoreTOC files and a title update.

This document describes builds A and B. `d3sno` (§19.1) supports all three.
Counts called corpus-wide mean build A, and other counts name what they cover.
Sections describe build A unless they say otherwise. Nothing in this document that
comes from data alone has been tested in the game.

---

## 2. Asset identifier — the SNO key

*"SNO" is a community-established abbreviation for the asset-identifier system
used in multiple Blizzard titles. It is retained here as a term of art.*

Every asset in the shipped data is uniquely addressed by the pair
`(snoGroup, snoHandle)`. These two fields appear verbatim in `CoreTOC.dat`,
in `Prefetch.dat`, and throughout SNO file bodies as cross-references.

### 2.1 Two encodings observed on disk

**Expanded encoding** (seen in file headers, cross-reference fields, and
`CoreTOC.dat` entries):

```
struct SNOKey_Expanded {
    int32  snoGroup;    // small non-negative integer; -1 = invalid
    int32  snoHandle;   // up to 2^24 − 1; -1 = invalid
};  // 8 bytes
```

**Packed encoding** (seen in compact key fields inside SNO file bodies and in
archive index entries):

```
uint32 packed = (snoHandle << 8) | (snoGroup & 0xFF)
```

The low byte carries the group; the upper three bytes carry the handle.

### 2.2 Range limits inferred from format geometry

- The packed encoding allocates 8 bits to the group → at most 256 groups
  representable; the empirically observed populated range is 0..69 with
  five gaps (§4.4).
- The packed encoding allocates 24 bits to the handle → at most
  16,777,216 assets per group.
- Combined theoretical address space: ≈ 1.17 billion slots.

Values `snoGroup == -1` and `snoHandle == -1` consistently mark "no asset"
entries; the game treats any record containing them as unresolved.

---

## 3. CPK archive format (Blizzard's variant)

> **Not to be confused with CRI Middleware's CPK.** Blizzard's archive
> container reuses the acronym but is unrelated. The CRI format uses magic
> `"CPK "` (`0x43504B20`); Blizzard's uses `0xA1B2C3D4`.

### 3.1 Magic and version

| Field | Value | Notes |
|---|---|---|
| Magic | `0xA1B2C3D4` | First 4 bytes of the file, in the archive's byte order |
| Format version | 6 (BE) or 7 (LE on build B; BE on the Xbox 360 build) | `uint32` right after the magic, at `0x04` |

### 3.2 General archive layout

The archive consists of a fixed header followed by **six** index tables (four
of them bit-packed) and a fixed-width sector region for compressed payloads. The layout —
confirmed by a round-trip parser exercised on every archive in the shipped
distribution — is:

```
┌─────────────────────────┐
│ Header (64 B v6 / 72 B  │  magic, version, decomp_fs, format constants,
│  v7; bit-packed widths) │  per-field bit widths, sector CRC32
├─────────────────────────┤
│ SortedFileInfo[]        │  per-file entries: FNV-1a name hash, decomp size,
│  (bit-packed)           │  Locations-range count + first-index
├─────────────────────────┤
│ Locations[]             │  decompressed-stream offset of every stored
│  (bit-packed)           │  copy of a file (§3.5)
├─────────────────────────┤
│ CompSectorToDecompOff[] │  decompressed-stream offset for every compressed
│  (bit-packed, "cs2do")  │  sector — used to locate sector boundaries
├─────────────────────────┤
│ DecompSectorToCompSec[] │  inverse map: comp-sector index for every
│  (bit-packed, "ds2cs")  │  decompressed sector — used for fast seeks
├─────────────────────────┤
│ FileName offsets[]      │  uint32 array, one entry per SFI record,
│  (1 × uint32 per file)  │  pointing into FileName data
├─────────────────────────┤
│ FileName data           │  null-terminated backslash-separated paths
│  (latin-1, NUL-term.)   │
├─────────────────────────┤
│ (alignment padding to   │  zero-filled up to first_sec; legacy layout
│  next read_sector)      │  only (§3.3.1.1)
├─────────────────────────┤
│ Compressed sector data  │  comp_sector_count × comp_sector bytes; chunks
│  (fixed-width slots)    │  of zlib data, optionally encrypted
└─────────────────────────┘
```

Differences vs. earlier descriptions of this format in the wild:

- **`ds2cs`** (DecompSectorToCompSector) gives `O(1)` random access into the
  global decompressed stream by mapping an offset straight to its compressed
  sector. A reader can do without it at `O(log n)` by binary-searching
  `cs2do`, which is what `cpklib.py` does.
- The `FileName` section is two tables, not one: a `uint32` offset array
  followed by a NUL-terminated string blob.

The four bit-packed index tables (`SortedFileInfo`, `Locations`, `cs2do`,
`ds2cs`) use per-field bit widths declared in the header (§3.3.1). Each table
starts on a byte boundary; unused bits in its last byte are padding.

### 3.3 Format parameters

| Parameter | Value |
|---|---|
| Endianness (word-level) | big-endian (v6) / little-endian (v7, build B) / big-endian (v7, Xbox 360) |
| Magic bytes on disk | `A1 B2 C3 D4` (BE) / `D4 C3 B2 A1` (LE) |
| `read_sector` (read unit size) | `0x10000` |
| `comp_sector` (compressed sector size) | `0x4000` |
| Header size | 64 bytes (v6) / 72 bytes (v7) |

**Bit-packer note.** The `SortedFileInfo`, `Locations`, `cs2do` and `ds2cs`
tables are MSB-first within each byte — the same
convention used by Luigi Auriemma's QuickBMS script for this format.

### 3.3.1 Header byte-level layout

Every byte of the 64-byte (v6) / 72-byte (v7) header is accounted for. Field
widths, contents, and (where applicable) algebraic relationships to other
fields:

| Off. | Size | Field | Meaning / value |
|---:|---:|---|---|
| `0x00` | 4 | `magic` | `0xA1B2C3D4` (byte order on disk reveals endianness) |
| `0x04` | 4 | `version` | `6` (v6, BE) or `7` (v7: LE on build B, BE on Xbox 360) |
| `0x08` | 8 | `decomp_fs` | total bytes in the decompressed global stream |
| `0x10` | 4 | `fmt_const` | layout discriminator. `2` = legacy layout (RoS, Act\*.cpk, CoreCommon.cpk). `10` = new layout introduced with **Patch 2.6.7** (May 2019). `0` = raw cutscene archive (plain Ogg payload, no zlib sectors). All 23 archives of build B use `2`, cutscenes included. See §3.3.1.1 |
| `0x14` | 4 | `file_count` | number of `SortedFileInfo` entries |
| `0x18` | 4 | `loc_count` | number of `Locations` entries: `file_count` plus any extra copies of files (§3.5) |
| `0x1C` | 4 | `header_sector` | legacy (`fmt_const=2`): `(first_compressed_sector_offset / read_sector)` so `first_sec = header_sector × read_sector`, always on a `read_sector` boundary. New (`fmt_const=10`): direct byte offset (`first_sec = header_sector`). |
| `0x20` | 4 | `fs_bc` | bit-width of size field in `SortedFileInfo` |
| `0x24` | 4 | `flcnt_bc` | bit-width of copy-count field in `SortedFileInfo` (8 in `CacheAct1.cpk`, 2 in `Common.cpk`) |
| `0x28` | 4 | `flidx_bc` | bit-width of first-Locations-index field in `SortedFileInfo` |
| `0x2C` | 4 | `loc_bc` | bit-width of `Locations` entries; equal to `bit_length(decomp_fs)` |
| `0x30` | 4 | `cs2do_bc` | bit-width of `cs2do` entries; equal to `loc_bc` (both index the decompressed stream) |
| `0x34` | 4 | `ds2cs_bc` | bit-width of `ds2cs` entries; equal to `bit_length(comp_sector_count)` |
| `0x38` | 4 | `sector_crc32` | CRC32 (zlib polynomial) of the entire compressed-sector region — every byte from `first_sec` to end-of-file. See §3.5.3 |
| `0x3C` | 4 | `read_sector` (v7 only; zero-padding on v6) | `0x00010000` |
| `0x40` | 4 | `comp_sector` (v7 only) | `0x00004000` |
| `0x44` | 4 | reserved (v7 only) | always zero on observed data |

v6 archives end the header at offset `0x40` (64 bytes); v7 extends to `0x48`
(72 bytes) to make `read_sector` and `comp_sector` explicit, since both are
runtime-defined on v7 (in practice every observed v7 archive uses the same
v6 values).

#### 3.3.1.1 Two layouts: `fmt_const` discriminator

Patch 2.6.7 (Necromancer balance pass) introduced a refactored archive
layout that ships side-by-side with the legacy one. The **only** byte that
distinguishes them is `fmt_const` at `0x10`, and it changes the meaning of
`header_sector`:

| Aspect | Legacy (`fmt_const = 2`) | New (`fmt_const = 10`) |
|---|---|---|
| Meaning of `header_sector` | count of `read_sector` units; `first_sec` always falls on a `read_sector` boundary | direct **byte offset** to the first compressed chunk; no rounding |

Everything else — table order, bit-packing, FNV-1a 64-bit hashing, the
encrypted-zlib chunk format, sector-CRC32 location, name-string layout —
is unchanged.

**Sector 0 holds ordinary chunks.** On build A its first chunk declares size 0
and stores 8 bytes, an empty zlib stream. On build B it is real data, in 20 of 21
non-empty archives. A reader that skips it reads wrong bytes with no error, which
is why `verify` compares each sector's inflated size with its `cs2do` gap.

Observed archives by layout:

| Archive group | `fmt_const` |
|---|:-:|
| `Act1.cpk` … `Act4.cpk`, `CacheActN.cpk`, `Common.cpk`, `CacheCommon.cpk`, `CoreCommon.cpk` | `2` |
| `Patch2_6_7.cpk`, `Patch2_6_8.cpk`, `Patch2_7_3.cpk` … `Patch2_7_7.cpk` | `10` |
| `<locale>_Cutscene.cpk` (raw Ogg payload, read with `d3cutscene.py`) | `0` |
| All of build B, including `<locale>_*Cutscene.cpk`, which hold zlib-packed `.ogv` files | `2` |

### 3.4 Chunk compression and encryption

All compressed content in CPK is **zlib**. There is no second compression
algorithm. Some chunks carry an additional **encryption** layer; the
`0x8000` bit in the `zsize_raw` field distinguishes the two cases:

| Flag | Pipeline to recover a file |
|---|---|
| `zsize_raw & 0x8000 == 0` | `zlib.decompress(chunk)` |
| `zsize_raw & 0x8000 != 0` | `zlib.decompress(stream_cipher_decrypt(chunk))` |

Each sector slot holds a run of chunks. Every chunk starts with a 6-byte
header of three `uint16` fields in the archive's byte order:

| Off. | Field | Meaning |
|---|---|---|
| `+0` | `decomp_low` | low 16 bits of the decompressed size |
| `+2` | `decomp_high` | high 16 bits of the decompressed size |
| `+4` | `zsize_raw` | bits 0–14: stored chunk size; bit 15 (`0x8000`): encrypted |

A `zsize_raw` of zero ends the sector's list of chunks. Declared sizes can exceed
16 bits: the largest seen is 2,495,344 B.

**Stream cipher** — derived by analysing paired ciphertext / known-plaintext
samples (zlib streams have highly constrained initial bytes, making the
keystream recoverable for the first tens of bytes and then extending
algorithmically). The recovered scheme is:

```
CIPHER_INIT_STATE = 0x873AE8E53C11D761   # 64-bit constant, global to all chunks

def decrypt_chunk(ciphertext: bytes) -> bytes:
    state = CIPHER_INIT_STATE
    out = bytearray()
    for c in ciphertext:
        out.append(c ^ (state & 0xFF))
        # Ciphertext-feedback step: each new ciphertext byte
        # becomes the most-significant byte of the next state.
        state = ((c & 0xFF) << 56) | (state >> 8)
        state &= 0xFFFFFFFFFFFFFFFF
    return bytes(out)
```

Cipher properties inferred from the observed behaviour:

- **Stream cipher with ciphertext feedback (CFB-like).** The update uses
  the *ciphertext* byte, not the plaintext — confirmed by verifying the
  identity `state_{n+1} = (c_n << 56) | (state_n >> 8)` against several
  chunks of known plaintext.
- **No IV / nonce.** The same initial state is used for every chunk in
  every archive.
- **Output is a standard zlib stream**, decompressable by any conformant
  zlib implementation.

This explains two earlier red herrings. The observed Shannon entropy of
"encrypted" chunks (≈ 7.84 bits/byte) is close to maximum because zlib
output itself is near-maximum entropy, and XOR with a keystream preserves
that. Similarly, the frequently seen prefix `19 0d` on encrypted chunks is
simply a `78 DA` zlib header XOR-ed with the two low bytes of the initial
state (`0x78 ⊕ 0x61 = 0x19`, `0xDA ⊕ 0xD7 = 0x0D`).

Because of the feedback, the initial state only influences the first 8
bytes of a chunk — but those include the zlib header, so with a wrong
constant every encrypted chunk fails to inflate as a whole.

Encryption is the exception: 1,316 of 73,644 chunks in `CacheAct1.cpk` and 635
of 65,734 in `Common.cpk`.

Known-plaintext attack via cross-platform corpus diff: the same logical
asset appears in both big-endian and little-endian archive variants. A
subset of chunks is stored as raw zlib on one variant and as the encrypted
form on the other. Aligning a known-plain chunk with its encrypted
counterpart yields the keystream by a single XOR operation over the full
chunk length. Validating the recovered keystream against additional chunks
confirms (a) whether the cipher carries internal state feedback, and
(b) whether any IV or per-chunk nonce is in use.

### 3.5 Additional format invariants worth noting

1. **Zero-fill on zlib short output.** Some chunks decompress to fewer
   bytes than `decomp_size` declares. The shortfall must be zero-padded
   so that byte offsets in the global decompressed stream stay in sync
   with the `Locations` table. Chunks do not span sector boundaries in
   practice. No such chunk occurs in `Common.cpk` or `CacheAct1.cpk`.
2. **Orphaned SortedFileInfo entries.** Some archives declare a
   `decomp_fs` in the header that exceeds the sum of physically present
   chunks by a small margin (low tens of kilobytes), leaving a handful
   of file entries that address a region the archive never actually
   filled. A correct extractor zero-fills the global stream up to
   `decomp_fs`, producing those entries as zero-filled placeholders
   rather than erroring.
3. **Chunks cut off at the slot boundary.** The last chunk of nearly every
   sector stops exactly at the end of the slot, before its zlib stream ends
   (35,621 of 35,640 sectors in `CacheAct1.cpk`, 37,346 of 37,357 in
   `Common.cpk`). One-shot `zlib.decompress` rejects these chunks. A streaming
   `decompressobj` returns exactly `decomp_size` bytes, and each sector's
   output then matches the distance to the next `cs2do` entry. A few sectors
   instead end in a stub of one or two zlib header bytes with `decomp_size` 0.
4. **Repeated files.** A `SortedFileInfo` row can own several consecutive
   `Locations` entries, each one a complete copy of the file, not a fragment:
   `decomp_fs` equals the sum of `size × copies`, with no gaps. `CacheAct1.cpk`
   has 38,039 locations for 22,915 files, with 2,820 files stored more than
   once, while `Common.cpk` has two such files and no other non-cache archive
   has any, and build B stores every file once. Repetition follows file type: 12 extensions repeat in the five
   `Cache*` archives, from `.acr` (85% of files) and `.mat` (72%) down to `.con`
   (10%), while `.snd`, `.prt`, `.tex`, `.ani`, `.app` and `.pow` never do. Only
   files listed as `Prefetch.dat` dependencies repeat (0 of the 11,462 others).
   The largest repeated file is 22,676 B, and extra copies cost 0.5 to 1.6% of a
   stream. None has a locale tag. Copies match byte for byte, except that in 869
   files they differ in the `flags` and `fileHash` header fields (§7.1). With
   all copies, 0.90 to 0.93 of a prefetch group's dependencies of these types
   lie within 1 MiB of each other, against 0.67 to 0.72 with one copy. The rule
   that decides when a copy is written has not been found, and the seek saving
   has not been measured. Tools that write in place must update every copy.
   Build B instead repeats 15,559 names across archives, all byte-identical.

### 3.5.3 Sector CRC32

The 4 bytes at header offset `0x38` carry a CRC32 (standard zlib
polynomial, `crc32` in any common library) computed over the contiguous
compressed-sector payload — i.e. `data[first_sec:]` where
`first_sec` is the start of the first compressed sector (§3.3.1.1).

Verified on every shipped archive examined: stored value matches recomputed
CRC exactly. This implies the engine validates archive integrity at load
time; tools that rebuild an archive must recompute and rewrite this field,
otherwise the rebuilt file will differ from a freshly-built archive in this
single 4-byte position even when sector contents are otherwise valid.

Reference (Python):

```python
import struct, zlib
with open("Archive.cpk", "rb") as f:
    data = f.read()
# … parse header to recover header_sector and read_sector …
first_sec = header_sector if fmt_const == 10 else header_sector * read_sector
assert struct.unpack(endian + "I", data[0x38:0x3C])[0] \
       == zlib.crc32(data[first_sec:]) & 0xFFFFFFFF
```

### 3.6 Archive packaging

Archive filenames in the shipped distribution exhibit a clear per-act
partitioning. Alongside act-specific archives (one set per act, I–V) there
is a "common" archive carrying cross-act shared content, and cutscene
archives follow the same partitioning. This is observable directly from
the shipped file listing; it is not derived from any internal
enumeration.

---

## 4. CoreTOC.dat

`CoreTOC.dat` is a global index mapping every `(snoGroup, snoHandle)`
pair to a human-readable asset name.

### 4.1 Binary format

Two forms. Build A is big-endian and flat, with a single count:

```
uint32 BE:  count
for each of `count` entries (136 bytes each):
    uint32 BE:  snoGroup
    uint32 BE:  snoHandle
    char[128]:  name (null-padded ASCII)
```

Build B is little-endian and segmented (211,835 entries):

```
int32 count[70]; int32 offset[70]; int32 count2[70]; uint32 unknown    // 844 bytes
for each group g, at 844 + offset[g]:
    { int32 group; int32 handle; int32 nameOffset; }[count[g]]         // 12 bytes
    NUL-terminated names; nameOffset counts from the end of the records
```

`count2` equals `count` in all 70 slots. The trailing word is unexplained.
`coretoc_parser.py` reads both forms.

### 4.2 Comparison with the PC variant

| Aspect | Build A | Build B |
|---|---|---|
| Endianness | big-endian | little-endian |
| Header | 4 bytes (count only) | 844 bytes (per-group entry counts, offsets, reserved fields) |
| Layout | flat, single record type | segmented per group |
| Record size | 136 B (fixed) | 12 B, plus names |

The PC form has the same segments. The `jybp/casc` table describes an 844-byte header as
above, while WhiteoutLib reads a 1,120-byte header with a fourth 70-entry array. Neither
PC form was tested here.

### 4.3 Groups absent from the PC mapping

The `CoreTOC.dat` examined here contains groups absent from the PC
`SnoExtensions` table (see the jybp/casc project). The most directly
verifiable example is `snoGroup = 52` → `TreasureClass` / `.trs`, which
is not present in any published PC mapping.

### 4.4 Canonical mapping `snoGroup → (name, extension)`

Compiled by correlating names in `CoreTOC.dat` with asset-name strings
embedded elsewhere in the data and with the publicly available
`SnoExtensions` table from the PC modding community.

**PC-shared core** (confirmed against the `SnoExtensions` table in the
jybp/casc project, i.e. cross-referenced against a third-party
open-source artefact):

| ID | Name | Ext. | ID | Name | Ext. |
|:-:|:--|:-:|:-:|:--|:-:|
| 0 | *(empty)* | — | 37 | Shaders | `.shd` |
| 1 | Actor | `.acr` | 38 | Shakes | `.shk` |
| 2 | Adventure | `.adv` | 39 | SkillKit | `.skl` |
| 5 | AmbientSound | `.ams` | 40 | Sound | `.snd` |
| 6 | Anim | `.ani` | 41 | SoundBank | `.sbk` |
| 7 | Anim2D | `.an2` | 42 | StringList | `.stl` |
| 8 | AnimSet | `.ans` | 43 | Surface | `.srf` |
| 9 | Appearance | `.app` | 44 | Textures | `.tex` |
| 11 | Cloth | `.clt` | 45 | Trail | `.trl` |
| 12 | Conversation | `.cnv` | 46 | UI | `.ui` |
| 14 | EffectGroup | `.efg` | 47 | Weather | `.wth` |
| 15 | Encounter | `.enc` | 48 | Worlds | `.wrl` |
| 17 | Explosion | `.xpl` | 49 | Recipe | `.rcp` |
| 19 | Font | `.fnt` | 51 | Condition | `.cnd` |
| 20 | GameBalance | `.gam` | 56 | Act | `.act` |
| 21 | Globals | `.glo` | 57 | Material | `.mat` |
| 22 | LevelArea | `.lvl` | 58 | QuestRange | `.qsr` |
| 23 | Light | `.lit` | 59 | Lore | `.lor` |
| 24 | MarkerSet | `.mrk` | 60 | Reverb | `.rev` |
| 25 | Monster | `.mon` | 61 | PhysMesh | `.phm` |
| 26 | Observer | `.obs` | 62 | Music | `.mus` |
| 27 | Particle | `.prt` | 63 | Tutorial | `.tut` |
| 28 | Physics | `.phy` | 64 | BossEncounter | `.bos` |
| 29 | Power | `.pow` | 66 | Accolade | `.aco` |
| 31 | Quest | `.qst` | | | |
| 32 | Rope | `.rop` | | | |
| 33 | Scene | `.scn` | | | |
| 34 | SceneGroup | `.scg` | | | |
| 36 | ShaderMap | `.shm` | | | |

**Groups outside that table.** Names come from joining the word at +0x10 of each
file to `CoreTOC.dat`, then comparing the file stem and the archive directory.
IDs 1 to 48 also run alphabetically, which fits 13 and 35.

| ID | Name | Ext. | Status | Evidence |
|:-:|:--|:-:|:--|:--|
| 3 | AiBehavior | `.aib` | confirmed | `ConstantAttack`, `PoltahrEscortFollow`, `SkeletonKing` |
| 4 | AiState | `.ais` | confirmed | `*_Attack`, `*_Idle` |
| 13 | ConversationList | `.cnl` | confirmed | 246 files; +0x30 holds a Conversation handle in 240 |
| 18 | FlagSet | `.flg` | confirmed | `GameFlags`, `PlayerFlags` |
| 35 | Script | `.scr` | confirmed | `Script\` directory; a Lua chunk in 794 of 794 files |
| 52 | TreasureClass | `.trs` | confirmed | `MonsterDropSpellRune_Normal`, `LootClicky_Type1` |
| 54 | Conductor | `.con` | confirmed | `Conductor\` directory; a Lua chunk in 250 of 250 files |
| 55 | TimedEvent | `.tme` | confirmed | `TimedEvent\` directory; 32-byte files such as `ZK Random Dungeon` |
| 65 | ControlScheme | `.ctr` | confirmed | Only entry is the placeholder `Axe Bad Data`, whose one file has handle 0. On build B it is 460 B, exactly the listed `ControlScheme` struct (444 B) plus the header (§7.3) |
| 67 | AnimTree | `.ant` | confirmed | `AnimTree\` directory; `NPC`, `Player`, `NPC_AdditiveFlinch` |
| 68 | Vibrations | `.vib` | confirmed | `Vibrations\` directory; `Console_LowHealth`, `Barbarian_WeaponThrow`. Rumble curves is an inference |
| 69 | DungeonFinder | `.dfn` | confirmed | Build B only: `DungeonFinder\` directory, 4 files |

**Summary:**

- 53 IDs come from the PC-shared core: 52 named groups plus the empty slot 0.
- 12 more groups are named here from files on disk.
- **65 distinct group IDs identified.** IDs 10, 16, 30, 50 and 53 within the
  0..69 observed range have no entries in `CoreTOC.dat`.

---

## 5. Prefetch.dat

`Prefetch.dat` encodes the assertion *"when asset X is loaded, the following
assets Y, Z, W, … should also be preloaded"*. The layout is the same on both
builds, in the build's byte order, and every byte of both files is accounted for.

### 5.1 Binary format

```
uint32:  parent_count
parent records (16 bytes each):
    uint32:  snoGroup            # parent group
    uint32:  snoHandle           # parent handle
    uint32:  dep_count           # number of this parent's dependencies
    uint32:  first_dep           # index of its first dependency
uint32:  total_deps_count        # = Σ dep_count
dependency records (8 bytes each):
    uint32:  snoGroup
    uint32:  snoHandle
```

Parent *i* owns records `[first_dep, first_dep + dep_count)`. The ranges partition
the list without gaps or overlaps, but not in parent order.

### 5.2 Format invariants (empirically validated)

- Build A: 77,186 parents and 376,385 dependencies. Build B: 147,638 and 844,045.
- **Parent `snoGroup` and `snoHandle` resolve in `CoreTOC.dat`** for every record.
- **`total_deps_count` equals Σ dep_count.**
- **Not every dependency resolves:** 420 on build A and 24,872 on build B do not.
- On build B, parents are sorted by the low 16 bits of the handle.

### 5.3 Semantic examples (verified end-to-end)

- `AnimSet\Monk_Male` → 406 animations.
- `Power\EmoteWait` → conversation `Hero_Wait`.
- `Globals\globals` → 362 banner textures and 9 actors.

---

## 6. Asset Registry (runtime model, working name)

> The term **"Asset Registry"** is used in this document as a working name
> for the logical structure that the game uses to index loaded assets by
> `(snoGroup, snoHandle)`. It is not claimed as an official identifier.

The invariants observable from the data files constrain any plausible
runtime model:

- **Approximately 60–70 group slots.** Observable as the populated range
  of `snoGroup` values in `CoreTOC.dat` entries and in `Prefetch.dat`
  parent/dependency records. Exact cardinality cannot be pinned from data
  alone because gaps exist in the populated range.
- **Per-group handle namespaces.** `snoHandle` values collide across groups
  and are unique only within a group.
- **Stable cross-references.** Every `(snoGroup, snoHandle)` appearing as a
  dependency in `Prefetch.dat` or as a reference inside an SNO file body
  resolves to a `CoreTOC.dat` entry, so the registry must support
  lookup by `(snoGroup, snoHandle)`.
- **Stable name lookup.** The game is observed to resolve asset names to
  handles (for example, when user-supplied strings in diagnostic commands
  or developer-mode interfaces reach the asset subsystem), so a
  name → handle index exists in some form.

Runtime implementation details beyond these invariants — such as the number
of parallel TOCs held in memory, the presence of a "pending act" slot, or a
developer-mode loose-file override manifest — are not observable from the
shipped data files and are not asserted here.

---

## 7. SNO file header

Every SNO file on disk begins with a small fixed-size header. The same header
format is shared across every observed group type (see §11).

### 7.1 Header fields

Observable by parsing the first bytes of any SNO file extracted from a CPK
archive:

| Offset | Field | Type | Meaning |
|---|---|---|---|
| +0x00 | `magic` | uint32 | `0xDEADBEEF` |
| +0x04 | `version` | uint32 | Same for every file of a group, e.g. Power `0x5A2`, Actor `0x113`, Monster `0x4D5`, Textures `0x3A` (see §11) |
| +0x08 | `flags` | uint32 | Mostly 1; up to 7 on build A and 17 on build B; meaning not determined from data alone |
| +0x0C | `fileHash` | uint32 | Working name. Zero exactly when `flags` is zero. Input unknown (below) |
| +0x10 | `snoHandle` | uint32 | Matches `CoreTOC.dat` in 133,131 of 133,132 files; the exception is a stub with handle 0 |
| +0x14, +0x18 | | uint32 | Zero in all 133,132 files |

The first four big-endian uint32s form a 16-byte universal prefix, and offsets
inside an SNO body count from its end, +0x10. The body type decides what follows
+0x1C. Files listed in §7.3 lack this header.

**Why identical copies differ, on build A.** `flags` and `fileHash` are zero in every copy
that crosses a compressed-sector boundary: 17,382 of 17,382 across the five
`Cache*` archives. Each of the 869 files with differing copies has exactly one
stamped state and one zero state. Another 463 zero copies lie inside one sector,
and all of them touch a sector edge or end within 4 bytes of one. As 418 stamped
copies also touch an edge, the exact rule is open. A rebuild changes which copies
cross a sector, and nothing here shows whether the game reads either field. Build B has
no zero state: all 274,414 SNO files are stamped, including 27,512 that cross a sector.

**What `fileHash` is not.** Unseeded CRC, Adler-32, MD5, SHA-1, FNV, Jenkins and
Murmur values of the body or the name do not match it, and it does not cover the
visible bytes alone:
479 identical bodies carry more than one hash, and 24 hashes span different
bodies. It does not depend on platform bytes either: of 85,222 assets shared by both
builds with a stamped hash, 47,703 have equal hashes though none is byte-identical. An
equal hash predicts equal logic: 868 of 870 such scripts have the same instructions or
differ only in constants, and no formula text changed in 7,677 records of 377 such powers.
So it is most likely a hash of the source asset before cooking, and it cannot be
recomputed from the archives.

### 7.2 Payload organisation

The remainder of an SNO file after its 16-byte header is a
type-specific body (see §12 and §13 for concrete examples). The body is
read in a single pass for most asset types; for types with auxiliary buffers
(notably `.app` files, §13) the body references further buffers whose sizes
are given in the fixed section.

### 7.3 Files without the SNO header

| File | Layout |
|---|---|
| `.can` | Build A only; build B stores this inside `.ani`. `Anim\<stem>\0000.can` pairs with `Anim\<stem>.ani` (9,140 of 9,140), and `.ani` +0xC8 gives its track count. Starts with `u32 tableBytes`, then `tableBytes / 4` track-name hashes, then three curve sections and attachments. Each section is zero padding, a `u32` table size, then its table. A curve table is 16 B per track, `{offset, size, 0, 0}`, with offsets from the table's start. A blob's byte 0 is its key count and byte 1 its codec. Sections walk in 8,332 of 9,136 files |
| `.nav` | Build A only; build B stores this inside `.scn`. `Scene\<stem>\0000.nav` pairs with `Scene\<stem>.scn` (1,730 of 1,747 scenes have one). Six sections in a row: a grid of 4 B squares, 32 B cells, 4 B records, 6 B grid squares, and two lists of 4 B records. The sum matches the file size in 2,135 of 2,147 scenes shared with build B. The rule for a short grid is open |
| `.dat`, magic `0xAABB0004` | SNO manifest: `{u32 group, u32 sno}` records after the magic. On build A, `Misc\ActN.app.dat` and `Misc\ActN.game.dat` together list exactly the SNOs of that act's archive and its locale archives. That does not hold on build B |
| `.dat`, magic `0xBBCC0005` | Sprite table: `{u32 nameHash, u32 texSno, u32 frame}` records after the magic. The hash is §12's, case-sensitive |
| `.sbt` | UTF-8 subtitle text with CRLF line ends, cue lines `HH:MM:SS:cc - HH:MM:SS:cc` |
| `.achu` | Protobuf wire format: categories, achievements, criteria and attributes (`d3sno achievements`, stage 44) |
| `.fsb` | Plain FSB5 sound banks |
| `.ogg`, `.ogv` | Plain Ogg |
| `ComplexTypeDescriptorSizes.dat` | Build B only: `u32 0xAABBCCDD`, then 396 records of `{char name[64], u32 size, u32 fieldOffset[256]}`, on 64-bit layout. It lists every SNO type's struct, and its name, size and offsets guided §12 and §13's build B layouts |

`CoreTOC.dat` and `Prefetch.dat` have no magic: their first words are counts.

---

## 8. Lookup, hashing, and the FNV-1a algorithm

### 8.1 Overall lookup behaviour

From observing how the game resolves cross-references, a two-level lookup
model is consistent with all observed behaviour:

```
function Lookup(snoGroup, snoHandle):
    # Fast path: small, densely populated handles use direct indexing.
    if snoHandle < FAST_TABLE_SIZE:
        return fastTable[snoHandle]
    # Invalid sentinels short-circuit.
    if snoHandle == -1 or snoGroup == -1: return None
    if snoGroup outside the observed populated range: return None
    # Slow path: per-group hash table keyed on snoHandle.
    bucket = fnv1a_32_uint32(snoHandle) & mask_for(snoGroup)
    return hash_tables[snoGroup].find_in_chain(bucket, snoHandle)
```

The choice of FNV-1a is directly verifiable from the CPK archive
(see §8.2).

### 8.2 FNV-1a constants (verifiable from CPK name hashes)

The `SortedFileInfo` table (§3.2) stores a **64-bit** FNV-1a hash for every
path in the `FileName` section. Hashing the lower-cased ASCII path, separators
as stored, yields the stored value for every entry (cross-validated across
every archive examined), which establishes both the algorithm and its
constants:

```
FNV1A64_OFFSET_BASIS = 0xCBF29CE484222325
FNV1A64_PRIME        = 0x100000001B3
```

The lookup model in §8.1 uses the **32-bit** variant with its standard
constants. No CPK table stores a 32-bit hash, so this part of the model cannot
be confirmed from the archives:

```
FNV1A_OFFSET_BASIS = 0x811C9DC5
FNV1A_PRIME        = 0x01000193   # 16,777,619
```

Reference implementation:

```python
def fnv1a_32(data: bytes) -> int:
    h = 0x811C9DC5
    for b in data:
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return h
```

For lookup purposes, `fnv1a_32_uint32(handle)` is the four-byte
little-endian representation of the handle fed into the same function.

---

## 9. Asset sourcing and locales (observations)

Two kinds of information are sometimes associated with an asset beyond the
SNO key itself:

1. **Source selector** — whether the asset should be fetched from inside
   an archive or from a loose file on disk. Distinct sourcing paths for
   these two cases are evidenced by the fact that the developer workflow
   supports loose-file overrides, but retail builds use only the archive
   path. The specific encoding used to record this preference inside the
   game is not determinable from data files, and a clean-room parser of
   the retail distribution does not need it: every retail asset comes
   from an archive.
2. **Locale tag** — per-asset locale distinguishes language variants for
   text and voice. Locale tagging is evidenced in asset naming (e.g.
   trailing `|xxYY` suffixes in archive entry names such as
   `StringList\Foo.stl|jpJP`) and in the per-locale audio packaging.
   See §17 for the set of locales observed.

Neither a runtime manifest structure combining these attributes with the
SNO key nor its specific binary layout is part of the data-file format
— this is deliberately not described here.

---

## 10. Group metadata

Each observed `snoGroup` has a canonical textual name. These names appear
verbatim in `CoreTOC.dat` entries (the 128-byte name field in each record;
see §4.1) and also in asset path prefixes inside CPK archives (e.g. paths
of the form `Actor\...`, `Power\...`, `Monster\...`). The table in §4.4
compiles those names for every identified group.

Beyond the name, the game appears to associate additional metadata with
each group — the set of valid schema versions, whether the group carries
a particular domain classification, and the reflection handler used to
deserialize its file body. This metadata is **not** stored in any shipped
data file and is deliberately out of scope for this document; clean-room
parsers do not need it to read the on-disk format.

One behavioural observation is worth stating: the authoring infrastructure
appears to support a user-generated-content data domain in addition to
the shipped "title" data, but no UGC ever shipped to consoles and this
mode produces no observable content in retail builds.

---

## 11. Shared deserialization framework (observation)

Every SNO file begins with the same 16-byte universal header (§7.1), and
every attempt to load a file whose schema fingerprint (`version` —
the second word of the header) disagrees with the value the runtime
expects for its group produces a refusal rather than a partial load.
These two facts — identical header layout across groups and consistent
version validation — are consistent with a single, schema-driven
deserializer parameterised by a per-group type descriptor rather than
per-group hand-written parsers.

The practical consequences for a clean-room parser are:

1. **Validate the universal header first.** Reject a file immediately if
   its `magic` or `version` does not match the value established for its group
   from known-good samples.
2. **Expect the body layout to be stable within a patch.** The header's
   `version` functions as a compatibility token: a
   single patch ships a single body layout per group.
3. **Expect body layouts to vary across patches.** An archive from patch
   A may not parse under a schema recovered from patch B even if both
   share group IDs and extensions.

Beyond these invariants, specifics of the runtime deserialization
machinery (in-memory type descriptors, dispatch mechanics, and similar
runtime-only artefacts) are not observable from data files and are not
asserted here.

---

## 12. Worked example: `.pow` (Power) file layout

All 1,021 `.pow` files in the corpus share one layout. The fixed section is
0x1A0 = 416 bytes including the 16-byte header. Tag maps, an optional list of
Power SNOs and the script follow it, so the smallest file is 628 B. Each pair is
`{offset, size}`, and file position = offset + 0x10.

| File offset | Content | Notes |
|---|---|---|
| 0x000 | File header (§7.1) | |
| 0x020, 0x030, 0x040 | Tag maps `M0`, `General`, `PVPGeneral`: pair + 8 zero bytes | `M0` and `PVPGeneral` always empty |
| 0x050 to 0x068 | Tag maps `Contact0` to `Contact3`: four pairs | |
| 0x090 to 0x0A8 | Tag maps `PVPContact0` to `3`: four pairs | Always empty; `PVP` names are guesses |
| 0x0D0 | `powerFlags`, uint32 | Bits 0 to 16 used; meanings open |
| 0x0D4, 0x0E4 | Two collision blocks of four uint32 | Named `ActorCollisionFlags` in build B's type list |
| 0x0F8 to 0x177 | Eight 16-byte slots, each a pair then 8 zero bytes, for optional lists of uint32 Power SNOs | Slots 0 and 2 in use, in 2 files and 1 file |
| 0x178 | `scripted`, boolean | |
| 0x17C | `useSecondaryResource`, boolean | |
| 0x180 | `formulaCount`, int32 | 0 to 40 |
| 0x190 | `compiledScriptRange` pair | Non-zero in 595 files, 3 of them empty chunks |
| 0x198 | `questMetaDataRef` | Always −1 |

All other bytes of the fixed section are zero, and it holds no float field. The
Lua chunk (§14) is at `offset + 0x10` and always ends the file.

**Build B** keeps this layout, little-endian, with 32 slots at 0x0F8, of which each list
item is 8 B. Everything after the slots moves up by 0x180, so the fixed section is
0x320 = 800 B and the script pair is at 0x310. All 3,006 files parse. Tag IDs rose
to 871, and five tags changed from type 0 to type 4, so use each record's own type.

**Tag maps.** A map is a `uint32 count` followed by records of
`uint32 type, uint32 tag, value`:

| Type | Value | Records |
|---|---|---|
| 0 | int32: enum, flag or hash | 13,608 |
| 1 | float32 | 88 |
| 2 | SNO handle, 4 bytes | 872 |
| 3 | 32-bit hash or −1 | 48 |
| 4 | Formula | 13,866 |
| 6 | Attribute id | 49 |

Attribute numbers differ by build, so none can be carried across.

### 12.1 Formula records

A type-4 value stores a formula twice: as readable source text and as compiled
stack bytecode.

```
uint32 zero[5]
uint32 textLength      // includes the terminating NUL
uint32 zero
uint32 codeLength      // a multiple of 4
char   text[textLength], padded with zeros to a multiple of 4
uint32 code[codeLength / 4]
```

An empty formula has the text `"\0"` and no code. The text is readable, for
example `Rune_A ? 3 : 1`. The game data carries the bytecode, so a tool that
changes a formula must write the text and a matching bytecode together. Changing
the text alone is not enough.

### 12.2 Bytecode

Each word is 4 bytes. The opcode is the first byte of its word on both builds,
and the other three bytes are zero. Operands follow in the build's byte order, so
on build A an opcode word reads as little-endian while its operands are
big-endian. The code is reverse Polish: operands first, then the operator. It
always ends with `END`, and it contains no jumps.

| Op | Name | Operands | Meaning |
|---|---|---|---|
| 0 | `END` | | Ends the formula; the value on top is the result |
| 1 | `CALL` | 1 word: function id in its first byte | Calls a function on the values before it |
| 5 | `PUSHID` | 4 words: class, a, b, c | Pushes a named value (below) |
| 6 | `PUSHF` | float32 | Pushes a constant |
| 7, 8 | `LT`, `GT` | | `<`, `>` |
| 9, 10 | `EQ`, `NE` | | `==`, `!=` |
| 11 to 14 | `ADD`, `SUB`, `MUL`, `DIV` | | The left operand is pushed first |
| 16 | `NEG` | | Unary minus |
| 17 | `SELECT` | | `cond ? a : b`, with cond, a and b pushed in that order |

**Function ids**, matched from the names in the text: 0 `Min`, 1 `Max`,
2 `Pin`, 3 `RangeInt`, 4 `RandomInt`, 5 `Floor`, 6 `Diminishing`, 7 `Pow`,
8 `Log`, 9 `RangeFloat`, 10 `RandomFloat`, 11 `Table`.

**Named values.** The class of a `PUSHID` says what a name in the text refers to:

| Text | Class | Operands |
|---|---|---|
| Attribute name, e.g. `Rune_A` | 0 | a = attribute id, b = parameter or −2 for none |
| `sLevel`, `iLevel`, `mLevel` | 1, 2, 3 | none |
| `mDamageMin#T`, `mDamageDelta#T` | 6 + 2T, +1 for delta | T = damage type: Physical, Fire, Lightning, Cold, Poison, Arcane… |
| `PowerTag.<power>."<tag>"` | 22 | a = the power's SNO handle, b = the tag id |
| `SF_n`, script formula n of the same power | 23 + n | none |
| Balance table names, e.g. `DmgTier1` | 63 + row (build B: 87 + row) | none |

Attribute ids differ between builds; for example `Rune_A` is 0x221 on build A and
0x2B2 on build B. A compiled formula therefore cannot be copied from one build to
another. Compile the text again for each build.

**Literals.** A literal is built digit by digit, rounding to float32 after every
step: v = v × 10 + d before the point, then v = v + d / 10ᵏ for the k-th digit
after it. About one literal in six then differs by one unit in the last place
from a correctly rounded conversion, and the stored bits follow this rule. A
formula with no name and no call is stored as one `PUSHF` of its value.

**Recompilation.** Of 13,456 formulas recompiled, 13,452 gave the stored bytecode.
With the rules above, every formula with text compiles to its stored bytecode on
all three builds, except two per build that refer to a power no longer present in
`CoreTOC.dat`.

### 12.3 Worked formula

The following formula is made up for this example, in the style of shipped
powers:

```
SF_0 * (Rune_B ? 1.25 : 1) + Min(sLevel * 0.05, 0.5)
```

It reads: take script formula 0 of this power, raise it by 25 % when rune B is
chosen, and add 5 % per skill level, at most 50 %. For build A it compiles to:

```
05000000 00000017 00000000 00000000 00000000   PUSHID 23 0 0 0     SF_0
05000000 00000000 00000222 FFFFFFFE 00000000   PUSHID 0 0x222 -2 0 Rune_B
06000000 3FA00000                              PUSHF 1.25
06000000 3F800000                              PUSHF 1.0
11000000                                       SELECT
0D000000                                       MUL
05000000 00000001 00000000 00000000 00000000   PUSHID 1 0 0 0      sLevel
06000000 3D4CCCCD                              PUSHF 0.05
0D000000                                       MUL
06000000 3F000000                              PUSHF 0.5
01000000 00000000                              CALL Min
0B000000                                       ADD
00000000                                       END
```

The record is 208 bytes: 32 bytes of head, 56 bytes of text (53 with the NUL,
padded) and 120 bytes of code.

Evaluated as a stack, with `SF_0 = 2.0`, rune B chosen and `sLevel = 5`:

| Step | Stack |
|---|---|
| `PUSHID SF_0`, `PUSHID Rune_B` | 2.0, 1 |
| `PUSHF 1.25`, `PUSHF 1.0` | 2.0, 1, 1.25, 1.0 |
| `SELECT`: the condition is true, so 1.25 is kept | 2.0, 1.25 |
| `MUL` | 2.5 |
| `PUSHID sLevel`, `PUSHF 0.05`, `MUL` | 2.5, 0.25 |
| `PUSHF 0.5`, `CALL Min` | 2.5, 0.25 |
| `ADD`, `END` | **2.75** |

Without rune B the result is 2.25.

### 12.4 What a formula edit can change

These changes follow from the layout alone, and none has been tested in the game:

- **Constants:** `1.25` → `1.5` gives a stronger rune bonus, and `0.5` → `1.0`
  raises the level cap.
- **Conditions:** use another rune (`Rune_C`), comparisons such as
  `sLevel > 10 ? 2 : 1`, or nested conditions.
- **Inputs:**
  - any attribute of the build's attribute table;
  - item or monster level;
  - monster damage by type;
  - a formula of another power, through `PowerTag.<power>."<tag>"`.
- **Functions:**
  - `Max`, and `Pin(x, low, high)` to clamp a value;
  - `Pow`, `Log` and `Floor`;
  - the random functions;
  - `Table` for balance tables.
- **Length:** the new formula may be longer or shorter than the old one. The
  record size then changes, and so do the map size, the pairs after it and the
  script offset (§12). A writer must recompute them.

Scripts read the formulas of their power through `Hydra.PowerGetFormulaValue(n)`
(below), so a changed `SF_n` also changes the values the Lua script sees.

`d3sno` disassembles and evaluates formulas (`python3 -m d3sno power <file>
--disasm`). From Python, `d3sno.formula_write` compiles formula text to bytecode
(`compile_formula`), builds the record (`formula_record`) and turns bytecode back
into text (`decompile`).

### 12.5 Script formulas and string hashes

**Script formulas.** `Hydra.PowerGetFormulaValue(n)` reads the type-4 record in
`General` with tag `0x41100 + (n / 10) * 0x100 + (n % 10) * 0x10`. Of 2,933 such
calls tested, 2,917 reach a non-empty formula. `n` runs to 39 on build A and 63 on
build B.

**String hash.** Several tags and the sprite tables (§7.3) use
`h = (h * 33 + byte) mod 2^32`, seed 0, on case-sensitive names. The player class
tag `0x507B0` applies it to the lower-cased name. Most hash values are unresolved.

> Note. A runtime representation of an active power (on-screen, in combat)
> does not appear in the on-disk `.pow` file and is outside the scope of
> this document. The `.pow` file encodes the *definition*; the instantiated
> state lives only in memory during play.

---

## 13. Worked example: `.app` (Appearance) file layout

`.app` files encode a 3D model: one or more meshes, skinning data, and
packed vertex/index buffers.

### 13.1 Top-level structure

The file begins with the 16-byte universal header (§7.1), followed by a
per-type fixed section. All offsets count from +0x10. Sizes below hold across
the corpus: 6,033 files, 114,846 sub-objects and 126,953 draws. Only the listed
fields are decoded.

| Offset | Field | Notes |
|---|---|---|
| +0x24 | bone count | |
| +0x28 / +0x2C | bone array offset / size | 176 bytes per bone |
| +0x70 / +0x74 / +0x78 | sub-object count / offset / size | 308 bytes each |
| +0xC8 / +0xCC / +0xD0 | hardpoint count / offset / size | 40 bytes each |
| +0x18C / +0x190 / +0x194 | material count / offset / size, build A | 20 bytes each |

### 13.2 Sub-object record — 308 bytes each

| Offset | Field | Notes |
|---|---|---|
| +0x4C | name string | Seen on a sample file only |
| +0xD0 | bounds centre | float × 3 |
| +0xDC | bounds half-extent | float × 3 |
| +0xFC / +0x100 / +0x104 | draw count / offset / size | 160 bytes each |
| +0x118 | position bias | float × 3 |
| +0x124 | position scale | float × 3 |

### 13.3 Draw record — 160 bytes each

| Offset | Field | Notes |
|---|---|---|
| +0x08 / +0x0C | descriptor offset / size | 16 bytes. Byte 0 is the format; bytes 8 to 11 repeat the vertex and index counts as uint16 |
| +0x10 | index count | Divisible by 3 in every draw, which points to triangle lists |
| +0x18 / +0x1C | index buffer offset / size | |
| +0x24 | vertex count | |
| +0x2C / +0x30 | stream A offset / size | May be padded to 16 bytes |
| +0x54 / +0x58 | stream B offset / size | Size 0 when rigid |
| +0x60 | bone range starts | Two uint16: byte offsets, 48 per bone |
| +0x64 | bone range sizes | Two uint16, 0 for an unused range. The draw's bone palette is range 1 then range 2 |
| +0x6C / +0x70 | stream C offset / size | |

### 13.4 Vertex and index widths

Indices are 16 bits wide. Vertices are split into streams, and no layout has a
32-byte vertex. Format 0x81 occurs only in files without bones and format 0x83
only in files with bones. Stream sizes match these strides in all 126,953 draws.

**Rigid, format 0x81: stream A 6 bytes, stream C 20 bytes**

| Stream | Offset | Type | Field |
|---|---|---|---|
| A | +0 | int16 BE × 3 | position |
| C | +0 | uint8 × 3 | normal |
| C | +3 | uint8 | always 0 |
| C | +4, +8 | uint8 × 4, twice | colour-like values, meaning unknown |
| C | +12 | uint16 **LE** × 2 | UV1 |
| C | +16 | uint16 **LE** × 2 | UV2 |

**Skinned, format 0x83: stream A 10 bytes, stream B 8 bytes, stream C 16 bytes**

| Stream | Offset | Type | Field |
|---|---|---|---|
| A | +0 | int16 BE × 3 | position |
| A | +6 | uint8 × 3 | normal |
| A | +9 | uint8 | always 0x80 |
| B | +0 to +7 | (uint8, uint8) × 4 | (bone weight, bone index) pairs |
| C | +0, +4 | uint8 × 4, twice | colour-like values, meaning unknown |
| C | +8 | uint16 **LE** × 2 | UV1 |
| C | +12 | uint16 **LE** × 2 | UV2 |

Decoding:

- **Position** is `raw × scale + bias`. The bias is required: decoded positions
  fit the bounds tightly only with it, in all 17,030 sub-objects tested.
- **Normal** is `(byte − 128) / 128`, axes X, Y, Z. Triangles are counter-clockwise
  around it in index order.
- **UV1** is `(raw − 0x8000) / 512`, V as stored: V = 0 is the texture's top
  row, as in glTF (checked against textures on PS3 and Switch; on Xbox 360 the
  UV bytes equal Switch's).
- **UV2** of a lightmapped draw is `(raw − 0x8000) / 8192`, with V then
  multiplied by the lightmap texture's V scale (1 when it is 0). Where a shader
  reads UV2 for another texture layer, it is `(raw − 0x8000) / 8192` with no V
  scale, followed by the layer's texture matrix. A few shader passes decode UV2
  at 1/512 instead; the vertex data fits 1/8192, and what the game shows there
  is not known.
- **Bone weights** sum to 255 in descending order. At most three were non-zero
  across the 227,439 records checked. Through the draw's palette they name
  skeleton bones, which is how the glTF skin is bound.
- **Tangents** are not stored: every byte has another field.
- **Bones:** word 0 of a bone record is its name hash, and the parent index follows at
  +4: -1 or an earlier bone, in 250 of 250 files. Model-space translation is at +0x40.
  Skinned bone indices are **local to the draw**: index i is entry i of the
  draw's palette, the bones of its two bone ranges (+0x60 / +0x64) in order.

### 13.5 Build B

All 13,403 files parse. Offsets of the top-level fields are unchanged. Bone records are
256 B, translation at +0x44, parent at +8. Sub-objects are 240 B, and there are no draw
records. Vertices are interleaved and little-endian:

| Layout | Stride | Content |
|---|---|---|
| Rigid | 28 | Position int16 × 3, 2 B padding, normal, colour × 2, UV1, UV2 |
| Skinned | 36 | The same, then 4 bone indices and 4 weights |

| Sub-object field | Offset |
|---|---|
| Vertex count | +0xA0 |
| Vertex offset / size | +0xB0 / +0xB4 |
| Skinning record offset / size | +0xB8 / +0xBC |
| Influence stream offset / size, 6 B per vertex | +0xC8 / +0xCC |
| Position bias, scale | +0xD8, +0xE4 |
| Index count | +0x28 |

Rigid indices are 16-bit, in one pool at fixed-section body +0x210 / +0x214, and each
sub-object starts at the running sum of earlier counts. A skinning record is 104 B:
palette count +0, palette +4 / +8, vertex count +0x18, vertices +0x28 / +0x2C, index
count +0x30, indices +0x40 / +0x44. Indices go through that palette.

Between builds the geometry is unchanged: in 1,300 of 1,300 rigid sub-objects compared,
triangles and vertices match, in a different order.

### 13.6 Alignment

The buffers have no 32-byte alignment. In 18,967 draws from 900 files, index and
stream A offsets are 16-byte aligned in 8,953 and at least 4-byte aligned in all
but 7, and many sub-object arrays are 4-byte aligned only. Tools that edit `.app`
files should keep the offsets they find.

---

## 14. Embedded scripting — Lua 5.1

### 14.1 Version identification

The compiled script blobs embedded in SNO files begin with the
standard Lua chunk signature `1B 4C 75 61 51` (`\x1BLuaQ`), which
identifies **Lua 5.1** specifically. The opcode set used in these blobs
enumerates 38 opcodes in the exact Lua 5.1 order (distinguishable from
5.2, 5.3, and LuaJIT by both count and ordering). The chunk header declares big-endian data, 4-byte integers, 4-byte
`size_t` and 8-byte floating-point numbers. Every chunk is stripped: there are
no source names, line tables or local variable names, while global names, field names
and strings survive. Each function's `linedefined` and `lastlinedefined` do survive.
Build B differs in being little-endian with an 8-byte `size_t`, so chunks do not carry
across builds.

Scripts occur in four file types. Each stores an offset + size pair at a fixed
position, and the offset counts from the end of the 16-byte file header:

| Type | Pair at | Blobs in `Common.cpk` + `CacheAct1.cpk` | Content |
|---|---|---|---|
| `.pow` (Power) | `0x190` | 108 | Skill logic; most `.pow` files have no blob |
| `.scr` (Script) | `0x20` | 261 | Actor and event scripts |
| `.con` (Conductor) | `0x48` | 101 | Scripted sequences, as `Phase_<n>_Sequence_<n>_Start` handlers |
| `.cnv` (Conversation) | `0x1E8` | 655 | Nearly always empty: 653 chunks hold only `RETURN` |

On build B the pairs are at `0x310` for `.pow` and `0xE8` for `.cnv`, and unchanged for the
other two. It has 8,145 chunks, 3,913 of them distinct.

Scripts reach the engine through one global table, `Hydra`, of which 597 names
are used in these two archives, such as `Hydra.PowerGetFormulaValue` or
`Hydra.ActorPlaySimpleConversation`. Across all 28 archives, scripts use 581
`Hydra` functions and 458 named constants. The engine calls back into functions the
script defines as globals, such as `OnStart` and `OnContact0`.

### 14.2 Practical consequences for tooling

- `lua_tool.py extract` finds the chunks by parsing them, decompiles each one
  and skips the empty ones. Paths follow the internal names, so
  `Power\Foo.pow` becomes `<out>/Power/Foo.pow.lua`. `--asm` adds a `.lst`
  disassembly and `--raw` the original `.luac` chunk, which standard Lua 5.1
  decompilers such as `unluac` and `luadec` can also read.
- The output is pseudo-Lua: logic and names are recovered, but because the
  chunks are stripped, parameters print as `a0`, other locals as `r<register>`
  and captured variables as `up<depth>_a<n>` or `up<depth>_r<register>`. A jump that fits no
  structure prints as `goto L<pc>` with a Lua 5.2 style label.
- The 4,755 chunks of the corpus reduce to 1,501 distinct ones, of which one is
  empty. Recompiling the text of the 1,571 script files with non-empty chunks and
  comparing each function's call sequence with the original bytecode gives:

  | Result | Files |
  |---|---|
  | Compiles, call order matches | 1,444 |
  | Uses `goto`, compiles as Lua 5.2, not compared | 86 |
  | Compiles, call order differs in places | 22 |
  | `goto` into a nested block, does not compile | 19 |

  7,505 of 7,527 compiled functions match. This covers call order, not the full
  logic: the pseudo-Lua can lose a local assignment that no call depends on. Treat
  `.lst` as authoritative where the two seem to disagree.
- `lua_tool.py extract --exact` writes real Lua 5.1 source instead, through
  `relua.py`. It recovers `local` scopes from register allocation and never prints
  `goto`, at the cost of plain names (`v<id>`). All 1,571 files recompile with
  Lua 5.1 to the same instructions, registers, jumps and constant values as the
  original, ignoring the order of the constant table and stack size. Where the
  bytecode cannot tell two forms apart, one is chosen: `if a then if b` prints as
  `if a and b`. On build B, 3,910 of 3,913 distinct chunks match in the same way. The
  other three differ in a jump or an extra `LOADNIL`: in two of them a local has no
  `LOADNIL` where the reference compiler always writes one. The scripts have only been
  compiled, never executed.

### 14.3 Parameter tagging

Small-integer tags are observed on script-bound parameter fields in SNO
bodies, distinguishing integer, float, string, and nil-valued parameters.
Each script-bound parameter carries a type tag alongside its value, so the
reader must dispatch on that tag. §12 lists the record types of `.pow` tag maps.

### 14.4 Event parameters

Compiled Lua chunks contain string constants naming the kinds of values
the engine pushes into a script as event parameters. These names are
directly observable as string literals in the bytecode constants pool
after decompiling a representative sample of `.pow` files. They describe
common game-object references (actors, monsters, worlds, players,
quests, markers, …), time/range values, and hashed-string keys. A
clean-room Lua analyzer can enumerate the full set empirically from a
corpus of decompiled chunks; no enum definition needs to be imported.

---

## 15. Field schema — tag taxonomy (concept)

The shared deserialization framework (§11) is driven by per-field type
tags. Integer tag values are directly observable in SNO file bodies as
leading bytes of individually tagged substructures; their symbolic
semantics are inferred by correlating how fields of a given tag behave
across many samples (numeric range, SNO-cross-reference resolution,
enum-like clustering, …).

From the shipped data, the schema exhibits three distinct dimensions:

- **A large vocabulary of field-tag values** spanning primitives
  (integer, float, boolean, angle, tick, velocity, …), SNO-reference
  tags (actor, monster, power, world, quest, boss encounter, …),
  asset-reference tags (texture, sound, particle, effect group,
  animation, …), and specialised runtime tags.
- **A secondary grouping of tags by thematic category**, used by the
  authoring tool (actor categories, power categories, animation
  categories, …). This grouping is visible from the layout of tagged
  substructures in data but exact cardinality cannot be fixed without
  access to a schema definition.
- **Disjoint 64 K-slot ID spaces** for tunable IDs. IDs drawn from the
  shipped data consistently fall in ranges of the form
  `0x10000..0x1FFFF`, `0x20000..0x2FFFF`, and so on; each range
  clusters with IDs of a specific thematic type (actor tuning, power
  tuning, shader map, power effect, surface, attribute, marker,
  appearance, animation, world/DRLG grouping, monster, …). A
  clean-room parser can reliably partition unknown IDs into categories
  by range alone, without needing to know the full enumeration.

Full enumeration of every tag's symbolic name is not required for
interoperability: a parser needs only (a) correct tag-to-field-width
mappings for primitives, and (b) recognition of the SNO-reference tag
width: 4 bytes in `.pow` tag records (§12).

---

## 16. Act structure

Five main acts plus an act-independent "common" partition are directly
visible in archive naming, in `Prefetch.dat`, and in asset categorisation:

- Acts I through V (V = Reaper of Souls).
- "Common" — assets shared across all acts (UI, globals, shared monster
  families, …).

The engine internally separates assets into loading-schedule categories
that distinguish client-side from server-side requirements (so that a
dedicated-server configuration can skip textures, UI, and similar
client-only assets). The specific enumeration used internally is not
stored in any data file and is not needed by a clean-room parser; the
observation that such a split exists is sufficient to explain why some
asset classes appear only in certain packaging subsets.

---

## 17. Localization

Assets can exist in locale-variant form, typically for text and voice.
This is observable directly in archive entry names: localized variants
are tagged with a `|xxYY` suffix (e.g. `StringList\Foo.stl|jpJP`) that
marks the locale code. Per-locale audio packaging is visible in the
distribution as separate locale subsets.

The set of locale codes observed in packaging is:

```
ENGLISH_EU, ENGLISH_SOUTHEAST_ASIA, SPANISH_EU, SPANISH_LATAM, FRENCH,
ITALIAN, GERMAN, KOREAN, PORTUGUESE_BRAZIL, PORTUGUESE_PORTUGAL, RUSSIAN,
CHINESE_CHINA, CHINESE_TAIWAN, TURKISH, POLISH, JAPANESE
```

Sixteen audio locales total — this matches the number of locale-specific
packaging subsets and is independently verifiable from the shipped
distribution.

Rune names (stage 48). `StringList\AttributeDescriptions.stl` keeps the name of each
skill rune under the label `NameRune_<letter>#<power>` (letter `A` to `E`, `<power>` the
Power SNO name exactly as the CoreTOC spells it: the label hash is the case-sensitive
`hash33`, so `Monk_FistsofThunder` matches and `Monk_FistsOfThunder` does not). The
five entries of a skill sit next to each other in the order E, D, C, B, A, so their
label hashes fall by `33 ** len("#" + power)` (mod 2^32) from one to the next.
`text.lookup_runes(strings, power)` gives the five names in rune order A to E,
`text.rune_table(strings, powers)` gives them for a list of names or of CoreTOC
(handle, name) pairs, and `d3sno runes FILE --toc CoreTOC.dat [--power NAME|HANDLE]
[--json]` prints them with the Power SNO handle. In the enUS text, 185 Switch powers
have all five names and `X1_Crusader_LawsOfValor` has an empty rune E (plus
`X1_Crusader_LawsOfValor_Passive` with only A); 116 PS3 powers have all five.
`Simple_Rune_<letter>#<power>` and `Rune_<letter>#<power>` are the short and full
rune descriptions (`records.rune_labels`).

Shader render state (stage 49). A `.shd` pass record (224 bytes on Switch and Xbox 360)
holds its render state at +0x08..+0x68: cull mode, depth write and compare function,
depth bias, stencil, alpha test (on, compare function, reference byte), alpha mask, fog,
fill mode, colour and alpha write, blending (on, operation, source and destination
factor) and a texture factor word; +0x00 is the render order and +0x04 the vertex
preprocess step. `shader.render_state(pass, build)` gives them by name with their enum
names (PS3 is refused: its block is not established). A Switch program record carries
the names of what the program uses as text: `shader.program_interface(program)` lists
the inputs (`in_*` streams of a vertex program, `vs_*` interpolated values of a pixel
program), the outputs and the samplers; PS3 and Xbox 360 records have no names.
`shader.shader_summary(shader)` and `d3sno shader FILE [--json]` print every pass with
its render state, texture stages and program interfaces. The appearance JSON of the
export (`data/app/<handle>.json`) also gives each look's shader map and, per texture
slot, its animation block read as for particles (UV scale, start, speed per second,
clamp flag, rotation, frames). Over the 1,564 Switch shaders,
shaders named `additive` blend (source alpha, one) and shaders named `transparent`
(source alpha, inverse source alpha).

Power script events (stage 50). `power_events.power_events(pow_file)`, `d3sno power FILE
--events` and the export's `data/pow/<handle>.json` (under `events`) give what a power's
script defines and switches on, read from its Lua bytecode:

- `template`, `template_name`, `template_stored`: `TAG_POWER_TEMPLATE` of the General map
  (6, `ANIMATION_POWER`, when the map has none).
- `dispatcher`: the message handler the engine uses for that template when the power has a
  script: `animation` (templates 3, 6), `non_animation` (7, 8, 9, 11, 24, 25, 35),
  `special_walk` (30, 41), `looping_animation` (40); `engine_gizmo`, `engine_potion` and
  `engine_use_item` (4, 21, 23) have no script events; any other template, null.
- `handlers`: the entry points the script defines, in the engine's order (`OnCreate`,
  `OnStart`, `OnContact0` to `OnContact3`, `OnProjectileImpact`, `OnProjectileWallBounce`,
  `OnProjectileToadIdle`, `OnEnd`, `OnInterrupt`, `OnBossEncounterCleanup`).
- `other_functions`: other global functions, such as `Buff0OnHiteffect`, which the
  engine never calls.
- `buffs`, one row per buff index 0 to 31 that has a `Buff<n><event>` function or an
  enable call:
  - `handlers`: the events with a function; `enabled`: the events with a
    `Hydra.PowerBuffEnable<event>` call; `no_enable_found`: handlers with no call found.
  - `trigger_on_hit_for_pets` (`OnHitEffect`), `trigger_on_damage_for_pets`
    (`OnDoDamageEffect`), `damage_shield_on_stagger` (`DamageShieldEffect`) and
    `hits_on_first_tick` (`PeriodicEffect`): the enable call's flag, present when that
    event is enabled; null when it is not one constant or calls disagree.
  - `period_seconds` and `period_ticks` (seconds × 60, cut to an integer).
  - `persist_after_death` and `remove_on_death` (its negation: the engine's
    `bRemoveOnDeath`, INFERRED), present when `PowerBuffEnablePersistAfterDeath` is called.
  - `enabled_by_choice`: events whose buff index the script picks from several (for
    example by rune); the call is counted for each of them. `enabled_by_creation_order`:
    events of a buff made by `PowerCreateBuff(flag, duration)`, whose index is the number
    of buffs the power had made before; it is counted from the start of the function.
- `unresolved_enable_calls`: enable calls whose buff could not be followed.

The buff of an enable call is followed through registers, upvalues and helper functions
that return a constant, with the possible values joined where code paths meet. On the
3,006 Switch powers, 2,382 with a script: 109 define `OnEnd` and 84 `OnInterrupt`; 2,113
buff rows hold 2,724 handlers and 2,406 enabled events; 87 enable calls stay unresolved.

---

## 18. Developer-only features (not applicable to retail builds)

Various artefacts in the data suggest the engine supports developer-time
workflows — hot-reload of modified assets, loose-file overrides of archived
content, and an RPC protocol between clients and an authoring server.
These features appear to be gated behind a command-line flag that is not
enabled in retail builds; they do not produce observable behaviour in the
shipped game and are out of scope for this document.

---

## 19. Tools

### 19.1 Reference parsers (RedMadKnight, publishable)

Built and exercised against shipped data files during the preparation of
this document:

| Tool | Role | Input / output | Status |
|---|---|---|---|
| `cpklib.py` | Reference Python library: archive reader (full parser for v6/v7), `CPKWriter` with byte-identical round-trip, same-size in-place file replacement | `*.cpk` ↔ Python objects | Round-trip verified on every observed archive |
| `cpkrebuild.py` | Extension layer adding full-rebuild operations: `replace_file` (size-changing), `delete_file`, `add_file`, configurable zlib level (`set_zlib_level(0..9)`), and `CPKWriter.create_new(version=6\|7, endian=…)` for from-scratch construction | live `CPKWriter` | Validated on archives from 4 MB to 80 MB; from-scratch archives reopen and round-trip cleanly |
| `cpk_tool.py` | Command-line front-end: `info` / `list` / `extract` (with extension/regex/size/locale filters) / `verify` / `replace` / `delete` / `add` / `create` (build new archive from a directory tree) | shell | All subcommands round-trip-verified |
| `d3cpk_extractor.py` | Whole-archive extraction with a text report and dumps of chunks that fail to inflate; built on `cpklib.py` (`d3cpk_extractor_v7.py` is the same tool) | `*.cpk` → directory tree | Run on `Common.cpk`: all 28,394 files extracted |
| `d3cutscene.py` / `d3cutscene_tool.py` | Reader and command-line front-end for raw cutscene archives (`fmt_const = 0`): info / list / validate / extract | `*_Cutscene.cpk` → `.ogv` | Contributed; not re-verified here against shipped data |
| `lua51.py` / `luadec.py` / `relua.py` / `lua_tool.py` | Lua 5.1 chunk reader and disassembler, decompilers to pseudo-Lua and to compilable source, and command-line front-end | `*.cpk` → `.lua` / `.lst` / `.luac` | Run on all 4,755 chunks of the corpus (§14.2) |
| `d3sno/` | Library and command line for three builds (Switch, PS3, Xbox 360): archives, index files, powers and formulas, meshes with OBJ and glTF export, animation, navigation, textures to PNG (Xbox 360 tiled textures included), text, balance tables, worlds, collision, materials, sound, gameplay records (actors, monsters, quests, conversations, scenes, recipes), UI and fonts for all three builds, shaders, FSB5 headers and sample names, names for tags, enum values and flag bits, structure checks, and writers for `.stl`, `.pow`, `.scr`, `.tex`, `.gam`, a generic writer for every other SNO type, a mesh-level `.app` writer with an octree builder, `.can` and `.nav` writers, an FSB5 writer, writers for CoreTOC, Prefetch, manifests and sprite tables with adding new files, a `.tex` encoder for all three builds, a collision mesh builder, and derivation of scene navigation, marker lists, list counts, actor bounds and sound-bank rows; Xbox 360 archive writer; content creation: a formula compiler and decompiler, a Lua chunk writer with porting between builds, animation curve encoding, FSB5 banks from Ogg Vorbis, new materials, shader program replacement, UI and font writers; modding tools: a PNG reader, texture import onto an existing `.tex`, mesh import from glTF / GLB / OBJ onto an existing `.app`, and `replace` / `add` commands that update the index files; mesh parts: adding, removing and moving sub-objects, draws, skinning records and material entries; `export` of a whole game copy to glTF, PNG and JSON with a manifest and coverage report, lightmap and second-layer UVs and animation velocity; `apply` of an edited export back into archives (meshes, textures, text, records, worlds, navigation, collision and animations); archive writing by streaming from the source, with memory independent of the archive size; second-UV shader tables for all three builds, a ×16 `KHR_texture_transform` on passes that decode UV2 at 1/512, glTF sampler wrap modes from the shader stages, reading ahead on several threads (`--jobs`), and a segmented archive layout packed in parallel (`--segment`); named JSON export and import of the 31 remaining SNO types, with curves, enums, flag bits, links and units (stage 23); the graph of links between game files with queries and the `links` command (stage 24); files of the 59 table types written from JSON alone and added to an archive as new SNO files, with the `create` command (stage 25); animation sets in the export (stage 26); export and apply of selected files and what they need (stage 27); cloth skinned from its influences, with the cloth record in the export (stage 28); parts, looks and actor looks in the export (stage 29); hardpoints and bone names in the export (stage 30); a cache of opened game folders and the `serve` command (stage 31); the generator commands, parents, tags and tiles of generated worlds in the export (stage 32); a physics view of `.phy` files and a ragdoll view of appearances (collision shapes, convex hulls and constraints) in the export (stage 33); a cloth-settings view of `.clt` files and a trail render view of `.trl` files in the export (stage 34); views of UI dialogs, fonts (with glyph textures as PNG) and Anim2D files, and named JSON export and import of `.ui` and `.fnt` (stage 36); lore, tutorial and camera views of `.lor`, `.tut` and `.obs` files in the export and in `apply` (stage 37); material and surface views of `.mat` and `.srf` files in the export and in `apply` (stage 38); effect group, light, weather and rope views of `.efg`, `.lit`, `.wth` and `.rop` files in the export and in `apply` (stage 39); music, ambient sound and reverb views of `.mus`, `.ams` and `.rev` files in the export and in `apply` (stage 40); AI behaviour and state, encounter, boss encounter, adventure, act, quest-range and accolade views in the export and in `apply` (stage 41); the scene clusters of fixed worlds and a seeded fill of their sub-scene slots (stage 47); the five rune names of each power from `AttributeDescriptions.stl` and the `runes` command (stage 48); shader render state, texture stages and program interface names, and the `shader` command (stage 49); power script events: handlers, enabled buff events with their flags, and the dispatcher of the power's template, in the export and the `power --events` command (stage 50) | `*.cpk` and files inside them | Every file of all three builds parses in strict mode; writers are byte-identical on every file (`.gam` 54 of 54 Switch, 41 of 41 PS3, all Xbox 360); every tag-map record is named; all 24 Xbox 360 archives rebuild byte for byte; the generic writer rebuilds every other SNO file of all three builds, PS3 `globals.glo` included; the `.app` writer rebuilds all 26,292 meshes with every count, size, quantisation step and PS3 skinning value re-derived; every index file and every texture payload rebuilds byte for byte, and every collision mesh rebuilds from its triangles; every formula with text compiles to its stored bytecode except two per build, every `.ani` (15,824 Switch) and every Switch and Xbox 360 UI dialog (397 and 334) is rebuilt from its decoded form, and every material is rebuilt from its fields; every texture exported to PNG and every mesh exported to glTF or OBJ imports back to the identical file; every mesh rebuilt from zero by the part rules comes back byte for byte; `export` of every non-cutscene archive of each build ends without error, every exported mesh imports back byte for byte, on a whole-game export of each build the Khronos glTF validator reports no error and no warning, and two runs give identical output on all three builds; `apply` of an unedited export writes nothing, and edited textures, meshes and text come back in a new export with every other file unchanged; streamed archive writing gives the same bytes as before on the largest archive of each build, which `verify` accepts, with at most 118 MB of memory above the parsed source; on the act 1 and common archives of each build, an automated edit of every record, world, scene, marker set and collision file (12,547 PS3, 48,298 Switch, 22,943 Xbox 360) is applied with no refusal, every written archive verifies, and every file not edited comes back unchanged; putting the original JSON back is applied with no refusal and restores every actor, material, monster, level, world, scene, marker set and collision mesh byte for byte; every unedited animation (6,815 PS3, 13,197 Switch, 9,532 Xbox 360) re-encodes to its stored bytes; the segmented layout gives the same bytes for 1 and 12 threads, reads back exactly and verifies on the largest archive of each build; every file of the 31 remaining SNO types (20,495 PS3, 37,528 Switch, 29,691 Xbox 360) exports to named JSON, and a changed number or an added curve node, then the original JSON, gives its stored bytes; the link index of each build's whole game folder reads every file, and of 0.66 to 2.3 million links per build fewer than 200 do not resolve; every file of the 59 table types (136,153 Xbox 360, 91,116 PS3, 169,881 Switch), written to JSON text and built from that JSON alone, gives its stored bytes; every animation set of the Switch act 1, common and core archives (3,146) is exported, and its 46,579 animation links equal the parser's; a selected export of a Switch monster and player character writes 575 files in 49 s and 6.5 min, each equal byte for byte to the whole-archive export where that has it, and `apply --select` of one edited texture writes only its archive, which reads back with the edit; on a Switch player character the cloth parts move with the body, and its naked parts per slot and the parts hidden in its first look are those of the game's default outfit; its 35 hardpoints are exported (32 named), and a helmet, shoulder pads, an axe and a shield placed at them sit on the head, shoulders, right hand and left forearm; on the Switch game folder a selected export of a shield takes 25 s without a cache and 14 s with one (it took 1.5 to 3.5 minutes before), and `serve` is ready in 5 s, then exports a shield or a helmet in 6 s and lists the 19,009 actors in 2 s, each output equal to a separate run; every world of the three builds (627 Switch, 210 PS3, 449 Xbox 360) reads with its generators (362, 105 and 274: 3,595, 954 and 2,698 commands, each with a parent and a named type), and an unedited JSON import of each gives its stored bytes; every `.phy` file (56 PS3, 70 Xbox 360, 75 Switch) reads as a physics view, and every appearance (6,033 PS3, 8,893 Xbox 360, 11,364 Switch) reads as a ragdoll view with every array size equal to its count times its record size: 1,260, 1,890 and 2,516 appearances with 19,789, 28,916 and 37,818 shapes and 8,208, 11,056 and 14,878 constraints; every `.clt` file (58 PS3, 66 Xbox 360, 77 Switch) reads as a cloth-settings view and every `.trl` file (166 PS3, 226 Xbox 360, 297 Switch) as a trail render view, each curve's node count equal to its node bytes / 12, and each view written back as JSON builds its file byte for byte; every UI dialog (397 Switch, 334 Xbox 360, 251 PS3), font (21, 5, 9) and Anim2D file (16, 14, 13) reads as a view with every control key equal to the hash of its path and every attribute named but 1 Xbox 360 and 6 PS3 uses, every Anim2D view written back as JSON builds its file byte for byte, and the named JSON of every `.ui` and `.fnt` file of the three builds imports back to its stored bytes; every `.lor` (250 PS3, 401 Xbox 360, 458 Switch), `.tut` (131, 189, 276) and `.obs` file (42, 59, 141) reads as a view and an unedited view written back gives its stored bytes, and the stored camera offset equals the one from yaw, pitch and distance in all but two cameras per build; every `.mat` file (1,775 PS3, 3,229 Xbox 360, 3,821 Switch) reads as a material view and every `.srf` file (18, 20 and 21) as a surface view, 207, 267 and 365 materials with ground layers, and every one of them written back from its view alone gives its stored bytes; every `.efg` (6,222 Switch, 3,412 PS3, 4,742 Xbox 360), `.lit` (1,486, 690, 1,178), `.wth` (636, 131, 494) and `.rop` file (280, 136, 210) reads as a view, and each view written back as JSON text builds its file byte for byte; every `.mus` (313 PS3, 512 Xbox 360, 549 Switch), `.ams` (561, 840, 958) and `.rev` file (15, 33, 36) reads as a view, and each, written back from its view as JSON text, gives its stored bytes; every `.aib`, `.ais`, `.adv`, `.qsr`, `.bos`, `.enc`, `.act` and `.aco` file (4,385 Switch, 3,736 Xbox 360, 2,551 PS3) reads as a view and, written as JSON text, builds its stored bytes; every Switch world (627) reads its scene clusters (90 records in 26 worlds) with no warning, an unedited JSON import of each still gives its stored bytes, and in `trOUT_Town` 59 of the 62 sub-scene slots get a scene for every seed and both game modes (the other 3, in New Tristram, belong to no cluster record); every Switch power (3,006) reads its script events, 109 scripts with `OnEnd` and 84 with `OnInterrupt`, and all but 87 buff enable calls name their buff |
| `coretoc_parser.py` | Global asset index parser, both forms | `CoreTOC.dat` | All observed groups identified |
| `prefetch_parser.py` | Preload dependency graph parser, both byte orders | `Prefetch.dat` + `CoreTOC.dat` | Every byte accounted for on both builds |

`verify`, on-demand reading, the faster decryption, the sector packer and the
current `d3cpk_extractor.py` were checked on two shipped archives, `Common.cpk`
and `CacheAct1.cpk` (v6, big-endian, `fmt_const = 2`): CRC and every chunk pass,
each file read on demand matches the global stream, a save without changes is
byte-identical, and rebuilt archives hold the same content. On v7 and
`fmt_const = 10` archives they have only run against the synthetic test suite.
`verify` also passed on all 28 archives of build A (§1), and after the sector 0 fix on the
6 archives rechecked from both builds. Agreement with a second reader was checked on
those, not on all 51.
Nobody has yet loaded a rebuilt archive in the game.

### 19.2 Reference open-source projects (cross-reference)

Publicly available projects covering related Blizzard formats, used to
cross-check independent observations:

| Project | Author | Relevance |
|---|---|---|
| `diablo3_xbox.bms` | Luigi Auriemma | QuickBMS script demonstrating CPK extraction with `zlib_noerror` on magic `\xA1\xB2\xC3\xD4` |
| CPKReaderWV | zeroKilo | CPK header parser (header-info only); full extraction is in this repository (§19.1) |
| jybp/casc | jybp | Open-source `SnoExtensions` table for the PC CASC build — shares its core with the console mapping (see §4.4) |
| StormLib | Ladislav Zezula | Reference MPQ implementation — not directly applicable |
| unluac, luadec | tehtmi; viruscamp and others | General-purpose Lua 5.1 decompilers, usable on the chunks from `lua_tool.py --raw`. No public project found that targets the Diablo III scripts themselves |
| CascLib | Ladislav Zezula | Reference CASC implementation — useful for cross-checking hypotheses about compression algorithms (its `CascDecompress` is zlib-only) |

---

## 20. Structural reference — consolidated

All format-level sizes, constants, and algorithmic parameters in one place:

| Item | Value | Source |
|---|---|---|
| SNO key (expanded encoding) | 8 bytes | Format layout |
| SNO key (packed encoding) | 4 bytes | Format layout |
| SNO file header | 16 bytes, magic `0xDEADBEEF` | On-disk prefix |
| `.pow` fixed section | 416 bytes (build B: 800), including the header | §12 |
| `.app` sub-object record | 308 bytes (build B: 240) | §13.2, §13.5 |
| `.app` draw record | 160 bytes (build B: none) | §13.3 |
| `.app` rigid vertex streams | 6 + 20 bytes | §13.4 |
| `.app` skinned vertex streams | 10 + 8 + 16 bytes | §13.4 |
| `.app` build B vertex | 28 bytes rigid, 36 bytes skinned | §13.5 |
| `.app` index width | 16 bits | §13.4 |
| CPK magic | `0xA1B2C3D4` | Empirical |
| CPK format version | 6 (BE) / 7 (LE on build B, BE on Xbox 360) | Empirical |
| CPK cipher initial state | `0x873AE8E53C11D761` | Recovered by known-plaintext attack against zlib prefixes (see §3.4) |
| CPK encryption flag | bit `0x8000` in `zsize_raw` | Empirical + cipher verification |
| CPK `read_sector` (read unit size) | `0x10000` | Header (implicit on v6, explicit on v7 at offset `0x3C`) |
| CPK `comp_sector` (compressed sector size) | `0x4000` | Header (implicit on v6, explicit on v7 at offset `0x40`) |
| CPK header size | 64 bytes (v6) / 72 bytes (v7) | Header |
| CPK header field `fmt_const` at `0x10` | `0x2` (legacy) / `0xA` (new layout, Patch 2.6.7+) / `0x0` (raw cutscene) — see §3.3.1.1 | §3.3.1 |
| CPK header field `cs2do_bc` at `0x30` | = `loc_bc` = `bit_length(decomp_fs)` | §3.3.1 |
| CPK header field `ds2cs_bc` at `0x34` | = `bit_length(comp_sector_count)` | §3.3.1 |
| CPK header field `sector_crc32` at `0x38` | CRC32 of `data[first_sec:]` (zlib polynomial) | §3.5.3 |
| FNV-1a 32-bit offset basis | `0x811C9DC5` | Standard value; lookup model (§8.1) |
| FNV-1a 32-bit prime | `0x01000193` (16,777,619) | Standard value; lookup model (§8.1) |
| FNV-1a 64-bit offset basis | `0xCBF29CE484222325` | Cross-validated on CPK `SortedFileInfo` hashes |
| FNV-1a 64-bit prime | `0x100000001B3` | Cross-validated on CPK `SortedFileInfo` hashes |
| Lua bytecode signature | `1B 4C 75 61 51` | On-disk prefix of script blobs |
| Lua opcode set | Lua 5.1 (38 opcodes, standard order) | Decoded script bytecode |
| Audio locales | 16 | Packaging directory names |
| `CoreTOC.dat` record size | 136 bytes (build B: 12, plus names) | Empirical |
| `Prefetch.dat` parent record | 16 bytes | Empirical |
| `Prefetch.dat` dependency record | 8 bytes | Empirical |

---

## 21. Coverage and open issues

### 21.1 Solved

- **CPK archive format** — compression (zlib) and encryption (stream
  cipher with fixed initial state `0x873AE8E53C11D761`) both recovered
  and round-trip-verified against shipped archives.
- **Complete byte-level header layout** (v6: 64 B, v7: 72 B) — every byte
  accounted for; see §3.3.1.
- **Sector-payload CRC32** at header offset `0x38` recovered and verified
  across all shipped archives; rebuild tooling must recompute it
  (§3.5.3).
- **Six-table archive layout** — SortedFileInfo, Locations, cs2do, ds2cs,
  FileName-offsets, FileName-data — confirmed by round-trip parser
  (§3.2).
- **Full archive rebuild + from-scratch construction** — `cpkrebuild.py`
  supports `replace_file`, `delete_file`, `add_file`, configurable zlib
  level, and `CPKWriter.create_new(version=6|7, endian=…)`. From-scratch
  archives reopen and round-trip cleanly through the reference reader.
- **`CoreTOC.dat`** — both forms fully parsed.
- **`Prefetch.dat`** — fully parsed on both builds, format invariants validated
  against `CoreTOC.dat`.
- **`snoGroup → (name, extension)` mapping** — every populated group
  observed in the shipped data has an entry (via the PC-shared core for
  most groups, plus 12 more named from files on disk; §4.4).
- **SNO key representation** (expanded / packed) and its range limits.
- **Universal SNO file header** (16 bytes, §7.1).
- **Shared deserialization framework as an observation** — verified by
  identical header layout across groups and consistent version
  validation.
- **Embedded scripting identified as Lua 5.1** — signature and opcode
  count both match the 5.1 baseline exactly, making the shipped
  bytecode decompilable with off-the-shelf tools.
- **Script recovery** — every Lua chunk in `.pow`, `.scr`, `.con` and `.cnv`
  files located and decompiled to pseudo-Lua, and the result recompiled and
  compared with the bytecode across the corpus (§14.2). `--exact` output matches
  the original instructions in all 1,571 files.
- **`.pow` layout** — fixed section, tag maps, record types and formula lookup,
  checked on all 1,021 files (§12).
- **`.app` vertex layout** — record sizes and stream strides on all 126,953
  draws, with position, normal and bone data decoded, and build B's layout
  on 13,403 files (§13).
- **Why copies of a file differ** — header zeroing at sector crossings (§7.1).
- **Hashing algorithm** — 64-bit FNV-1a with the standard constants,
  verified against the `FileName` and `SortedFileInfo` sections of CPK
  archives.
- **Bit-packer invariant** — MSB-first within each byte in the
  `SortedFileInfo`, `Locations`, `cs2do` and `ds2cs` tables.
- **Two on-disk layouts** discriminated by `fmt_const` at header
  offset `0x10` (legacy `2` vs new `10`, the latter introduced with
  Patch 2.6.7). Differences confined to (a) the encoding of
  `header_sector` — multiple of `read_sector` vs direct byte offset —
  and (b) the absence of a sector-0 skip preamble in the new layout.
  Reader and writer in `cpklib.py` branch on `fmt_const`; round-trip
  identity holds for both layouts on every shipped archive tested
  (Act\*.cpk, CoreCommon.cpk, Patch2_6_7…2_7_7.cpk).
- **Every file of the three builds** — read in strict mode and written back byte
  for byte by `d3sno` (§19.1), Xbox 360 archives included. The formats it decodes,
  edits and creates are listed under "Supported formats" at the top of this
  document.
- **`.tex`** — decoded to PNG on all three builds, Xbox 360 tiling included, and
  encoded from images with every payload rebuilt byte for byte.
- **`.can` and `.nav`** — decoded and written on PS3 and Xbox 360.
- **Index files** — CoreTOC, Prefetch, manifests and sprite tables are written byte
  for byte, and new files can be added to them and to the archives.
- **Collision meshes** — rebuilt from their triangles, tree and neighbours
  included.
- **Content creation** — formulas compile from text to the stored bytecode (§12.2);
  Lua chunks are written back and ported between builds; animation curves are
  encoded from key frames; FSB5 banks are built from Ogg Vorbis with their seek
  tables; materials are built from their fields; shader programs are replaced from
  a donor; Switch and Xbox 360 UI dialogs and fonts are decoded and written.
- **Modding tools** — textures import from PNG and meshes from glTF, GLB and OBJ
  onto the original file; an unchanged export imports back byte for byte on every
  texture and mesh of the three builds. Files are added to or replaced in archives
  from the command line, with CoreTOC and Prefetch updated.
- **Mesh parts** — sub-objects, draws, skinning records and material entries are
  added and removed on import or from Python, and a sub-object is moved in from a
  mesh with the same skeleton (`mesh-transplant`). Every value of these records is
  derived, laid out or copied by stated rules: a mesh rebuilt from zero by them
  comes back byte for byte on every file of the three builds. New PS3 geometry is
  cut into draws within the size limits.
- **Export** — `export` writes the user's own game copy as glTF 2.0, PNG and JSON
  with a manifest (one entry per file, each SNO link resolvable) and a coverage
  report (every skipped file with a reason). Coordinates stay as stored:
  right-handed, z up, actors facing +x, and quaternions `[x, y, z, w]` rotate as
  `v' = q v q*`, the glTF reading. Lightmapped meshes get a second UV set. Where
  a shader reads the second UV set for another texture layer, that layer's
  texture is named per material, from a shader table per build (PS3, Switch and
  Xbox 360). Passes that decode the second UV set at 1/512 get a ×16
  `KHR_texture_transform` on that texture, so a viewer that ignores the
  extension shows the 1/8192 reading. Sampler wrap modes (clamp or repeat) come
  from the shader stages. Animations carry their average velocity (`--travel`
  adds an optional travel node). Output is deterministic. Where a format question
  is still open, the file says so in a flag instead of guessing. The output is
  game content and stays on the user's computer. The particle, effect, light,
  sound, AI, camera, physics and other remaining SNO types are written as named
  JSON: curves as node lists with their loop points, distribution and scalar
  function; enum values, flag bits and SNO links by name; and in the manifest
  schema the unit of each value (time in ticks of 1/60 s, speed per tick,
  acceleration per tick squared, angles in radians, mass as weight / 32.2).
  Values stay as stored, and bytes the type information does not name are kept
  as raw words.
- **Links** — `d3sno.links` builds the graph of a whole game folder: every SNO
  field, SNO array and SNO tag of 59 types, the material and texture links of
  appearances, and balance ids resolved against the `.gam` rows. It answers what a
  file uses, what uses it, and everything it needs or is needed by, and writes the
  graph as JSON. On each build every file reads, and fewer than 200 of 0.66 to 2.3
  million links do not resolve.
- **Apply** — `apply` compares an edited export folder with the hashes in its
  manifest, imports each changed mesh, texture and text table onto its original
  file, and writes only the archives that changed (`--copy-unchanged` for a whole
  game folder), with a report. Archives are written one at a time by streaming,
  so memory does not grow with their size; one edit in the largest archive of
  each build applies and verifies. Threads (`--jobs`) read ahead, and with
  `--segment` pack the archive in parallel, with the same output for any number
  of threads. Records, worlds, navigation and collision
  (JSON) and animations (glTF) are applied too: the edited file is compared with
  the template's own export, leaf by leaf, and only the values that differ are
  written, each in its stored type. Markers and scene entries can be added or
  removed; navigation cells keep their geometry; a collision mesh keeps its
  triangle order, bounds and tree boxes while they still enclose the edit, and is
  refitted otherwise (with a warning); an animation curve is re-encoded in its
  stored codec. A value the export derives (enum names, bounds, a world's layout,
  a scene neighbour's border) must agree with the value the edited JSON gives;
  otherwise it is refused, and one faulty entry is refused without stopping the
  others. Rows of an edited list are paired with the stored rows by position,
  and unchanged rows are copied as stored. A file stored several times in one
  archive is replaced in every copy. On the act 1 and common archives of each
  build, an automated edit of every record, world, scene, marker set and
  collision file and then the original JSON are both applied with no refusal,
  and the second restores the stored bytes of every file. The 31 remaining SNO
  types import the same way, with curve nodes and array elements added or
  removed; on every file of these types on all three builds, a changed number or
  an added curve node, then the original JSON, gives the stored bytes.

### 21.2 Open

- **`.pow` details** — `powerFlags` bits and the meaning of collision blocks
  (§12).
- **`flags` and `fileHash` in the SNO header** (§7.1) — the meaning of `flags`, the
  input of the hash, and the exact zeroing rule at sector edges on build A.
- **Why files are repeated** inside an archive (§3.5) — the load unit behind the
  copies, and whether the game accepts a rebuilt archive that stores each file
  once, or the segmented layout (`--segment`).
- **`.app` details** (§13) — the colour-like values; what the game shows on the
  few shader passes that decode UV2 at 1/512; the root of the octree, the order
  of the Switch compact lists, and the tail and zero-weight slots of the bone
  palette.
- **Values not yet derived** — how scenes are cut into navigation cells, marker
  bounds, and the Prefetch dependency list of a new file.
- **Second UV set** — a few Switch flow-effect shaders mix UV2 with a texture
  read; their primitives (28 in the whole game) are exported as unknown. No
  shipped world rotates a scene, so placing markers in a rotated scene is
  untested.
- **Sound** — the Switch frame codec (FSB5 mode 16) is not decoded.
- **Shaders** — GPU programs cannot be compiled, only copied from another
  shader; the shader pass keys are not derived.
- **Record import limits** — `apply` writes no new record files and deletes
  none; groups that the export writes only as an unnamed tree are not imported;
  navigation geometry and the number of navigation cells cannot change. With
  the default archive layout, `--jobs` saves no time. Whether
  the game accepts edited records, and which of a file's differing repeated
  copies it reads, is not known.
- **Mesh import limits** — cloth parts can only be kept or removed whole; a
  changed PS3 draw over the size limits is refused (import the geometry as a new
  mesh instead); the import creates no material entries (use the library); a
  sub-object cannot be moved between different skeletons. On Switch and Xbox 360
  a skin edit rewrites the compact influence list, whose layout in the game is
  not known, and a written skinning record that is not the last may hold fewer
  than 45 bones. Whether the game accepts new parts, new material entries and
  moved parts is not known.
- **Links (stage 24)** — links held only inside formulas or Lua scripts, and
  links by name hash (animation tags, sound samples, string keys), are not in
  the graph. On PS3 some link fields of the older revision have no known place
  (a PS3 material does link its shader map and textures).
- **Remaining SNO types (stage 23)** — PS3 holds an older revision of these
  formats: about 200,000 PS3 values (mostly acts, control schemes, AI states and
  light and shake curves) have no known place and stay raw words. How the game
  evaluates a curve (distribution
  and scalar functions) is named, not modelled.
- **New files (stage 25)** — whether the game loads a new SNO file added to an
  archive is not known.
- **Fonts** — the Xbox 360 font texture tiling is not decoded in every case.

### 21.3 Highest-leverage next steps

1. **Testing in the game** — a changed texture, mesh (with new parts) and archive.
2. **The open items above.**

Nobody has tested a rebuilt archive or a changed file in the game. Every result
here comes from data alone.

---

## Appendix A — Asset load sequence (observable effects)

From observing the order and timing of file opens, reads, and completion
events at the file-system layer (and via packet capture where the game
issues network requests for patchable content), the asset-load pipeline
has the following observable stages:

```
Startup:
    → read Prefetch.dat                   (build dependency graph in memory)
    → read CoreTOC.dat                    (build (group, handle) → name table)
On asset request (snoGroup, snoHandle):
    → resolve to an asset descriptor
      · fast path: direct-indexed table
      · slow path: per-group hash (FNV-1a of handle; §8)
    → if descriptor has no payload yet:
        · allocate payload record
        · resolve the (CPK archive, byte range) for this asset
        · read the 16-byte file header
        · validate magic and version (§7, §11)
        · read the body (single pass for most types)
    → if the type has auxiliary buffers (e.g. `.app`):
        · read each buffer at the offset/size declared in the fixed section
    → mark asset as loaded; fire any registered listeners
```

This ordering is observable externally (via file-system traces) and does
not rely on any runtime-internal information.

---

## Appendix B — Working-name glossary

For readers cross-referencing this document against community resources
or their own parsers, the following table collects the working names used
here against the public format-level names that are independently
observable:

| Working name (this document) | Observable counterpart |
|---|---|
| SNO key (expanded) | 8-byte `(snoGroup, snoHandle)` pair in `CoreTOC.dat` / `Prefetch.dat` |
| SNO key (packed) | 4-byte compact encoding inside SNO bodies and archive index |
| SNO file header | 16-byte prefix of an SNO file on disk (§7.1) |
| Power file layout | `.pow` file fixed section (§12) |
| Tag map | `uint32 count` plus typed tag records in `.pow` (§12) |
| Appearance file layout | `.app` file top-level structure (§13) |
| Sub-object record | 308-byte mesh sub-object, 240 on build B (§13.2, §13.5) |
| Draw record | 160-byte draw descriptor with its vertex streams (§13.3) |
| Shared deserialization framework | inferred schema-driven deserializer (§11) |
| Field tag | per-field type tag observable in SNO bodies (§15) |
| Tag ID space | one of the observed 64 K-stride ID ranges (§15) |

Community-established terms retained as-is:

- **SNO** — the asset-identifier system used in several Blizzard titles.
- **CPK** — Blizzard's archive format (distinct from CRI's CPK; the
  community Luigi Auriemma script, CPKReaderWV, and similar tools use
  this term).
- **CoreTOC**, **Prefetch** — the shipped filenames of the two index
  files, directly visible in the distribution.
- **SortedFileInfo**, **Locations**, **cs2do**, **ds2cs** — table
  names used by the open-source CPK-reading community (Auriemma's
  QuickBMS script and CPKReaderWV) and by `cpklib.py` in this
  repository.
