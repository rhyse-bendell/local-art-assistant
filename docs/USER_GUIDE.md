# User guide

## Make your first stencil

1. Choose **New**, name the project, and choose **Create**.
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

- **Classical** is the *Oil Paint Effect*, a filter with brush size, vibrance and contrast. The same settings always give the same picture. Results are at most 1600 pixels on the long side.
- **AI** repaints the photo. **Change amount** under Advanced controls how far it may drift. Faces may not stay recognisable.

## Compare results

- **Original | Latest**, **Before / After** (drag the orange line), **Classical**, **AI** and **Compare Both**.
- Scroll to zoom, drag to move, double-click to fit. All pictures move together.
- The lists under the picture hold every earlier result. **Show** reveals the steps in between.
- **Reuse These Settings** puts an old result's settings back in the panel.

Running a photo again never replaces an earlier result.

## AI notes

- **Guidance** is only used by AI. For Classical, it's saved as a note.
- AI jobs run one at a time. Classical results don't wait for them.
- Each AI result stores its prompt, seed, model and full workflow, so you can see how it was made.

## Where things are

**Open Project Folder** shows everything as ordinary files: `sources` (your copies), `runs` (one folder per result) and `exports`. To back up a project, copy its folder.
