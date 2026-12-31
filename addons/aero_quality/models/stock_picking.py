from collections import defaultdict

from odoo import api, fields, models


class StockPicking(models.Model):
    _inherit = "stock.picking"

    aero_inspection_ids = fields.One2many("aero.inspection", "picking_id", string="Inspections")
    aero_inspection_count = fields.Integer(compute="_compute_aero_inspection_count")

    @api.depends("aero_inspection_ids")
    def _compute_aero_inspection_count(self):
        for picking in self:
            picking.aero_inspection_count = len(picking.aero_inspection_ids)

    def _pre_action_done_hook(self):
        # Refuse before Odoo offers to confirm the delivery of an expired lot anyway.
        self.move_ids.move_line_ids.filtered("picked")._aero_check_quality_gate()
        return super()._pre_action_done_hook()

    def _action_done(self):
        result = super()._action_done()
        for picking in self:
            if picking.state == "done" and picking.picking_type_code == "incoming":
                picking._aero_open_inspections()
        return result

    def _aero_open_inspections(self):
        self.ensure_one()
        quantities = defaultdict(float)
        # Read the lines from the moves: a line added through the API may lack its picking_id.
        for line in self.move_ids.move_line_ids:
            if line.lot_id and line.product_id.aero_requires_inspection:
                quantities[line.lot_id] += line.quantity_product_uom
        inspection_type = "return" if self.location_id.usage == "customer" else "incoming"
        for lot, quantity in quantities.items():
            lot._aero_open_inspection(quantity, inspection_type, picking=self)

    def action_aero_inspections(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Inspections"),
            "res_model": "aero.inspection",
            "view_mode": "list,form",
            "domain": [("picking_id", "=", self.id)],
        }
