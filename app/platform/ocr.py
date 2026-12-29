"""Read a screenshot locally with no persistent image or external model."""

import base64
import io
import subprocess
from dataclasses import dataclass

from fastapi import HTTPException
from PIL import Image, ImageChops, ImageOps


@dataclass(frozen=True)
class Word:
    text: str
    left: int
    top: int
    width: int
    height: int
    confidence: float  # 0 to 100


def read_image(encoded: str) -> str:
    """The text in reading order, for tables."""
    return _tesseract(encoded, (2400, 4200), "--psm", "6")


def read_words(encoded: str) -> list[Word]:
    """Every word and where it is, for screens made of separate cards. Their big digits are read better scaled down."""
    # Only black and white text is kept: a coloured ring around a number stops it from being read.
    rows = [line.split("\t") for line in _tesseract(encoded, (900, 4200), "--psm", "11", output="tsv", color=False).splitlines()[1:]]
    return [Word(r[11], *map(int, r[6:10]), float(r[10])) for r in rows if len(r) == 12 and r[0] == "5" and r[11].strip()]


def _tesseract(encoded: str, size: tuple[int, int], *options: str, output: str = "txt", color: bool = True) -> str:
    try:
        with Image.open(io.BytesIO(base64.b64decode(encoded, validate=True))) as im:
            if im.width * im.height > 16_000_000:
                raise ValueError
            image = ImageOps.exif_transpose(im).convert("RGB")
            image.thumbnail(size)
            if image.convert("L").resize((1, 1)).getpixel((0, 0)) < 128:
                image = ImageOps.invert(image)
            red, green, blue = image.split()
            gray = image.convert("L") if color else ImageChops.lighter(ImageChops.lighter(red, green), blue)
            buf = io.BytesIO()
            gray.save(buf, "PNG")
    except (ValueError, OSError, Image.DecompressionBombError):
        raise HTTPException(422, "Use a clear PNG or JPEG screenshot under 16 megapixels.")
    try:
        result = subprocess.run(
            ["tesseract", "stdin", "stdout", *options, "-l", "eng", output],
            input=buf.getvalue(), capture_output=True, timeout=20, check=True,
        )
    except (OSError, subprocess.SubprocessError):
        raise HTTPException(503, "Screenshot reading unavailable. Try a smaller crop or enter the figures manually.")
    return result.stdout.decode("utf-8", errors="replace")
