import re

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.fields import Command

# Letters used for drawing revisions: I, O, Q, S, X and Z are skipped, they are misread too easily.
REVISION_LETTERS = "ABCDEFGHJKLMNPRTUVWY"


class AeroEngineeringChange(models.Model):
    """Replaces a released bill of materials by a new revision, with somebody else's approval."""

    _name = "aero.engineering.change"
    _description = "Engineering Change"
    _inherit = ["aero.audit.mixin", "mail.thread", "mail.activity.mixin"]
    _order = "id desc"

    _initial_state = "draft"
    # Locked during the review too: what is approved is what was submitted.
    _locked_states = ("review", "approved", "rejected")
    _workflow_fields = frozenset(
        {
            "name", "company_id", "new_bom_id", "requester_id", "line_ids", "cost_before",
            "cost_after", "local_rate_before", "local_rate_after", "decided_by_id",
            "decided_date",
        }
    )

    name = fields.Char(string="Reference", default="/", readonly=True, copy=False)
    title = fields.Char(required=True, tracking=True)
    company_id = fields.Many2one(
        "res.company", required=True, readonly=True, default=lambda self: self.env.company
    )
    bom_id = fields.Many2one(
        "mrp.bom",
        string="Current Revision",
        required=True,
        index=True,
        domain=[("type", "=", "normal")],
    )
    product_tmpl_id = fields.Many2one(
        related="bom_id.product_tmpl_id", string="Product", store=True, index=True
    )
    new_bom_id = fields.Many2one(
        "mrp.bom", string="New Revision", readonly=True, copy=False, index=True
    )
    reason = fields.Selection(
        [
            ("nonconformance", "Corrective Action"),
            ("improvement", "Design Improvement"),
            ("obsolescence", "Part No Longer Available"),
            ("customer", "Customer Request"),
        ],
        required=True,
        default="improvement",
        tracking=True,
    )
    nonconformance_id = fields.Many2one(
        "aero.nonconformance", string="Originating Nonconformance", index="btree_not_null"
    )
    description = fields.Text(string="Justification")
    open_order_policy = fields.Selection(
        [
            ("keep", "Finish on the current revision"),
            ("update", "Move to the new revision if not started"),
        ],
        string="Open Manufacturing Orders",
        required=True,
        default="keep",
        tracking=True,
        help="What happens on approval to the confirmed orders. Draft orders always move to the "
        "new revision, orders in progress always finish on the current one.",
    )
    open_order_count = fields.Integer(compute="_compute_open_order_count", compute_sudo=True)
    requester_id = fields.Many2one(
        "res.users",
        string="Requested By",
        readonly=True,
        copy=False,
        default=lambda self: self.env.user,
        tracking=True,
    )
    state = fields.Selection(
        [
            ("draft", "Draft"),
            ("review", "Under Review"),
            ("approved", "Approved"),
            ("rejected", "Rejected"),
        ],
        string="Status",
        default="draft",
        required=True,
        readonly=True,
        copy=False,
        index=True,
        tracking=True,
    )
    # What the approver decided on. Recorded on submission, because costs move afterwards.
    line_ids = fields.One2many(
        "aero.engineering.change.line", "change_id", string="Differences", readonly=True, copy=False
    )
    cost_before = fields.Float(
        string="Material Cost Before", digits="Product Price", readonly=True, copy=False
    )
    cost_after = fields.Float(
        string="Material Cost After", digits="Product Price", readonly=True, copy=False
    )
    cost_change = fields.Float(
        string="Cost Change per Unit", digits="Product Price", compute="_compute_cost_change"
    )
    local_rate_before = fields.Float(
        string="Local Content Before (%)", readonly=True, copy=False
    )
    local_rate_after = fields.Float(string="Local Content After (%)", readonly=True, copy=False)
    decided_by_id = fields.Many2one("res.users", string="Decided By", readonly=True, copy=False)
    decided_date = fields.Datetime(string="Decided On", readonly=True, copy=False)

    _one_change_per_revision = models.UniqueIndex(
        "(bom_id) WHERE state IN ('draft', 'review')",
        "Another engineering change is already open for this revision.",
    )

    @api.depends("cost_before", "cost_after")
    def _compute_cost_change(self):
        for change in self:
            change.cost_change = change.cost_after - change.cost_before

    def _compute_open_order_count(self):
        for change in self:
            change.open_order_count = self.env["mrp.production"].search_count(
                change._get_open_order_domain()
            )

    def _get_open_order_domain(self):
        self.ensure_one()
        return [("bom_id", "=", self.bom_id.id), ("state", "not in", ("done", "cancel"))]

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "/") == "/":
                vals["name"] = (
                    self.env["ir.sequence"].next_by_code("aero.engineering.change") or "/"
                )
            if not self.env.su:
                # Nobody files a change in the name of someone else, to approve it afterwards.
                vals["requester_id"] = self.env.uid
        changes = super().create(vals_list)
        if not self.env.su and any(change.new_bom_id for change in changes):
            raise AccessError(self.env._("The new revision is created from the change itself."))
        return changes

    def write(self, vals):
        if "bom_id" in vals and self.new_bom_id:
            raise UserError(
                self.env._("The current revision cannot change once the new one has been created.")
            )
        return super().write(vals)

    # -------------------------------------------------------------------------
    # Workflow
    # -------------------------------------------------------------------------

    def action_create_revision(self):
        """Copy the current revision. The copy stays archived, so nothing can be built with it."""
        self.ensure_one()
        self._check_engineer()
        self._check_state("draft")
        if not self.new_bom_id:
            self._check_current_revision()
            revision = self.bom_id.copy(
                {"active": False, "code": self._get_next_code(self.bom_id.code)}
            )
            self.sudo().new_bom_id = revision
        return self.action_open_revision()

    @api.model
    def _get_next_code(self, code):
        """``KNT Rev.A`` becomes ``KNT Rev.B``, and ``KNT Rev.Y`` becomes ``KNT Rev.AA``."""
        match = re.fullmatch(r"(.*\bRev\.?\s*)([A-Z]?)([A-Z])", code or "")
        if not match:
            return f"{code or ''} Rev.B".strip()
        prefix, first, last = match.groups()
        following = [letter for letter in REVISION_LETTERS if letter > last]
        if following:
            return prefix + first + following[0]
        return prefix + (chr(ord(first) + 1) if first else "A") + "A"

    def action_submit(self):
        self._check_engineer()
        for change in self:
            change._check_state("draft")
            change._check_current_revision()
            if not change.new_bom_id:
                raise UserError(self.env._("%s: create the new revision first.", change.name))
            if not change.description:
                raise UserError(self.env._("%s: explain why the change is needed.", change.name))
            differences = change._get_differences()
            if not differences:
                raise UserError(
                    self.env._("%s: the new revision is identical to the current one.", change.name)
                )
            if change.new_bom_id.code == change.bom_id.code:
                raise UserError(
                    self.env._("%s: give the new revision its own reference.", change.name)
                )
            change.sudo().write(
                {
                    "state": "review",
                    "requester_id": self.env.uid,
                    "line_ids": [Command.clear(), *map(Command.create, differences)],
                    "cost_before": change.bom_id.aero_material_cost,
                    "cost_after": change.new_bom_id.aero_material_cost,
                    "local_rate_before": change.bom_id.aero_local_rate,
                    "local_rate_after": change.new_bom_id.aero_local_rate,
                }
            )
        return True

    def action_send_back(self):
        self._check_approver()
        for change in self:
            change._check_state("review")
            change.sudo().state = "draft"
        return True

    def action_reject(self):
        self._check_approver()
        for change in self:
            change._check_state("review")
            change._decide("rejected")
        return True

    def action_approve(self):
        self._check_approver()
        for change in self:
            change._check_state("review")
            if change.requester_id == self.env.user:
                raise UserError(
                    self.env._("%s must be approved by someone other than its requester.", change.name)
                )
            change._check_current_revision()
            change._release()
            change._decide("approved")
        return True

    def _release(self):
        """Swap the revisions, then apply the decision about the open orders."""
        self.ensure_one()
        change = self.sudo()
        change.bom_id.action_archive()
        change.new_bom_id.action_unarchive()
        states = ["draft", "confirmed"] if change.open_order_policy == "update" else ["draft"]
        orders = self.env["mrp.production"].sudo().search(
            [("bom_id", "=", change.bom_id.id), ("state", "in", states)]
        )
        for order in orders:
            order._link_bom(change.new_bom_id)
            order.is_outdated_bom = False
            order.message_post(
                body=self.env._(
                    "%(change)s: moved to %(revision)s.",
                    change=change.name,
                    revision=change.new_bom_id.code,
                )
            )

    def _decide(self, state):
        self.sudo().write(
            {
                "state": state,
                "decided_by_id": self.env.uid,
                "decided_date": fields.Datetime.now(),
            }
        )

    def _check_state(self, expected):
        self.ensure_one()
        if self.state != expected:
            states = dict(self._fields["state"]._description_selection(self.env))
            raise UserError(
                self.env._(
                    "%(change)s: this is only possible in the status %(state)s.",
                    change=self.name,
                    state=states[expected],
                )
            )

    def _check_current_revision(self):
        if not self.bom_id.active:
            raise UserError(
                self.env._(
                    "%(change)s: %(revision)s is no longer the current revision.",
                    change=self.name,
                    revision=self.bom_id.display_name,
                )
            )

    def _check_engineer(self):
        if not self.env.user.has_group("mrp.group_mrp_manager"):
            raise AccessError(self.env._("Only a manufacturing administrator can revise a product."))

    def _check_approver(self):
        if not self.env.user.has_group("aero_quality.group_aero_quality_manager"):
            raise AccessError(
                self.env._("Only a quality manager can decide on an engineering change.")
            )

    def _get_differences(self):
        """Compare the components of both revisions, in the unit of each product."""
        self.ensure_one()
        before, after = self.bom_id._aero_components(), self.new_bom_id._aero_components()
        return [
            {
                "product_id": product.id,
                "quantity_before": before.get(product, 0.0),
                "quantity_after": after.get(product, 0.0),
            }
            for product in (before | after)
            if product.uom_id.compare(before.get(product, 0.0), after.get(product, 0.0)) != 0
        ]

    @api.ondelete(at_uninstall=False)
    def _unlink_except_submitted(self):
        if self.filtered(lambda change: change.state != "draft"):
            raise UserError(self.env._("Only a draft engineering change can be deleted."))

    def unlink(self):
        abandoned = self.new_bom_id
        result = super().unlink()
        abandoned.sudo().unlink()
        return result

    # -------------------------------------------------------------------------
    # Smart buttons
    # -------------------------------------------------------------------------

    def action_open_revision(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": "mrp.bom",
            "res_id": self.new_bom_id.id,
            "view_mode": "form",
        }

    def action_open_orders(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Open Manufacturing Orders"),
            "res_model": "mrp.production",
            "view_mode": "list,form",
            "domain": self._get_open_order_domain(),
        }


class AeroEngineeringChangeLine(models.Model):
    _name = "aero.engineering.change.line"
    _description = "Engineering Change Difference"
    _order = "id"

    change_id = fields.Many2one(
        "aero.engineering.change",
        string="Engineering Change",
        required=True,
        ondelete="cascade",
        index=True,
    )
    product_id = fields.Many2one("product.product", string="Component", required=True)
    uom_id = fields.Many2one(related="product_id.uom_id")
    quantity_before = fields.Float(string="Before", digits="Product Unit")
    quantity_after = fields.Float(string="After", digits="Product Unit")
    kind = fields.Selection(
        [("added", "Added"), ("removed", "Removed"), ("changed", "Quantity Changed")],
        string="Change",
        compute="_compute_kind",
    )

    @api.depends("quantity_before", "quantity_after")
    def _compute_kind(self):
        for line in self:
            if not line.quantity_before:
                line.kind = "added"
            elif not line.quantity_after:
                line.kind = "removed"
            else:
                line.kind = "changed"
