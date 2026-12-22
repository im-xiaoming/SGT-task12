import base64
import io

from PIL import Image


def make_image(fmt="PNG", size=(200, 120), color=(30, 120, 200), mode="RGB"):
    """Return raw bytes of a generated image (noise added so it compresses realistically)."""
    img = Image.new(mode, size, color if mode == "RGB" else color + (255,))
    # a few lines so the image is not trivially uniform
    for x in range(0, size[0], 7):
        for y in range(0, size[1], 3):
            img.putpixel((x, y), (255, 255, 255) if mode == "RGB" else (255, 255, 255, 128))
    buf = io.BytesIO()
    img.save(buf, fmt)
    return buf.getvalue()


def b64(raw):
    return base64.b64encode(raw).decode()
