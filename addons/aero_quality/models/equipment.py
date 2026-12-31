from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

CALIBRATION_NOTICE_DAYS = 30
# As found by the laboratory. An adjusted instrument may be used again, but what it measured
# before the adjustment is in doubt just the same.
USABLE_RESULTS = ("pass", "adjusted")
SUSPECT_RESULTS = ("adjusted", "fail")


class MaintenanceEquipment(models.Model):
    _inherit = "maintenance.equipment"

    aero_measuring = fields.Boolean(
        string="Measuring Instrument",
        tracking=True,
        help="Needs a valid calibration before it can be used in an inspection.",
    )
    aero_calibration_ids = fields.One2many(
        "aero.calibration", "equipment_id", string="Calibrations"
    )
    aero_calibration_id = fields.Many2one(
        "aero.calibration",
        string="Last Calibration",
        compute="_compute_aero_calibration_id",
        store=True,
    )
    aero_calibration_due = fields.Date(
        string="Calibrated Until",
        compute="_compute_aero_calibration_id",
        store=True,
        help="Empty when the instrument may not be used: never calibrated, or found out of tolerance.",
    )
    aero_calibration_state = fields.Selection(
        [
            ("none", "Not Calibrated"),
            ("valid", "Valid"),
            ("expiring", "Expiring Soon"),
            ("expired", "Expired"),
            ("out_of_tolerance", "Out of Tolerance"),
        ],
        string="Calibration Status",
        compute="_compute_aero_calibration_state",
    )

    @api.depends(
        "aero_calibration_ids.state",
        "aero_calibration_ids.date",
        "aero_calibration_ids.date_due",
        "aero_calibration_ids.result",
    )
    def _compute_aero_calibration_id(self):
        for equipment in self:
            last = equipment.aero_calibration_ids.filtered(lambda c: c.state == "confirmed").sorted(
                lambda c: (c.date, c.id)
            )[-1:]
            equipment.aero_calibration_id = last
            equipment.aero_calibration_due = last.result in USABLE_RESULTS and last.date_due

    @api.depends("aero_calibration_id.result", "aero_calibration_due")
    def _compute_aero_calibration_state(self):
        today = fields.Date.context_today(self)
        for equipment in self:
            due = equipment.aero_calibration_due
            if not equipment.aero_calibration_id:
                equipment.aero_calibration_state = "none"
            elif not due:
                equipment.aero_calibration_state = "out_of_tolerance"
            elif due < today:
                equipment.aero_calibration_state = "expired"
            elif due <= today + timedelta(days=CALIBRATION_NOTICE_DAYS):
                equipment.aero_calibration_state = "expiring"
            else:
                equipment.aero_calibration_state = "valid"

    def _aero_check_calibration(self):
        """Refuse a measurement taken with an instrument that proves nothing."""
        for equipment in self:
            if equipment.aero_calibration_state not in ("valid", "expiring"):
                states = dict(
                    self._fields["aero_calibration_state"]._description_selection(self.env)
                )
                raise UserError(
                    self.env._(
                        "%(equipment)s cannot be used for an inspection. Calibration status: %(state)s",
                        equipment=equipment.display_name,
                        state=states[equipment.aero_calibration_state],
                    )
                )

    def action_aero_calibrations(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Calibrations"),
            "res_model": "aero.calibration",
            "view_mode": "list,form",
            "domain": [("equipment_id", "=", self.id)],
            "context": {"default_equipment_id": self.id},
        }

    @api.model
    def _aero_calibration_due_domain(self):
        """Instruments that need a calibration now or within the notice period."""
        limit = fields.Date.context_today(self) + timedelta(days=CALIBRATION_NOTICE_DAYS)
        return [
            ("aero_measuring", "=", True),
            "|",
            ("aero_calibration_due", "=", False),
            ("aero_calibration_due", "<=", fields.Date.to_string(limit)),
        ]

    @api.model
    def _cron_remind_calibration(self):
        """Schedule one activity per instrument whose calibration is due."""
        today = fields.Date.context_today(self)
        for equipment in self.search(self._aero_calibration_due_domain()):
            if equipment.activity_ids:
                continue
            responsible = equipment.technician_user_id or equipment.owner_user_id or self.env.user
            equipment.activity_schedule(
                "mail.mail_activity_data_todo",
                date_deadline=max(equipment.aero_calibration_due or today, today),
                summary=self.env._("Calibrate the instrument"),
                user_id=responsible.id,
            )


