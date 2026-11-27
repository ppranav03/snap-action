"""Turn an uploaded file into a clean, model-ready JPEG without touching disk."""

from io import BytesIO

from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

register_heif_opener()

# A 48 MP iPhone photo fits; absurdly large "decompression bombs" don't.
MAX_PIXELS = 60_000_000
# Long edge sent to the model. Keeps flyer text readable and uploads small.
MAX_EDGE = 2048


class BadImageError(ValueError):
    pass


def prepare_image(data: bytes) -> bytes:
    try:
        with Image.open(BytesIO(data)) as source:
            if source.width * source.height > MAX_PIXELS:
                raise BadImageError("Image dimensions are too large")
            # iPhone photos store rotation as metadata; apply it to the pixels.
            image = ImageOps.exif_transpose(source).convert("RGB")
    except BadImageError:
        raise
    except Exception as exc:  # Pillow raises many types for corrupt input
        raise BadImageError("File is not a readable image") from exc

    image.thumbnail((MAX_EDGE, MAX_EDGE))
    output = BytesIO()
    # exif=b"" drops metadata such as GPS location before the image leaves here.
    image.save(output, "JPEG", quality=85, exif=b"")
    return output.getvalue()
