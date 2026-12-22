"""The two style presets: names, AI prompts and defaults."""

STENCIL, OIL = "stencil", "oil"
CLASSICAL, AI = "classical", "ai"

STYLE_LABELS = {STENCIL: "Cricut Stencil / Line Art", OIL: "Impressionist Oil Painting"}
RESULT_LABELS = {
    (STENCIL, CLASSICAL): "Classical stencil", (STENCIL, AI): "AI stencil",
    (OIL, CLASSICAL): "Oil Paint Effect", (OIL, AI): "AI Impressionist Painting",
}

AI_PRESETS = {
    STENCIL: {
        "workflow": "sdxl_img2img_stencil_api.json",
        "positive": "black and white linocut stencil illustration, bold solid black shapes on a plain white "
                    "background, clean smooth contours, simplified details, high contrast, flat graphic "
                    "woodcut print, large open areas",
        "negative": "color, gray, shading, gradient, halftone, texture, noise, fine hatching, thin lines, "
                    "photograph, 3d render, text, letters, watermark, signature, frame, border",
        "denoise": 0.45, "cfg": 7.0, "from_strokes": False,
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
}


def assemble_prompt(style: str, guidance: str, subject: str = "") -> str:
    """What the photo shows goes first, where the model weighs it most, then guidance, then the style preset."""
    parts = [subject.strip(), guidance.strip(), AI_PRESETS[style]["positive"]]
    return ", ".join(p for p in parts if p)
