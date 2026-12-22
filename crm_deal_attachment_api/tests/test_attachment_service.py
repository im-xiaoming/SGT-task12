from odoo.tests.common import TransactionCase, new_test_user, tagged

from ..lib.image_utils import ImageValidationError
from .common import b64, make_image


@tagged("post_install", "-at_install", "crm_deal_attachment_api")
class TestDealAttachmentService(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.lead = cls.env["crm.lead"].create({"name": "Deal API test", "type": "opportunity"})
        cls.service = cls.env["crm.deal.attachment.service"]
        cls.png = make_image("PNG", size=(300, 200))

    def _payload(self, **kw):
        payload = {
            "image_base64": b64(self.png),
            "filename": "login error.png",
            "mimetype": "image/png",
            "lead_id": self.lead.id,
        }
        payload.update(kw)
        return payload

    def assertCode(self, code, payload, status=None):
        with self.assertRaises(ImageValidationError) as ctx:
            self.service.upload_screenshot(payload)
        self.assertEqual(ctx.exception.code, code, ctx.exception.message)
        if status:
            self.assertEqual(ctx.exception.status, status)

    def test_upload_creates_attachment_and_chatter(self):
        res = self.service.upload_screenshot(self._payload())
        att = self.env["ir.attachment"].browse(res["attachment_id"])
        self.assertEqual(att.res_model, "crm.lead")
        self.assertEqual(att.res_id, self.lead.id)
        self.assertEqual(att.mimetype, "image/png")
        self.assertRegex(att.name, r"^DEAL-%06d_\d{8}-\d{6}_login-error\.png$" % self.lead.id)
        self.assertEqual(att.file_size, res["file_size"])
        self.assertIn(att, self.lead.message_ids[0].attachment_ids)

    def test_lead_id_as_string_accepted(self):
        res = self.service.upload_screenshot(self._payload(lead_id=str(self.lead.id)))
        self.assertEqual(res["lead_id"], self.lead.id)

    def test_resize_through_service(self):
        big = make_image("JPEG", size=(3840, 2160))
        res = self.service.upload_screenshot(self._payload(image_base64=b64(big), mimetype="image/jpeg"))
        self.assertTrue(res["resized"])
        self.assertEqual((res["width"], res["height"]), (1920, 1080))
        self.assertLess(res["file_size"], res["original_size"])

    def test_config_parameters(self):
        icp = self.env["ir.config_parameter"].sudo()
        icp.set_param("crm_deal_attachment_api.max_dimension", "800")
        big = make_image("PNG", size=(1600, 400))
        res = self.service.upload_screenshot(self._payload(image_base64=b64(big)))
        self.assertEqual(res["width"], 800)
        icp.set_param("crm_deal_attachment_api.max_size_mb", "0.001")
        self.assertCode("FILE_TOO_LARGE", self._payload(image_base64=b64(big)), 413)

    def test_errors(self):
        self.assertCode("INVALID_PAYLOAD", ["not", "a", "dict"])
        self.assertCode("MISSING_FIELD", self._payload(filename=""))
        self.assertCode("INVALID_LEAD_ID", self._payload(lead_id="abc"))
        self.assertCode("INVALID_LEAD_ID", self._payload(lead_id=-1))
        self.assertCode("INVALID_LEAD_ID", self._payload(lead_id=True))
        self.assertCode("DEAL_NOT_FOUND", self._payload(lead_id=999999999), 404)
        self.assertCode("UNSUPPORTED_MIMETYPE", self._payload(mimetype="image/gif"), 415)
        self.assertCode("MIMETYPE_MISMATCH", self._payload(mimetype="image/jpeg"), 415)
        self.assertCode("MIMETYPE_MISMATCH", self._payload(image_base64="data:image/jpeg;base64," + b64(self.png)), 415)
        self.assertCode("INVALID_BASE64", self._payload(image_base64="@@@@"))
        self.assertCode("INVALID_IMAGE", self._payload(image_base64=b64(self.png[:80])))

    def test_access_denied_for_portal_user(self):
        portal = new_test_user(self.env, login="portal_deal_api", groups="base.group_portal")
        with self.assertRaises(ImageValidationError) as ctx:
            self.service.with_user(portal).upload_screenshot(self._payload())
        self.assertIn(ctx.exception.code, ("ACCESS_DENIED", "DEAL_NOT_FOUND"))
