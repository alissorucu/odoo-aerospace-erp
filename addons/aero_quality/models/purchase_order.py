from odoo import api, fields, models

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

    def _aero_purchase_rule_error(self):
        """Return why aerospace purchasing rules forbid this order, or False."""
        self.ensure_one()
        Approval = self.env["aero.supplier.approval"].sudo()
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
