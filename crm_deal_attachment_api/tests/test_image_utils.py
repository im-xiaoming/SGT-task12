import base64
import datetime
import unittest

from odoo.tests.common import BaseCase, tagged

from ..lib import image_utils as iu
from ..lib.image_utils import ImageValidationError
from .common import b64, make_image


@tagged("post_install", "-at_install", "crm_deal_attachment_api")
class TestImageUtils(BaseCase):

    def assertCode(self, code, func, *args, **kwargs):
        with self.assertRaises(ImageValidationError) as ctx:
            func(*args, **kwargs)
        self.assertEqual(ctx.exception.code, code, ctx.exception.message)
        return ctx.exception

    # --- mimetype -----------------------------------------------------
    def test_mimetype_normalization(self):
        self.assertEqual(iu.normalize_mimetype(" IMAGE/JPG "), "image/jpeg")
        self.assertEqual(iu.normalize_mimetype("image/png; charset=binary"), "image/png")
        exc = self.assertCode("UNSUPPORTED_MIMETYPE", iu.normalize_mimetype, "application/pdf")
        self.assertEqual(exc.status, 415)
        self.assertCode("UNSUPPORTED_MIMETYPE", iu.normalize_mimetype, "image/svg+xml")
        self.assertCode("MISSING_FIELD", iu.normalize_mimetype, "")

    # --- base64 -------------------------------------------------------
    def test_decode_plain_datauri_whitespace_urlsafe(self):
        raw = make_image()
        encoded = b64(raw)
        self.assertEqual(iu.decode_base64(encoded, 10**7), (raw, None))
        self.assertEqual(iu.decode_base64("data:image/png;base64," + encoded, 10**7), (raw, "image/png"))
        wrapped = "\n".join(encoded[i:i + 76] for i in range(0, len(encoded), 76))
        self.assertEqual(iu.decode_base64(wrapped, 10**7)[0], raw)
        urlsafe = base64.urlsafe_b64encode(raw).decode()
        self.assertEqual(iu.decode_base64(urlsafe, 10**7)[0], raw)

    def test_decode_invalid(self):
        self.assertCode("INVALID_BASE64", iu.decode_base64, "abc$def=", 10**7)
        self.assertCode("INVALID_BASE64", iu.decode_base64, "abcde", 10**7)
        self.assertCode("INVALID_BASE64", iu.decode_base64, "data:image/png;base64,", 10**7)
        self.assertCode("MISSING_FIELD", iu.decode_base64, None, 10**7)

    def test_decode_too_large_before_decoding(self):
        exc = self.assertCode("FILE_TOO_LARGE", iu.decode_base64, "A" * 4000, 1000)
        self.assertEqual(exc.status, 413)

    # --- content validation ----------------------------------------
    def test_sniff(self):
        self.assertEqual(iu.sniff_mimetype(make_image("PNG")), "image/png")
        self.assertEqual(iu.sniff_mimetype(make_image("JPEG")), "image/jpeg")
        if iu.WEBP_SUPPORTED:
            self.assertEqual(iu.sniff_mimetype(make_image("WEBP")), "image/webp")
        else:
            self.assertEqual(iu.sniff_mimetype(b"RIFF\x00\x00\x00\x00WEBPVP8 "), "image/webp")
        self.assertIsNone(iu.sniff_mimetype(b"%PDF-1.7 ..."))

    def test_validate_mismatch_corrupt_bomb(self):
        png = make_image("PNG")
        self.assertEqual(iu.validate_image(png, "image/png", 10**7), (200, 120))
        self.assertCode("MIMETYPE_MISMATCH", iu.validate_image, png, "image/jpeg", 10**7)
        self.assertCode("UNSUPPORTED_MIMETYPE", iu.validate_image, b"GIF89a....", "image/png", 10**7)
        self.assertCode("INVALID_IMAGE", iu.validate_image, png[:60], "image/png", 10**7)
        self.assertCode("IMAGE_TOO_LARGE", iu.validate_image, png, "image/png", 1000)

    # --- processing ------------------------------------------------
    def test_resize_keeps_ratio_and_format(self):
        raw = make_image("JPEG", size=(4000, 2000))
        res = iu.process_image(raw, "image/jpeg", max_dimension=1920, quality=80)
        self.assertTrue(res.resized)
        self.assertEqual((res.width, res.height), (1920, 960))
        self.assertEqual((res.original_width, res.original_height), (4000, 2000))
        self.assertEqual(iu.sniff_mimetype(res.data), "image/jpeg")

    def test_small_image_kept_if_not_smaller(self):
        raw = make_image("PNG", size=(50, 50))
        res = iu.process_image(raw, "image/png", max_dimension=1920)
        self.assertFalse(res.resized)
        self.assertLessEqual(len(res.data), len(raw))

    def test_png_rgba(self):
        rgba = make_image("PNG", size=(3000, 100), mode="RGBA")
        res = iu.process_image(rgba, "image/png", max_dimension=1000)
        self.assertEqual((res.width, res.height), (1000, 33))

    def test_webp_rejected_when_unsupported(self):
        if iu.WEBP_SUPPORTED:
            self.assertEqual(iu.normalize_mimetype("image/webp"), "image/webp")
        else:
            self.assertCode("UNSUPPORTED_MIMETYPE", iu.normalize_mimetype, "image/webp")
            fake_webp = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 20
            self.assertCode("UNSUPPORTED_MIMETYPE", iu.validate_image, fake_webp, "image/png", 10**7)

    @unittest.skipUnless(iu.WEBP_SUPPORTED, "Pillow built without WEBP")
    def test_webp(self):
        webp = make_image("WEBP", size=(2500, 2500))
        res = iu.process_image(webp, "image/webp", max_dimension=500)
        self.assertEqual(iu.sniff_mimetype(res.data), "image/webp")
        self.assertEqual(res.width, 500)

    # --- filename --------------------------------------------------
    def test_filename_standard(self):
        ts = datetime.datetime(2026, 12, 22, 9, 5, 7)
        self.assertEqual(
            iu.build_filename(42, "Ảnh chụp màn hình Đơn hàng #1.PNG", "png", ts),
            "DEAL-000042_20261222-090507_anh-chup-man-hinh-don-hang-1.png",
        )
        # path traversal and fake extension are neutralised
        self.assertEqual(
            iu.build_filename(7, "../../etc/passwd.exe", "jpg", ts),
            "DEAL-000007_20261222-090507_passwd.jpg",
        )
        self.assertEqual(iu.build_filename(7, "!!!.png", "png", ts), "DEAL-000007_20261222-090507_screenshot.png")
