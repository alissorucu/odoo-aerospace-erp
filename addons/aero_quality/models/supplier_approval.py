from datetime import timedelta

from odoo import api, fields, models

EXPIRY_NOTICE_DAYS = 60


class AeroSupplierApproval(models.Model):
    _name = "aero.supplier.approval"
    _description = "Supplier Approval"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "date_to, id"

    partner_id = fields.Many2one(
        "res.partner", string="Supplier", required=True, index=True, tracking=True
    )
    certificate_type = fields.Selection(
        [
            ("as9100", "AS9100"),
            ("as9120", "AS9120"),
            ("nadcap", "Nadcap"),
            ("iso9001", "ISO 9001"),
            ("audit", "On-Site Audit"),
        ],
        string="Basis",
        required=True,
        tracking=True,
    )
    certificate_number = fields.Char(tracking=True)
    certificate_file = fields.Binary(string="Certificate", attachment=True)
    certificate_filename = fields.Char()
    date_from = fields.Date(
        string="Valid From", required=True, default=fields.Date.context_today, tracking=True
    )
    date_to = fields.Date(string="Valid To", required=True, tracking=True)
    category_ids = fields.Many2many(
        "product.category",
        string="Scope",
        help="Leave empty to cover every product category. Child categories are included.",
    )
    suspended = fields.Boolean(tracking=True)
    responsible_id = fields.Many2one(
        "res.users",
        string="Responsible",
        default=lambda self: self.env.user,
        tracking=True,
        help="Reminded before the approval expires.",
    )
    state = fields.Selection(
        [
            ("planned", "Not Started"),
            ("valid", "Valid"),
            ("expiring", "Expiring Soon"),
            ("expired", "Expired"),
            ("suspended", "Suspended"),
        ],
        string="Status",
        compute="_compute_state",
    )
    note = fields.Text(string="Notes")

    _dates_ordered = models.Constraint(
        "CHECK(date_to >= date_from)", "The end date cannot be before the start date."
    )

    @api.depends("date_from", "date_to", "suspended")
    def _compute_state(self):
        today = fields.Date.context_today(self)
        for approval in self:
            if approval.suspended:
                approval.state = "suspended"
            elif not approval.date_from or not approval.date_to or approval.date_from > today:
                approval.state = "planned"
            elif approval.date_to < today:
                approval.state = "expired"
            elif approval.date_to <= today + timedelta(days=EXPIRY_NOTICE_DAYS):
                approval.state = "expiring"
            else:
                approval.state = "valid"

    @api.depends("partner_id", "certificate_type")
    def _compute_display_name(self):
        labels = dict(self._fields["certificate_type"]._description_selection(self.env))
        for approval in self:
            parts = [approval.partner_id.display_name, labels.get(approval.certificate_type)]
            approval.display_name = " - ".join(part for part in parts if part)

    @api.model
    def _is_approved(self, partner, product):
        """Is this supplier approved today for the category of this product?"""
        today = fields.Date.context_today(self)
        approvals = self.search(
            [
                ("partner_id", "=", partner.commercial_partner_id.id),
                ("suspended", "=", False),
                ("date_from", "<=", today),
                ("date_to", ">=", today),
            ]
        )
        ancestors = {int(i) for i in (product.categ_id.parent_path or "").split("/") if i}
        return any(
            not approval.category_ids or ancestors & set(approval.category_ids.ids)
            for approval in approvals
        )

    @api.model
    def _cron_remind_expiring(self):
        """Schedule one renewal activity per approval that is about to expire."""
        today = fields.Date.context_today(self)
        expiring = self.search(
            [
                ("suspended", "=", False),
                ("date_to", ">=", today),
                ("date_to", "<=", today + timedelta(days=EXPIRY_NOTICE_DAYS)),
            ]
        )
        for approval in expiring.filtered(lambda a: not a.activity_ids):
            approval.activity_schedule(
                "mail.mail_activity_data_todo",
                date_deadline=approval.date_to - timedelta(days=EXPIRY_NOTICE_DAYS // 2),
                summary=self.env._("Renew the supplier approval"),
                user_id=approval.responsible_id.id or self.env.uid,
            )
