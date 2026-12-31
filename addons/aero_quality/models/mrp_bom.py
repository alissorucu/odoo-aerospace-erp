from odoo import fields, models


class MrpBom(models.Model):
    _inherit = "mrp.bom"

    aero_material_cost = fields.Float(
        string="Material Cost", compute="_compute_aero_local_rate", digits="Product Price"
    )
    aero_local_rate = fields.Float(
        string="Local Content Indicator (%)",
        compute="_compute_aero_local_rate",
        help="Weighted by direct material cost. Labour and overhead are not included, so it does "
        "not replace the official local content calculation.",
    )

    def _compute_aero_local_rate(self):
        for bom in self:
            total, local = bom._aero_cost_split()
            bom.aero_material_cost = total
            bom.aero_local_rate = 100 * local / total if total else 0.0

    def _aero_cost_split(self, parents=()):
        """Return the (total, local) material cost, going down through sub-assemblies."""
        self.ensure_one()
        total = local = 0.0
        if self.id in parents:
            return total, local
        for line in self.bom_line_ids:
            product = line.product_id
            quantity = line.product_uom_id._compute_quantity(line.product_qty, product.uom_id)
            sub_bom = self._bom_find(product, company_id=self.company_id.id)[product]
            if sub_bom:
                sub_total, sub_local = sub_bom._aero_cost_split(parents + (self.id,))
                output = sub_bom.product_uom_id._compute_quantity(
                    sub_bom.product_qty, product.uom_id
                )
                factor = quantity / output if output else 0.0
                total += sub_total * factor
                local += sub_local * factor
            else:
                cost = product.standard_price * quantity
                total += cost
                local += cost * product.aero_local_rate / 100
        return total, local
