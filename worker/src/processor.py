"""Image validation and multi-stage PNG transformations (grayscale, compress, thumbnail) using Pillow."""

from __future__ import annotations

import io
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from PIL import Image, ImageOps, UnidentifiedImageError

ALLOWED_PILLOW_FORMATS = {"JPEG", "PNG", "WEBP"}


class InvalidImageError(Exception):
    """Permanent validation error for corrupt, unsupported, or oversized images."""

    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code


@dataclass(frozen=True)
class ImageOutput:
    """Encoded PNG output bytes and exact pixel dimensions."""

    data: bytes
    width: int
    height: int


@contextmanager
def _open_validated_image(
    source_path: Path,
    *,
    max_image_bytes: int,
    max_pixels: int,
) -> Iterator[Image.Image]:
    """Validate file size, magic/format, pixel limit, and EXIF orientation."""
    file_size = source_path.stat().st_size
    if file_size <= 0:
        raise InvalidImageError("EMPTY_IMAGE", "Uploaded image file is empty.")
    if file_size > max_image_bytes:
        raise InvalidImageError("IMAGE_TOO_LARGE", "Image file exceeds maximum allowed byte size.")

    Image.MAX_IMAGE_PIXELS = max_pixels

    try:
        with Image.open(source_path) as probe:
            img_format = (probe.format or "").upper()
            if img_format not in ALLOWED_PILLOW_FORMATS:
                raise InvalidImageError(
                    "UNSUPPORTED_IMAGE_FORMAT",
                    f"Unsupported image format: {img_format or 'unknown'}.",
                )
            width, height = probe.size
            if width <= 0 or height <= 0 or (width * height) > max_pixels:
                raise InvalidImageError("IMAGE_DIMENSIONS_EXCEEDED", "Image pixel count exceeds limit.")
            probe.verify()

        with Image.open(source_path) as img:
            yield ImageOps.exif_transpose(img)
    except InvalidImageError:
        raise
    except Image.DecompressionBombError as exc:
        raise InvalidImageError("DECOMPRESSION_BOMB", "Image exceeds pixel safety threshold.") from exc
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise InvalidImageError("CORRUPT_IMAGE", "Image bytes could not be decoded.") from exc


def _normalize_mode_for_png(img: Image.Image) -> Image.Image:
    if img.mode in {"L", "LA", "RGB", "RGBA"}:
        return img
    target_mode = "RGBA" if "A" in img.getbands() else "RGB"
    return img.convert(target_mode)


def apply_grayscale_png(
    source_path: Path,
    *,
    max_image_bytes: int,
    max_pixels: int,
) -> ImageOutput:
    """Convert image to lossless black-and-white PNG."""
    with _open_validated_image(source_path, max_image_bytes=max_image_bytes, max_pixels=max_pixels) as img:
        has_alpha = "A" in img.getbands()
        gray = ImageOps.grayscale(img)
        if has_alpha:
            alpha = img.convert("RGBA").getchannel("A")
            gray = Image.merge("LA", (gray, alpha))
        buf = io.BytesIO()
        gray.save(buf, format="PNG", optimize=True, compress_level=9)
        return ImageOutput(data=buf.getvalue(), width=gray.width, height=gray.height)


def compress_image_png(
    source_path: Path,
    *,
    max_image_bytes: int,
    max_pixels: int,
    colors: int = 128,
) -> ImageOutput:
    """Compress an image into an optimized palette-quantized PNG preserving pixel dimensions."""
    with _open_validated_image(source_path, max_image_bytes=max_image_bytes, max_pixels=max_pixels) as img:
        normalized = _normalize_mode_for_png(img)
        if normalized.mode in {"L", "LA"}:
            quantized = normalized
        else:
            # FASTOCTREE supports both RGB and RGBA without dropping transparency
            quantized = normalized.quantize(colors=colors, method=Image.Quantize.FASTOCTREE)
        buf = io.BytesIO()
        quantized.save(buf, format="PNG", optimize=True, compress_level=9)
        return ImageOutput(data=buf.getvalue(), width=quantized.width, height=quantized.height)


def generate_png_thumbnail(
    source_path: Path,
    *,
    max_image_bytes: int,
    max_pixels: int,
    thumb_max_size: int,
) -> ImageOutput:
    """Validate real image bytes and generate a resized PNG thumbnail."""
    with _open_validated_image(source_path, max_image_bytes=max_image_bytes, max_pixels=max_pixels) as img:
        normalized = _normalize_mode_for_png(img)
        normalized.thumbnail((thumb_max_size, thumb_max_size), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        normalized.save(buf, format="PNG", optimize=True, compress_level=9)
        return ImageOutput(data=buf.getvalue(), width=normalized.width, height=normalized.height)
