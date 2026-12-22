"""Pure-Python helpers (no Odoo import) for validating and compressing images.

Kept framework-free so the rules can be unit tested in isolation and reused
by other integrations.
"""
import base64
import binascii
import io
import re
import unicodedata
from dataclasses import dataclass

from PIL import Image, ImageOps, features

# Odoo calls Image.preinit() and freezes the plugin list (Image._initialized = 2),
# so only BMP/GIF/JPEG/PPM/PNG are registered. Register WEBP explicitly, and
# accept it only if Pillow was built with libwebp.
try:
    from PIL import WebPImagePlugin  # noqa: F401  (registers the format)
    WEBP_SUPPORTED = bool(features.check("webp")) and "WEBP" in Image.SAVE
except ImportError:
    WEBP_SUPPORTED = False
ALLOWED_MIMETYPES = {
    "image/png": "png",
    "image/jpeg": "jpg",
}
if WEBP_SUPPORTED:
    ALLOWED_MIMETYPES["image/webp"] = "webp"
# Common aliases sent by external clients.
MIMETYPE_ALIASES = {
    "image/jpg": "image/jpeg",
    "image/pjpeg": "image/jpeg",
    "image/x-png": "image/png",
}

_DATA_URI_RE = re.compile(r"^data:(?P<mime>[\w.+-]+/[\w.+-]+)?(;[\w-]+=[\w.-]+)*;base64,", re.I)
_WHITESPACE_RE = re.compile(r"\s+")
_BASE64_RE = re.compile(r"^[A-Za-z0-9+/]*={0,2}$")


class ImageValidationError(Exception):
    """Validation failure carrying an API error code and HTTP status."""

    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


@dataclass
class ProcessedImage:
    data: bytes
    mimetype: str
    width: int
    height: int
    original_size: int
    original_width: int
    original_height: int
    resized: bool
    compressed: bool

    @property
    def extension(self):
        return ALLOWED_MIMETYPES[self.mimetype]


def normalize_mimetype(mimetype):
    if not mimetype or not isinstance(mimetype, str):
        raise ImageValidationError("MISSING_FIELD", "Field 'mimetype' is required.")
    mime = mimetype.strip().lower().split(";")[0].strip()
    mime = MIMETYPE_ALIASES.get(mime, mime)
    if mime not in ALLOWED_MIMETYPES:
        raise ImageValidationError(
            "UNSUPPORTED_MIMETYPE",
            "Mimetype '%s' is not allowed. Allowed: %s." % (mimetype, ", ".join(sorted(ALLOWED_MIMETYPES))),
            status=415,
        )
    return mime


def decode_base64(value, max_bytes):
    """Strictly decode a base64 string (optionally a data URI).

    The length check runs *before* decoding so an oversized payload is
    rejected without allocating the decoded buffer.
    Returns (raw_bytes, mimetype_from_data_uri_or_None).
    """
    if not value or not isinstance(value, str):
        raise ImageValidationError("MISSING_FIELD", "Field 'image_base64' is required.")

    uri_mime = None
    match = _DATA_URI_RE.match(value)
    if match:
        uri_mime = match.group("mime")
        value = value[match.end():]
    value = _WHITESPACE_RE.sub("", value)
    if not value:
        raise ImageValidationError("INVALID_BASE64", "Field 'image_base64' is empty.")

    # 4 base64 chars -> 3 bytes; allow for padding.
    estimated = (len(value) * 3) // 4 - value[-2:].count("=")
    if estimated > max_bytes:
        raise ImageValidationError(
            "FILE_TOO_LARGE",
            "Image is %.2f MB, limit is %.2f MB." % (estimated / 1048576, max_bytes / 1048576),
            status=413,
        )

    # Accept URL-safe alphabet too, then decode strictly.
    value = value.replace("-", "+").replace("_", "/")
    if not _BASE64_RE.match(value):
        raise ImageValidationError("INVALID_BASE64", "Field 'image_base64' contains non-base64 characters.")
    if len(value) % 4:
        raise ImageValidationError("INVALID_BASE64", "Base64 length is not a multiple of 4 (bad padding).")
    try:
        raw = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ImageValidationError("INVALID_BASE64", "Invalid base64 data: %s" % exc) from exc
    if not raw:
        raise ImageValidationError("INVALID_BASE64", "Decoded image is empty.")
    return raw, uri_mime


