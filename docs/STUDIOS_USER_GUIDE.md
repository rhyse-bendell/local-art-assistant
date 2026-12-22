# Project Library and Training Studio

Open both from the Hub. They use the same project as Art Studio, and **Return to Hub** brings you back.

## Project Library

The Library shows every photo and result in the project. Choose one to see what it was made from, and with which settings, prompt, seed and LoRA.

- **Add Photos** and **Add Folder** list photos without copying them. There's no limit of 100 here.
- **Send to Art Studio** copies the chosen photos into the project, so you can make stencils and paintings from them.
- **Show Related** shows the photo behind a result, or the results made from a photo.
- **Locate** points to a photo that you moved.
- **Remove from Library** only takes a photo off the list. The file stays, but its tags and captions go.

## Training Studio

A LoRA is a small file that teaches the AI a subject or a style. Work through the tabs from left to right. **Only the Train tab needs an NVIDIA card.**

### 1. Photo Library

Add photos. 15 to 40 good ones work better than hundreds of similar ones. Vary the angle, light, clothes and background.

### 2. Tag & Caption

1. Select one or more photos. **Select All** or Ctrl+A selects everything shown.
2. Tick the tags that fit. **Add My Own Tag** makes new ones. **Undo** takes back your last changes.
3. Choose **Draft From Tags**, or type a caption yourself.
4. Read the captions and choose **Approve**. Only approved captions are used.

Describe what changes from photo to photo, such as clothes, place and light. Leave out what should become part of the subject. Private notes are never used for training.

### 3. Dataset

1. Choose **New Dataset** and give it a trigger word. This is a made-up word that calls up the subject later, such as `faer1_subject`.
2. Mark photos **Train**. Mark two or three as **Holdout**: the training never sees them, so they're a fair comparison.
3. Choose **Show Similar and Blurry Photos** and exclude the ones you don't need.
4. Choose **Make Dataset Version**. It copies the pictures, without location or camera details, into a numbered folder that never changes. Later changes go into a new version.

### 4. Train

If you answered **Y** in setup, the trainer is ready. Otherwise close the app and double-click `scripts\Setup_Training_Studio.bat`. It shows the download size, source and licenses, and asks once. It needs the AI engine and SDXL model from the normal setup.

Then choose a name and **Start Training**. The suggested settings are a sensible start.

- Training can take from half an hour to several hours. Keep the window open: training stops when it closes.
- **Stop and Save** lets you go on later with **Continue This Run**.
- If something else is using the graphics card, you're asked first.

### 5. Evaluate

You see the same pictures at each stage of training, next to the holdout photo. Look for the earliest stage that shows the subject well. Choose **Use This One** to add it to the Model Library.

### 6. Model Library

The LoRAs of this project. You can add a file you already have, share a LoRA with your other projects on this PC, or remove it.

## Use a LoRA in Art Studio

1. Choose **AI (local)** as the method.
2. Under **AI**, choose the LoRA. **None** works exactly as before.
3. Start with a strength of 0.8. Lower it if the result looks stiff or too much like the training photos.

The trigger word is added for you. Only SDXL LoRAs can be used. A LoRA made for another kind of model is refused before any work starts.
