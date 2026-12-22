import json
import logging
import re

from odoo import http
from odoo.http import request

from ..lib.image_utils import ImageValidationError

_logger = logging.getLogger(__name__)

_BEARER_RE = re.compile(r"^Bearer\s+(?P<token>\S+)\s*$", re.I)
# JSON envelope + filename etc. on top of the base64 payload.
_BODY_OVERHEAD = 64 * 1024


class CrmDealAttachmentController(http.Controller):

    def _json(self, status, body):
        return request.make_json_response(body, status=status)

    def _error(self, status, code, message):
        return self._json(status, {"success": False, "error": {"code": code, "message": message}})

    def _authenticate(self):
        """Resolve the user from an Odoo API key sent as 'Authorization: Bearer <key>'."""
        match = _BEARER_RE.match(request.httprequest.headers.get("Authorization", ""))
        if not match:
            return None
        uid = request.env["res.users.apikeys"]._check_credentials(scope="rpc", key=match.group("token"))
        if not uid:
            return None
        request.update_env(user=uid)
        return uid

    @http.route(
        "/api/crm/deal/attachment",
        type="http",
        auth="none",
        methods=["POST"],
        csrf=False,
        readonly=False,
        save_session=False,
    )
    def upload_deal_attachment(self, **_kwargs):
        if not request.db:
            return self._error(400, "NO_DATABASE", "No database selected; configure dbfilter or pass ?db=.")
        if not self._authenticate():
            return self._error(401, "UNAUTHORIZED", "Missing or invalid API key (Authorization: Bearer <key>).")

        service = request.env["crm.deal.attachment.service"]
        max_bytes = service._get_config()["max_bytes"]
        content_length = request.httprequest.content_length or 0
        if content_length > (max_bytes * 4) // 3 + _BODY_OVERHEAD:
            return self._error(413, "FILE_TOO_LARGE", "Request body is too large.")

        if request.httprequest.mimetype != "application/json":
            return self._error(415, "INVALID_CONTENT_TYPE", "Content-Type must be application/json.")
        try:
            payload = json.loads(request.httprequest.get_data(cache=False) or b"null")
        except (ValueError, UnicodeDecodeError):
            return self._error(400, "INVALID_JSON", "Body is not valid JSON.")

        try:
            # Savepoint: if anything fails after the attachment is created
            # (e.g. chatter post), nothing half-done is committed.
            with request.env.cr.savepoint():
                result = service.upload_screenshot(payload)
        except ImageValidationError as exc:
            _logger.info("Deal attachment rejected (%s): %s", exc.code, exc.message)
            return self._error(exc.status, exc.code, exc.message)
        except Exception:
            _logger.exception("Unexpected error while uploading a deal attachment")
            return self._error(500, "INTERNAL_ERROR", "Unexpected server error.")
        return self._json(201, {"success": True, "data": result})
