import datetime
import json

from odoo.tests.common import HttpCase, new_test_user, tagged

from .common import b64, make_image

URL = "/api/crm/deal/attachment"


@tagged("post_install", "-at_install", "crm_deal_attachment_api")
class TestDealAttachmentController(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(cls.env, login="deal_api_bot", groups="sales_team.group_sale_salesman_all_leads")
        cls.api_key = cls.env["res.users.apikeys"].with_user(cls.user)._generate(
            None, "test", datetime.datetime.now() + datetime.timedelta(days=1)
        )
        cls.lead = cls.env["crm.lead"].create({"name": "Deal HTTP test", "type": "opportunity"})
        cls.png = make_image("PNG", size=(320, 200))

    def _post(self, payload, key=None, headers=None):
        hdrs = {"Content-Type": "application/json"}
        if key is not False:
            hdrs["Authorization"] = "Bearer %s" % (key or self.api_key)
        hdrs.update(headers or {})
        body = payload if isinstance(payload, (str, bytes)) else json.dumps(payload)
        return self.url_open(URL, data=body, headers=hdrs)

    def _payload(self, **kw):
        p = {"image_base64": b64(self.png), "filename": "screen.png", "mimetype": "image/png", "lead_id": self.lead.id}
        p.update(kw)
        return p

    def test_success_201(self):
        resp = self._post(self._payload())
        self.assertEqual(resp.status_code, 201, resp.text)
        data = resp.json()
        self.assertTrue(data["success"])
        att = self.env["ir.attachment"].browse(data["data"]["attachment_id"])
        self.assertEqual((att.res_model, att.res_id), ("crm.lead", self.lead.id))
        self.assertEqual(att.create_uid, self.user)

    def test_auth(self):
        self.assertEqual(self._post(self._payload(), key=False).status_code, 401)
        resp = self._post(self._payload(), key="wrong-key")
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.json()["error"]["code"], "UNAUTHORIZED")

    def test_bad_requests(self):
        cases = [
            (self._post("{not json"), 400, "INVALID_JSON"),
            (self._post(self._payload(), headers={"Content-Type": "text/plain"}), 415, "INVALID_CONTENT_TYPE"),
            (self._post(self._payload(lead_id=987654321)), 404, "DEAL_NOT_FOUND"),
            (self._post(self._payload(image_base64="!!notbase64!!")), 400, "INVALID_BASE64"),
            (self._post(self._payload(mimetype="application/pdf")), 415, "UNSUPPORTED_MIMETYPE"),
            (self._post(self._payload(image_base64=b64(make_image("JPEG")))), 415, "MIMETYPE_MISMATCH"),
        ]
        for resp, status, code in cases:
            with self.subTest(code=code):
                self.assertEqual(resp.status_code, status, resp.text)
                self.assertEqual(resp.json()["error"]["code"], code)

    def test_body_too_large(self):
        self.env["ir.config_parameter"].sudo().set_param("crm_deal_attachment_api.max_size_mb", "0.01")
        resp = self._post(self._payload(image_base64="A" * 200_000))
        self.assertEqual(resp.status_code, 413)

    def test_get_not_allowed(self):
        self.assertEqual(self.url_open(URL).status_code, 405)