class AeroCalibration(models.Model):
    _name = "aero.calibration"
    _description = "Calibration"
    _inherit = ["aero.audit.mixin", "mail.thread", "mail.activity.mixin"]
    _order = "date desc, id desc"

    _initial_state = "draft"
    _locked_states = ("confirmed",)
    _workflow_fields = frozenset({"name", "previous_id", "confirmed_by_id"})

    name = fields.Char(string="Reference", default="/", readonly=True, copy=False)
    equipment_id = fields.Many2one(
        "maintenance.equipment",
        string="Instrument",
        required=True,
        index=True,
        domain=[("aero_measuring", "=", True)],
        tracking=True,
    )
    date = fields.Date(
        string="Calibrated On", required=True, default=fields.Date.context_today, tracking=True
    )
    date_due = fields.Date(string="Valid To", tracking=True)
    result = fields.Selection(
        [
            ("pass", "In Tolerance"),
            ("adjusted", "Out of Tolerance, Adjusted"),
            ("fail", "Out of Tolerance, Out of Service"),
        ],
        string="As-Found Result",
        required=True,
        default="pass",
        tracking=True,
        help="The condition in which the laboratory received the instrument, before any adjustment.",
    )
    deviation = fields.Text(
        string="Deviation Found", help="How far, and in which direction, the readings were off."
    )
    partner_id = fields.Many2one("res.partner", string="Laboratory")
    certificate_number = fields.Char(tracking=True)
    certificate_file = fields.Binary(string="Certificate", attachment=True)
    certificate_filename = fields.Char()
    state = fields.Selection(
        [("draft", "Draft"), ("confirmed", "Confirmed")],
        string="Status",
        default="draft",
        required=True,
        readonly=True,
        copy=False,
        index=True,
        tracking=True,
    )
    confirmed_by_id = fields.Many2one(
        "res.users", string="Confirmed By", readonly=True, copy=False
    )
    previous_id = fields.Many2one(
        "aero.calibration",
        string="Previous Calibration",
        readonly=True,
        copy=False,
        help="Every measurement taken since then is in doubt when the instrument was out of tolerance.",
    )
    suspect_inspection_ids = fields.Many2many(
        "aero.inspection", string="Inspections in Doubt", compute="_compute_suspects"
    )
    suspect_inspection_count = fields.Integer(compute="_compute_suspects")
    affected_lot_count = fields.Integer(string="Affected Products", compute="_compute_suspects")
    reinspection_ids = fields.One2many(
        "aero.inspection", "origin_calibration_id", string="Re-inspections"
    )

    _dates_ordered = models.Constraint(
        "CHECK(date_due IS NULL OR date_due > date)",
        "The calibration must stay valid for at least one day.",
    )

    def _get_previous(self):
        """The calibration this one follows. Recorded on confirmation, looked up before."""
        self.ensure_one()
        if self.state == "confirmed" or not self.date:
            return self.previous_id
        return self.equipment_id.aero_calibration_ids.filtered(
            lambda c: c.state == "confirmed" and c.result in USABLE_RESULTS and c.date <= self.date
        ).sorted(lambda c: (c.date, c.id))[-1:]

    @api.depends("result", "date", "equipment_id", "state")
    def _compute_suspects(self):
        for calibration in self:
            inspections = self.env["aero.inspection"]
            previous = calibration._get_previous()
            if calibration.result in SUSPECT_RESULTS and previous:
                # A rejected lot is already out of use: only the accepted ones are in doubt.
                inspections = inspections.search(
                    [
                        ("line_ids.calibration_id", "=", previous.id),
                        ("state", "=", "passed"),
                    ]
                )
            calibration.suspect_inspection_ids = inspections
            calibration.suspect_inspection_count = len(inspections)
            calibration.affected_lot_count = len(inspections.lot_id._aero_where_used())

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "/") == "/":
                vals["name"] = self.env["ir.sequence"].next_by_code("aero.calibration") or "/"
        return super().create(vals_list)

    def action_confirm(self):
        if not self.env.user.has_group("aero_quality.group_aero_quality_user"):
            raise AccessError(self.env._("Only quality staff can confirm a calibration."))
        for calibration in self:
            calibration._check_can_confirm()
            calibration.sudo().write(
                {
                    "state": "confirmed",
                    "confirmed_by_id": self.env.uid,
                    "previous_id": calibration._get_previous().id,
                }
            )
            calibration.equipment_id.sudo().activity_feedback(
                ["mail.mail_activity_data_todo"], feedback=calibration.name
            )
        return True

    def _check_can_confirm(self):
        self.ensure_one()
        if self.state != "draft":
            raise UserError(self.env._("%s is already confirmed.", self.name))
        if self.date > fields.Date.context_today(self):
            raise UserError(self.env._("%s: the calibration date is in the future.", self.name))
        if not self.certificate_number:
            raise UserError(self.env._("%s: enter the number of the certificate.", self.name))
        if self.result in USABLE_RESULTS and not self.date_due:
            raise UserError(
                self.env._("%s: enter until when the calibration is valid.", self.name)
            )
        if self.result in SUSPECT_RESULTS and not self.deviation:
            raise UserError(self.env._("%s: describe the deviation that was found.", self.name))

    def action_reinspect(self):
        """Quarantine what is still in stock among the lots accepted with this instrument.

        What was already installed cannot be quarantined on its own: those products are
        listed by ``action_affected_lots`` and decided one by one.
        """
        self.ensure_one()
        if not self.env.user.has_group("aero_quality.group_aero_quality_manager"):
            raise AccessError(self.env._("Only a quality manager can recall accepted lots."))
        if self.state != "confirmed":
            raise UserError(self.env._("%s must be confirmed first.", self.name))
        lots = self.suspect_inspection_ids.lot_id.filtered(
            lambda lot: lot.aero_quality_state == "released" and lot.product_qty > 0
        )
        # Already looked at again because of this calibration, whatever the outcome.
        lots -= self.reinspection_ids.lot_id
        if not lots:
            raise UserError(self.env._("None of these lots is still in stock and released."))
        for lot in lots:
            lot._aero_reinspect(calibration=self)
        return self._action_inspections(self.env._("Re-inspections"), self.reinspection_ids)

    def action_suspect_inspections(self):
        self.ensure_one()
        return self._action_inspections(
            self.env._("Inspections in Doubt"), self.suspect_inspection_ids
        )

    def _action_inspections(self, name, inspections):
        return {
            "type": "ir.actions.act_window",
            "name": name,
            "res_model": "aero.inspection",
            "view_mode": "list,form",
            "domain": [("id", "in", inspections.ids)],
        }

    def action_affected_lots(self):
        self.ensure_one()
        return self.suspect_inspection_ids.lot_id._aero_action_where_used(self.name)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_confirmed(self):
        if self.filtered(lambda c: c.state == "confirmed"):
            raise UserError(self.env._("A confirmed calibration cannot be deleted."))
