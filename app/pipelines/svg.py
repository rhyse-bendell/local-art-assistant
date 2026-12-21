"""True vector SVG for stencil masks: traced outlines, physical size in millimetres."""

import re
import xml.etree.ElementTree as ET

import cv2
import numpy as np

SVG_NS = "http://www.w3.org/2000/svg"
_SCALE = 4  # trace on an enlarged mask so outlines follow pixel edges, not pixel centres


def trace(mask: np.ndarray, tolerance_px: float) -> list[list[np.ndarray]]:
    """Outlines of each black shape, in mask pixels: [outer, hole, hole...] per shape."""
    black = np.pad((mask == 0).astype(np.uint8), 1)
    big = cv2.resize(black, None, fx=_SCALE, fy=_SCALE, interpolation=cv2.INTER_NEAREST)
    contours, tree = cv2.findContours(big, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    shapes: dict[int, list[np.ndarray]] = {}
    height, width = mask.shape
    for index, contour in enumerate(contours):
        parent = tree[0][index][3]
        if tolerance_px > 0:
            contour = cv2.approxPolyDP(contour, tolerance_px * _SCALE, True)
        if len(contour) < 3:
            continue
        points = (contour[:, 0, :].astype(np.float64) + 0.5) / _SCALE - 1
        points[:, 0] = points[:, 0].clip(0, width)
        points[:, 1] = points[:, 1].clip(0, height)
        if parent < 0:
            shapes.setdefault(index, []).insert(0, points)
        else:
            shapes.setdefault(parent, []).append(points)
    return list(shapes.values())


def build(shapes, mask_shape: tuple[int, int], width_mm: float, title: str) -> str:
    """SVG text. One <path> per opening; the user unit is 1 mm and the background is transparent."""
    height_px, width_px = mask_shape
    mm = width_mm / width_px
    height_mm = height_px * mm
    svg = ET.Element("svg", {
        "xmlns": SVG_NS, "version": "1.1", "width": f"{width_mm:.3f}mm", "height": f"{height_mm:.3f}mm",
        "viewBox": f"0 0 {width_mm:.3f} {height_mm:.3f}"})
    ET.SubElement(svg, "title").text = title
    group = ET.SubElement(svg, "g", {"fill": "#000000", "stroke": "none", "fill-rule": "evenodd"})
    for outlines in shapes:
        d = "".join("M" + "L".join(f"{x * mm:.3f},{y * mm:.3f}" for x, y in outline) + "Z"
                    for outline in outlines)
        ET.SubElement(group, "path", {"d": d})
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(svg, encoding="unicode") + "\n"


def parse(text: str) -> tuple[float, float, list[list[np.ndarray]]]:
    """Read back an SVG written by build(): (width_mm, height_mm, shapes in mm)."""
    root = ET.fromstring(text.encode("utf-8"))
    if root.find(f".//{{{SVG_NS}}}image") is not None:
        raise ValueError("SVG contains an embedded raster image")
    size = [float(re.fullmatch(r"([\d.]+)mm", root.get(k)).group(1)) for k in ("width", "height")]
    shapes = []
    for path in root.iter(f"{{{SVG_NS}}}path"):
        outlines = [np.array([[float(v) for v in p.split(",")] for p in part.rstrip("Z").split("L")])
                    for part in path.get("d").split("M") if part]
        shapes.append(outlines)
    return size[0], size[1], shapes


def rasterize(text: str, mask_shape: tuple[int, int]) -> np.ndarray:
    """Render the SVG's paths back to a mask of the given pixel size."""
    height_px, width_px = mask_shape
    width_mm, _, shapes = parse(text)
    out = np.full(mask_shape, 255, np.uint8)
    shift = 8
    for outlines in shapes:
        # Pixel (0,0) covers 0..1, so its centre is at 0.5.
        polys = [np.round((o * width_px / width_mm - 0.5) * (1 << shift)).astype(np.int32) for o in outlines]
        cv2.fillPoly(out, polys, 0, lineType=cv2.LINE_8, shift=shift)
    return out


def bounds_mm(shapes, mask_shape, width_mm: float) -> tuple[float, float] | None:
    """Width and height of the artwork itself, which is what Design Space reports."""
    if not shapes:
        return None
    points = np.concatenate([s[0] for s in shapes]) * (width_mm / mask_shape[1])
    size = points.max(axis=0) - points.min(axis=0)
    return round(float(size[0]), 2), round(float(size[1]), 2)
