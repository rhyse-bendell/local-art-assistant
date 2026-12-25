# Test report, 25 December 2026

## Version 0.9.0: simple pencil sketches

| What | Result |
|---|---|
| Classical sketches of a portrait, a group of three, a cat, food, plants and a drawn fairy, in up to seven looks | Looked at by eye: clean lines, clear faces, little clutter. A busy background still adds some loose lines, unless it is removed |
| Ten variations of one portrait | Clearly different, and the same man in all ten |
| AI sketches with the real SDXL at 768 px, a portrait and a group | Faithful to the lines. With *Keep faces true*, on by default, all three faces in the group kept their likeness. Without it they lost it |
| Repeatable, every slider has an effect, lines follow a known shape, texture is left out, only the subject, panel, AI steps with a stand-in | Automated |

**Not tested:** real photos taken by a user, and speed on a real NVIDIA card.

## Version 0.8.0: variations

| What | Result |
|---|---|
| Batches of ten: charcoal on three photos, oil on two (made-up people) | Looked at by eye: clearly different papers, strokes and colors. Faces lose detail in broad-brush and quick looks |
| Eight detailed stencils of one dark portrait | Differ less than charcoal and oil. *Very different* therefore mixes the three kinds of stencil |
| Five AI variations of one portrait with the real SDXL at 768 px, without separate face drawing | Clearly different, and the same man in all five |
| Saved settings make the same picture again, for each style and method | Automated. ComfyUI is a stand-in here, so identical AI pictures on a real card are not proven |
| Folder, button, loading settings, bad files, canceling, deleting, older results | Automated |

**Not tested:** a large AI batch on a real NVIDIA card.

## Version 0.7.0: faces

All pictures were made with the real models, SDXL and FLUX.2 klein 4B, on a test machine **without** a graphics card. Every person in them is made up. Pictures were judged by eye. "Likeness" is a face recognition score used only for testing: 1 is the same picture, and it isn't proof that nobody is recognizable.

| What | Result |
|---|---|
| AI charcoal as before, one woman in costume, seed 77 | Reproduced the problem: the smile became a blank stare, and the staff and earring were lost |
| The same with a structure guide (ControlNet) | Staff and earring better, face still wrong. Not included |
| The same with High Fidelity, through the app | Smile, eyes, hair, earring and costume match the photo. The face has the drawing's grain |
| Creative Interpretation, same seed | A freer drawing of a different-looking woman. The leaf on the dress is gone |
| AI charcoal of a turned head in hard side light, final version in one go | Likeness, gaze, stubble and light match the photo |
| AI oil painting of three people, through the app | All three recognizable. Without face keeping, their faces were distorted |
| Morph, three photos | Natural at normal strengths, background stays straight |
| Made-up face, two women looking at the camera | Different person, same smile, light, hair and earrings, no visible seam. Likeness to the original 0.45 to 0.52 |
| Made-up face, man in hard side light with his head turned 38 degrees | Convincing, but he still resembles the original (0.66 and 0.67) and looks in another direction. With a description of the new person: 0.58. The app now warns |
| A kept person in a second photo | Freckles and eye color come back. Likeness 0.62 and 0.61, against 0.46 and 0.48 for new people in the same place. One person and one photo were tried |
| Finding, choosing, masks, versions, deleting, export, a missing version, the window | Automated, on Linux and Windows. ComfyUI is a stand-in in these tests |
| Setup on a clean Windows machine | One question. Small stand-in files took the place of the large models |

**Not tested:** speed and memory on a real NVIDIA card, real people's photos in the AI steps, LoRAs together with face keeping, strong profiles, and covered faces. For the costume and the group, the last tuning of grain and brushstrokes was applied to the saved AI pictures.

## Version 0.6.0: charcoal sketches

| What | Result |
|---|---|
| All eight looks on one photo, and the classic look on four more pictures | Looked at by eye: visible strokes and grain, and the face stays recognizable. Small faces in busy photos lose detail |
| Every slider changes the drawing, hidden ones don't | Automated |
| Only the subject, transparent copy, live preview, reuse of settings | Automated, and one result looked at by eye |
| The AI version | Automated with a stand-in for ComfyUI only. **How a real SDXL charcoal drawing looks is not tested** |

## Version 0.5.0: pick what matters in a photo

**It works from end to end with the real models, on two pictures so far.** They ran in the real ComfyUI 0.49.0, on a computer without a graphics card.

