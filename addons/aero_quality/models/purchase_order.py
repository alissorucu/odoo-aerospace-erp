from odoo import api, fields, models
from odoo.exceptions import UserError

from .product_template import CRITICAL_CLASSES


class PurchaseOrder(models.Model):
    _inherit = "purchase.order"

    aero_export_license = fields.Char(
        string="Export Licence / End-User Certificate", copy=False, tracking=True
    )
    aero_export_controlled = fields.Boolean(compute="_compute_aero_purchase_warning")
    aero_purchase_warning = fields.Text(compute="_compute_aero_purchase_warning")

    @api.depends(
        "partner_id", "state", "aero_export_license", "order_line.product_id.aero_part_class",
        "order_line.product_id.aero_export_controlled",
    )
    def _compute_aero_purchase_warning(self):
        """Show the buyer what will block the order before they try to confirm it."""
        for order in self:
            order.aero_export_controlled = any(
                order.order_line.product_id.mapped("aero_export_controlled")
            )
            editable = order.state in ("draft", "sent") and order.partner_id
            order.aero_purchase_warning = editable and order._aero_purchase_rule_error()

    def _confirmation_error_message(self):
        return super()._confirmation_error_message() or self._aero_purchase_rule_error()

    def button_approve(self, force=False):
        # Reached without button_confirm too: second approval step, or a call from the API.
        self.filtered(lambda order: order.state != "purchase")._aero_check_purchase_rules()
        return super().button_approve(force=force)

    def write(self, vals):
        result = super().write(vals)
        if {"partner_id", "aero_export_license"} & set(vals):
            self.filtered(lambda order: order.state == "purchase")._aero_check_purchase_rules()
        return result

    def _aero_check_purchase_rules(self, products=None):
        for order in self:
            error = order._aero_purchase_rule_error(products)
            if error:
                raise UserError(error)

    def _aero_purchase_rule_error(self, products=None):
        """Return why aerospace purchasing rules forbid this order, or False.

        :param products: check only these products, for lines added to a confirmed order
        """
        self.ensure_one()
        Approval = self.env["aero.supplier.approval"].sudo()
        if products is None:
            products = self.order_line.product_id
        unapproved = products.filtered(
            lambda p: p.aero_part_class in CRITICAL_CLASSES
            and not Approval._is_approved(self.partner_id, p)
        )
        if unapproved:
            return self.env._(
                "%(partner)s has no valid supplier approval for these critical parts:\n%(products)s",
                partner=self.partner_id.display_name,
                products="\n".join(f"- {product.display_name}" for product in unapproved),
            )
        controlled = products.filtered("aero_export_controlled")
        if controlled and not self.aero_export_license:
            return self.env._(
                "An export licence or end-user certificate number is required for:\n%(products)s",
                products="\n".join(f"- {product.display_name}" for product in controlled),
            )
        return False


class PurchaseOrderLine(models.Model):
    _inherit = "purchase.order.line"

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines._aero_check_confirmed_order()
        return lines

    def write(self, vals):
        result = super().write(vals)
        if "product_id" in vals:
            self._aero_check_confirmed_order()
        return result

    def _aero_check_confirmed_order(self):
        """A part added to an order that is already confirmed is held to the same rules."""
        for order, lines in self.grouped("order_id").items():
            if order.state == "purchase":
                order._aero_check_purchase_rules(lines.product_id)
