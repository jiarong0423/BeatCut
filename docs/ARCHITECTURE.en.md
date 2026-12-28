# Architecture
[中文](ARCHITECTURE.md) | [Home](../README.en.md)

In one line: a browser page for editing, local Python for the maths, ffmpeg for reading and writing video. No framework, no cloud, no database. Code comments are mostly in Chinese.

## The big picture
```mermaid
flowchart LR
  UI["Page: ui.html"] <-->|"HTTP, this computer only"| SV["server.py"]
  AI["AI assistant"] <-->|MCP| MCP["mcp_server.py"] <--> SV
  SV --> CORE["core.py<br/>stores edits, plans the export"]
  CORE --> ST[("project folder<br/>edits.json")]
  CORE --> LIVE["live.py<br/>live preview"]
  CORE --> SEG["segments.py<br/>export in pieces"]
  LIB["effects: plugins/<br/>assets: packs/"] --> LIVE & SEG
  SEG --> REF["reframe.py<br/>ratio and compositing"]
  GATE["cover_gate.py<br/>keeps clear of faces"] --> LIVE & REF
  REF --> OUT["mp4 + srt"]
```

## Three rules
1. **Preview and export share the same code.** Both call `reframe.Composer` and `fx.process`, so what you see is what you get.
2. **Footage is never touched; edits are data.** Everything lives in one `edits.json`, every step can be undone, and video is only computed on export.
3. **Nothing is done twice.** Each piece has a fingerprint built from its footage, assets, effects and captions. Same fingerprint, same cached clip.

## Folders
| Where | What |
|---|---|
| `app/studio/` | The app: server, page, editing logic, preview, export, tests |
| `app/studio/i18n.py`, `i18n/` | Interface language: one table from the Chinese source text to English, applied only on the way to the screen. Saved projects and logic never depend on it |
| `app/studio/plugins/` | Effects, transitions, filters, lettering, stickers, templates. Drop a file in and it loads |
| `app/canvas/` | Animated text cards: drawing, motion, sound |
| `app/cover/` | Finds text or pictures that cover a face or person and moves them |
| `app/effects/` | Shared picture formulas (shake, zoom blur, chromatic split) |
| `app/core/` | Speech-model settings, Chinese word breaking, model loading |
| `app/pipeline/` | Load guard: does not start without enough memory, pauses or stops when it runs out |
| `app/models/`, `app/fonts/` | Small bundled models (face, matte) and fonts |
| `packs/`, `assets/` | Asset packs, music, sounds, each with a licence card |
| `tools/` | Installer, test runner, asset-drawing scripts |
| `.runtime/` (after installing) | Private Python, packages and ffmpeg; delete to uninstall |

## From "export" to a finished file
1. **`core.py`** turns `edits.json` into a list of steps and checks memory.
2. **`segments.py`** renders each piece: cuts, speed, colour, overlays, effects. Unchanged pieces are reused.
3. **`cover_gate.py`** measures faces and bodies over time and moves text or pictures that cover them; if there is no room it says which item.
4. **`reframe.py`** changes the ratio (crop around the face, blurred sides or a small window) and adds titles and big words.
5. **`burn.py`** draws the captions and saves an `.srt`.
6. **`meter.py`** measures speech, music and effects and warns when something drowns the voice.

## Finding the person
- Plain backdrop: `backdrop.py` recognises green, blue, pink and white, and removes it by colour. No model.
- Anything else: `smallmodel.py` runs YuNet (faces) and PP-HumanSeg (people), then `cutout.py` refines the edge with OpenCV.
- Both models run on the CPU through OpenCV and total under 10 MB.

## A project on disk
`BeatCut/<project>/studio/` inside your Movies/Videos folder:

| File | What |
|---|---|
| `edits.json` | Every edit. Back up this and `assets/` to restore a project |
| `assets/` | Footage, photos and sounds you added |
| `captions/` | Transcripts |
| `segments/`, `preview.mp4` | Rebuildable cache; deleting it costs one slow run |
| `exports/` | Finished films, one per ratio |

## Add an effect
Create a file in `app/studio/plugins/` with a function that takes a picture and returns one:
```python
import registry

def warm(frame, c):               # frame: this frame (RGB); c.t: progress 0-1; c.sec: seconds in
    out = frame.astype('float32')
    out[..., 0] *= 1.2
    return out.clip(0, 255).astype('uint8')

registry.add('overlay', 'my_warm', 'My tint', 'filter', 'Mine', warm, use='warmer')
```
Strength and keeping clear of people are handled by the engine; add `cover='whole'` to affect the whole frame. The page, MCP and templates all read the registry, so nothing else changes. For user-adjustable fields see `plugins/q_comic_formula.py`.

## Add an asset pack
Put files and a `catalog.json` in `packs/<name>/`. Each item needs `licence` and `sha256`; items without a licence, with a missing file or changed content are not listed.

## Three systems
Memory, load, stopping process groups and non-ASCII paths are all handled in `app/studio/machine.py`. A test rejects system checks anywhere else.

## Security
- The server listens on `127.0.0.1`. Writes need a custom header and a local origin, so other web pages cannot send commands.
- Writes are limited to the project's `studio/` folder.
- Every download is pinned and checked by sha256; packages are locked by hash.

## Tests
`python3 tools/run_tests.py` runs over 500 checks without footage or network. GitHub runs them on all three systems, and also does a real install, import, effect and export.
