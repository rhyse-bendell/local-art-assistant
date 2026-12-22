# Technical decisions

Where the MVP specification (2026-12-21) left room, or where this build differs from it.

## Differences from the specification

- **Loose pieces are bridged by default, not filled.** The specification asks for filling and lists bridges as a stretch goal. In testing, filling erased a whole flower and an animal's eye, because their outlines were closed. Both modes exist and both must end with zero islands. To go back, change `islands` in `StencilParams`.
- **Thin lines are widened to the smallest detail** before cutting. Short fragments are dropped. Removing every thin line lost most of the drawing.
- **The SVG never has a white background.** Design Space would treat it as another shape to cut. The background setting only affects PNG export.
- **Imported copies are byte-for-byte originals.** Rotation is applied when a photo is read, so the copy's checksum still matches your file.
- **Duplicate photos are refused**, so adding a folder twice is harmless.

## Stencil geometry

- White must join edge to edge. Touching at a corner counts as loose.
- White that reaches the edge of the picture is attached to the surrounding sheet.
- Every photo is processed at 1600 px on the long side, so settings behave the same for all photos.
- Each SVG is drawn back to pixels and compared with the mask. It must match at 98% or more and contain no islands, or the run fails.
- One SVG unit is 1 mm. Each opening is one path.

## Paintings

- The first version used OpenCV's oil filter, which turns shapes into blobs. It was replaced on 2026-12-22 by a painter that lays three layers of strokes, large to small, following the shapes in the photo. The old filters remain under Advanced.
- Stroke sizes are relative to the picture, so the small live preview matches the full-size result.
- Stroke placement uses a fixed random seed, so the same settings give the same picture.

## Jobs and data

- One CPU worker and one AI worker. A slow AI job never delays classical work.
- `run.json` is the authority for a result. `project.json` lists photos and runs. Both are written to a temporary file, then swapped in.
- Opening a project marks unfinished runs as interrupted, so a lock file stops two windows from opening the same project.

## AI backend

- AI paintings start from the brushstroke version of the photo with a change amount of 0.38. Starting from the bare photo at 0.55, SDXL replaced the subject in a real test.
- The description of the photo goes first in the prompt, before the guidance and the style words.
- Photos smaller than the chosen size are enlarged before the AI step. SDXL was trained at about 1024 px.

- ComfyUI is pinned to 0.49.0, the newest release that had portable Windows downloads on 2026-12-21. Newer 0.49.x tags had none.
- `--windows-standalone-build` is not passed, because it opens a browser and turns on ComfyUI's asset database.
- The app stops only a ComfyUI that it started. After a crash it recognises its own server by the output folder it was given.
- AI stencils skip edge detection. The AI picture is already line art, and edge detection would double every line.
- Any model file can be chosen, but only SDXL Base 1.0 is supported.
