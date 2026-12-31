from odoo import models
from odoo.fields import Domain


class StockQuant(models.Model):
    _inherit = "stock.quant"

    def _get_gather_domain(self, product_id, location_id, lot_id=None, package_id=None, owner_id=None, strict=False):
        domain = super()._get_gather_domain(product_id, location_id, lot_id, package_id, owner_id, strict)
        if self.env.context.get("aero_usable_only"):
            usable = ["released"] if product_id.aero_requires_inspection else ["released", "none"]
            domain &= Domain("lot_id", "=", False) | Domain(
                "lot_id.aero_quality_state", "in", usable
            )
        return domain
