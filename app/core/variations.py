"""Thinks up clearly different settings for one style, so that many versions of a photo can be made at once.

Many mixes are drawn by chance around the ready-made looks. Those that differ most from each other, and from the settings in
the panel, are kept. The same seed gives the same mixes.
"""

import copy
from dataclasses import asdict, dataclass

import numpy as np

from .. import styles
from ..pipelines import charcoal, oil, painter, pencil, stencil, stencil_presets
from .jobs import HIGH, MAX_SEED, SETTINGS, check_parameters

MOST = 50
LITTLE, CLEAR, VERY = "little", "clear", "very"
REACH = {LITTLE: 0.3, CLEAR: 0.65, VERY: 1.0}        # share of each range below that chance may use
POOL = 12                                            # mixes drawn for each one that is kept

# Ranges that still give a usable picture. A slider that isn't listed keeps its value.
RANGES = {
    styles.CHARCOAL: {
        "outline": (15, 95), "line_width": (10, 70), "sketchiness": (0, 85), "detail": (40, 95), "shading": (30, 90), "layers": (25, 95),
        "stroke_size": (10, 80), "stroke_length": (15, 95), "hatch_angle": (0, 180), "follow_shapes": (0, 95), "smudging": (0, 85),
        "paper_grain": (15, 80), "grain_size": (10, 75), "contrast": (-10, 50), "brightness": (-20, 25), "highlights": (20, 65),
        "edge_fade": (0, 65), "dust": (0, 45)},
    styles.OIL: {
        "stroke_size": (12, 62), "stroke_length": (0, 95), "detail": (35, 85), "looseness": (5, 75), "color_variation": (5, 85),
        "colored_light": (5, 85), "paint_thickness": (10, 85), "bristles": (5, 70), "canvas_texture": (0, 60), "brightness": (-10, 40),
        "vibrance": (-35, 65), "contrast": (-20, 35)},
    styles.PENCIL: {
        "detail": (22, 85), "simplify": (15, 80), "busy_areas": (5, 65), "face_detail": (45, 90), "smoothness": (20, 85), "line_width": (12, 85),
        "line_variation": (15, 90), "pressure": (45, 100), "looseness": (0, 75), "shading": (0, 65), "shading_softness": (0, 80),
        "hatch_angle": (0, 180), "pencil_grain": (10, 75)},
    # Sizes that decide whether it can be cut stay as they are.
    styles.STENCIL: {
        "edge_sensitivity": (25, 80), "interior_detail": (25, 85), "shadows": (20, 75), "balance": (-22, 22), "local_contrast": (5, 65),
        "noise_reduction": (10, 65), "simplification": (5, 65), "line_density": (30, 90), "line_smooth": (5, 70), "line_simplify": (0, 45),
        "outer_mm": (0.6, 2.0), "stroke_mm": (0.5, 1.5)},
}
LOOKS = {styles.CHARCOAL: charcoal.PRESETS, styles.OIL: painter.PRESETS, styles.PENCIL: pencil.PRESETS}
COLORS = {styles.CHARCOAL: ("paper", "stick", "chalk"), styles.PENCIL: ("paper", "pencil"), styles.OIL: ()}      # set by looks, not in the ranges
# What the AI is told besides the user's own guidance. It is saved with the result like any other guidance.
WORDS = {
    styles.CHARCOAL: {
        "gestural": "loose gestural sketch, few bold sweeping lines", "smudged": "soft smudged tones, gentle diffused light",
        "chiaroscuro": "dramatic chiaroscuro, deep black shadows", "fine-hatching": "fine cross-hatching, delicate precise lines",
        "blocky": "broad side of the charcoal stick, simple blocky shapes", "academic": "classical academic figure study, careful modelling",
        "airy": "light airy sketch, lots of bare paper"},
    styles.OIL: {
        "knife": "thick palette knife slabs of paint", "misty": "soft misty morning light",
        "swirling": "bold swirling strokes, strong contours", "dabs": "small broken dabs of pure color", "glazed": "thin luminous glazes, smooth transitions",
        "sketchy": "quick alla prima oil sketch, loose unfinished edges", "contoured": "dark painted contours around the shapes"},
    styles.PENCIL: {
        "one-line": "one continuous flowing line, extremely minimal", "sketchbook": "quick sketchbook study, light construction lines",
        "illustration": "elegant storybook illustration linework", "architect": "precise thin technical pencil lines",
        "soft-lead": "soft dark pencil, bold varied line weight"},
    styles.STENCIL: {},
}
# How far the AI may move from the picture: (least, most) at the widest reach.
CHANGE = {True: (0.26, 0.46), False: (0.35, 0.62)}
STENCIL_CHANGE = (0.35, 0.6)


@dataclass
class Variation:
    label: str               # a few words, also used in the file name
    params: dict
    words: str = ""          # added to the guidance


def think_up(style: str, method: str, now: dict, count: int, reach: str, seed: int) -> list[Variation]:
    """`count` variations on the settings `now`, as they would be recorded for one run."""
    if not 1 <= count <= MOST:
        raise ValueError(f"Between 1 and {MOST} variations can be made at once.")
    rng = np.random.default_rng(seed)
    pool = [_mix(style, method, now, REACH[reach], rng) for _ in range(count * POOL)]
    spots = np.array([_place(style, v.params, v.label) for v in pool])
    nearest = np.abs(spots - _place(style, now, "")).mean(axis=1)
    kept, used = [], {}
    for _ in range(count):
        # The next one is the mix farthest from everything so far. A look that was used already counts less.
        score = [near * 0.75 ** used.get(v.label.split()[0], 0) for near, v in zip(nearest, pool, strict=True)]
        best = int(np.argmax(score))
        kept.append(pool[best])
        used[pool[best].label.split()[0]] = used.get(pool[best].label.split()[0], 0) + 1
        nearest = np.minimum(nearest, np.abs(spots - spots[best]).mean(axis=1))
    for variation in kept:
        if method == styles.AI and now["ai"]["seed"] is None:
            variation.params["ai"]["seed"] = int(rng.integers(MAX_SEED))
        check_parameters(style, method, variation.params)
    return kept