def sniff_mimetype(raw):
    """Detect the real image type from magic bytes."""
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    return None


def validate_image(raw, declared_mime, max_pixels):
    """Check magic bytes match the declared type and the image really decodes."""
    real_mime = sniff_mimetype(raw)
    if real_mime is None or real_mime not in ALLOWED_MIMETYPES:
        raise ImageValidationError(
            "UNSUPPORTED_MIMETYPE",
            "Content is not one of: %s." % ", ".join(sorted(ALLOWED_MIMETYPES)),
            status=415,
        )
    if real_mime != declared_mime:
        raise ImageValidationError(
            "MIMETYPE_MISMATCH",
            "Declared mimetype '%s' does not match content '%s'." % (declared_mime, real_mime),
            status=415,
        )
    try:
        with Image.open(io.BytesIO(raw)) as img:
            width, height = img.size
            if width * height > max_pixels:
                raise ImageValidationError(
                    "IMAGE_TOO_LARGE",
                    "Image has %d pixels, limit is %d." % (width * height, max_pixels),
                    status=413,
                )
            img.verify()  # detects truncated/corrupt files
    except ImageValidationError:
        raise
    except Exception as exc:  # PIL raises many exception types
        raise ImageValidationError("INVALID_IMAGE", "Image data is corrupt or unreadable: %s" % exc) from exc
    return width, height


def process_image(raw, mimetype, max_dimension=1920, quality=85):
    """Resize (keep aspect ratio) and re-encode to shrink the file.

    The original format is kept: screenshots are mostly text, and converting
    PNG to JPEG would blur it. If re-encoding does not make the file smaller
    and no resize was needed, the original bytes are kept untouched.
    """
    with Image.open(io.BytesIO(raw)) as src:
        src.load()
        orig_w, orig_h = src.size
        img = ImageOps.exif_transpose(src)

        resized = False
        if max_dimension and max(img.size) > max_dimension:
            img = img.copy()
            img.thumbnail((max_dimension, max_dimension), Image.Resampling.LANCZOS)
            resized = True

        out = io.BytesIO()
        if mimetype == "image/jpeg":
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            img.save(out, "JPEG", quality=quality, optimize=True, progressive=True)
        elif mimetype == "image/webp":
            img.save(out, "WEBP", quality=quality, method=6)
        else:
            img.save(out, "PNG", optimize=True)
        data = out.getvalue()
        width, height = img.size

    if not resized and len(data) >= len(raw):
        return ProcessedImage(raw, mimetype, orig_w, orig_h, len(raw), orig_w, orig_h, False, False)
    return ProcessedImage(data, mimetype, width, height, len(raw), orig_w, orig_h, resized, True)


def slugify(text, max_len=50):
    text = unicodedata.normalize("NFKD", text or "")
    # Vietnamese 'đ' has no decomposition.
    text = text.replace("đ", "d").replace("Đ", "D")
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text[:max_len].rstrip("-")


def build_filename(lead_id, original_filename, extension, timestamp):
    """Standard name: DEAL-<id 6 digits>_<YYYYMMDD-HHMMSS>_<slug>.<ext>

    The extension always comes from the validated content, never from the
    client, so a 'photo.exe' cannot be stored as such.
    """
    stem = (original_filename or "").rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    if "." in stem:
        stem = stem.rsplit(".", 1)[0]
    slug = slugify(stem) or "screenshot"
    return "DEAL-%06d_%s_%s.%s" % (lead_id, timestamp.strftime("%Y%m%d-%H%M%S"), slug, extension)
