# Faerie Art Lab

A private Windows 11 desktop app that turns photos into Cricut-ready stencils and impressionist-style paintings. Everything runs on your own computer: no accounts, no uploads, no online services.

![Faerie Art Lab comparing a photo with its painted version](docs/images/main_window.png)

| Style | Classical (works on any PC) | AI (optional, needs an NVIDIA card) |
|---|---|---|
| **Cricut Stencil / Line Art** | Line art, a cut-safe PNG and a true vector SVG | A local AI redraws the photo, then the same cut-safe steps run on it |
| **Impressionist Oil Painting** | Brushstroke painter with ready-made looks and 12 sliders | A local AI repaints the brushstroke version |

## Install and start

1. Put this folder somewhere with a short path, such as `C:\FaerieArtLab`. Avoid OneDrive folders.
2. Double-click `scripts\Start_Art_Lab.bat`. The first time, it offers to run setup.
3. After that, the same file starts the app at the Hub, where you choose a project and open Art Studio.

Setup asks separately before downloading anything for the AI styles. See [docs/SETUP.md](docs/SETUP.md).

## Guides

- [Using the Hub](docs/HUB_USER_GUIDE.md)
- [Art Studio guide](docs/USER_GUIDE.md), including the first Cricut test
- [Setup](docs/SETUP.md)
- [Privacy](docs/PRIVACY.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)
- [Test report, A01 to A20](docs/TEST_REPORT.md)
- [Technical decisions](docs/DECISIONS.md) and [how the Hub is built](docs/HUB_ARCHITECTURE.md)
- [Changes](CHANGELOG.md) and [moving to version 0.2](docs/MIGRATION.md)

## What works today

**Working:** the Hub, projects, import, both classical styles, batches, cancel, history, comparison, export, reopening offline.

**Working, still being tuned:** the two AI styles. SDXL runs on a Windows PC with an NVIDIA card, but its pictures can stray from the photo.

**Planned:** Project Library, then Training Studio for datasets and LoRAs.

**Not included:** LoRA loading or training, ControlNet, brush editing, HEIC photos, and a packaged `.exe`.

## For developers

```text
hub             the Central Hub (starts workspaces, never edits artwork)
app             Art Studio
app/core        projects, settings, job queues, export, health
app/pipelines   stencil, SVG tracing, brushstroke painter (no GUI or network code)
app/backends    ComfyUI client and process control
app/widgets     PySide6 widgets
workflows       ComfyUI API templates (built-in nodes only)
scripts         setup, start, validate, model download, tests
```

`scripts\Run_Tests.bat` runs the tests without a GPU or internet. `scripts\Run_Tests.bat --ai` runs the real AI tests. To add a style, write a pipeline or workflow, register it in `app/styles.py`, and handle it in `app/core/jobs.py`.

The code is under the [MIT license](LICENSE). ComfyUI (GPL-3.0) and the SDXL model (CreativeML Open RAIL++-M) are separate downloads with their own licenses and aren't part of this repository.
