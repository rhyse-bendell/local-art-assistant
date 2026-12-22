# Changes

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
