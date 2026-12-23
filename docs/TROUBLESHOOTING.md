# Troubleshooting

Run `scripts\Setup_Art_Lab.bat` again first. It repairs most problems and never touches your projects. Logs are in `runtime\logs`, and each result has its own log under **View Log**.

| What you see | What to do |
|---|---|
| Windows says it protected your PC | Choose **More info**, then **Run anyway**. The scripts aren't signed. |
| Python 3.12 was not found | Let setup install it, or get 3.12 (64-bit) from python.org. Then run setup again. |
| Another OpenCV package conflicts | Delete the `.venv` folder and run setup again. |
| The window doesn't appear | Look in `runtime\logs`: `hub.log` for the Hub, `app.log` for Art Studio, `library.log` for the Library, `training.log` for Training Studio. |
| The Hub won't start | Use `scripts\Start_Art_Studio.bat` to open Art Studio without it. |
| "Faerie Art Lab is already open" | Look for the Hub or Art Studio on the taskbar. |
| A photo wasn't added | The message gives the reason. For HEIC photos from an iPhone, save them as JPG first. |
| The subject finder isn't installed | Close the app and run `scripts\Setup_Art_Lab.bat`. Until then, use **Whole image** or paint a mask. |
| *Pick What Matters* says a model isn't installed | Close the app and run `scripts\Setup_Art_Lab.bat`. It needs an NVIDIA card with 8 GB, and says so if there isn't enough free space. |
| The AI didn't list what I want, or it says *Not found* | Click the thing in the photo, or try simpler words: *dog* instead of *my old beagle*. |
| Part of the subject is missing, or background is included | Choose **See and Edit Mask** and paint it in or out. See-through things such as wings are often missed. |
| The stencil is mostly black | Lower **Shadows**, move **Black and white** to the left, or use **Join with bridges**. |
| A result is gone from the list | Tick **Show archived and superseded** under **Results**. |
| Tiny pieces tear when cutting | Raise **Smallest detail**, make the stencil wider, set **Cut safety** to Strong, or use the preset for small stencils. |
| Wrong size in Design Space | See the size check in the [user guide](USER_GUIDE.md#check-it-in-cricut-design-space). |
| "This project is already open" | Close the other window. If the app crashed, just try again. |
| A result says **Interrupted** | The app closed before it finished. Process the photo again. |

## AI styles

| What you see | What to do |
|---|---|
| AI engine not configured | Run setup and answer **Y** to the AI question, or choose a folder in **Settings > AI Backend**. |
| Port 8188 is in use by another program | Close that program, or choose another port in Settings. |
| The AI model isn't installed | Run setup again. |
| The engine stopped while starting | Open `runtime\logs\comfyui.log`. An old NVIDIA driver is the usual cause. |
| The graphics card ran out of memory | Use 768 px, close games and browsers, or turn on **Low-memory mode**. |
| Model download stops with code 22 or 403 | Open the address shown in a browser, download the file, put it in the folder shown, and run setup again. |
| Unpacking fails | Move this folder to a short path such as `C:\FaerieArtLab`. |

## Training and LoRAs

| What you see | What to do |
|---|---|
| The trainer isn't installed | Close the app and run `scripts\Setup_Training_Studio.bat`. The other tabs work without it. |
| The trainer can't find an NVIDIA graphics card | Update the NVIDIA driver, then run that setup again. |
| Training ran out of graphics memory | Close games and browsers. Then choose 768 px under **Advanced**. |
| Training failed for another reason | The message names the `train.log` with the details. |
| "This ComfyUI was started outside Faerie Art Lab" | Close your own ComfyUI, so the app can start its own. Or set the LoRA to **None**. |
| A LoRA says "not found" | It was removed from the Model Library. Choose another one, or **None**. |
| The LoRA has little effect | Raise its strength, or choose a later step under **Evaluate**. |
| Results copy the training photos | Lower the strength, or choose an earlier step. |

To check the whole path, run `.venv\Scripts\python.exe -m training_studio.selftest` in this folder.
