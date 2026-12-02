"""Images bound for a model are re-encoded here first, so what leaves the server
carries no metadata (EXIF, GPS location, XMP, colour profile) whatever the
client sent."""

from io import BytesIO

from PIL import Image, ImageOps

MAX_SIDE = 1024  # enough to recognise food; keeps upload and token cost small
MAX_PIXELS = 40_000_000


class InvalidImage(ValueError):
    pass


def clean_jpeg(data: bytes) -> bytes:
    """An upright JPEG of at most MAX_SIDE pixels a side, rebuilt from pixels only."""
    try:
        with Image.open(BytesIO(data)) as image:
            if image.width * image.height > MAX_PIXELS:
                raise InvalidImage("The image is too large.")
            upright = ImageOps.exif_transpose(image).convert("RGB")
            upright.thumbnail((MAX_SIDE, MAX_SIDE))
            # A new image from raw pixels carries none of the original's metadata.
            clean = Image.frombytes("RGB", upright.size, upright.tobytes())
            out = BytesIO()
            clean.save(out, format="JPEG", quality=85)
            return out.getvalue()
    except InvalidImage:
        raise
    except (OSError, ValueError, Image.DecompressionBombError):
        raise InvalidImage("That file is not a supported image.")
