from collections import defaultdict
from contextlib import contextmanager

from odoo import api, fields, models
from odoo.exceptions import UserError

from .product_template import CRITICAL_CLASSES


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
    aero_origin_change_ids = fields.One2many(
        "aero.engineering.change", "new_bom_id", string="Introduced By"
    )
    aero_change_ids = fields.One2many(
        "aero.engineering.change", "bom_id", string="Engineering Changes"
    )
    aero_change_count = fields.Integer(compute="_compute_aero_change_count")
    aero_locked = fields.Boolean(string="Revision Locked", compute="_compute_aero_locked")

    def _compute_aero_local_rate(self):
        for bom in self:
            total, local = bom._aero_cost_split()
            bom.aero_material_cost = total
            bom.aero_local_rate = 100 * local / total if total else 0.0

    @api.depends("aero_change_ids", "aero_origin_change_ids")
    def _compute_aero_change_count(self):
        for bom in self:
            bom.aero_change_count = len(bom.aero_change_ids | bom.aero_origin_change_ids)

    @api.depends("product_tmpl_id.aero_part_class", "aero_origin_change_ids.state")
    def _compute_aero_locked(self):
        locked = self._aero_get_locked()
        for bom in self:
            bom.aero_locked = bom._origin in locked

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

    # -------------------------------------------------------------------------
    # Revision control
    # -------------------------------------------------------------------------

    def _aero_get_locked(self):
        """Return the revisions whose content may not change any more.

        For a critical product that is every revision something was built with, and every one
        that was submitted for approval.
        """
        controlled = self._origin.sudo().filtered(
            lambda bom: bom.type == "normal"
            and bom.product_tmpl_id.aero_part_class in CRITICAL_CLASSES
        )
        used = self.env["mrp.production"].sudo()._read_group(
            [("bom_id", "in", controlled.ids), ("state", "not in", ("draft", "cancel"))],
            aggregates=["bom_id:recordset"],
        )[0][0]
        submitted = controlled.filtered(
            lambda bom: any(change.state != "draft" for change in bom.aero_origin_change_ids)
        )
        return (used | submitted).with_env(self.env)

    @api.model_create_multi
    def create(self, vals_list):
        boms = super().create(vals_list)
        boms.filtered("active")._aero_check_single_revision()
        return boms

    def write(self, vals):
        with self._aero_revision_lock():
            result = super().write(vals)
        if vals.get("active"):
            self._aero_check_single_revision()
        return result

    @api.ondelete(at_uninstall=False)
    def _unlink_except_locked(self):
        self._aero_get_locked()._aero_raise_locked()

    @contextmanager
    def _aero_revision_lock(self):
        """Refuse a change to the content of a locked revision.

        The content is compared, not the written fields: saving a form or importing the same
        file again writes the same values, and must stay possible.
        """
        locked = self._aero_get_locked()
        before = {bom: (bom._aero_content(), bom.display_name) for bom in locked}
        yield
        for bom, (content, name) in before.items():
            if bom._aero_content() != content:
                bom._aero_raise_locked(name)

    def _aero_content(self):
        self.ensure_one()
        return (
            self.product_tmpl_id, self.product_id, self.code, self.type, self.product_qty,
            self.product_uom_id,
            sorted(
                (line.product_id.id, line.product_qty, line.product_uom_id.id)
                for line in self.bom_line_ids
            ),
        )

    def _aero_components(self):
        """Return {component: quantity in the unit of the component}."""
        self.ensure_one()
        components = defaultdict(float)
        for line in self.bom_line_ids:
            components[line.product_id] += line.product_uom_id._compute_quantity(
                line.product_qty, line.product_id.uom_id
            )
        return dict(components)

    def _aero_check_single_revision(self):
        """A second active revision would be a way around the engineering change."""
        for bom in self:
            others = self.with_context(active_test=False).search(
                [("product_tmpl_id", "=", bom.product_tmpl_id.id), ("id", "!=", bom.id)]
            )
            others._aero_get_locked().filtered(
                lambda other: not other.product_id
                or not bom.product_id
                or other.product_id == bom.product_id
            )._aero_raise_locked()

    def _aero_raise_locked(self, name=None):
        """Only the engineering change itself (in sudo) swaps locked revisions."""
        if self and not self.env.su:
            raise UserError(
                self.env._(
                    "%s is a released revision of a critical product. "
                    "Use an engineering change to replace it.",
                    name or self[0].display_name,
                )
            )

    def action_aero_changes(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Engineering Changes"),
            "res_model": "aero.engineering.change",
            "view_mode": "list,form",
            "domain": ["|", ("bom_id", "=", self.id), ("new_bom_id", "=", self.id)],
            "context": {"default_bom_id": self.id},
        }


class MrpBomLine(models.Model):
    _inherit = "mrp.bom.line"

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines.bom_id._aero_get_locked()._aero_raise_locked()
        return lines

    def write(self, vals):
        with (self.bom_id | self.bom_id.browse(vals.get("bom_id")))._aero_revision_lock():
            return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_locked(self):
        self.bom_id._aero_get_locked()._aero_raise_locked()
