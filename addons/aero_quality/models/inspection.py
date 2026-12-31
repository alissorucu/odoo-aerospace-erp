from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.fields import Command

from .product_template import CRITICAL_CLASSES

CHECK_TYPES = [("visual", "Visual / Document"), ("measure", "Measurement")]
CRITERIA_FIELDS = ("name", "check_type", "value_min", "value_max", "unit")


class AeroInspectionTemplate(models.Model):
    _name = "aero.inspection.template"
    _description = "Inspection Plan"

    name = fields.Char(required=True)
    active = fields.Boolean(default=True)
    line_ids = fields.One2many(
        "aero.inspection.template.line", "template_id", string="Checks", copy=True
    )


class AeroInspectionTemplateLine(models.Model):
    _name = "aero.inspection.template.line"
    _description = "Inspection Plan Check"
    _order = "sequence, id"

    template_id = fields.Many2one("aero.inspection.template", required=True, ondelete="cascade")
    sequence = fields.Integer(default=10)
    name = fields.Char(string="Check", required=True)
    check_type = fields.Selection(CHECK_TYPES, string="Type", required=True, default="visual")
    value_min = fields.Float(string="Minimum", digits=(16, 4))
    value_max = fields.Float(string="Maximum", digits=(16, 4))
    unit = fields.Char()

    _limits_ordered = models.Constraint(
        "CHECK(check_type != 'measure' OR value_max >= value_min)",
        "The maximum cannot be lower than the minimum.",
    )


class AeroInspection(models.Model):
    _name = "aero.inspection"
    _description = "Quality Inspection"
    _inherit = ["aero.audit.mixin", "mail.thread", "mail.activity.mixin"]
    _order = "id desc"

    _closed_states = ("passed", "failed")

    name = fields.Char(string="Reference", default="/", readonly=True, copy=False)
    inspection_type = fields.Selection(
        [
            ("incoming", "Incoming"),
            ("final", "Final Acceptance"),
            ("return", "Customer Return"),
        ],
        string="Type",
        default="incoming",
        required=True,
        readonly=True,
    )
    picking_id = fields.Many2one("stock.picking", string="Receipt", readonly=True, index=True)
    production_id = fields.Many2one(
        "mrp.production", string="Manufacturing Order", readonly=True, index=True
    )
    origin_nonconformance_id = fields.Many2one(
        "aero.nonconformance", string="Re-inspection After", readonly=True
    )
    partner_id = fields.Many2one("res.partner", string="Supplier", readonly=True, index=True)
    product_id = fields.Many2one("product.product", required=True, readonly=True, index=True)
    part_class = fields.Selection(related="product_id.aero_part_class")
    lot_id = fields.Many2one(
        "stock.lot", string="Lot / Serial Number", required=True, readonly=True, index=True
    )
    quantity = fields.Float(digits="Product Unit", readonly=True)
    uom_id = fields.Many2one(related="product_id.uom_id")
    company_id = fields.Many2one(
        "res.company", required=True, readonly=True, default=lambda self: self.env.company
    )
    coc_required = fields.Boolean(compute="_compute_coc_required")
    coc_number = fields.Char(string="Certificate of Conformity", tracking=True)
    coc_file = fields.Binary(string="Certificate File", attachment=True)
    coc_filename = fields.Char()
    line_ids = fields.One2many("aero.inspection.line", "inspection_id", string="Checks")
    state = fields.Selection(
        [("draft", "To Inspect"), ("passed", "Passed"), ("failed", "Failed")],
        string="Status",
        default="draft",
        required=True,
        readonly=True,
        copy=False,
        index=True,
        tracking=True,
    )
    inspector_id = fields.Many2one("res.users", string="Inspected By", readonly=True, copy=False)
    inspection_date = fields.Datetime(string="Inspected On", readonly=True, copy=False)
    nonconformance_ids = fields.One2many(
        "aero.nonconformance", "inspection_id", string="Nonconformances"
    )
    note = fields.Text(string="Notes")

    @api.depends("inspection_type", "part_class")
    def _compute_coc_required(self):
        for inspection in self:
            inspection.coc_required = (
                inspection.inspection_type == "incoming"
                and inspection.part_class in CRITICAL_CLASSES
            )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "/") == "/":
                vals["name"] = self.env["ir.sequence"].next_by_code("aero.inspection") or "/"
        return super().create(vals_list)

    @api.model
    def _create_for_lot(
        self, lot, quantity, inspection_type, picking=None, production=None, nonconformance=None
    ):
        """Open the inspection of a lot with a snapshot of its plan.

        The checks are copied, so a later change to the plan does not rewrite past evidence.
        """
        company = (picking or production or lot).company_id or self.env.company
        partner = picking.partner_id.commercial_partner_id if picking else self.env["res.partner"]
        return self.create(
            {
                "inspection_type": inspection_type,
                "picking_id": picking and picking.id,
                "production_id": production and production.id,
                "origin_nonconformance_id": nonconformance and nonconformance.id,
                "partner_id": partner.id,
                "company_id": company.id,
                "product_id": lot.product_id.id,
                "lot_id": lot.id,
                "quantity": quantity,
                "line_ids": [
                    Command.create(
                        {"sequence": line.sequence, **{f: line[f] for f in CRITERIA_FIELDS}}
                    )
                    for line in lot.product_id.aero_inspection_template_id.line_ids
                ],
            }
        )

    def action_pass(self):
        for inspection in self:
            inspection._check_can_close()
            if not inspection.line_ids:
                raise UserError(
                    self.env._("%s: add at least one check before releasing the lot.", inspection.name)
                )
            if inspection.line_ids.filtered(lambda line: line.result != "pass"):
                raise UserError(
                    self.env._("%s: every check must be completed and passed.", inspection.name)
                )
            if inspection.coc_required and not inspection.coc_number:
                raise UserError(
                    self.env._(
                        "%s: a critical part needs its certificate of conformity number.",
                        inspection.name,
                    )
                )
            inspection._close("passed")
            inspection.lot_id.sudo().aero_quality_state = "released"
        return True

    def action_fail(self):
        self.ensure_one()
        self._check_can_close()
        failed = self.line_ids.filtered(lambda line: line.result == "fail")
        if not failed and not self.note:
            raise UserError(
                self.env._("%s: record the failed check, or explain the problem in the notes.", self.name)
            )
        self._close("failed")
        nonconformance = self.env["aero.nonconformance"].create(
            {
                "inspection_id": self.id,
                "product_id": self.product_id.id,
                "lot_id": self.lot_id.id,
                "partner_id": self.partner_id.id,
                "company_id": self.company_id.id,
                "quantity": self.quantity,
                "severity": "major" if self.part_class in CRITICAL_CLASSES else "minor",
                "description": "\n".join(line._describe_failure() for line in failed) or self.note,
            }
        )
        return {
            "type": "ir.actions.act_window",
            "res_model": "aero.nonconformance",
            "res_id": nonconformance.id,
            "view_mode": "form",
        }

    def _check_can_close(self):
        self.ensure_one()
        if not self.env.user.has_group("aero_quality.group_aero_quality_user"):
            raise AccessError(self.env._("Only quality staff can complete an inspection."))
        if self.state != "draft":
            raise UserError(self.env._("%s is already completed.", self.name))

    def _close(self, state):
        self.sudo().write(
            {
                "state": state,
                "inspector_id": self.env.uid,
                "inspection_date": fields.Datetime.now(),
            }
        )

    @api.ondelete(at_uninstall=False)
    def _unlink_except_closed(self):
        if self.filtered(lambda i: i.state != "draft"):
            raise UserError(self.env._("A completed inspection cannot be deleted."))