| What | Result |
|---|---|
| A photo of a person before mountains | The 4B model listed woman, cap, sunglasses, backpack and mountain. SAM 3.1 cut out each one cleanly. The backpack was called surroundings, which left holes in the person. Things that lie mostly within a picked person are now picked with them, and a second run confirmed it |
| Clicking in the photo with the real SAM 3.1 | Three of four clicks cut out what was there. In the fourth, a dark corner, nothing was found, and the app says so |
| A game character in front of leaves | Girl and staff were listed, ticked and cut out cleanly, including loose hair. Line art, a stencil and both kinds of painting were made from the cut-out and looked at by eye |
| The app's side: list, ticks, clicks, own words, batches, cancel, missing models, painting backgrounds | Automated, with a stand-in for the two models |
| Setup | On a clean Windows machine, one Y installed everything. Small files stood in for the large models |

**Not tested:**

- Speed and memory use on a real graphics card.
- The larger 8B model that cards with 11 GB or more get. It uses the same steps as the 4B model, and its checksum matches the one that Hugging Face gives.
- AI paintings (SDXL) with the background softened or removed. Only the steps around SDXL were tested.

## Version 0.4.0: better stencils and managed results

**All automated tests pass, and each of the 18 acceptance criteria could be shown.** Still open: how good AI stencils look with the real SDXL model, and a real cut on a Cricut.

The suite has 264 tests. Two need a real SDXL model and were not run. The other 262 passed on Linux and on Windows Server 2025, with the real subject models. On Windows, a first start on a clean machine also installed everything with a single Y.

| # | Criterion | Result | Evidence |
|---|---|---|---|
| 1 | Recognizable silhouette against dense leaves | Passed | Automated on a drawn scene with a known outline: over 96% overlap. Looked at by eye, also on three pictures |
| 2 | Staff and wings kept through mask correction | Passed | Automated, through the real mask window |
| 3 | Background is really removed | Passed | Automated: no marks outside the mask |
| 4 | Three modes differ | Passed | Automated, and by eye |
| 5 | Controls visibly change the result | Passed | Automated: every control that is shown, in all three modes |
| 6 | Small stencils stay cut-safe | Passed | Automated for every cut-safe preset, 63 to 76 mm wide |
| 7 | True vector files, right size and shape | Passed | Automated, and drawn again by Chromium: exact width, one connected sheet, over 99% the same as the picture |
| 8 | Paintings still work | **Partly** | Automated. AI painting only with a stand-in server; its code is unchanged |
| 9 | Normal saving keeps everything | Passed | Automated: earlier files are identical |
| 10 | Replacing needs a valid target | Passed | Automated |
| 11 | A failed or canceled replacement changes nothing | Passed | Automated, also for a crash and a full disk |
| 12 | Superseded results can be restored | Passed | Automated |
| 13 | Name, note, archive, restore, inspect | Passed | Automated, through the real window |
| 14 | Previews don't enter the history | Passed | Automated |
| 15 | Settings and prompts survive a restart | Passed | Automated |
| 16 | Batches never mix up targets | Passed | Automated: two photos with both methods |
| 17 | Older projects load | Passed | Automated: opening one changes no file |
| 18 | Earlier tests still pass | Passed | Three expectations were changed on purpose: a list position, the AI's default change amount, and a bridge width that is now its own setting |

**Pictures looked at by eye:** the drawn scene, two photos of people, and a screenshot of a game character in front of leaves. The result was compared with version 0.3.1. The subject was recognizable in all of them. The old version showed mostly background. **Weak spot:** a close-up that fills the frame, with patterned fur, is still hard to read as a detailed stencil. See the cat in [samples](samples/README.md).

![The drawn test scene as silhouette, detailed stencil, line art and woodcut](images/stencil_modes.png)

**The subject finder:** the real models found the whole figure and most of the staff in the drawn scene, but only two of the four see-through wings. This is why the mask editor matters.

**AI stencils:** the full job ran in the real ComfyUI 0.49.0 with a model that has SDXL's structure but random content. The result was noise, as expected, and it stayed inside the subject's mask. **This says nothing about how good real AI stencils look.**

### Prove the rest on your PC

