# Troubleshooting

Run `scripts\Setup_Art_Lab.bat` again first. It repairs most problems and never touches your projects. Logs are in `runtime\logs`, and each result has its own log under **View Log**.

| What you see | What to do |
|---|---|
| Windows says it protected your PC | Choose **More info**, then **Run anyway**. The scripts aren't signed. |
| Python 3.12 was not found | Let setup install it, or get 3.12 (64-bit) from python.org. Then run setup again. |
| Another OpenCV package conflicts | Delete the `.venv` folder and run setup again. |
| The window doesn't appear | Look in `runtime\logs`: `hub.log` for the Hub, `app.log` for Art Studio, `library.log` for the Library. |
| The Hub won't start | Use `scripts\Start_Art_Studio.bat` to open Art Studio without it. |
| "Faerie Art Lab is already open" | Look for the Hub or Art Studio on the taskbar. |
| A photo wasn't added | The message gives the reason. For HEIC photos from an iPhone, save them as JPG first. |
| The stencil is mostly black | Use **Join with bridges**, less detail, or a photo with a lighter background. |
| Tiny pieces tear when cutting | Raise **Smallest detail**, make the stencil wider, or choose **Simplified**. |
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