def _mix(style: str, method: str, now: dict, reach: float, rng) -> Variation:
    params = copy.deepcopy(now)
    label = "custom"
    if reach > 0.5:               # otherwise it stays close to the panel's settings
        label = _look(style, params, rng, any_kind=reach == 1)
    for name, (low, high) in RANGES[style].items():
        value = params[name]
        if name in ("shading", "outline") and not value:
            continue              # "Lines only" keeps its character
        # Chance pulls towards a random spot of the range. Looks keep most of what makes them special.
        pull = reach * rng.uniform(0, 0.55)
        new = value + (rng.uniform(low, high) - value) * pull
        params[name] = round(float(new), 1) if isinstance(low, float) else round(float(new))
    if style == styles.CHARCOAL and reach > 0.5 and rng.random() < 0.45 * reach and params["paper"] == "white":
        params["paper"] = str(rng.choice(["cream", "gray", "kraft"]))
        params["chalk"] = int(rng.integers(30, 75)) if params["paper"] != "cream" else 0
        label += f" {params['paper']}"
    if style == styles.CHARCOAL and reach > 0.5 and rng.random() < 0.3 * reach and params["paper"] != "black":
        params["stick"] = str(rng.choice([s for s in charcoal.STICKS if s != params["stick"]]))
        label += f" {params['stick']}"
    if style == styles.CHARCOAL and rng.random() < 0.6:
        params["edge_fade"] = now["edge_fade"]         # most drawings fill the sheet
    if style == styles.PENCIL and reach > 0.5:
        if rng.random() < 0.45 * reach and params["paper"] == "white":
            params["paper"] = str(rng.choice(["cream", "gray", "kraft"]))
            label += f" {params['paper']}"
        if rng.random() < 0.4 * reach:
            params["pencil"] = str(rng.choice([p for p in pencil.PENCILS if p != params["pencil"]]))
            label += f" {params['pencil']}"
    if style == styles.OIL and reach > 0.5 and rng.random() < 0.8:
        params["palette"] = str(rng.choice([p for p in oil.PALETTES if p != now["palette"]]))
        label += f" {params['palette'].replace('_', '-')}"
    words = ""
    if method == styles.AI:
        ai = params["ai"]
        low, high = STENCIL_CHANGE if style == styles.STENCIL else CHANGE[ai["fidelity"] == HIGH]
        ai["denoise"] = round(float(np.clip(ai["denoise"] + (rng.uniform(low, high) - ai["denoise"]) * reach, 0.05, 1)), 2)
        ai["cfg"] = round(float(np.clip(ai["cfg"] + rng.uniform(-2, 2) * reach, 3, 10)), 1)
        if WORDS[style] and reach > 0.5:
            name = str(rng.choice(list(WORDS[style])))
            words, label = WORDS[style][name], f"{name} {label}"
    return Variation(label, params, words)


def _look(style: str, params: dict, rng, any_kind: bool) -> str:
    """Begin with a ready-made look. What the user chose about the subject, the background and the size stays."""
    if style == styles.STENCIL:
        same = [k for k, (_, p) in stencil_presets.PRESETS.items() if any_kind or p["mode"] == params["mode"]]
        name = str(rng.choice(same))
        wanted = stencil_presets.PRESETS[name][1]
        fresh = asdict(stencil.StencilParams())
        for key in (*RANGES[style], "detail", "look", "line_character"):
            params[key] = wanted.get(key, fresh[key])
        if any_kind:                 # silhouettes, detailed stencils and line art side by side
            params["mode"], params["cut_safety"] = wanted["mode"], wanted["cut_safety"]
        return name.replace("_", "-")
    if style == styles.OIL and params["technique"] != "strokes":
        params["technique"] = "strokes"
    looks = LOOKS[style]
    name = str(rng.choice(list(looks)))
    fresh = asdict(SETTINGS[style]())
    for key in (*RANGES[style], *COLORS[style]):
        params[key] = looks[name].get(key, fresh[key])
    return name


def _place(style: str, params: dict, label: str) -> np.ndarray:
    """The settings as numbers from 0 to 1, for measuring how different two mixes are."""
    numbers = [(params[name] - low) / (high - low) for name, (low, high) in RANGES[style].items()]
    if style == styles.CHARCOAL:       # the color of the paper is seen first
        numbers += [float(params["paper"] == p) * 2.5 for p in charcoal.PAPERS] + [float(params["stick"] == s) * 1.5 for s in charcoal.STICKS]
    if style == styles.PENCIL:
        numbers += [float(params["paper"] == p) * 2.5 for p in pencil.PAPERS] + [float(params["pencil"] == p) * 2 for p in pencil.PENCILS]
        numbers += [params["shading"] / 30]
    if style == styles.OIL:
        numbers += [float(params["palette"] == p) * 4 for p in oil.PALETTES]
    if style == styles.STENCIL:
        numbers += [float(params["mode"] == v) * 3 for v in (stencil.SILHOUETTE, stencil.DETAILED, stencil.LINE_ART)]
        numbers += [float(params["look"] == v) * 1.5 for v in ("clean", "bold", "storybook", "woodcut")]
    if "ai" in params:
        numbers += [params["ai"]["denoise"] * 6, params["ai"]["cfg"] / 7] + [float(label.startswith(w)) * 2 for w in WORDS[style]]
    return np.array(numbers, float)
