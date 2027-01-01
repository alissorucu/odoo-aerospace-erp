from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.fields import Command


class AeroNonconformance(models.Model):
    _name = "aero.nonconformance"
    _description = "Nonconformance Report"
    _inherit = ["aero.audit.mixin", "mail.thread", "mail.activity.mixin"]
    _order = "id desc"

    _initial_state = "open"
    _locked_states = ("closed",)
    # The lot cannot change afterwards: its status was set when the report was opened.
    _workflow_fields = frozenset(
        {
            "name", "inspection_id", "product_id", "lot_id", "company_id", "decided_by_id",
            "closed_date", "return_picking_id", "scrap_ids",
        }
    )

    name = fields.Char(string="Reference", default="/", readonly=True, copy=False)
    inspection_id = fields.Many2one(
        "aero.inspection", string="Inspection", readonly=True, index=True
    )
    product_id = fields.Many2one("product.product", required=True)
    lot_id = fields.Many2one(
        "stock.lot",
        string="Lot / Serial Number",
        required=True,
        index=True,
        domain="[('product_id', '=', product_id)]",
    )
    partner_id = fields.Many2one("res.partner", string="Supplier", index=True)
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company
    )
    quantity = fields.Float(string="Affected Quantity", digits="Product Unit")
    severity = fields.Selection(
        [("minor", "Minor"), ("major", "Major")], default="minor", required=True, tracking=True
    )
    description = fields.Text(required=True)
    root_cause = fields.Text()
    corrective_action = fields.Text()
    disposition = fields.Selection(
        [
            ("use_as_is", "Use As Is (Concession)"),
            ("rework", "Rework and Re-inspect"),
            ("return", "Return to Supplier"),
            ("scrap", "Scrap"),
        ],
        string="Decision",
        tracking=True,
    )
    state = fields.Selection(
        [("open", "Open"), ("review", "Under Review"), ("closed", "Closed")],
        string="Status",
        default="open",
        required=True,
        readonly=True,
        copy=False,
        index=True,
        tracking=True,
    )
    responsible_id = fields.Many2one(
        "res.users", string="Responsible", default=lambda self: self.env.user, tracking=True
    )
    decided_by_id = fields.Many2one("res.users", string="Decided By", readonly=True, copy=False)
    closed_date = fields.Datetime(string="Closed On", readonly=True, copy=False)
    affected_lot_count = fields.Integer(
        string="Affected Products", compute="_compute_affected_lot_count"
    )
    return_picking_id = fields.Many2one(
        "stock.picking", string="Supplier Return", readonly=True, copy=False
    )
    scrap_ids = fields.Many2many("stock.scrap", string="Scrap Orders", readonly=True, copy=False)
    reinspection_ids = fields.One2many(
        "aero.inspection", "origin_nonconformance_id", string="Re-inspections"
    )
    engineering_change_ids = fields.One2many(
        "aero.engineering.change", "nonconformance_id", string="Engineering Changes"
    )
    engineering_change_count = fields.Integer(compute="_compute_engineering_change_count")

    @api.depends("lot_id")
    def _compute_affected_lot_count(self):
        for ncr in self:
            ncr.affected_lot_count = len(ncr.lot_id._aero_where_used())

    @api.depends("engineering_change_ids")
    def _compute_engineering_change_count(self):
        for ncr in self:
            ncr.engineering_change_count = len(ncr.engineering_change_ids)

    @api.onchange("lot_id")
    def _onchange_lot_id(self):
        if self.lot_id and not self.inspection_id:
            self.quantity = self.lot_id.product_qty
            supplier = self.lot_id.sudo().purchase_order_ids.partner_id[:1]
            self.partner_id = supplier.commercial_partner_id

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "/") == "/":
                vals["name"] = self.env["ir.sequence"].next_by_code("aero.nonconformance") or "/"
            if "quantity" not in vals and vals.get("lot_id"):
                vals["quantity"] = self.env["stock.lot"].sudo().browse(vals["lot_id"]).product_qty
        records = super().create(vals_list)
        # An NCR opened by hand blocks the lot too, otherwise it could still be used.
        records.lot_id.sudo().aero_quality_state = "rejected"
        return records

    def action_review(self):
        if not self.env.user.has_group("aero_quality.group_aero_quality_user"):
            raise AccessError(self.env._("Only quality staff can send a nonconformance to review."))
        for ncr in self:
            if ncr.state != "open":
                raise UserError(self.env._("%s is not open.", ncr.name))
            ncr.sudo().state = "review"

    def action_close(self):
        for ncr in self:
            if not self.env.user.has_group("aero_quality.group_aero_quality_manager"):
                raise AccessError(
                    self.env._("Only a quality manager can decide on a nonconformance.")
                )
            if ncr.state != "review":
                raise UserError(self.env._("%s must be under review first.", ncr.name))
            if not ncr.disposition or not ncr.root_cause:
                raise UserError(
                    self.env._("%s: enter the root cause and the decision before closing.", ncr.name)
                )
            ncr._apply_disposition()
            ncr.sudo().write(
                {
                    "state": "closed",
                    "decided_by_id": self.env.uid,
                    "closed_date": fields.Datetime.now(),
                }
            )

    # -------------------------------------------------------------------------
    # Disposition: the decision is carried out in stock, not only recorded
    # -------------------------------------------------------------------------

    def _apply_disposition(self):
        self.ensure_one()
        # The decision may come from someone without warehouse rights.
        ncr = self.sudo()
        getattr(ncr, f"_apply_{self.disposition}")()

    def _apply_use_as_is(self):
        self.lot_id._aero_update_quality_state(closing=self)

    def _apply_rework(self):
        self.lot_id._aero_reinspect(nonconformance=self)

    def _apply_return(self):
        receipt_line = self.lot_id._aero_received_lines().filtered(
            lambda line: line.location_id.usage == "supplier"
        )[-1:]
        if not receipt_line:
            raise UserError(
                self.env._("%s was not received from a supplier, it cannot be returned.", self.lot_id.name)
            )
        quants = self._get_lot_quants()
        pending = self._get_pending_putaway()
        waiting = self._get_waiting_quantity(quants, pending)

        wizard = self.env["stock.return.picking"].create(
            {"picking_id": receipt_line.move_id.picking_id.id}
        )
        wizard_line = wizard.product_return_moves.filtered(
            lambda line: line.move_id == receipt_line.move_id
        )
        total = sum(quants.mapped("quantity"))
        wizard_line.quantity = self.product_id.uom_id._compute_quantity(total, wizard_line.uom_id)
        picking = wizard._create_return()
        # Odoo may have reserved another lot of the same product: pin the rejected one.
        move = picking.move_ids
        move.move_line_ids.unlink()
        move.move_line_ids = [
            Command.create(
                {
                    "picking_id": picking.id,
                    "product_id": self.product_id.id,
                    "product_uom_id": self.product_id.uom_id.id,
                    "lot_id": self.lot_id.id,
                    "package_id": quant.package_id.id,
                    "owner_id": quant.owner_id.id,
                    "quantity": quant.quantity,
                    "location_id": quant.location_id.id,
                    "location_dest_id": move.location_dest_id.id,
                }
            )
            for quant in quants
        ]
        self.return_picking_id = picking
        self._reduce_putaway(pending, waiting)

    def _apply_scrap(self):
        quants = self._get_lot_quants()
        pending = self._get_pending_putaway()
        waiting = self._get_waiting_quantity(quants, pending)
        pending._do_unreserve()
        scraps = self.env["stock.scrap"].create(
            [
                {
                    "product_id": self.product_id.id,
                    "product_uom_id": self.product_id.uom_id.id,
                    "lot_id": self.lot_id.id,
                    "package_id": quant.package_id.id,
                    "owner_id": quant.owner_id.id,
                    "scrap_qty": quant.quantity,
                    "location_id": quant.location_id.id,
                    "origin": self.name,
                    "company_id": self.company_id.id,
                }
                for quant in quants
            ]
        )
        scraps.do_scrap()
        self.scrap_ids = scraps
        self._reduce_putaway(pending, waiting)

    def _get_lot_quants(self):
        """Everything of the lot that is in stock: a return or a scrap takes all of it."""
        quants = self.env["stock.quant"].search(
            [
                ("lot_id", "=", self.lot_id.id),
                ("location_id.usage", "=", "internal"),
                ("quantity", ">", 0),
                ("company_id", "=", self.company_id.id),
            ]
        )
        if not quants:
            raise UserError(self.env._("Lot %s is no longer in stock.", self.lot_id.name))
        in_stock = sum(quants.mapped("quantity"))
        if self.product_id.uom_id.compare(in_stock, self.quantity) > 0:
            # Never remove more than the report says: the decision cannot be undone.
            number = self.lot_id._aero_format_number
            raise UserError(
                self.env._(
                    "%(ncr)s covers %(reported)s %(uom)s, but %(in_stock)s %(uom)s of lot %(lot)s "
                    "are in stock. A return or a scrap takes everything in stock: "
                    "confirm it by correcting the affected quantity.",
                    ncr=self.name,
                    reported=number(self.quantity),
                    in_stock=number(in_stock),
                    uom=self.product_id.uom_id.name,
                    lot=self.lot_id.name,
                )
            )
        return quants

    def _get_pending_putaway(self):
        """Moves waiting to bring this receipt from quarantine into stock."""
        received = self.lot_id._aero_received_lines().move_id
        return received.move_dest_ids.filtered(
            lambda move: move.state not in ("done", "cancel") and not move.origin_returned_move_id
        )

    def _get_waiting_quantity(self, quants, moves):
        """How much of the lot these transfers are still waiting for.

        Units that were already put away are not awaited any more, and the same transfer
        may be waiting for another lot of the receipt.
        """
        return sum(
            quant.quantity
            for quant in quants
            if any(quant.location_id._child_of(source) for source in moves.location_id)
        )

    def _reduce_putaway(self, moves, quantity):
        """Stop waiting for goods that will never reach the stock."""
        for move in moves:
            move._do_unreserve()
            taken = min(
                move.product_uom_qty,
                self.product_id.uom_id._compute_quantity(quantity, move.product_uom),
            )
            quantity -= move.product_uom._compute_quantity(taken, self.product_id.uom_id)
            if move.product_uom.compare(taken, move.product_uom_qty) == 0:
                move._action_cancel()
            else:
                move.product_uom_qty -= taken
                move._action_assign()

    @api.ondelete(at_uninstall=False)
    def _unlink_never(self):
        raise UserError(self.env._("A nonconformance report cannot be deleted, only closed."))

    # -------------------------------------------------------------------------
    # Smart buttons
    # -------------------------------------------------------------------------

    def action_affected_lots(self):
        self.ensure_one()
        return self.lot_id.action_aero_where_used()

    def action_engineering_changes(self):
        """List the design changes this report led to, or let an engineer start the first one."""
        self.ensure_one()
        start = not self.engineering_change_ids and self.env["aero.engineering.change"].has_access("create")
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Engineering Changes"),
            "res_model": "aero.engineering.change",
            "view_mode": "form" if start else "list,form",
            "domain": [("nonconformance_id", "=", self.id)],
            "context": {
                "default_nonconformance_id": self.id,
                "default_reason": "nonconformance",
                "default_description": self.corrective_action,
            },
        }

    def action_open_return(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": "stock.picking",
            "res_id": self.return_picking_id.id,
            "view_mode": "form",
        }

    def action_open_scraps(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Scrap Orders"),
            "res_model": "stock.scrap",
            "view_mode": "list,form",
            "domain": [("id", "in", self.scrap_ids.ids)],
        }
