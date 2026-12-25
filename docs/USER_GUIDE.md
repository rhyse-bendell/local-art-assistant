# Art Studio guide

Art Studio opens from the [Hub](HUB_USER_GUIDE.md). Choose **Return to Hub** when you're done.

## Make your first stencil

1. In the Hub, choose **New**, name the project, choose **Create**, then **Open Art Studio**.
2. Drop photos onto the list on the left (JPG, PNG or WEBP, up to 100 per project). The app copies them and never changes your originals.
3. Tick the photos to process. With none ticked, the app processes the photo on screen.
4. On the right, choose **Cricut Stencil / Line Art** and set **Finished width**.
5. Press the **Process** button on the right.
6. Choose **Export Selected** and keep **SVG** ticked.

The app guesses the main subject and leaves the background out. To decide yourself what is kept, press **Pick What Matters**.

## Pick what matters in a photo

With an NVIDIA card, a local AI can look at the photo and cut out exactly the people and objects you want.

1. Select a photo and press **Pick What Matters**. The AI lists what it sees, and ticks what it takes to be the subject.
2. Tick or untick things in the list, or click them in the photo. Everything tinted is left out. If there are several of a kind, open the entry to pick single ones.
3. Something missing? Click it in the photo, or type it, such as *dog, red umbrella*, and press **Find**.
4. Press **Use These**. Line art, stencils and paintings of this photo now use exactly those things.

- **In a batch**, choose *What matters, picked with AI* under Subject. For photos you haven't looked at yet, the AI picks by itself.
- **Ragged or missing edges?** Correct the result with **See and Edit Mask**.
- The list is kept with the photo, so the AI only looks once. **Look Again** starts over.
- The AI can miss things or name them wrongly. Look at the tint before you cut.

## Stencil and line art settings

Start with a **Preset**, then change what you like. The panel only shows settings that change your picture. Sizes are in millimeters on the finished piece.

| Setting | What it does |
|---|---|
| **Output** | *Silhouette*: the outer shape, with openings if you raise Inside detail. *Detailed stencil*: solid shapes and lines. *Line art*: lines only, not changed for cutting. |
| **Subject** | *What matters, picked with AI*, two *quick guesses* that need no graphics card, *My corrected mask*, or *Whole image*. Each photo remembers its own choice. |
| **Background** | Remove it, simplify it, or keep it. |
| **Detail** | From very simple to very detailed. Small stencils need less. |
| **Style** | Clean, woodcut, storybook or bold. |
| **Cut safety** | *Off* for drawings. *Moderate* or *Strong* join loose pieces and widen thin openings. |

More settings are in four groups that open with a click: **Subject and mask**, **Structure and tone**, **Lines** and **Cutting**.

- **Cutting > Loose pieces:** white areas inside black fall out when cut. *Join with bridges* holds them with thin strips. *Fill in solid* cuts them away.
- **Cutting > Narrowest opening** and **Narrowest gap:** raise these if small parts tear.

Black is where paint goes through. White is the stencil sheet. The **Details** tab reports how many loose pieces were found, bridged and cut away.

"Cut-safe" means one connected sheet, with thin openings and strips widened to your settings. It doesn't mean that the picture looks good, or that every material cuts cleanly. Look at it, and test on scrap first.

### Correct the mask

**See and Edit Mask** tints everything that is left out.

- **Add** and **Remove** paint with the brush. Ctrl + wheel changes its size, the wheel zooms, and the right button moves the picture.
- **Grow**, **Shrink** and **Smooth** change the whole edge. **Undo** and **Redo** work for every step.
- **Reset to This** brings the automatic mask back.

Saving stores the mask with the project, and the photo uses it from then on. Older results keep the mask they were made with.

### Turn line art into a stencil

Select the line art under **Results** and choose **Make Cut-Safe**. You get a new result with bridges. The line art stays as it is.

### Live preview

With **Live preview** ticked, a rough picture appears first, then a full one with the cut check. Its title says "not saved". Only **Process** makes a result.

## Results: keep, replace, archive, delete

**Saving**, above the Process button, decides what happens to earlier results. The line below it says what Process will do.

- **Always create new** (normal): every result is kept.
- **Replace active result:** you choose which result the new one replaces. When the new one is finished, the old one is marked *Superseded*. Its files stay, and **Restore** makes it current again. If the new one fails or is canceled, nothing changes.
- **Ask every time:** asks when you press Process.

Tick **This project only** to use a different choice for one project.

The **Results** tab lists every result of the photo with its version, settings and notes. Select one to see it, or two or three to **Compare**.

- **Reuse Settings** puts its settings and mask back in the panel.
- **Name** and **Notes** are for you.
- **Archive** hides a result without removing anything. Tick **Show archived and superseded** to see it again.
- **Delete** asks first, then removes that result's files for good. Exported copies and other results stay.

Exports are separate copies. They never replace a file that is already there.

