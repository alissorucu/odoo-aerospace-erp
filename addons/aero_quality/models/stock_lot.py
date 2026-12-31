from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError


class StockLot(models.Model):
    _inherit = "stock.lot"

    aero_quality_state = fields.Selection(
        [
            ("none", "Not Inspected"),
            ("quarantine", "Quarantine"),
            ("released", "Released"),
            ("rejected", "Rejected"),
        ],
        string="Quality Status",
        default="none",
        required=True,
        readonly=True,
        copy=False,
        index=True,
        tracking=True,
    )
    aero_requires_inspection = fields.Boolean(related="product_id.aero_requires_inspection")
    aero_inspection_ids = fields.One2many("aero.inspection", "lot_id", string="Inspections")
    aero_inspection_count = fields.Integer(compute="_compute_aero_counts")
    aero_nonconformance_ids = fields.One2many(
        "aero.nonconformance", "lot_id", string="Nonconformances"
    )
    aero_nonconformance_count = fields.Integer(compute="_compute_aero_counts")
    aero_is_manufactured = fields.Boolean(compute="_compute_aero_is_manufactured")
    aero_where_used_count = fields.Integer(compute="_compute_aero_where_used_count")

    @api.model_create_multi
    def create(self, vals_list):
        lots = super().create(vals_list)
        # Checked on the result, because a status can also arrive as a context default.
        if any(lot.aero_quality_state != "none" for lot in lots):
            self._aero_check_state_access()
        return lots

    def write(self, vals):
        if "aero_quality_state" in vals:
            self._aero_check_state_access()
        return super().write(vals)

    def _aero_check_state_access(self):
        """Only the quality workflow changes the status (in sudo), users never write it."""
        if not self.env.su:
            raise AccessError(
                self.env._("The quality status cannot be set by hand. Use a quality inspection.")
            )

    @api.depends("aero_inspection_ids", "aero_nonconformance_ids")
    def _compute_aero_counts(self):
        for lot in self:
            lot.aero_inspection_count = len(lot.aero_inspection_ids)
            lot.aero_nonconformance_count = len(lot.aero_nonconformance_ids)

    def _compute_aero_is_manufactured(self):
        manufactured = self._aero_produced_lines().lot_id
        for lot in self:
            lot.aero_is_manufactured = lot in manufactured

    def _compute_aero_where_used_count(self):
        for lot in self:
            lot.aero_where_used_count = len(lot._aero_where_used())

    # -------------------------------------------------------------------------
    # Quality gate
    # -------------------------------------------------------------------------

    def _aero_is_blocked(self):
        """Is this lot unusable because quality has not approved it?"""
        self.ensure_one()
        if self.aero_quality_state in ("quarantine", "rejected"):
            return True
        return self.aero_quality_state == "none" and self.aero_requires_inspection

    def _aero_is_expired(self):
        self.ensure_one()
        return bool(self.expiration_date) and self.expiration_date <= fields.Datetime.now()

    def _aero_update_quality_state(self, closing=None):
        """Set the status from what is still open on the lot.

        An open nonconformance keeps the lot rejected and a pending inspection keeps it in
        quarantine, whoever passes another inspection or accepts another deviation meanwhile.

        :param closing: the nonconformance that is being closed right now
        """
        self.ensure_one()
        lot = self.sudo()
        open_ncrs = lot.aero_nonconformance_ids.filtered(lambda ncr: ncr.state != "closed")
        if closing:
            open_ncrs -= closing
        if open_ncrs:
            lot.aero_quality_state = "rejected"
        elif lot.aero_inspection_ids.filtered(lambda inspection: inspection.state == "draft"):
            lot.aero_quality_state = "quarantine"
        else:
            lot.aero_quality_state = "released"

    def _aero_open_inspection(self, quantity, inspection_type, **origin):
        """Open the inspection of the lot, which puts it in quarantine."""
        self.ensure_one()
        lot = self.sudo()
        inspection = self.env["aero.inspection"].sudo()._create_for_lot(
            lot, quantity, inspection_type, **origin
        )
        lot._aero_update_quality_state(closing=origin.get("nonconformance"))
        return inspection

    def _aero_reinspect(self, nonconformance=None, calibration=None):
        """Open a new inspection, linked to the operation that brought the lot into stock."""
        self.ensure_one()
        produced = self._aero_produced_lines()[-1:]
        received = self._aero_received_lines()[-1:]
        quantity = self.product_qty or sum((produced or received).mapped("quantity_product_uom"))
        return self._aero_open_inspection(
            quantity,
            "final" if produced else "incoming",
            picking=received.move_id.picking_id if not produced else None,
            production=produced.move_id.production_id,
            nonconformance=nonconformance,
            calibration=calibration,
        )

    def action_aero_request_inspection(self):
        """Start an inspection by hand: opening stock, or doubt about an already released lot."""
        self.ensure_one()
        if not self.env.user.has_group("aero_quality.group_aero_quality_user"):
            raise AccessError(self.env._("Only quality staff can request an inspection."))
        if self.aero_nonconformance_ids.filtered(lambda ncr: ncr.state != "closed"):
            # A new inspection must not become a way around the quality manager's decision.
            raise UserError(
                self.env._("Lot %s has an open nonconformance report. It must be decided first.", self.name)
            )
        inspection = self.aero_inspection_ids.filtered(lambda i: i.state == "draft")[:1]
        inspection = inspection or self._aero_reinspect()
        return {
            "type": "ir.actions.act_window",
            "res_model": "aero.inspection",
            "res_id": inspection.id,
            "view_mode": "form",
        }

    # -------------------------------------------------------------------------
    # Traceability
    # -------------------------------------------------------------------------

    def _aero_produced_lines(self):
        return self.env["stock.move.line"].search(
            [
                ("lot_id", "in", self.ids),
                ("state", "=", "done"),
                ("move_id.production_id", "!=", False),
            ],
            order="id",
        )

    def _aero_received_lines(self):
        return self.env["stock.move.line"].search(
            [
                ("lot_id", "in", self.ids),
                ("state", "=", "done"),
                # Not line.picking_id: it may be empty on lines added through the API.
                ("move_id.picking_type_id.code", "=", "incoming"),
            ],
            order="id",
        )

    def _aero_where_used(self):
        """Every lot that contains this one, at any level: the scope of a recall."""
        found = self.env["stock.lot"]
        to_explore = self
        while to_explore:
            consumed = self.env["stock.move.line"].search(
                [
                    ("lot_id", "in", to_explore.ids),
                    ("state", "=", "done"),
                    ("move_id.raw_material_production_id", "!=", False),
                ]
            )
            to_explore = consumed.produce_line_ids.lot_id - found - self
            found |= to_explore
        return found

    def _aero_as_built(self):
        """Return the as-built record of a manufactured lot.

        :return: ``rows`` (one per consumed component, sub-assemblies included),
            ``deviations`` (differences with the planned components), ``productions`` and
            ``changes`` (the engineering changes built into it).
        """
        self.ensure_one()
        rows, productions = self._aero_collect_as_built()
        return {
            "rows": rows,
            "productions": productions,
            "deviations": productions._aero_component_deviations(),
            "changes": productions.bom_id.aero_origin_change_ids.filtered(
                lambda change: change.state == "approved"
            ),
            "acceptance": self.aero_inspection_ids.filtered(
                lambda i: i.inspection_type == "final" and i.state == "passed"
            )[:1],
        }

    def _aero_collect_as_built(self, level=1, parents=()):
        self.ensure_one()
        rows, productions = [], self.env["mrp.production"]
        if self.id in parents:
            return rows, productions
        produced = self._aero_produced_lines()
        productions |= produced.move_id.production_id
        consumed = produced.consume_line_ids.sorted(
            lambda line: (line.product_id.default_code or "", line.id)
        )
        for line in consumed:
            lot = line.lot_id
            inspection = lot.aero_inspection_ids.filtered(lambda i: i.state != "draft")[:1]
            rows.append(
                {
                    "level": level,
                    "product": line.product_id,
                    "lot": lot,
                    "quantity": line.quantity,
                    "uom": line.product_uom_id,
                    # Parts that need no inspection still have a supplier: the purchase order's.
                    "supplier": inspection.partner_id
                    or lot.sudo().purchase_order_ids.partner_id.commercial_partner_id[:1],
                    "inspection": inspection,
                    "nonconformances": lot.aero_nonconformance_ids,
                    "revision": lot._aero_produced_lines().move_id.production_id.bom_id[:1].code,
                }
            )
            if lot:
                sub_rows, sub_productions = lot._aero_collect_as_built(
                    level + 1, parents + (self.id,)
                )
                rows += sub_rows
                productions |= sub_productions
        return rows, productions

    # -------------------------------------------------------------------------
    # Smart buttons
    # -------------------------------------------------------------------------

    def _aero_format_number(self, value):
        """Shortest form of a number, with the decimal separator of the reader's language."""
        separator = self.env["res.lang"]._get_data(code=self.env.lang or "en_US").decimal_point
        return f"{value:.10g}".replace(".", separator or ".")

    def action_aero_as_built(self):
        return self.env.ref("aero_quality.action_report_as_built").report_action(self)

    def action_aero_where_used(self):
        self.ensure_one()
        return self._aero_action_where_used(self.name)

    def _aero_action_where_used(self, origin):
        """Open the products that contain any of these lots, at any level."""
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Affected by %s", origin),
            "res_model": "stock.lot",
            "view_mode": "list,form",
            "views": [
                (self.env.ref("aero_quality.stock_lot_where_used_list").id, "list"),
                (False, "form"),
            ],
            "domain": [("id", "in", self._aero_where_used().ids)],
        }

    def action_aero_inspections(self):
        return self._aero_related_action(self.env._("Inspections"), "aero.inspection")

    def action_aero_nonconformances(self):
        return self._aero_related_action(self.env._("Nonconformances"), "aero.nonconformance")

    def _aero_related_action(self, name, model):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": name,
            "res_model": model,
            "view_mode": "list,form",
            "domain": [("lot_id", "=", self.id)],
            "context": {"default_lot_id": self.id, "default_product_id": self.product_id.id},
        }
