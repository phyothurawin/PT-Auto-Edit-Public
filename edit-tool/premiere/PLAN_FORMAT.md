# Edit plan (`plan.json`) and creative notes (`creative.json`)

Flow: transcript (`words.json`) + `creative.json` → `direct.py` → `plan.json` + `captions.srt` → `build.py` → new Premiere sequence.

## creative.json (the choices that need taste)

Written by Claude from the transcript (or by hand). Times are given by **words**, so they survive pause cutting.

```json
{
  "name": "AutoEdit - <video> v1",          // new sequence name (must not exist yet)
  "family": "founder",                      // founder | tech (picks the music bed)
  "source": "D:/.../example-recording.mov",
  "hook":  {"until_word": "life", "texts": {"MAIN TEXT 1": "LOYALTY", "MAIN TEXT 2": "..."}},
  "cards": [{"word": "First", "n": 1, "texts": {"Text 1": "FIRST"}, "dur": 1.3}],
  "broll": [{"word": "trouble", "path": "D:/.../clip.mp4", "in": 0, "dur": 1.5, "offset": 0}],
  "punch": [{"word": "rare"}],
  "music": true
}
```
`n` = which occurrence of the word (default 1). Text keys are the template's own field names.

## plan.json (what the builder places; all times in seconds on the new timeline)

| Key | Meaning |
|---|---|
| `name`, `template` | new sequence name; template sequence to clone (`kit.json` `template_sequence`) |
| `source`, `source_size` | talking-head file; `[w, h]` (filled by build.py) |
| `segments` | `[{"in","out"}]` source ranges placed back to back on V1/A1 |
| `zooms` | `[{"at","dur","from","to","out","in","until"?}]` Transform scale move on an adjustment layer (V4), baked per frame with his ease (`out`/`in` = keyframe influence 0-1); `until` holds the end value |
| `adj_stretch` | `[scaleWidth, scaleHeight]` to stretch a landscape adjustment layer to the vertical frame |
| `broll` | `[{"at","dur","path","in","size"?}]` on V3, audio removed, scaled to fill |
| `titles` | `[{"at","dur","mogrt","texts","track"?}]` templates on V7 + track |
| `sfx` | `[{"at","path","in","dur","db"?}]` on the first free of A2/A3/A5 |
| `music` | `{"path","in","db"}` on A4 for the whole edit |
| `captions_srt` | SRT file turned into a caption track |

## Rules the director applies (from `../style/STYLE_DNA.md`)

- Pauses over 0.30 s are cut (0.10 s kept before a word, 0.12 s after).
- Zooms: intro zoom-out 193 → 100 over 3.32 s at 0 s; section zoom-out 170 → 100 over 0.72 s after each card; punch-in 100 → 125 over 0.73 s on chosen words, held until the next cut.
- Sound: drum hit on each card, whoosh 0.13 s before each section zoom, shutter click 0.07 s before each B-roll, pop at the hook.
- Captions: one upper-case word each, hidden under the hook and cards.
