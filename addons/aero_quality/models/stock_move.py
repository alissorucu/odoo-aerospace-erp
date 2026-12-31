from odoo import models


class StockMove(models.Model):
    """Reserve only usable lots, so that nobody picks a lot the quality gate will refuse."""

    _inherit = "stock.move"

    def _aero_reserving(self):
        if self.location_dest_id.usage in ("production", "customer"):
            return self.with_context(aero_usable_only=True)
        return self

    def _update_reserved_quantity_vals(self, need, location_id, lot_id=None, package_id=None, owner_id=None, strict=True):
        # Not _update_reserved_quantity: a move fed by another move calls this one directly.
        return super(StockMove, self._aero_reserving())._update_reserved_quantity_vals(
            need, location_id, lot_id, package_id, owner_id, strict
        )

    def _get_available_quantity(self, location_id, lot_id=None, package_id=None, owner_id=None, strict=False, allow_negative=False):
        return super(StockMove, self._aero_reserving())._get_available_quantity(
            location_id, lot_id, package_id, owner_id, strict, allow_negative
        )
