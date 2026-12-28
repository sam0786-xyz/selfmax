"""Read a screenshot locally with no persistent image or external model."""

import base64
import io
import subprocess

from fastapi import HTTPException
from PIL import Image, ImageOps


def read_image(encoded: str) -> str:
    try:
        with Image.open(io.BytesIO(base64.b64decode(encoded, validate=True))) as im:
            if im.width * im.height > 16_000_000:
                raise ValueError
            gray = ImageOps.exif_transpose(im).convert("L")
            gray.thumbnail((2400, 4200))
            if gray.resize((1, 1)).getpixel((0, 0)) < 128:
                gray = ImageOps.invert(gray)
            buf = io.BytesIO()
            gray.save(buf, "PNG")
    except (ValueError, OSError, Image.DecompressionBombError):
        raise HTTPException(422, "Use a clear PNG or JPEG screenshot under 16 megapixels.")
    try:
        result = subprocess.run(
            ["tesseract", "stdin", "stdout", "--psm", "6", "-l", "eng"],
            input=buf.getvalue(), capture_output=True, timeout=20, check=True,
        )
    except (OSError, subprocess.SubprocessError):
        raise HTTPException(503, "Screenshot reading unavailable. Try a smaller crop or enter the figures manually.")
    return result.stdout.decode("utf-8", errors="replace")
