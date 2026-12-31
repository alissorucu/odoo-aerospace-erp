from odoo import api, fields, models
from odoo.exceptions import ValidationError

PART_CLASSES = [
    ("standard", "Standard"),
    ("critical", "Critical"),
    ("flight_safety", "Flight Safety Critical"),
]
CRITICAL_CLASSES = ("critical", "flight_safety")


class ProductTemplate(models.Model):
    _inherit = "product.template"

    aero_part_class = fields.Selection(
        PART_CLASSES,
        string="Part Class",
        default="standard",
        required=True,
        tracking=True,
        help="Critical classes can only be purchased from an approved supplier.",
    )
    aero_requires_inspection = fields.Boolean(
        string="Inspection Required",
        tracking=True,
        help="Each lot is quarantined until it is inspected: on receipt for purchased parts, "
        "at the end of production for manufactured ones.",
    )
    aero_inspection_template_id = fields.Many2one(
        "aero.inspection.template", string="Inspection Plan"
    )
    aero_export_controlled = fields.Boolean(
        string="Export Controlled",
        tracking=True,
        help="Purchase orders need a licence or end-user certificate number.",
    )
    aero_local_rate = fields.Float(
        string="Local Content (%)",
        help="Rate declared by the supplier of a purchased part. For manufactured products the "
        "rate is computed on the bill of materials.",
    )

    @api.constrains("aero_local_rate")
    def _check_aero_local_rate(self):
        for product in self:
            if not 0 <= product.aero_local_rate <= 100:
                raise ValidationError(self.env._("Local content must be between 0 and 100."))

    @api.constrains("aero_requires_inspection", "tracking")
    def _check_aero_inspection_tracking(self):
        for product in self:
            if product.aero_requires_inspection and product.tracking == "none":
                raise ValidationError(
                    self.env._(
                        "%s: products that require inspection must be tracked by lot or serial number.",
                        product.display_name,
                    )
                )
