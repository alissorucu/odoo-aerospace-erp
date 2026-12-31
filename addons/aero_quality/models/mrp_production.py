from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import UserError

from .product_template import CRITICAL_CLASSES


class MrpProduction(models.Model):
    _inherit = "mrp.production"

    aero_inspection_ids = fields.One2many("aero.inspection", "production_id", string="Inspections")
    aero_inspection_count = fields.Integer(compute="_compute_aero_inspection_count")

    @api.depends("aero_inspection_ids")
    def _compute_aero_inspection_count(self):
        for production in self:
            production.aero_inspection_count = len(production.aero_inspection_ids)

    def action_confirm(self):
        for production in self:
            bom = production.bom_id
            if bom and not bom.active and bom.product_tmpl_id.aero_part_class in CRITICAL_CLASSES:
                raise UserError(
                    self.env._(
                        "%(order)s: %(revision)s is not a released revision, nothing can be built with it.",
                        order=production.name,
                        revision=bom.display_name,
                    )
                )
        return super().action_confirm()

    def pre_button_mark_done(self):
        for production in self:
            if production.product_tracking == "serial" and len(production.lot_producing_ids) > 1:
                # Odoo links every consumed lot to every serial number of the order.
                raise UserError(
                    self.env._(
                        "%s: build each serial number on its own manufacturing order, "
                        "so that its as-built record lists only its own components.",
                        production.name,
                    )
                )
        # Refuse before Odoo offers to confirm the use of an expired lot anyway.
        self.move_raw_ids.move_line_ids.filtered("picked")._aero_check_quality_gate()
        return super().pre_button_mark_done()

    def _post_inventory(self, cancel_backorder=False):
        already_done = self.move_finished_ids.move_line_ids.filtered(lambda l: l.state == "done")
        result = super()._post_inventory(cancel_backorder=cancel_backorder)
        for production in self:
            lines = production.move_finished_ids.move_line_ids.filtered(lambda l: l.state == "done")
            production._aero_open_final_inspections(lines - already_done)
        return result

    def _aero_open_final_inspections(self, lines):
        self.ensure_one()
        quantities = defaultdict(float)
        for line in lines:
            if line.lot_id and line.product_id.aero_requires_inspection:
                quantities[line.lot_id] += line.quantity_product_uom
        for lot, quantity in quantities.items():
            lot._aero_open_inspection(quantity, "final", production=self)

    def _aero_is_first_article(self):
        """Was nothing accepted yet that was built with this revision of a critical product?"""
        self.ensure_one()
        if not self.bom_id or self.product_id.aero_part_class not in CRITICAL_CLASSES:
            return False
        return not self.env["aero.inspection"].sudo().search_count(
            [
                ("inspection_type", "=", "final"),
                ("state", "=", "passed"),
                ("production_id.bom_id", "=", self.bom_id.id),
            ],
            limit=1,
        )

    def _aero_component_deviations(self):
        """List components whose consumption differs from what the order planned."""
        deviations = []
        for move in self.move_raw_ids:
            planned = move.product_uom_qty if move.bom_line_id else 0.0
            actual = move.quantity if move.state == "done" else 0.0
            if move.product_uom.compare(planned, actual) != 0:
                deviations.append(
                    {
                        "production": move.raw_material_production_id,
                        "product": move.product_id,
                        "planned": planned,
                        "actual": actual,
                        "uom": move.product_uom,
                    }
                )
        return deviations

    def action_aero_inspections(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Inspections"),
            "res_model": "aero.inspection",
            "view_mode": "list,form",
            "domain": [("production_id", "=", self.id)],
        }
