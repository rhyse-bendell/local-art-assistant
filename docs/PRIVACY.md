# Privacy

- **Photos stay on your computer.** The app only makes network connections to `127.0.0.1`, which is your own PC. The code refuses any other address and ignores proxy settings.
- **The Hub makes no network connections** and opens no websites.
- **No telemetry, accounts or update checks.**
- **Setup is the only part that uses the internet.** It contacts pypi.org, and, if you agree, github.com, huggingface.co and winget. It sends no photos or project details. The license button in Settings opens your web browser.
- **The AI engine runs locally.** The app starts ComfyUI in offline mode, reachable only from this PC, with add-on nodes turned off. Temporary copies of your photos are deleted from its folders after each job.
- **Your own ComfyUI is different.** If you connect one that you started yourself, its add-ons and settings decide what happens to pictures sent to it, and it may keep copies.

## Things to know

- **Projects are not encrypted.** Anyone who can use your Windows account can open them.
- **OneDrive uploads files.** If your projects folder is inside OneDrive, Dropbox, Google Drive or iCloud, that service will upload it. The app warns you. The default folder is `Documents` in your user folder, not the OneDrive version of Documents.
- **Copies in `sources` keep their original details**, which may include where a photo was taken. Results and exports don't carry them.
- **Exported file names include the photo's name.** Rename them before sharing if that matters.
- **Nothing is deleted for you.** To erase a project, delete its folder. Recent project paths are kept in `runtime\settings.json` and `runtime\hub\projects.json`.