class AeroInspectionLine(models.Model):
    _name = "aero.inspection.line"
    _description = "Quality Inspection Check"
    _order = "sequence, id"

    inspection_id = fields.Many2one(
        "aero.inspection", required=True, ondelete="cascade", index=True
    )
    sequence = fields.Integer(default=10)
    name = fields.Char(string="Check", required=True)
    check_type = fields.Selection(CHECK_TYPES, string="Type", required=True, default="visual")
    value_min = fields.Float(string="Minimum", digits=(16, 4))
    value_max = fields.Float(string="Maximum", digits=(16, 4))
    unit = fields.Char()
    # Zero is a valid measurement, so "measured" is stored separately.
    is_measured = fields.Boolean(string="Measured")
    measured_value = fields.Float(string="Value", digits=(16, 4))
    visual_result = fields.Selection([("ok", "OK"), ("nok", "Not OK")], string="Finding")
    result = fields.Selection(
        [("pending", "Pending"), ("pass", "Pass"), ("fail", "Fail")],
        compute="_compute_result",
        store=True,
    )

    @api.depends(
        "check_type", "value_min", "value_max", "is_measured", "measured_value", "visual_result"
    )
    def _compute_result(self):
        for line in self:
            if line.check_type == "measure":
                if not line.is_measured:
                    line.result = "pending"
                elif line.value_min <= line.measured_value <= line.value_max:
                    line.result = "pass"
                else:
                    line.result = "fail"
            else:
                line.result = {"ok": "pass", "nok": "fail"}.get(line.visual_result, "pending")

    @api.onchange("measured_value")
    def _onchange_measured_value(self):
        if self.measured_value:
            self.is_measured = True

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines._check_inspection_is_open()
        return lines

    def write(self, vals):
        self._check_inspection_is_open()
        # The person who measures must not be able to move the goalposts.
        protected = {*CRITERIA_FIELDS, "inspection_id"} & set(vals)
        if protected and not (
            self.env.su or self.env.user.has_group("aero_quality.group_aero_quality_manager")
        ):
            raise AccessError(
                self.env._("Only a quality manager can change the acceptance criteria.")
            )
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_closed(self):
        self._check_inspection_is_open()

    def _check_inspection_is_open(self):
        if self.inspection_id.filtered(lambda i: i.state != "draft"):
            raise UserError(self.env._("The checks of a completed inspection cannot be changed."))

    def _describe_failure(self):
        self.ensure_one()
        if self.check_type == "measure":
            return self.env._(
                "%(name)s: measured %(value)g %(unit)s, accepted %(low)g to %(high)g",
                name=self.name,
                value=self.measured_value,
                unit=self.unit or "",
                low=self.value_min,
                high=self.value_max,
            )
        return self.env._("%s: not OK", self.name)