## Check it in Cricut Design Space

No stencil from this app has been checked in Design Space or cut yet, so please do this before cutting anything important.

1. Make three results of one photo at 3 inches wide: the presets **Clean silhouette**, **Balanced detailed stencil** and **Cricut-friendly small stencil**. Export them as SVG.
2. In Design Space, choose **Upload**, pick the SVG and add it to the canvas.
3. Compare its size with "Size of the black artwork alone" in the **Details** tab. Design Space measures the black shapes, not the page, so this can be smaller than 3 inches. If the size is wrong, type the correct width in Design Space.
4. Select everything and choose **Attach** so the pieces keep their positions.
5. Cut each one from scrap in the material you want to use. Check three things: nothing white falls out, no bridge tears, and the size is right.
6. If something tears, set **Cut safety** to Strong or raise **Bridge thickness**, and note under **Results** what worked.

If the SVG gives trouble, upload the transparent PNG instead.

## Paintings

**Classical** paints your photo with thousands of brushstrokes. The same settings always give the same picture. Results are at most 2000 pixels on the long side.

Start with a **Look** (Impressionist, Monet-like, Van Gogh-like, Soft or Small color dabs), then move the sliders:

- **Brush size, Stroke length, Detail, Looseness:** the shape of the strokes. Raise Detail if a face gets lost.
- **Color variation, Colored shadows, Brightness, Color vibrance, Contrast:** the color.
- **Paint thickness, Bristle marks, Canvas texture:** the surface.

**Background**, under *What matters in the photo*, has three choices, also for AI paintings:

- **Keep it** paints the whole photo.
- **Soften it** paints the background loose, pale and calm, so the subject stands out. **How soft** sets how much.
- **Remove it** paints only the subject, on white. A copy with a transparent background is saved beside it.

**Live preview**, above the picture, repaints a smaller version as you move a slider. It isn't saved. Press **Process** to keep a full-size result.

**Technique** under Advanced also has the two simpler filters from the first version.

## Make many variations at once

1. Choose a style and a method. With *Both*, half of the pictures are classical and half are AI.
2. Next to **Make Variations**, set how many you want and how different they should be. Ten is a good start.
3. Press **Make Variations**. The newest finished picture shows up in the app. **Open Folder** opens the folder where they all collect, and it works while more are being made.
4. In the folder, open the first picture and click through the rest with the arrow keys.

- **A little different** stays close to your settings. **Clearly different** also uses other looks, papers, charcoals and colors. **Very different** goes as far as usable pictures allow, and stencils then mix silhouettes, detailed stencils and line art.
- The subject, background, size, LoRA and face choices stay as you set them. With *High Fidelity*, the AI's change amount stays in the range that is safe for people.
- Variations are always new results. **Cancel** keeps what is finished.

### Use the settings of a picture again

Every finished picture, also from an ordinary run, gets a copy in the `pictures` folder of the project. The settings that made it are inside the PNG, and in a small file in the `settings` folder next to it. Press **Load Settings from Picture…**, choose either file, and the panel is set up the same way, for any photo and in any project.

- The same photo with the same settings gives the same classical picture. AI pictures also need the same model and card to come out identical.
- The settings include your guidance words. They don't include the photo, its name, its description or face data. **Export** leaves the settings out.
- Editing a picture or sending it through a chat app usually removes the settings. Then use the file in `settings`.
- Deleting a picture in the folder keeps the result in the app. Deleting the result in the app also deletes the copy.
- Stencils also get their SVG, in the folder `for cutting`.

## Compare results

- **Original | Latest**, **Before / After** (drag the orange line), **Classical**, **AI** and **Compare Both**.
- Scroll to zoom, drag to move, double-click to fit. All pictures move together.
- The lists under the picture hold every current result. **Show** reveals the steps in between, such as the subject mask.

## Charcoal sketches

Choose **Charcoal Sketch** under *Style*. Pick a **Look** first, then change what you like. The preview follows.

- **Paper** and **Charcoal** set the colors. On black paper, white chalk is used.
- **Lines:** detail, how strong and wide the outlines are, and how sketchy. Raise *Detail* for faces.
- **Shading and strokes:** how dark, how many layers, stroke width, length and angle, and *Smudging*. With *Shading* at 0 only lines are left.
- **Light and dark:** brightness, contrast, how much paper stays bare, and white chalk on the lightest parts.
- **Paper and finish:** grain, unfinished edges, dust and smears.

To draw **just the subject**, set *Background* to *Remove it*, and use **Pick What Matters** to say what counts. You also get a copy with a transparent background.

With AI, **Start from the drawing above** keeps the subject in place. Without it, the AI works from the photo, so only the paper and the charcoal color apply.

## Simple pencil sketches

Choose **Simple Pencil Sketch** under *Style*. It draws clean lines along the edges that matter and leaves the rest of the paper empty. Pick a **Look** first, then change what you like.

