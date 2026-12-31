from odoo import fields, models
from odoo.exceptions import UserError


class StockMoveLine(models.Model):
    _inherit = "stock.move.line"

    def _action_done(self):
        self._aero_check_quality_gate()
        return super()._action_done()

    def _aero_check_quality_gate(self):
        """Every stock movement of a lot passes here, whatever screen or API triggered it."""
        for line in self.filtered(lambda l: l.lot_id and l.quantity):
            if line._aero_is_exempt_move():
                continue
            lot = line.lot_id
            if lot._aero_is_blocked():
                states = dict(lot._fields["aero_quality_state"]._description_selection(self.env))
                raise UserError(
                    self.env._(
                        "%(product)s, lot %(lot)s cannot be used. Quality status: %(state)s.\n"
                        "The lot must first pass its quality inspection.",
                        product=line.product_id.display_name,
                        lot=lot.name,
                        state=states[lot.aero_quality_state],
                    )
                )
            leaves_stock = line.location_dest_id.usage in ("production", "customer")
            if leaves_stock and lot._aero_is_expired():
                raise UserError(
                    self.env._(
                        "%(product)s, lot %(lot)s cannot be used. Its shelf life ended on %(date)s.",
                        product=line.product_id.display_name,
                        lot=lot.name,
                        date=fields.Date.to_string(lot.expiration_date),
                    )
                )

    def _aero_is_exempt_move(self):
        """Entering stock, or leaving it as a return or as scrap, needs no approval."""
        self.ensure_one()
        source, destination = self.location_id, self.location_dest_id
        return (
            source.usage in ("supplier", "customer", "inventory")
            or bool(self.move_id.production_id)
            # Dismantling is how a rejected assembly is taken apart.
            or bool(self.move_id.unbuild_id or self.move_id.consume_unbuild_id)
            or destination.usage in ("supplier", "inventory")
            or destination.aero_quarantine
        )
