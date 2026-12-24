# PT Auto Edit (public source review)

A Windows-first local video editing and automation toolkit. This repository is a clean, source-only review copy of the private working version backed up on December 25, 2026.

## Main components

- `clip-tool/`: transcript-based livestream clipping, editing timeline, caption/cover tooling, B-roll, local export, and shared AI/MCP workflows.
- `edit-tool/`: longer-form editing, storyboard and timeline tools, motion graphics, and local export.
- `pt_shared/`: shared editing instructions, preferences, UI controls, and MCP structures.

## Reviewing the code

Use this repository to inspect implementation and propose targeted patches. Start with `clip-tool/desktop.py`, `clip-tool/server.py`, `clip-tool/ui.html`, `edit-tool/server.py`, `edit-tool/editor.py`, and `pt_shared/`.

This is not a turnkey installer or a complete media package. For local execution, install the project's Python requirements, FFmpeg/FFprobe and any optional OCR, JavaScript/browser-rendering or AI dependencies needed for the feature being tested. Supply any required licensed runtime libraries, model files, music, fonts, templates and source footage yourself. Use the private working checkout for integration tests and deployment. Client data, generated project artifacts, private editorial preferences, commercial music, media, binaries, credentials, and private Git history are intentionally omitted. Some example paths and client-specific names have been generalized.

### Local configuration

The clip tools read settings such as `CLIP_LIVESTREAMS`, `CLIP_OUTPUT_YT`, `CLIP_OUTPUT_TT`, `CLIP_ICONS`, `CLIP_LUTS`, and `PT_AUTO_EDIT_EXPORT_ROOT` from the local environment. Set them to your own directories. Keep API credentials in local environment variables or app settings; do not commit them.

The app's own source is shared for review. No additional open-source license has been selected for it. Existing third-party source notices are retained where applicable.
