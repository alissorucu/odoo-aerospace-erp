from odoo import api, fields, models
from odoo.exceptions import UserError

# Changing one of these on a line that is already done moves the stock again.
STOCK_FIELDS = {"product_id", "lot_id", "quantity", "location_id", "location_dest_id"}


class StockMoveLine(models.Model):
    _inherit = "stock.move.line"

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        # A line added to a finished operation moves stock without any validation.
        lines.filtered(lambda line: line.state == "done")._aero_check_quality_gate()
        return lines

    def write(self, vals):
        result = super().write(vals)
        if STOCK_FIELDS & set(vals):
            self.filtered(lambda line: line.state == "done")._aero_check_quality_gate()
        return result

    def _action_done(self):
        self._aero_check_quality_gate()
        named = self.filtered(lambda line: line.lot_name and not line.lot_id)
        result = super()._action_done()
        # A lot typed by its name only becomes a known lot during the validation.
        named.exists()._aero_check_quality_gate()
        return result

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
        if destination.usage in ("supplier", "inventory") or destination.aero_quarantine:
            return True
        move = self.move_id
        # Dismantling is how a rejected assembly is taken apart.
        if move.production_id or move.unbuild_id or move.consume_unbuild_id:
            return True
        # A receipt, a customer return or a stock count brings goods in. It is no way to
        # send a blocked lot straight on to production or to a customer.
        return source.usage in ("supplier", "customer", "inventory") and destination.usage not in (
            "production",
            "customer",
        )
