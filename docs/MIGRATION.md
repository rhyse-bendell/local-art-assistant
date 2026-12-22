# Moving from version 0.1

There is nothing to convert. Run `git pull` and start the app as usual. You don't need to run setup again.

## What changes in your projects

Adding a project to the Hub creates one small file in its folder, `hub.json`. Photos, results, exports and `project.json` aren't touched. Renaming a project in the Hub changes its name in `project.json`.

The Project Library and Training Studio add a `library` folder, and `training` and `models` folders once you use them. Tags, captions and dataset choices are in `library\assets.sqlite`, so back it up with the project.

Projects made in the Hub are ordinary Art Studio projects.

## Going back

- **Use Art Studio without the Hub:** double-click `scripts\Start_Art_Studio.bat`.
- **Go back to the version before the Hub:** run `git checkout checkpoint/before-hub`. It opens the same projects and ignores the new files. Results made with a LoRA can be seen there, but not made again. To return, run `git checkout main`.
- **Remove every trace of the Hub:** delete `runtime\hub` and each project's `hub.json`. No artwork depends on them.

## If a record is damaged

| File | What happens |
|---|---|
| `runtime\hub\projects.json` | It's kept under another name and the list starts empty. Add your projects again |
| `hub.json` | It's kept under another name and a new one is made, with the same ID if the project is still on the list |
| `library\assets.sqlite` | It's kept under another name and a new one is made from your photos and results. Tags and captions stay in the old file |
| `project.json` | The Hub shows the problem and changes nothing |

Files written by a newer version are never changed.
