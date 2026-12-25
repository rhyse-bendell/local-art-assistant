# Faerie Art Lab

A private Windows 11 desktop app that turns photos into Cricut-ready stencils, impressionist-style paintings, and charcoal and pencil sketches. Everything runs on your own computer: no accounts, no uploads, no online services.

![Art Studio with a photo, its stencil and the list of results](docs/images/main_window.png)

| Style | Classical (works on any PC) | AI (optional, needs an NVIDIA card) |
|---|---|---|
| **Cricut Stencil / Line Art** | Finds the subject, then draws a silhouette, a detailed stencil or line art, as a PNG and a true vector SVG | A local AI redraws the photo, then the same cut-safe steps run on it |
| **Impressionist Oil Painting** | Brushstroke painter with ready-made looks and 12 sliders | A local AI repaints the brushstroke version |
| **Charcoal Sketch** | Strokes, smudging and paper grain with eight looks and 19 sliders | A local AI redraws the charcoal drawing |
| **Simple Pencil Sketch** | Clean, smooth lines along the edges that matter, with seven looks and 13 sliders | A local AI redraws the pencil lines |

**Pick what matters:** with an NVIDIA card, a local AI lists what is in a photo and cuts out the people and objects you tick, for line art, stencils, or paintings and sketches with the background kept, softened or removed.

## Install and start

1. Put this folder somewhere with a short path, such as `C:\FaerieArtLab`. Avoid OneDrive folders.
2. Double-click `scripts\Start_Art_Lab.bat`. The first time, it offers to run setup.
3. After that, the same file starts the app at the Hub, where you choose a project and what to do with it.

Setup lists everything on one screen, with sizes and licenses, and asks once. See [docs/SETUP.md](docs/SETUP.md).

## Guides

- [Using the Hub](docs/HUB_USER_GUIDE.md)
- [Project Library, Training Studio and LoRAs](docs/STUDIOS_USER_GUIDE.md)
- [Art Studio guide](docs/USER_GUIDE.md), including the first Cricut test
- [Setup](docs/SETUP.md)
- [Privacy](docs/PRIVACY.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)
- [Test report](docs/TEST_REPORT.md)
- [Technical decisions](docs/DECISIONS.md) and [how the Hub is built](docs/HUB_ARCHITECTURE.md)
- [Changes](CHANGELOG.md) and [moving from version 0.1](docs/MIGRATION.md)

## What works today

**Working:** the Hub, projects, import, both classical styles, the subject finder and mask editor, batches, cancel, result history, comparison, export, face morphs, the Project Library, tags, captions and datasets. All of it works offline.

**Working, still being tuned:** the two AI styles. SDXL runs on a Windows PC with an NVIDIA card, but its pictures can stray from the photo. Made-up faces run on the same engine.

**Built, but not yet tried with a real graphics card:** training LoRAs, and using them with SDXL. The [test report](docs/TEST_REPORT.md) says exactly what was tested.

**Not included:** automatic tagging or captions, training for models other than SDXL, ControlNet, painting on pictures, HEIC photos, and a packaged `.exe`.

## For developers

```text
hub             the Central Hub (starts workspaces, never edits artwork)
app             Art Studio
project_library the Project Library
training_studio datasets, training, comparison and the Model Library
shared          the project catalog, photo grid and window code that both use
app/core        projects, settings, job queues, export, health
app/faces       finding, reshaping, replacing and keeping faces
app/pipelines   subject finder, stencil, SVG tracing, brushstroke painter (no GUI or network code)
app/backends    ComfyUI client and process control
app/widgets     PySide6 widgets
workflows       ComfyUI API templates (built-in nodes only)
scripts         setup, start, validate, model download, tests
```

`scripts\Run_Tests.bat` runs the tests without a GPU or internet. `scripts\Run_Tests.bat --ai` runs the real AI tests. To add a style, write a pipeline or workflow, register it in `app/styles.py`, and handle it in `app/core/jobs.py`.

The code is under the [MIT license](LICENSE). ComfyUI (GPL-3.0), the SDXL model (CreativeML Open RAIL++-M), Qwen3-VL (Apache-2.0), SAM 3.1 (SAM License) and the trainer, sd-scripts (Apache-2.0), are separate downloads with their own licenses and aren't part of this repository. So are the two subject models, IS-Net and U²-Net (Apache-2.0).
