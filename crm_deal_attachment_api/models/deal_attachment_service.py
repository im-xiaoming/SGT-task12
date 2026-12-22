import logging

from odoo import api, fields, models
from odoo.exceptions import AccessError

from ..lib import image_utils
from ..lib.image_utils import ImageValidationError

_logger = logging.getLogger(__name__)

PARAM_PREFIX = "crm_deal_attachment_api."
DEFAULTS = {
    "max_size_mb": 5.0,
    "max_dimension": 1920,
    "quality": 85,
    "max_pixels": 40_000_000,
}


class CrmDealAttachmentService(models.AbstractModel):
    """Business logic of the upload, independent of HTTP so it can be tested
    and reused (e.g. from a cron or another controller)."""

    _name = "crm.deal.attachment.service"
    _description = "CRM Deal Attachment Upload Service"

    @api.model
    def _get_config(self):
        icp = self.env["ir.config_parameter"].sudo()
        config = {}
        for key, default in DEFAULTS.items():
            raw = icp.get_param(PARAM_PREFIX + key)
            try:
                config[key] = type(default)(raw) if raw not in (None, "") else default
            except (TypeError, ValueError):
                _logger.warning("Invalid value %r for %s%s, using %r", raw, PARAM_PREFIX, key, default)
                config[key] = default
        config["max_bytes"] = int(config["max_size_mb"] * 1024 * 1024)
        config["quality"] = max(1, min(95, config["quality"]))
        return config

    @api.model
    def _parse_lead_id(self, value):
        if isinstance(value, bool):
            value = None
        try:
            lead_id = int(value)
            if str(lead_id) != str(value).strip():
                raise ValueError
        except (TypeError, ValueError):
            raise ImageValidationError("INVALID_LEAD_ID", "Field 'lead_id' must be a positive integer.")
        if lead_id <= 0:
            raise ImageValidationError("INVALID_LEAD_ID", "Field 'lead_id' must be a positive integer.")
        return lead_id

    @api.model
    def _get_lead(self, lead_id):
        """Fetch the deal with the *caller's* access rights."""
        lead = self.env["crm.lead"].browse(lead_id).exists()
        if not lead:
            raise ImageValidationError("DEAL_NOT_FOUND", "CRM Deal %s does not exist." % lead_id, status=404)
        try:
            lead.check_access("write")
        except AccessError:
            raise ImageValidationError(
                "ACCESS_DENIED", "You are not allowed to attach files to Deal %s." % lead_id, status=403
            )
        return lead

    @api.model
    def upload_screenshot(self, payload):
        """Validate the payload and create an ir.attachment on the deal.

        :param dict payload: image_base64, filename, mimetype, lead_id
        :raises ImageValidationError: with code/status for the API response
        :return: dict describing the created attachment
        """
        if not isinstance(payload, dict):
            raise ImageValidationError("INVALID_PAYLOAD", "Body must be a JSON object.")
        missing = [f for f in ("image_base64", "filename", "mimetype", "lead_id") if payload.get(f) in (None, "")]
        if missing:
            raise ImageValidationError("MISSING_FIELD", "Missing required field(s): %s." % ", ".join(missing))
        if not isinstance(payload["filename"], str):
            raise ImageValidationError("INVALID_FILENAME", "Field 'filename' must be a string.")

        config = self._get_config()

        # Cheap checks first, expensive decoding last.
        lead_id = self._parse_lead_id(payload["lead_id"])
        mimetype = image_utils.normalize_mimetype(payload["mimetype"])
        raw, uri_mime = image_utils.decode_base64(payload["image_base64"], config["max_bytes"])
        if len(raw) > config["max_bytes"]:
            raise ImageValidationError("FILE_TOO_LARGE", "Image exceeds %s MB." % config["max_size_mb"], status=413)
        if uri_mime and image_utils.normalize_mimetype(uri_mime) != mimetype:
            raise ImageValidationError(
                "MIMETYPE_MISMATCH", "Data URI type '%s' differs from 'mimetype'." % uri_mime, status=415
            )
        image_utils.validate_image(raw, mimetype, config["max_pixels"])
        lead = self._get_lead(lead_id)

        processed = image_utils.process_image(
            raw, mimetype, max_dimension=config["max_dimension"], quality=config["quality"]
        )
        name = image_utils.build_filename(
            lead.id, payload["filename"], processed.extension, fields.Datetime.now()
        )

        attachment = self.env["ir.attachment"].create({
            "name": name,
            "raw": processed.data,
            "mimetype": processed.mimetype,
            "res_model": "crm.lead",
            "res_id": lead.id,
            "description": "Uploaded via API (original filename: %s)" % payload["filename"][:200],
        })
        lead.message_post(
            body="Screenshot uploaded via API: %s" % name,
            attachment_ids=attachment.ids,
            message_type="comment",
            subtype_xmlid="mail.mt_note",
        )
        _logger.info(
            "Deal %s: attachment %s created by uid %s (%d -> %d bytes)",
            lead.id, attachment.id, self.env.uid, processed.original_size, len(processed.data),
        )
        return {
            "attachment_id": attachment.id,
            "lead_id": lead.id,
            "name": attachment.name,
            "mimetype": attachment.mimetype,
            "file_size": len(processed.data),
            "original_size": processed.original_size,
            "width": processed.width,
            "height": processed.height,
            "original_width": processed.original_width,
            "original_height": processed.original_height,
            "resized": processed.resized,
            "compressed": processed.compressed,
            "url": "/web/content/%s?download=true" % attachment.id,
        }