1. Process the fairy photo with the subject found automatically. Paint in the wings if they are missing.
2. Make an AI stencil of the same photo and compare the two.
3. Cut the three samples described in the [Art Studio guide](USER_GUIDE.md#check-it-in-cricut-design-space).

## Version 0.3.0: Project Library, Training Studio and LoRAs, 22 December 2026

**Everything passed that can be tested without an NVIDIA card. Training a real SDXL LoRA, and how good its pictures are, is not proven yet.** The suite now has 192 tests. All of them passed on Linux and on Windows Server 2025.

What "tested" means in this table:

- **Automated:** the shipped code and windows, driven by a script. Where a trainer or AI engine is needed, a small stand-in program takes its place. That proves the app's side only.
- **Real process:** the shipped program started on its own and was used through its window.
- **Real engines:** sd-scripts 0.13.1 and ComfyUI 0.49.0, both unmodified, on a processor with no network. The model had SDXL's structure but random content, so the pictures were noise.

| ID | Test | Result | Evidence |
|---|---|---|---|
| L01 | 1,000 photos stay responsive | Passed | Automated |
| L02 | Scan twice, no duplicates | Passed | Automated |
| L03 | Moved photo is reported | Passed | Automated |
| L04 | Where results came from | Passed | Automated. Missing details are shown as unknown |
| L05 | Projects don't mix | Passed | Automated |
| L06 | Send to Art Studio, limit of 100 | Passed | Automated, and real process |
| T01 | Import a large folder | Passed | Automated |
| T02 | Tag many photos, undo | Passed | Automated |
| T03 | Train, holdout and exclude are kept | Passed | Automated, and real process |
| T04 | Pictures with matching captions | Passed | Automated |
| T05 | Dataset versions never change | Passed | Automated |
| T06 | No trainer installed | Passed | Automated |
| M01 | No LoRA: nothing changes | Passed | Automated: the job sent to the engine is identical |
| M02 | LoRA is used and recorded | **Partly** | Automated, and real engines: the picture changed with the LoRA. Not tried with real SDXL |
| M03 | Wrong kind of LoRA is refused | Passed | Automated |
| M04 | Real training | **Partly** | Real engines: finished with a log, checkpoints and a LoRA. Not tried on a graphics card or with real SDXL |
| M05 | Stop, continue, busy graphics card | **Partly** | Automated with the stand-in trainer. Not tried on a graphics card |
| M06 | Chosen LoRA appears in Art Studio | Passed | Automated, and real engines |

The trainer setup script also ran for real on Windows Server 2025, downloads included. The installed trainer started and accepted every option the app uses. That machine had no graphics card, so nothing was trained there, and the graphics card check was switched off.

**Not tested:** training speed, memory use on any graphics card, how good a LoRA gets, the 8-bit optimizer while training, and training for hours.

### Prove the rest on your PC

1. Run `scripts\Setup_Training_Studio.bat`. It ends with a short real training on your graphics card, and pictures with and without the result. This settles M02 and M04.
2. Follow the [Training Studio guide](STUDIOS_USER_GUIDE.md#training-studio) with 15 to 40 photos.
3. During training, choose **Stop and Save**, then **Continue This Run**. This settles M05.

## Version 0.2.0: the Hub, 22 December 2026

**All 12 Hub acceptance tests passed on Windows Server 2025, without a graphics card or AI.** The suite now has 147 tests: the 116 from before, unchanged, and 31 new ones.

"Real" means the shipped Hub or Art Studio ran as its own process. In the automated tests, a script presses Art Studio's buttons and answers its message boxes. In the walkthrough, Windows' accessibility interface presses the buttons in the real windows, starting from `Start_Art_Lab.bat`.

| ID | Test | Result | Evidence |
|---|---|---|---|
| H01 | Normal launch shows the Hub | Passed | Real process, and the walkthrough |
| H02 | First run without projects | Passed | Hub window test |
| H03 | New project | Passed | Registry test: the editor's own code opens it |
| H04 | Register an old project | Passed | Every file's contents and time are unchanged, using a project made by the version before the Hub |
| H05 | Open Faerie and make a stencil | Passed | Real process, and the walkthrough |
| H06 | Return to Hub, project released | Passed | Real process, and the walkthrough |
| H07 | Switch to Ironwood | Passed | Real process, and the walkthrough |
| H08 | Restart, and a missing folder | Passed | Restart: walkthrough. Missing folder: window test |
| H09 | Leave while work is running | Passed | Real process: No keeps working, Yes cancels and keeps finished results |
| H10 | Art Studio stops unexpectedly | Passed | Real process, and a forced stop in the walkthrough |
| H11 | No AI, offline | Passed | Windows had no AI. Offline: the Hub tests on Linux with the network removed |
| H12 | Nothing else broke | Passed | All 116 earlier tests, and `python -m app <folder>` as a real process |

**Not tested:** a real Windows 11 PC, high-DPI screens, more than one monitor, keyboard-only use, very slow or network drives, and returning to the Hub while a real AI job runs. The AI and Cricut limits below still apply.

### Check it yourself

1. Start with `scripts\Start_Art_Lab.bat`. The Hub should appear.
2. Add your existing projects and compare their photo and result counts.
3. Open one in Art Studio. Check your old results, make a stencil and a painting, and export one.
4. Choose **Return to Hub**, switch to another project and open Art Studio. Only that project's work should show.
5. Return, close the Hub and start again. The second project should still be selected.
6. Start an AI job and choose **Return to Hub**. Try both answers.

## Update for version 0.1.0, 22 December 2026

- SDXL has now made a painting through the app on a Windows PC with an NVIDIA card. The connection worked, but the picture had lost the subject of the photo. The AI defaults were changed in response, **and the new ones have not been tried with SDXL yet**.
- The painting filter was replaced by the brushstroke painter, with new tests for every slider, every look, the live preview, photo descriptions and the three-strength comparison.
- The table below describes the first version.

## Version 0.1.0, 21 December 2026

**17 of 20 acceptance tests passed. The three that need real AI output (A17, A18, A19) were not run**, because no NVIDIA card or SDXL model was available.

### Where tests ran

| | Machine | What ran |
|---|---|---|
| **Windows** | GitHub's Windows Server 2025 (build 26100, the Windows 11 24H2 generation), Python 3.12.10, 16 GB, no NVIDIA card | Setup twice with Windows PowerShell 5.1, 87 automated tests, `Validate_Install.ps1`, and the real launcher opening and closing the window |
| **Linux** | 4 threads, 16 GB, no graphics card | The same 87 tests, the full app with all network access removed, and the AI connection against a real ComfyUI 0.49.0 |

Nothing has run on an actual Windows 11 PC, with a real person at the controls, or in Cricut Design Space.

## Results

| ID | Test | Result | Evidence |
|---|---|---|---|
| A01 | Clean setup, CPU only | Passed | Setup on a clean Windows machine; the launcher opened the window without ComfyUI |
| A02 | Import | Passed | `test_a02…`, and 21 photos dropped on the window in `test_full_session_and_reopen`. The drop is simulated |
| A03 | 100-photo cap | Passed | `test_a03…` |
| A04 | Classical stencil | Passed | `test_a04…`: two photos at three detail levels |
| A05 | Island safety | Passed | `test_a05…`, plus 12 random patterns, in both modes |
| A06 | SVG integrity | Passed | `test_a06…`: drawn by Qt's separate SVG engine, over 97% match, no islands |
| A07 | Physical size | Passed | `test_a07…`, `test_a13…`: 76.2 mm, matching viewBox, PNG prints 3 inches wide |
| A08 | Classical painting | Passed | `test_a08…`: repeat runs are pixel-identical |
| A09 | Both styles, batch of 5 | Passed | `test_a09…`: ten separate results |
| A10 | Responsiveness | Passed | `test_a10…`: no freeze reached 0.5 s while 8 jobs ran and photos were being switched |
| A11 | Rerun keeps old results | Passed | `test_a11…` |
| A12 | Reopen | Passed | `test_a12…`, `test_full_session_and_reopen` |
| A13 | Artifacts and export | Passed | `test_a13…`. The Explorer buttons were not clicked in a test |
| A14 | Error isolation | Passed | `test_a14…` |
| A15 | Cancel | Passed | `test_a15…`, `test_cancel_button` |
| A16 | Local privacy | Passed for classical | `test_a16…`, and a full session on Linux with no network. Offline AI jobs also ran there, with the stand-in model below |
| A17* | Real AI painting | **Not run: GPU/model unavailable** | |
| A18* | Real AI stencil | **Not run: GPU/model unavailable** | |
| A19* | Classical and AI side by side | **Not run: GPU/model unavailable** | The layout and order were checked with a fake server and the stand-in model |
| A20* | AI failure handling | Passed | A real ComfyUI process was killed mid-job on Linux: the AI job failed with a message and the classical job finished |

\* Depends on the AI engine.

## What the stand-in model proves

A file of random numbers in the shape of an older Stable Diffusion 1.5 model was loaded into a real ComfyUI server running on the processor. Upload, prompt, progress, download, cancel, rejected prompts, cleanup and shutdown all worked through the app. The pictures were noise. **This tests the plumbing only. It says nothing about SDXL quality, speed or memory use.**

## Installed for these tests

- Python packages pinned in `requirements-lock.txt`, from pypi.org.
- ComfyUI 0.49.0 source (GPL-3.0). Both Windows portable archives were downloaded and their checksums recorded in `config/model_manifest.json`. The GTX 10 archive was unpacked through the setup script on Linux. Neither was started on Windows.
- SDXL Base 1.0 was **not** downloaded: huggingface.co is blocked on the build machine. Its checksum was copied from the model's web page.

## Still to do on your PC

1. Double-click `scripts\Start_Art_Lab.bat`, then run setup.
2. Follow the [first stencil steps](USER_GUIDE.md#make-your-first-stencil) and the [Design Space check](USER_GUIDE.md#check-it-in-cricut-design-space).
3. With an NVIDIA card, let setup install the AI styles. It finishes by running A17 and A18 for real. `scripts\Run_Tests.bat --ai` repeats them.
4. Choose **Both** on one photo to complete A19.

## Known limits, most important first

1. The AI defaults are still being tuned. AI pictures may stray from the photo.
2. Dark or busy backgrounds make heavy stencils. There is no subject selection yet.
3. Bridges take the shortest path, which isn't always the prettiest.
4. Paintings are at most 2000 px on the long side.
5. There is no way to remove a single photo or result inside the app.
