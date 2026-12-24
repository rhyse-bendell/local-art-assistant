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

## AI paintings and stencils

1. Fill in **What's in this photo?** in a few words, such as "a woman with long red hair, seen from behind". It's saved with each photo, and **Pick What Matters** fills it in if it's empty. Without it, the AI has to guess, and may paint something else.
2. For paintings, leave **Start from the brushwork above** ticked. The AI then repaints your brushwork result, which keeps the subject in place.
3. Tick **Try three strengths** to get three versions to compare. Pick one from the **AI** list under the picture.

- **Change amount** is how far the AI may move from the picture. Below 0.3 changes little. Above 0.5 it may replace the subject.
- **Prompt strength** is how strictly it follows the words.
- Small photos are enlarged first, because the model draws poorly at small sizes.
- Faces may not stay recognisable.
- **LoRA** adds a subject or style you trained. See [Use a LoRA](STUDIOS_USER_GUIDE.md#use-a-lora-in-art-studio).
- For stencils, the AI starts from the drawing that your settings make, and may only change the subject. The background stays white.
- **Guidance** describes the style you want.
- AI jobs run one at a time. Classical results don't wait for them.
- Each AI result stores its prompt, seed, model and full workflow, so you can see how it was made.

## Where things are

**Open Project Folder** shows everything as ordinary files: `sources` (your copies), `masks`, `runs` (one folder per result) and `exports`. To back up a project, copy its folder.
