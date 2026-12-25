# Changes

## 0.9.0, 25 December 2026: simple pencil sketches

Just run `git pull`. Setup doesn't need to run again.

- **New style, Simple Pencil Sketch:** clean, smooth lines along the edges that matter, without the clutter of every detail. Seven looks from minimal to loose, 13 sliders, five pencil colors, and a live preview.
- **Faces are drawn from close up**, so eyes and mouths stay clear even in a group photo.
- **Shading is optional** and off at first.
- Works with everything else: only the subject, the AI version, variations, and settings saved in the picture.

## 0.8.0, 25 December 2026: variations

Just run `git pull`. Setup doesn't need to run again.

- **Make Variations:** 2 to 50 versions of a photo with different settings, classical, AI or both. You choose how different.
- **Open Folder:** all pictures of a batch lie side by side in one folder, to click through.
- **Settings travel with the picture**, inside the PNG and in a small file beside it. *Load Settings from Picture* puts them back in the panel.
- **Colors** for oil paintings: golden evening, blue hour, muted, vivid, autumn, rose dusk and earth tones.

## 0.7.0, 25 December 2026: faces

**After updating, run `scripts\Setup_Art_Lab.bat` once** if you want made-up faces. It adds local AI models, about 8 GB, and asks first. Everything else works after `git pull` alone.

- **AI charcoal and paintings keep faces.** Each face is drawn again at full size in the style of the picture. *Keep faces true* sets how closely.
- **High Fidelity or Creative Interpretation** for AI artwork, with a warning when the change amount gets risky for people.
- **Face & Identity**, a new section in the panel: keep faces, reshape one (Creative Morph), or replace one with a made-up person (Synthetic Replacement).
- **Several versions per photo**, side by side with the original. Any style can use any version, and nothing is overwritten.
- **Made-up people** can be kept under a name and used in other photos.
- **Delete All Face Data** removes changed photos, portraits and outlines.
- **Export** can leave the photo's name out of file names.

## 0.6.0, 24 December 2026: charcoal sketches

Just run `git pull`. Setup doesn't need to run again.

- **New style, Charcoal Sketch**, with eight ready-made looks, five papers, four charcoal colors, 19 sliders and a live preview.
- **Just the subject:** keep, soften or remove the background, and use Pick What Matters, as for paintings. Removing also saves a transparent copy.
- **AI version:** the local AI redraws your charcoal drawing. The result always gets the paper and charcoal color you chose.
- **Fixed:** some phone photos (JPGs with a second picture inside) were refused.

## 0.5.0, 23 December 2026: pick what matters in a photo

**After updating, run `scripts\Setup_Art_Lab.bat` once.** It adds two local AI models, 7 or 12 GB depending on your card, and asks first.

- **Pick What Matters:** a local AI looks at the photo and lists what is in it, with the subject ticked. Change the ticks, click things in the photo, or type what you want.
- **Exact cut-outs** of just those people and objects, for line art, stencils and paintings. You can still correct the edge by hand.
- **Paintings** can keep, soften or remove the background. Removing also saves a transparent copy.
- **Batches:** the AI picks the subject by itself in photos you haven't looked at.
- The AI's description fills in *What's in this photo?* if you left it empty.

## 0.4.0, 22 December 2026: better stencils, and results you can manage

**After updating, run `scripts\Setup_Art_Lab.bat` once.** It adds the subject finder, about 350 MB, and asks first.

- **The subject is found on your PC** and the background is left out. You can correct the mask by hand, and it's kept with the project.
- **Three kinds of output:** silhouette, detailed stencil and line art, each drawn in its own way, with eight presets.
- **New settings**, with sizes in millimeters: shadows, inside detail, line thickness and style, bridges, narrowest opening and more. The panel only shows settings that have an effect.
- **Line art stays line art.** It can be turned into a cut-safe stencil afterwards, as a separate result.
- **AI stencils** start from the drawing and may only change the subject.
- **Results tab:** names, notes, versions, compare, reuse, archive, restore and delete.
- **Saving:** always create new, replace a result you choose, or ask every time. A replaced result is kept and can be restored.
- **Setup** continues by itself when a download breaks off.
- **Fixed:** opening another project while one was open could cause an error in the window.

Older projects open unchanged. Their settings load as whole-image stencils, which will look better than before but not identical.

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
