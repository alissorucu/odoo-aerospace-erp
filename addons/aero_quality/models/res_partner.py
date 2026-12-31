from odoo import api, fields, models


class ResPartner(models.Model):
    _inherit = "res.partner"

    aero_approval_ids = fields.One2many(
        "aero.supplier.approval", "partner_id", string="Supplier Approvals"
    )
    aero_approval_state = fields.Selection(
        [
            ("approved", "Approved"),
            ("expiring", "Expiring Soon"),
            ("not_approved", "Not Approved"),
        ],
        string="Supplier Approval",
        compute="_compute_aero_approval_state",
    )

    @api.depends("aero_approval_ids.state")
    def _compute_aero_approval_state(self):
        for partner in self:
            states = set(partner.sudo().aero_approval_ids.mapped("state"))
            if "valid" in states:
                partner.aero_approval_state = "approved"
            elif "expiring" in states:
                partner.aero_approval_state = "expiring"
            else:
                partner.aero_approval_state = "not_approved"

    def action_aero_approvals(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Supplier Approvals"),
            "res_model": "aero.supplier.approval",
            "view_mode": "list,form",
            "domain": [("partner_id", "=", self.id)],
            "context": {"default_partner_id": self.id},
        }
