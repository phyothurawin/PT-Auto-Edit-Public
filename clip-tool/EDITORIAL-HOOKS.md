# Opening hooks and editorial decisions

## Install on Windows

Save `PT-Auto-Edit-Editorial-Hooks.zip` in `Downloads\Compressed`. Let active exports finish and close the tools. Run the block in PowerShell. It extracts the update next to the download and installs it into your existing PT-Auto-Edit Git checkout.

```powershell
$downloads = Join-Path $env:USERPROFILE 'Downloads\Compressed'
$package = Join-Path $downloads 'PT-Auto-Edit-Editorial-Hooks'
Expand-Archive -LiteralPath "${package}.zip" -DestinationPath $package -Force -ErrorAction Stop
# Run from the local PT Auto Edit repository root.
git fetch (Join-Path $package 'PT-Auto-Edit-Editorial-Hooks.bundle') feat/editorial-hooks
if ($LASTEXITCODE -eq 0) { git merge --ff-only FETCH_HEAD }
```

The bundle includes the startup repair `589797c`, the Storyboard updates and Livestream Review `7dfa4af`. Git stops if local history has diverged or a file would be overwritten. In that case, run `git status --short --branch` and have local Codex reconcile your commits with the fetched branch. Keep using the launchers in your existing checkout.

## Try it

1. Open **Clip Tool → Livestream Review → Livestream Review preset → Opening hooks and B-roll for Shorts**. Both features start off. Choose a hook style and save the preset for future recordings. Play the included `Opening-Hook-Preview.mp4` to compare all three designs.
2. Choose **Opening words**, **Clip headline** or **Write my own**. You can change the position, accent and duration (1–5 seconds), hide captions during the hook, and enable its centered zoom or opening sound. The hook plays over the first kept shot and stops at its end if the shot is short. Spoken audio and exported subtitle timings are preserved.
3. For automatic B-roll on talking-head Shorts, add footage with descriptive names to `clip-tool/B-Roll`, or point the existing `CLIP_BROLL` environment variable to your catalog. Enable **Add local B-roll to matching spoken moments** and save the preset before adding a recording. Both automatic selection and the ChatGPT plan packet support these suggestions. Livestream Review uses local signed-in Codex for its visual check.
4. Run a recording as usual. Unresolved cuts appear in **Needs your review**. If the footage check is unavailable or a suggested insert adds too little, the tool keeps the source picture and can continue exporting an otherwise approved clip.
5. Under **Ready clips**, use **Hook & B-roll** on a Short to change its hook wording, disable a suggested placement, or restore a previously accepted placement. Re-export to see the change. The regular Clip Tool also has per-clip settings under **Appearance → Title → Opening hook**.

## How the decisions work

- Selection asks for a quote from the opening and a quote from the payoff. Among overlapping candidates, the selector favors evidence near those boundaries and uses fewer joins as a tiebreaker. A demonstration should include the visible result when the narration promises to show something.
- During context review, a flagged cut can receive up to four nearby word endings. Each alternative needs a matching three-word phrase in the aligned transcript, a pause and a passing local audio-ending check. The reviewer considers the whole assembled clip before accepting an adjustment. Ambiguous cuts can still require listening.
- B-roll selection starts with a specific spoken action, comparison or result. The planner then proposes a local file and explains what it would show. The tool verifies the exact phrase against the final cut, reserves room for the opening and closing, and checks for conflicts with motion placements. Livestream Review compares sampled frames from the original and the proposed asset before applying it. Each Short can use up to two inserts, normally 2–5 seconds each. A project marked as a screen demonstration keeps its original picture.
- Each delivered clip's `source.json` records source times and editorial choices. For candidates that reached visual review, it records the reason for using the insert or keeping the original. Repeated visual reviews can reuse a cached decision for the same media and placement.

## Research behind the changes

OpusClip describes adding an editable animated hook over the current opening, using opening captions or the clip's theme. The clip retains its length. PT Auto Edit ships three original designs that use this approach. [OpusClip hook guide](https://help.opus.pro/docs/article/add-a-viral-hook)

OpusClip describes finding B-roll opportunities in the transcript, then filling the selected spots. It also lets editors target a particular sentence. [OpusClip AI B-roll](https://help.opus.pro/docs/article/ai-broll)

OpusClip's published criteria include hook, flow, value and trend. Its ClipAnything guide describes visual, audio and sentiment cues. These are broad signals. PT Auto Edit uses its own selection, audio checks and source-versus-insert comparison. [Virality Score](https://help.opus.pro/docs/article/virality-score) · [ClipAnything](https://help.opus.pro/docs/article/9947095-clip-anything)

## Local Codex handoff

`clip-tool/opening_hooks.py` draws hook artwork and calculates its timing. `opening-hooks.js` serves both editing surfaces. `clip.py` composites video, captions, sound and hook artwork. `live_editorial.py` owns evidence ranking, acoustic alternatives, placement validation and visual review. `livestream_review.py` handles recording presets, visual-review caching, archive edits and exports. `context_review.py` presents nearby endings to the assembled-clip reviewer. The shared Git history contains the prior releases.

From the repo root, run `python -m pytest -q clip-tool` with FFmpeg and FFprobe on PATH. The hook tests encode real video and audio, and use fixture responses for AI decisions. The browser smoke check covered both hook editors. Editorial quality still needs evaluation with the creator's original footage and the local signed-in Codex account. For a first comparison, run the same recording used in OpusClip and record which openings, endings and inserts you keep or change.