- **Detail** decides how many lines are drawn. The most important ones come first, so lowering it leaves out the least important.
- **Simplify** ignores fine texture such as stubble, leaves and knitwear.
- **Busy areas** decides how close together lines may be. Lower it if patterned clothes look cluttered.
- **Face detail** draws faces from close up, so eyes and mouths stay clear in a group photo.
- **Smooth lines** turns bumpy lines into long, calm curves.
- **Looseness** makes it look more like a quick sketch.
- **Shading** is off at first. Raise it for light pencil tones in the darker shapes.

A busy background, such as trees, adds lines that say little. Choose **Remove it** under *Background* to draw only the people or things you care about. That also saves a copy with a transparent background.

With AI, the drawing is redrawn by the local AI. The classical version is usually the cleaner one, and much faster.

## AI paintings and stencils

1. Fill in **What's in this photo?** in a few words, such as "a woman with long red hair, seen from behind". It's saved with each photo, and **Pick What Matters** fills it in if it's empty. Without it, the AI has to guess, and may paint something else.
2. For paintings, leave **Start from the brushwork above** ticked. The AI then repaints your brushwork result, which keeps the subject in place.
3. Tick **Try three strengths** to get three versions to compare. Pick one from the **AI** list under the picture.

- **Fidelity** sets the two controls below it for you. *High Fidelity* keeps the photo's light and shapes and draws each face again. *Creative Interpretation* gives the AI more freedom, and people may get wrong mouths, hands, bodies or clothes.
- **Change amount** is how far the AI may move from the picture. Below 0.3 changes little. From 0.45 people often come out wrong, and above 0.5 it may replace the subject.
- **Prompt strength** is how strictly it follows the words.
- Small photos are enlarged first, because the model draws poorly at small sizes.
- **LoRA** adds a subject or style you trained. See [Use a LoRA](STUDIOS_USER_GUIDE.md#use-a-lora-in-art-studio).
- For stencils, the AI starts from the drawing that your settings make, and may only change the subject. The background stays white.
- **Guidance** describes the style you want.
- AI jobs run one at a time. Classical results don't wait for them.
- Each AI result stores its prompt, seed, model and full workflow, so you can see how it was made.

## Faces and identity

Open the **Face & Identity** section in the panel. Each photo has its own choice, and your original photo is never changed.

| Identity | What the artwork is made from | Needs |
|---|---|---|
| **Preserve Original** | Your photo | Nothing extra |
| **Creative Morph** | A copy in which you reshaped the face | Nothing extra |
| **Synthetic Replacement** | A copy in which the face is a made-up person's | NVIDIA card, and one more run of setup (about 8 GB) |

**Keep faces true** works with AI paintings and AI charcoal. The AI draws a whole picture too coarsely for small faces, so each face is drawn again at full size in the same style, and set into the picture. Higher follows the photo more closely. 0 turns it off. Every face adds a little time.

### Change a face

1. Choose *Creative Morph* or *Synthetic Replacement*, then press **Make or Choose a Face…**.
2. Click a face in the photo. The outline shows which one is chosen. Only that face changes.
3. If a face isn't found, or the outline is wrong, press **Mark by Hand…** or **See and Edit Its Mask…**.
4. **Morph:** move the sliders, or press **Surprise Me**. The right side shows the result at once. Press **Keep This Version**.
   **Made-up face:** say who it should be if you like, such as "a woman of about fifty with freckles", choose how many tries, and press **Make New Faces**.
5. Compare the versions in the list, choose one, and press **Use for Artwork**.

To change several people, pick the version with the first change under *Begin with* and choose the next face. Every style, with and without AI, then uses that version. A new version never replaces an older one, and changing art settings doesn't touch any version.

### Use the same made-up person again

**Keep This Person…** saves a made-up face under a name, such as "Forest Muse 01". Choose that name under *Person* for another photo. The AI then gets that person's portrait to follow. Expect a strong likeness, not an identical twin. A seed alone repeats a picture. It doesn't make the same person in another photo.

### Good to know

- **A changed face doesn't make anyone anonymous.** Hair, body, clothes, tattoos, the place and the original photo can still tell who it is.
- It works best with faces that look roughly at the camera, are sharp and at least about 100 pixels high. Strong profiles, hands or hair over the face, blur and tiny faces give weaker results. With a turned head, a new face may look in another direction or still resemble the person. Describing somebody quite different helps. The window warns you.
- Hair, ears and neck stay as they are.
- **Delete Version…** and **Delete All Face Data…** remove changed photos, portraits, outlines and named people from your disk. Finished artwork stays until you delete it.
- Everything runs on your PC. Exports hold only the artwork. Untick **Use the photo's name in the file names** to leave that out too.

## Where things are

**Open Project Folder** shows everything as ordinary files: `sources` (your copies), `masks`, `runs` (one folder per result), `pictures` (one folder per photo, to click through) and `exports`. To back up a project, copy its folder.
