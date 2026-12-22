# Test report, 21 December 2026

**17 of 20 acceptance tests passed. The three that need real AI output (A17, A18, A19) were not run**, because no NVIDIA card or SDXL model was available.

## Update, 22 December 2026

- SDXL has now made a painting through the app on a Windows PC with an NVIDIA card. The connection worked, but the picture had lost the subject of the photo. The AI defaults were changed in response, **and the new ones have not been tried with SDXL yet**.
- The painting filter was replaced by the brushstroke painter, with new tests for every slider, every look, the live preview, photo descriptions and the three-strength comparison.
- The table below describes the first version.

## Where tests ran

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
