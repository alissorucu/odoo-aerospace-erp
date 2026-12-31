from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.fields import Command


class AeroNonconformance(models.Model):
    _name = "aero.nonconformance"
    _description = "Nonconformance Report"
    _inherit = ["aero.audit.mixin", "mail.thread", "mail.activity.mixin"]
    _order = "id desc"

    _closed_states = ("closed",)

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

    @api.depends("lot_id")
    def _compute_affected_lot_count(self):
        for ncr in self:
            ncr.affected_lot_count = len(ncr.lot_id._aero_where_used())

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
        records = super().create(vals_list)
        # An NCR opened by hand blocks the lot too, otherwise it could still be used.
        records.lot_id.sudo().aero_quality_state = "rejected"
        return records

    def action_review(self):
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
        still_open = (self.lot_id.aero_nonconformance_ids - self).filtered(
            lambda n: n.state != "closed"
        )
        if not still_open:
            self.lot_id.aero_quality_state = "released"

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
                    "quantity": quant.quantity,
                    "location_id": quant.location_id.id,
                    "location_dest_id": move.location_dest_id.id,
                }
            )
            for quant in quants
        ]
        self.return_picking_id = picking
        self._reduce_putaway(pending, total)

    def _apply_scrap(self):
        quants = self._get_lot_quants()
        pending = self._get_pending_putaway()
        pending._do_unreserve()
        total = sum(quants.mapped("quantity"))
        scraps = self.env["stock.scrap"].create(
            [
                {
                    "product_id": self.product_id.id,
                    "product_uom_id": self.product_id.uom_id.id,
                    "lot_id": self.lot_id.id,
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
        self._reduce_putaway(pending, total)

    def _get_lot_quants(self):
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
        return quants

    def _get_pending_putaway(self):
        """Moves waiting to bring this receipt from quarantine into stock."""
        received = self.lot_id._aero_received_lines().move_id
        return received.move_dest_ids.filtered(
            lambda move: move.state not in ("done", "cancel") and not move.origin_returned_move_id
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
