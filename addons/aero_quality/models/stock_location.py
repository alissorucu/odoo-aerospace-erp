from odoo import fields, models


class StockLocation(models.Model):
    _inherit = "stock.location"

    aero_quarantine = fields.Boolean(
        string="Quarantine Location",
        help="Lots without quality approval can only be moved to quarantine locations.",
    )
