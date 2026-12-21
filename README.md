# Faerie Art Lab

A private Windows 11 desktop app that turns photos into Cricut-ready stencils and impressionist-style paintings. Everything runs on your own computer: no accounts, no uploads, no online services.

![Faerie Art Lab comparing a photo with its stencil](docs/images/main_window.png)

| Style | Classical (works on any PC) | AI (optional, needs an NVIDIA card) |
|---|---|---|
| **Cricut Stencil / Line Art** | Line art, a cut-safe PNG and a true vector SVG | A local AI redraws the photo, then the same cut-safe steps run on it |
| **Impressionist Oil Painting** | "Oil Paint Effect" filter | "AI Impressionist Painting" |

## Install and start

1. Put this folder somewhere with a short path, such as `C:\FaerieArtLab`. Avoid OneDrive folders.
2. Double-click `scripts\Start_Art_Lab.bat`. The first time, it offers to run setup.
3. After that, the same file starts the app.

Setup asks separately before downloading anything for the AI styles. See [docs/SETUP.md](docs/SETUP.md).

## Guides

- [User guide](docs/USER_GUIDE.md), including the first Cricut test
- [Setup](docs/SETUP.md)
- [Privacy](docs/PRIVACY.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)
- [Test report, A01 to A20](docs/TEST_REPORT.md)
- [Technical decisions](docs/DECISIONS.md)

## What works today

**Working:** projects, import, both classical styles, batches, cancel, history, comparison, export, reopening offline.

**Built but not yet proven with the real model:** the two AI styles. The app has completed AI jobs against a real ComfyUI 0.49.0 server, but only with a stand-in model that makes noise. No picture has been made with SDXL yet, because that needs an NVIDIA card.

**Not included:** LoRA loading or training, ControlNet, brush editing, HEIC photos, and a packaged `.exe`.

## For developers

```text
app/core        projects, settings, job queues, export, health
app/pipelines   stencil, SVG tracing, oil effect (no GUI or network code)
app/backends    ComfyUI client and process control
app/widgets     PySide6 widgets
workflows       ComfyUI API templates (built-in nodes only)
scripts         setup, start, validate, model download, tests
```

`scripts\Run_Tests.bat` runs the tests without a GPU or internet. `scripts\Run_Tests.bat --ai` runs the real AI tests. To add a style, write a pipeline or workflow, register it in `app/styles.py`, and handle it in `app/core/jobs.py`.

The code is under the [MIT license](LICENSE). ComfyUI (GPL-3.0) and the SDXL model (CreativeML Open RAIL++-M) are separate downloads with their own licenses and aren't part of this repository.
