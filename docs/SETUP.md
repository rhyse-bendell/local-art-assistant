# Setup

## What you need

| | Classical styles | AI styles (optional) |
|---|---|---|
| Computer | 64-bit Windows 11 | The same |
| Graphics | Anything | NVIDIA. 12 GB of memory is comfortable, 8 GB may work at 768 px |
| Free disk space | 3 GB, plus your projects | About 33 GB |
| Downloads | About 550 MB | About 16 to 21 GB |
| Internet | During setup only | During setup only |

## Install

Double-click `scripts\Start_Art_Lab.bat`. The first time, it shows everything it will install, with sizes, sources and licenses, and asks **one question**:

- **Y** installs all of it and accepts the licenses.
- **B** installs only the basics: the app and the subject finder.
- **N** cancels. Nothing is downloaded.

After that it runs on its own, tests the result and opens the app. If an optional part fails, it tells you and waits for a key.

With a suitable NVIDIA card, the list includes the AI styles and the trainer. That is about 24 GB of downloads and needs 47 GB of free space during setup, or 19 GB and 41 GB with less than 11 GB of graphics memory. Parts that your computer can't use are left out, and setup says why.

Run `scripts\Setup_Art_Lab.bat` again at any time to repair the app or add what's missing. It only asks if there is something new to install.

Setup will:

1. Check Windows, disk space and your graphics card.
2. Find Python 3.12. If it's missing, it offers to install it with winget, or shows the official address.
3. Create `.venv` in this folder and install the packages listed in `requirements-lock.txt`. Each one is checked against a known hash.
4. Download the subject finder for stencils into `runtime\models\subject`.
5. Install the optional parts you agreed to.
6. Test the classical styles and the subject finder on sample photos and save the result in `runtime\health.json`.

To choose where projects are saved, use the app's Settings, or run:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\Setup_Art_Lab.ps1 -ProjectsRoot "D:\Art"
```

## The subject finder

Two small models find the subject of a photo. They run on any processor and are part of the basics:

| Download | Size | From | License |
|---|---|---|---|
| IS-Net general use | 179 MB | github.com/danielgatis/rembg | [Apache-2.0](https://github.com/xuebinqin/DIS) |
| U²-Net human segmentation | 176 MB | github.com/danielgatis/rembg | [Apache-2.0](https://github.com/xuebinqin/U-2-Net/blob/master/LICENSE) |

Without them, you can still use the whole picture or paint a mask yourself.

## The AI styles

These come with **Y** if you have an NVIDIA card with at least 8 GB of memory:

| Download | Size | From | License |
|---|---|---|---|
| ComfyUI 0.49.0 portable | 2.0 GB | github.com/Comfy-Org/ComfyUI | GPL-3.0 |
| `sd_xl_base_1.0.safetensors` | 6.94 GB | huggingface.co/stabilityai | [CreativeML Open RAIL++-M](https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0/blob/main/LICENSE.md) |
| Qwen3-VL 8B, looks at a photo (cards with 11 GB or more) | 10.6 GB | huggingface.co/Comfy-Org | [Apache-2.0](https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct) |
| Qwen3-VL 4B, the same for smaller cards | 5.24 GB | huggingface.co/Comfy-Org | [Apache-2.0](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct) |
| SAM 3.1, cuts things out | 1.75 GB | huggingface.co/Comfy-Org | [SAM License](https://github.com/facebookresearch/sam3/blob/main/LICENSE) |

- The SAM License allows personal and commercial use. It forbids military, weapons, nuclear and espionage uses, use against trade controls, and reverse engineering. If you pass the model on, its license goes with it.
- Setup reconnects when a download breaks off, and continues where it stopped. Files are only used if their checksum matches.
- Cards older than the GTX 16 series get ComfyUI's CUDA 12.6 build automatically.
- Unpacking uses 7-Zip's small standalone program, version 26.05 (LGPL-2.1-or-later). Nothing is installed for it.
- Setup never changes your NVIDIA driver. If the engine won't start, update the driver from [nvidia.com](https://www.nvidia.com/Download/index.aspx).
- Setup finishes by making two real test pictures. If they succeed, the AI styles work on your PC.

Already have ComfyUI? Point to it in **Settings > AI Backend**, or run setup with `-ComfyDir "C:\path\to\ComfyUI_windows_portable"`.

## The trainer for Training Studio (optional)

You only need this to train your own LoRAs. It comes with **Y** in the normal setup, on a GTX 16 or RTX 20 series card or newer. If you already have the AI styles, `scripts\Setup_Training_Studio.bat` adds just the trainer, also with one question:

| Download | From | License |
|---|---|---|
| sd-scripts 0.13.1, the trainer | github.com/kohya-ss/sd-scripts | Apache-2.0 |
| PyTorch 2.16.0 for CUDA 13.2 | download.pytorch.org | BSD-3-Clause |
| NVIDIA CUDA and cuDNN libraries | pypi.org | NVIDIA's own licenses |
| Other Python packages | pypi.org | Listed in `config/trainer-requirements-lock.txt` |

The download is about 2.4 GB. Every file is checked against a fixed checksum. The trainer gets its own folder, `runtime\trainer`, so it can't disturb the app or ComfyUI. Delete that folder to remove it.

## Check an installation

```powershell
powershell -ExecutionPolicy Bypass -File scripts\Validate_Install.ps1        # quick
powershell -ExecutionPolicy Bypass -File scripts\Validate_Install.ps1 -AI    # also makes two AI pictures
```

Exit codes: 0 all good, 1 a required part failed, 2 only the AI part failed.

## Remove it

Delete this folder. Your projects are stored separately, in `Documents\FaerieArtLab\Projects` unless you changed that.
