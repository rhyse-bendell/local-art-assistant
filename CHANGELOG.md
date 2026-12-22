# Changes

## 0.3.1, 22 December 2026

- The first start asks one question. One screen lists every download with its size, source and license, and setup then runs on its own until the app opens.
- With a suitable NVIDIA card, that includes the AI styles and the trainer for Training Studio.
- 7-Zip no longer has to be installed, so Windows doesn't ask for an administrator.

## 0.3.0, 22 December 2026: Project Library, Training Studio and LoRAs

- **Project Library:** browse all photos and results, see how each was made, and list folders of photos without copying them.
- **Training Studio:** tag and caption photos, make numbered dataset versions, train SDXL LoRAs on this PC, compare the results and keep the best one.
- **Art Studio:** choose a LoRA and its strength under AI. With None, everything works as before.
- **Optional trainer:** `scripts\Setup_Training_Studio.bat` installs it separately. Nothing else needs it.
- **Fixed:** the app could close by itself while starting, if a Windows accessibility tool was running.

New: `shared/`, `project_library/`, `training_studio/`. Projects gain a `library` folder, and `training` and `models` folders when used. `project.json` and old results aren't changed.

## 0.2.0, 22 December 2026: the Central Hub

- The app opens at the Hub. Choose or create a project there, then open Art Studio for it.
- Art Studio has **Return to Hub** at the top left, and shows the current project at the top right.
- The Hub finds existing projects, remembers the last one, and can rename, locate and unlist projects.
- `scripts\Start_Art_Studio.bat` opens Art Studio without the Hub.
- Training Studio, Project Library and Dreamscape Studio are shown as planned. They aren't built yet.

New: `hub/`, `app/core/hub_link.py`. Changed: `app/__main__.py`, `app/main_window.py`, `scripts/Start_Art_Lab.bat`. Stencils, painting, AI workflows, export and the project format are unchanged.

**Known issue:** the AI engine stops when you return to the Hub and starts again with Art Studio, so AI work has to warm up each time.

## 0.1.0, 21 and 22 December 2026

- Classical stencils and paintings, local AI, projects, batches, comparison and export.
- Brushstroke painter with live preview.
