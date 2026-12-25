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

- The old stencil only knew how dark each pixel was. Now a mask of the subject guides every step, and lines are kept if they are long, clear and not part of a busy texture such as leaves.
- The subject finder uses IS-Net and U²-Net through OpenCV, so Art Studio needs no PyTorch. In a comparison on test photos, smaller models lost arms, and BiRefNet was three times slower for a similar mask.
- Line art never goes through the cut-safe steps. Turning it into a stencil makes a new result.
- A mask file never changes. A correction adds a new file, and each result records which one it used.

## Picking what matters

- Two models share the work. Qwen3-VL names what is in the photo and says what the subject is. SAM 3.1 finds each name and gives its exact shape. Neither can do the other's part well.
- Both run in the ComfyUI that is already there, so Art Studio still needs no PyTorch and there is no second AI engine.
- Everything listed is cut out at once and stored, so ticking and unticking needs no AI.
- Setup picks the 8B model for cards with 11 GB or more, and the 4B model otherwise. The app uses the best one it finds.
- The picked things become an ordinary mask. Stencils, line art, paintings and the mask editor needed no second path.
- For a painting without background, the subject's own colors are spread past its edge before painting, and the subject is cut out afterwards. Otherwise the old background shows as a fringe.

## Paintings

- The first version used OpenCV's oil filter, which turns shapes into blobs. It was replaced on 2026-12-22 by a painter that lays three layers of strokes, large to small, following the shapes in the photo. The old filters remain under Advanced.
- Stroke sizes are relative to the picture, so the small live preview matches the full-size result.
- Stroke placement uses a fixed random seed, so the same settings give the same picture.

## Charcoal sketches

- Strokes are laid until each spot is as dark as planned, broad to fine. The paper's grain then decides where charcoal catches. A filter over the photo would show no strokes.
- With the background removed, only the subject is drawn. Nothing is cut out afterwards, so strokes may run a little past the edge.
- An AI drawing is put into the chosen paper and charcoal colors afterwards, because SDXL adds tints of its own.
- It shares the background and subject settings with paintings. A slider that would do nothing is hidden, and a test checks both directions.

## Simple pencil sketches

- Edge filters draw every change in brightness, including shadows and texture. A small network from the Informative Drawings project (MIT license, 9 MB, part of this repository) marks where a person would draw a line. It runs in OpenCV on the processor, so there is no new dependency or download.
- Its marks are fuzzy and uneven, so they are only a guide. They are traced to paths, joined where they go on in the same direction, sorted by strength, length and flow, and drawn again as smooth strokes. That is what keeps the result simple.
- Faces are found and looked at from close up, because in a whole picture an eye is a few pixels wide. The 468 face points tell features from skin, so eyes and lips stay while stubble and wrinkles go. Eyes and lips keep the network's own marks: drawn again as strokes, they lost the likeness.
- What the network found is remembered for the last photos, so line and shading sliders respond quickly.
- For AI drawings, the lines go to the AI without the photo's tones. With them, the drawing came back shaded.

## Faces and identity

- `app/faces` is separate from the styles. It turns a photo into another photo, which every style then uses as its source. If that file is missing or damaged, the job stops. It never falls back to the original.
- **Why AI drawings distorted faces:** SDXL works on a grid with eight pixels to a cell. A face 100 pixels high is about twelve cells, too few for eyes and a mouth. Our own drawing had also lost the eyes before the AI saw them. So each face is drawn from the photo at 768 pixels, refined at a low change amount and set in. Shrinking it averages its grain away and leaves something like a gray photo, so it then takes on the tones, finest strokes and measured roughness of the drawing around it. A painted face is gone over with visible brushstrokes first. A lower change amount for the whole picture alone would not add the missing detail.
- A structure guide (ControlNet Union for SDXL, 2.5 GB) was tried with the same seed. It helped the costume a little and the face hardly at all, so it isn't included.
- **Finding faces:** YuNet (MIT) and the MediaPipe face mesh (Apache-2.0), 1.5 MB together, run inside OpenCV and come with the app.
- **Morph** moves the mesh points along the face's own directions and bends the photo smoothly between them. No AI is needed, so it is exact, immediate and repeatable.
- **Made-up faces:** FLUX.2 klein 4B (Apache-2.0) through ComfyUI's built-in nodes. Face swappers built on InsightFace were rejected because their models may not be used commercially, and because they copy a real person's face.
- The original face is reshaped by chance and blurred before the model sees it. Pose, light and the place of the features survive, and the expression is told in words.
- There is no way to load a photo of a real person as the new face.
- A named person is a portrait plus words, not a seed.

## Variations

- Settings are drawn by chance around the ready-made looks, 12 for each one wanted. Those farthest from each other and from the panel are kept. Plain chance gave many near-twins.
- For oil, sliders alone gave ten paintings in the same colors. Color moods were added, as a setting of their own.
- `runs` stays as it is. The `pictures` folder holds copies, so a file viewer can click through them, and users can rename or delete them freely.

## Jobs and data

- One CPU worker and one AI worker. A slow AI job never delays classical work.
- A replacement counts from the moment the new result's `run.json` says it is complete. That is one atomic write. Marking the old result as superseded follows, and is finished at the next start if the app was closed in between.
- Results are superseded or archived with a label, not moved, so restoring can't lose a file. Deleting moves the folder away in one step first, so a result is never half gone.
- The new fields in `run.json` and `project.json` are optional, so version 0.3 projects need no migration.
- `run.json` is the authority for a result. `project.json` lists photos and runs. Both are written to a temporary file, then swapped in.
- Opening a project marks unfinished runs as interrupted, so a lock file stops two windows from opening the same project.

## AI backend

- AI paintings start from the brushstroke version of the photo with a change amount of 0.38. Starting from the bare photo at 0.55, SDXL replaced the subject in a real test.
- The description of the photo goes first in the prompt, before the guidance and the style words.
- Photos smaller than the chosen size are enlarged before the AI step. SDXL was trained at about 1024 px.

- ComfyUI is pinned to 0.49.0, the newest release that had portable Windows downloads on 2026-12-21. Newer 0.49.x tags had none.
- `--windows-standalone-build` is not passed, because it opens a browser and turns on ComfyUI's asset database.
- The app stops only a ComfyUI that it started. After a crash it recognises its own server by the output folder it was given.
- AI stencils start from the app's own drawing (65%) mixed with the photo's tones (35%). A mask keeps the AI from drawing outside the subject.
- The AI's stencil picture is only turned into pure black and white. Looking for edges in it again would double every line.
- Any model file can be chosen, but only SDXL Base 1.0 is supported.
