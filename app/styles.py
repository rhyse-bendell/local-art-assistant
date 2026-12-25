"""The style presets: names, AI prompts and defaults."""

STENCIL, OIL, CHARCOAL, PENCIL = "stencil", "oil", "charcoal", "pencil"
DRAWINGS = (CHARCOAL, PENCIL)
CLASSICAL, AI = "classical", "ai"

STYLE_LABELS = {STENCIL: "Cricut Stencil / Line Art", OIL: "Impressionist Oil Painting", CHARCOAL: "Charcoal Sketch",
                PENCIL: "Simple Pencil Sketch"}
RESULT_LABELS = {
    (STENCIL, CLASSICAL): "Classical stencil", (STENCIL, AI): "AI stencil",
    (OIL, CLASSICAL): "Oil Paint Effect", (OIL, AI): "AI Impressionist Painting",
    (CHARCOAL, CLASSICAL): "Charcoal sketch", (CHARCOAL, AI): "AI charcoal sketch",
    (PENCIL, CLASSICAL): "Pencil sketch", (PENCIL, AI): "AI pencil sketch",
}

AI_PRESETS = {
    STENCIL: {
        "workflow": "sdxl_img2img_stencil_api.json",
        "positive": "black and white linocut stencil illustration, bold solid black shapes on a plain white "
                    "background, clean smooth contours, simplified details, high contrast, flat graphic "
                    "woodcut print, large open areas",
        "negative": "color, gray, shading, gradient, halftone, texture, noise, fine hatching, thin lines, "
                    "photograph, 3d render, text, letters, watermark, signature, frame, border",
        # Starting from our own drawing of the subject keeps it recognizable at this strength.
        "denoise": 0.5, "cfg": 7.0, "from_strokes": True,
    },
    OIL: {
        "workflow": "sdxl_img2img_impressionist_api.json",
        "positive": "impressionist oil painting on canvas, visible expressive brush strokes, thick impasto "
                    "paint, broken color, natural light, luminous vibrant palette, painterly soft edges",
        "negative": "photograph, photorealistic, smooth digital art, 3d render, cartoon, anime, text, "
                    "watermark, signature, frame, deformed, blurry, low quality",
        # Repainting our own brushstroke version needs far less change than turning a photo into paint,
        # so the subject survives.
        "denoise": 0.38, "cfg": 6.0, "from_strokes": True,
    },
    CHARCOAL: {
        "workflow": "sdxl_img2img_impressionist_api.json",      # the same steps; the words make the difference
        "positive": "charcoal drawing on textured paper, expressive hand-drawn charcoal strokes, smudged shading, deep blacks, "
                    "strong light and shadow, visible paper grain, fine art sketch, monochrome",
        "negative": "color, photograph, photorealistic, smooth digital art, 3d render, cartoon, anime, oil paint, text, "
                    "watermark, signature, frame, deformed, blurry, low quality",
        "denoise": 0.4, "cfg": 6.0, "from_strokes": True,
    },
    PENCIL: {
        "workflow": "sdxl_img2img_impressionist_api.json",
        "positive": "simple pencil line drawing on plain white paper, clean confident flowing contour lines, few well-chosen lines, "
                    "minimal detail, lots of empty paper, elegant graphite sketch, monochrome",
        "negative": "color, shading, smudges, cross-hatching, dark background, busy details, texture, photograph, photorealistic, "
                    "3d render, cartoon, anime, text, watermark, signature, frame, border, deformed, blurry",
        "denoise": 0.4, "cfg": 6.0, "from_strokes": True,
    },
}

# The stencil preset above is for detailed stencils. The other two drawings need other words.
MODE_PROMPTS = {
    "silhouette": {
        "positive": "solid black silhouette cut-out on a plain white background, one clear readable shape, smooth clean "
                    "outline, flat black, no interior detail, papercut",
        "negative": AI_PRESETS[STENCIL]["negative"] + ", facial features, folds"},
    "line_art": {
        "positive": "clean black ink line drawing on a plain white background, confident flowing contour lines, varied line "
                    "weight, elegant illustration, coloring book page",
        "negative": "color, gray, shading, solid black areas, gradient, halftone, texture, noise, photograph, 3d render, "
                    "text, letters, watermark, signature, frame, border"},
}
LOOK_WORDS = {"woodcut": "carved woodcut print with bold hatching", "storybook": "charming rounded storybook illustration",
              "bold": "bold poster graphic with few large shapes"}


def ai_words(style: str, mode: str = "", look: str = "") -> tuple[str, str]:
    """(positive, negative) preset text."""
    preset = AI_PRESETS[style]
    if style == STENCIL:
        preset = MODE_PROMPTS.get(mode, preset)
    return ", ".join(filter(None, (LOOK_WORDS.get(look, ""), preset["positive"]))), preset["negative"]


def assemble_prompt(style: str, guidance: str, subject: str = "", mode: str = "", look: str = "") -> str:
    """What the photo shows goes first, where the model weighs it most, then guidance, then the style preset."""
    parts = [subject.strip(), guidance.strip(), ai_words(style, mode, look)[0]]
    return ", ".join(p for p in parts if p)
