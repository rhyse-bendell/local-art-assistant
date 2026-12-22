# Art Studio guide

Art Studio opens from the [Hub](HUB_USER_GUIDE.md). Choose **Return to Hub** when you're done.

## Make your first stencil

1. In the Hub, choose **New**, name the project, choose **Create**, then **Open Art Studio**.
2. Drop photos onto the list on the left (JPG, PNG or WEBP, up to 100 per project). The app copies them and never changes your originals.
3. Tick the photos to process. With none ticked, the app processes the photo on screen.
4. On the right, choose **Cricut Stencil / Line Art** and set **Finished width**.
5. Press the **Process** button on the right.
6. Choose **Export Selected** and keep **SVG** ticked.

Photos with a clear subject and a light, plain background make the best stencils.

## Stencil settings

- **Detail:** Simplified, Balanced or Detailed. Small stencils usually need less detail.
- **Cut-safe stencil and SVG:** also makes a version in which every white part is connected, so nothing falls out.
- **Loose pieces:** what to do with white areas completely surrounded by black, such as the white of an eye.
  - *Join with bridges* keeps them, held by thin strips.
  - *Fill in solid* cuts them away. This is simpler, but can remove a whole face if its outline is closed.
- **Smallest detail** (Advanced): openings, strips and bridges are kept about this wide. Raise it if small parts tear.

Black is where paint goes through. White is the stencil sheet. The **Details** tab reports how many loose pieces were found, bridged and filled.

"Cut-safe" means no loose pieces and no openings narrower than your setting. It can't promise that a particular material will cut cleanly, so test on scrap first.

## Check it in Cricut Design Space

This has not been tested yet, so please do it before cutting anything important.

1. Export a 3 inch cut-safe stencil as SVG.
2. In Design Space, choose **Upload**, pick the SVG and add it to the canvas.
3. Compare its size with "Size of the black artwork alone" in the **Details** tab. Design Space measures the black shapes, not the page, so this can be smaller than 3 inches. If the size is wrong, type the correct width in Design Space.
4. Select everything and choose **Attach** so the pieces keep their positions.
5. Cut a scrap piece and check that nothing white falls out.

If the SVG gives trouble, upload the transparent PNG instead.

## Paintings

**Classical** paints your photo with thousands of brushstrokes. The same settings always give the same picture. Results are at most 2000 pixels on the long side.

Start with a **Look** (Impressionist, Monet-like, Van Gogh-like, Soft or Small color dabs), then move the sliders:

- **Brush size, Stroke length, Detail, Looseness:** the shape of the strokes. Raise Detail if a face gets lost.
- **Color variation, Colored shadows, Brightness, Color vibrance, Contrast:** the color.
- **Paint thickness, Bristle marks, Canvas texture:** the surface.

**Live preview**, above the picture, repaints a smaller version as you move a slider. It isn't saved. Press **Process** to keep a full-size result.

**Technique** under Advanced also has the two simpler filters from the first version.

## Compare results

- **Original | Latest**, **Before / After** (drag the orange line), **Classical**, **AI** and **Compare Both**.
- Scroll to zoom, drag to move, double-click to fit. All pictures move together.
- The lists under the picture hold every earlier result. **Show** reveals the steps in between.
- **Reuse These Settings** puts an old result's settings back in the panel.

Running a photo again never replaces an earlier result.

## AI paintings and stencils

1. Fill in **What's in this photo?** in a few words, such as "a woman with long red hair, seen from behind". It's saved with each photo. Without it, the AI has to guess, and may paint something else.
2. For paintings, leave **Start from the brushwork above** ticked. The AI then repaints your brushwork result, which keeps the subject in place.
3. Tick **Try three strengths** to get three versions to compare. Pick one from the **AI** list under the picture.

- **Change amount** is how far the AI may move from the picture. Below 0.3 changes little. Above 0.5 it may replace the subject.
- **Prompt strength** is how strictly it follows the words.
- Small photos are enlarged first, because the model draws poorly at small sizes.
- Faces may not stay recognisable.
- **LoRA** adds a subject or style you trained. See [Use a LoRA](STUDIOS_USER_GUIDE.md#use-a-lora-in-art-studio).
- **Guidance** describes the style you want. It is only used by AI. For Classical, it's saved as a note.
- AI jobs run one at a time. Classical results don't wait for them.
- Each AI result stores its prompt, seed, model and full workflow, so you can see how it was made.

## Where things are

**Open Project Folder** shows everything as ordinary files: `sources` (your copies), `runs` (one folder per result) and `exports`. To back up a project, copy its folder.
