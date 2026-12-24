# AutoEdit inside Premiere

Goal: a script builds Thura's edit in Premiere Pro with his real toolkit (zoom moves, adjustment layers, his MOGRT templates, SFX library, edge-blur and grade layers). He reviews, tweaks and exports in Premiere. Style rules: `..\style\STYLE_DNA.md`.

## Flow

```
transcribe (your local transcription tool)  ->  words.json
Claude writes creative.json        (hook text, list cards, B-roll picks, punch words)
python direct.py words.json creative.json work\<name>     -> plan.json + captions.srt
python build.py work\<name>\plan.json --frames 0,2,8       -> new sequence in the open Premiere project
```

## Parts

| Part | File | Status (2026-11-27 night) |
|---|---|---|
| Bridge panel | `bridge-panel\` (installed copy: `%APPDATA%\Adobe\CEP\extensions\AutoEditBridge`) | working; re-copy `CSXS`, `index.html`, `main.js` after edits (host `.jsx` files are read from this folder on every job) |
| Python client | `premiere.py` (`probe`, `run file.jsx`) | working |
| Helpers in Premiere | `bridge-panel\host\autoedit.jsx` | working: find items, add effects (QE), bake eased keyframes, export stills |
| Builder | `bridge-panel\host\builder.jsx`, `build.py` | written, syntax-checked, **not yet run** (Premiere was blocked) |
| Director | `direct.py` | working, unit tests pass (`python -m pytest tests`) |
| Kit | `kit.json` | his SFX files, zoom curves, templates, music beds |
| Template sequence | "AutoEdit Template 9x16" in `testing for Claude.prproj` | made from his "Roy_Mind_Went_Blank_Reel Copy 01": full-length Lumetri (V2) and edge blur + glitch (V6); still carries his old caption track, which scripts cannot delete |

## Proven in Premiere 27.0 (test project "testing for Claude")

- import a clip and make a sequence; import his saved sequences from his projects (`importSequences`)
- place clips, sound files and a .mogrt; set MOGRT text (JSON `textEditValue`)
- add Transform to an adjustment layer and bake his ease curve frame by frame: the 193 → 100 zoom-out matches his
- export PNG stills for checking

## Known limits

- His CamMove presets are adjustment layers inside nested sequences; placed as a nest they do nothing. The builder recreates them as adjustment layer + Transform with the same numbers.
- The only adjustment-layer item reachable by script is landscape; it is stretched (`adj_stretch`) to cover the vertical frame.
- His ELEVENPERCENT / EP / Creator Mode templates exist only as cached `.aegraphic` files. Importing one hung the hidden After Effects helper (`AfterFX.exe -m`). The kit uses his local `.mogrt` files instead (Weight Change Font, Three style text, Blur and Up…).
- Masks, Lumetri curves and caption-track styles cannot be created by script, so they come from the template sequence.

## Safety

- Tests run in `testing for Claude.prproj` only. The builder only adds a new sequence; it refuses a name that exists.
- `kit_src\` holds read-only copies of his project files with ASCII names (Premiere scripting could not open the path with an em dash).
