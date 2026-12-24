"""Reading photos (upright, sRGB) and writing metadata-free results."""

import io
from pathlib import Path

import numpy as np
from PIL import Image, ImageCms, ImageOps

from .metadata import atomic_write_bytes

SUPPORTED = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP"}
Image.MAX_IMAGE_PIXELS = 250_000_000  # a clear error above this, not a memory blow-up


class ImageError(Exception):
    """An image that can't be read, with a message fit for the user."""


def open_upright(path: Path) -> tuple[Image.Image, int]:
    """Fully decode `path`; return an upright sRGB image (RGB, or RGBA if it has alpha) and its EXIF orientation."""
    try:
        with Image.open(path) as img:
            if img.format not in (*SUPPORTED.values(), "MPO"):       # MPO: a phone's JPG with a second picture behind it
                raise ImageError(f"{img.format} content isn't supported (use JPG, PNG or WEBP)")
            orientation = int(img.getexif().get(0x0112, 1) or 1)
            icc = img.info.get("icc_profile")
            has_alpha = "A" in img.getbands() or "transparency" in img.info
            img.load()
            upright = ImageOps.exif_transpose(img)
    except ImageError:
        raise
    except Image.DecompressionBombError as exc:
        raise ImageError("the image is too large to process safely") from exc
    except Exception as exc:  # Pillow raises many types for damaged files
        raise ImageError(f"the file is damaged or not a valid image ({exc})") from exc
    if upright.mode.startswith("I"):  # 16-bit greyscale PNG
        array = np.asarray(upright, dtype=np.float64)
        upright = Image.fromarray((array / 257.0).clip(0, 255).astype(np.uint8))
    if icc and upright.mode == "RGB":
        try:
            upright = ImageCms.profileToProfile(
                upright, ImageCms.ImageCmsProfile(io.BytesIO(icc)), ImageCms.createProfile("sRGB"))
        except ImageCms.PyCMSError:
            pass  # an odd profile only shifts colour slightly
    return upright.convert("RGBA" if has_alpha else "RGB"), orientation


def load_rgb(path: Path, max_side: int | None = None) -> np.ndarray:
    """Upright RGB uint8 array, transparency flattened onto white, optionally bounded in size."""
    img, _ = open_upright(path)
    return np.asarray(fit(flatten(img), max_side))


def gray_to_rgb(gray: np.ndarray) -> np.ndarray:
    return np.repeat(gray[..., None], 3, axis=2)


def flatten(img: Image.Image) -> Image.Image:
    if img.mode == "RGBA":
        base = Image.new("RGB", img.size, "white")
        base.paste(img, mask=img.getchannel("A"))
        return base
    return img.convert("RGB")


def fit(img: Image.Image, max_side: int | None) -> Image.Image:
    if max_side and max(img.size) > max_side:
        scale = max_side / max(img.size)
        size = tuple(max(1, round(v * scale)) for v in img.size)
        return img.resize(size, Image.Resampling.LANCZOS)
    return img


def encode(array_or_image, fmt: str = "PNG", dpi: float | None = None) -> bytes:
    """Encode pixels only: no EXIF, GPS or text chunks are ever carried over."""
    img = array_or_image if isinstance(array_or_image, Image.Image) else Image.fromarray(array_or_image)
    clean = Image.frombytes(img.mode, img.size, img.tobytes())
    options = {"dpi": (dpi, dpi)} if dpi else {}
    if fmt == "JPEG":
        clean = flatten(clean)
        options.update(quality=95, subsampling=0)
    out = io.BytesIO()
    clean.save(out, fmt, **options)
    return out.getvalue()


def save(path: Path, array_or_image, dpi: float | None = None) -> None:
    fmt = "JPEG" if path.suffix.lower() in (".jpg", ".jpeg") else "PNG"
    atomic_write_bytes(path, encode(array_or_image, fmt, dpi), durable=False)
