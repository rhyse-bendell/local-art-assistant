# How the Hub and the studios are built

```text
scripts\Start_Art_Lab.bat
  python -m hub                          the Hub: projects and navigation
    python -m app --from-hub <folder>    Art Studio, in its own process
    python -m project_library …          the Project Library
    python -m training_studio …          Training Studio
      runtime\trainer\venv\…\python      the trainer, with its own packages

scripts\Start_Art_Studio.bat
  python -m app [folder]                 Art Studio without the Hub
```

| File | Job |
|---|---|
| `hub/__main__.py` | Starts the Hub. Allows one Hub at a time |
| `hub/main_window.py` | The Hub window. Disk checks run in the background |
| `hub/dialogs.py` | Settings, help and the project manager |
| `hub/project_registry.py` | Project identity, the project list, rename, locate |
| `hub/project_summary.py` | Read-only checks and counts |
| `hub/workspace_launcher.py` | Runs one workspace and reports how it ended |
| `app/core/hub_link.py` | The few messages a workspace sends to the Hub |

## Project identity

- `hub.json`, inside each project folder, holds a permanent ID. It is the authority for identity.
- `project.json` stays the authority for the project's name, photos and Art Studio settings.
- `runtime\hub\projects.json` lists the known folders and the current project. If it's lost, adding the projects again restores the same IDs.
- A copied folder has the same ID as the original, so the Hub asks before giving the copy its own.

## Opening and returning

1. The Hub passes the project folder as a normal argument, so any folder name works.
2. Art Studio takes its usual lock, opens the project, shows its window and reports `ready`. The Hub then hides.
3. **Return to Hub** is the same as closing the window. Art Studio asks about running work, saves, releases the lock and reports `closed`.
4. The Hub reappears when the process ends. If it ended without reporting `closed`, the Hub says that it stopped unexpectedly.

The messages are lines of JSON on standard output. There are no sockets, and a workspace runs the same without a Hub.

## Rules for new workspaces

- A separate process and entry point, started with a project folder.
- Report `ready`, `project` and `closed` through `hub_link`.
- Never open a project with `Project.open` just to look at it. That marks unfinished runs as interrupted. Use `project_summary`.
- Nothing in `hub` may import `app.main_window`.

## Differences from the specification

- **Rename takes the project's lock for a moment.** The specification says the Hub never holds it. Without it, a rename could be overwritten by an editor that has the project open. The Hub never holds it while Art Studio runs.
- **The Hub follows project changes made inside Art Studio.** New, Open and Recent still work there. On return, the Hub adds that project if needed, makes it current and says so.
- **`workspace_state` in `hub.json` is only a note** about which workspace was opened last. Nothing depends on it.

## The catalog

Each project has `library/assets.sqlite`, used by the Library, Training Studio and, for reading LoRAs, Art Studio.

- For photos and results it's only an index. `project.json` and `run.json` stay the authority and are only read. If the file is damaged, it's set aside and built again.
- Tags, captions, dataset choices and the list of LoRAs exist only here.
- `shared/catalog.py` holds the tables. To change them, add a migration. The old file is backed up first.

## Datasets and training

- A dataset version is `training/datasets/<name>/v001`, with `train`, `holdout` and `manifest.json`. The manifest has a checksum for every picture. Training refuses a version that was changed.
- A training run is `training/runs/<run>`. `run.json` records the dataset, the base model's checksum, the settings and the trainer version.
- `training_studio/trainer.py` is the interface for trainers. `sd_scripts.py` is the only one so far. It reads the trainer's status files and sends it commands as files.
- `runtime/training.lock` allows one training run at a time and keeps Art Studio's AI off the graphics card meanwhile.
- LoRAs are copied to `models/loras`. Art Studio gives ComfyUI one LoRA at a time through `runtime/comfyui_loras`, and only while it's used.

## Studio differences from the specification

- **The trainer is sd-scripts 0.13.1, not OneTrainer.** The specification allows another verified local trainer. This one has numbered releases to pin, no window of its own, and can save and stop on request. It also trains from the SDXL file that Art Studio already uses.
- **Trigger words aren't stored in captions.** They're added when a version is made, so a photo can be used in two datasets.
- **No automatic tags or captions.** The specification makes these optional. The catalog can already tell machine tags from yours.
- **No crops or masks yet.** The manifest has empty entries for them.
- **SDXL only, and only the picture part of the model is trained**, not its text readers. This needs less graphics memory.
- **Training stops when the window closes.** If the window itself crashes, the trainer goes on, and the next window picks it up.
