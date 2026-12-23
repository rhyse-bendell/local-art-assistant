"""Ready-made stencil settings. A preset sets the controls; every control can be changed afterwards."""

from .stencil import CUT_LEVELS, DETAILED, LINE_ART, SILHOUETTE

# name -> (label, settings). The subject, the finished width and the PNG background stay as the user chose them,
# except where a preset is about a size.
PRESETS = {
    "clean_silhouette": ("Clean silhouette", {
        "mode": SILHOUETTE, "detail": "simplified", "look": "clean", "cut_safety": "moderate", "interior_detail": 0,
        "simplification": 35, "min_detail_mm": 1.5, "mask_smooth_mm": 0.6}),
    "open_silhouette": ("Silhouette with openings", {
        "mode": SILHOUETTE, "detail": "balanced", "look": "clean", "cut_safety": "moderate", "interior_detail": 50,
        "simplification": 35, "min_detail_mm": 1.5, "mask_smooth_mm": 0.6, "stroke_mm": 1.2, "outer_mm": 1.5}),
    "balanced_stencil": ("Balanced detailed stencil", {
        "mode": DETAILED, "detail": "balanced", "look": "clean", "cut_safety": "moderate"}),
    "high_detail": ("High-detail stencil", {
        "mode": DETAILED, "detail": "detailed", "look": "clean", "cut_safety": "moderate", "interior_detail": 75,
        "edge_sensitivity": 65, "simplification": 10, "stroke_mm": 0.5, "outer_mm": 0.7, "min_detail_mm": 0.5,
        "bridge_mm": 0.7, "min_line_mm": 0.5, "min_gap_mm": 0.5, "min_island_mm": 1.5, "cut_priority": 20}),
    "small_cricut": ("Cricut-friendly small stencil", {
        "mode": DETAILED, "detail": "simplified", "look": "bold", "cut_safety": "strong", "width_mm": 63.5,
        "interior_detail": 35, "edge_sensitivity": 40, "simplification": 50, "noise_reduction": 50,
        "stroke_mm": 0.7, "outer_mm": 0.8, "min_detail_mm": 0.9}),      # the bold look draws these heavier
    "storybook_stencil": ("Storybook stencil", {
        "mode": DETAILED, "detail": "balanced", "look": "storybook", "cut_safety": "moderate", "shadows": 42,
        "interior_detail": 50, "simplification": 45, "outer_mm": 1.4}),
    "contour_drawing": ("Clean contour drawing", {
        "mode": LINE_ART, "detail": "balanced", "look": "clean", "cut_safety": "off", "shadows": 0, "stroke_mm": 0.6,
        "outer_mm": 0.9, "line_density": 50, "line_smooth": 45, "line_character": "brush", "min_detail_mm": 0.5}),
    "woodcut_lines": ("Woodcut-style line art", {
        "mode": LINE_ART, "detail": "detailed", "look": "woodcut", "cut_safety": "off", "shadows": 55, "stroke_mm": 0.6,
        "outer_mm": 1.0, "line_density": 65, "line_smooth": 15, "line_simplify": 35, "line_character": "carved",
        "min_detail_mm": 0.5}),
}
DEFAULT = "balanced_stencil"
KEEP = ("subject", "background", "width_mm", "background_treatment")     # a preset leaves these alone unless it sets them


def settings(name: str, current: dict, defaults: dict) -> dict:
    """The full settings after choosing a preset."""
    wanted = PRESETS[name][1]
    new = {**defaults, **{k: current[k] for k in KEEP if k in current}}
    new.update(CUT_LEVELS.get(wanted["cut_safety"], {}))
    return {**new, **wanted}


def matching(current: dict, defaults: dict) -> str:
    """The preset these settings belong to, or 'custom'."""
    return next((name for name in PRESETS if settings(name, current, defaults) == current), "custom")
