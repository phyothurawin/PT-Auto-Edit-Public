# Clip Tool explainer styles

Choose Graphic Design → Explainer B-roll. Mark a source range or select transcript words and choose Explain selection. Generation sends the displayed words and relative times to the configured Codex CLI. When only subtitles exist the displayed overlapping cues are used. The renderer writes silent MP4 files into the project's Explainers folder. Adding the preview creates a normal full-frame Footage layer. Removed source intervals skip the matching animation time.

## Adding a style

1. Copy build.js or glass.js to a new lowercase style ID with a .js extension. Export scene(stage) returning a function of (beat, progress, changed). Progress runs from zero to one within each beat. Use stage.isPortrait for layout. Keep rendering deterministic and offline.
2. Use beat.source, beat.title and beat.items (two or three strings). Optional beat.times are normalized per-item reveal times. Render generated labels as text, never as markup.
3. Add a silent 144×256 H.264 sample with the same ID and .mp4 extension. Register the ID and display name in styles.json. Restart the Clip Tool and refresh the page.

The renderer uses Node, FFmpeg, the Doorless checkout beside PT-Auto-Edit (or EXPLAINER_ROOT) and the cached HyperFrames Chrome headless shell (or HYPERFRAMES_BROWSER_PATH). To test without Codex, pipe a UTF-8 JSON job into node render.cjs with a new MP4 path as the argument.

```json
{"style":"build","duration":4,"portrait":true,"beats":[{"at":0,"source":"Claude Code / Codex","title":"My tasks","items":["Sketch layout","Build app","Launch"],"times":[0.24,0.38,0.58]}]}
```
