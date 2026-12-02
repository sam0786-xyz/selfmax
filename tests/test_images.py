from io import BytesIO

import pytest
from PIL import Image

from app.platform import images
from app.platform.images import InvalidImage, clean_jpeg

GPS_IFD = 0x8825
ORIENTATION = 0x0112


def photo(size=(3000, 2000), orientation=None, fmt="JPEG", mode="RGB") -> bytes:
    """A camera-like photo with GPS location, an ICC profile, and optionally an orientation tag."""
    image = Image.new(mode, size, "orange")
    exif = Image.Exif()
    exif[0x010F] = "Apple"  # camera make
    exif.get_ifd(GPS_IFD).update({1: "N", 2: (28.0, 36.0, 50.0), 3: "E", 4: (77.0, 12.0, 30.0)})
    if orientation:
        exif[ORIENTATION] = orientation
    out = BytesIO()
    extra = {"exif": exif, "icc_profile": b"fake-icc"} if fmt == "JPEG" else {}
    image.save(out, format=fmt, **extra)
    return out.getvalue()


def opened(data: bytes) -> Image.Image:
    return Image.open(BytesIO(data))


def test_fixture_really_has_location():
    assert opened(photo()).getexif().get_ifd(GPS_IFD)


def test_metadata_is_removed():
    clean = opened(clean_jpeg(photo()))
    assert clean.format == "JPEG"
    assert dict(clean.getexif()) == {}
    assert "exif" not in clean.info
    assert "icc_profile" not in clean.info


def test_shrunk_to_max_side():
    assert opened(clean_jpeg(photo((3000, 2000)))).size == (1024, 683)
    assert opened(clean_jpeg(photo((400, 300)))).size == (400, 300)  # never enlarged


def test_orientation_is_applied_then_dropped():
    # Orientation 6: stored landscape, shown rotated 90 degrees.
    assert opened(clean_jpeg(photo((300, 200), orientation=6))).size == (200, 300)


def test_png_with_transparency_becomes_jpeg():
    assert opened(clean_jpeg(photo((50, 50), fmt="PNG", mode="RGBA"))).mode == "RGB"


@pytest.mark.parametrize("data", [b"not an image", b"", b"\xff\xd8\xff\xe0 truncated jpeg"])
def test_unreadable(data):
    with pytest.raises(InvalidImage):
        clean_jpeg(data)


def test_too_many_pixels(monkeypatch):
    monkeypatch.setattr(images, "MAX_PIXELS", 100 * 100)
    with pytest.raises(InvalidImage, match="too large"):
        clean_jpeg(photo((101, 100)))
