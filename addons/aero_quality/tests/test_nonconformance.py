from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .common import AeroCommon


@tagged("post_install", "-at_install", "aero")
class TestNonconformance(AeroCommon):
    def test_failure_opens_ncr_and_manager_decides(self):
        """R6: only a manager decides, and only with a root cause."""
        _receipt, lot = self._receive("L-1")
        self._inspect(lot, passed=False)
        ncr = lot.aero_nonconformance_ids.with_user(self.inspector)
        self.assertEqual(lot.aero_quality_state, "rejected")
        self.assertEqual(ncr.severity, "major")
        self.assertIn("measured 41 %, accepted 33 to 37", ncr.description)

        ncr.action_review()
        ncr.disposition = "use_as_is"
        with self.assertRaises(AccessError):
            ncr.action_close()
        with self.assertRaisesRegex(UserError, "root cause"):
            ncr.with_user(self.manager).action_close()
        self.assertEqual(lot.aero_quality_state, "rejected")

        ncr.root_cause = "Oven temperature"
        ncr.with_user(self.manager).action_close()
        self.assertEqual(ncr.decided_by_id, self.manager)
        self.assertEqual(lot.aero_quality_state, "released")

    def test_closed_ncr_is_locked(self):
        _receipt, lot = self._receive("L-1")
        ncr = self._decide(lot, "use_as_is")
        with self.assertRaises(UserError):
            ncr.root_cause = "Rewritten"
        with self.assertRaises(AccessError):
            ncr.state = "open"

    def test_return_ships_the_rejected_lot_back(self):
        """R7: the return holds the rejected lot, and its put-away is no longer awaited."""
        receipt, lots = self._receive("GOOD", "BAD")
        putaway = self._putaway(receipt)
        self._inspect(lots[0])
        ncr = self._decide(lots[1], "return")

        supplier_return = ncr.return_picking_id
        self.assertEqual(supplier_return.move_line_ids.lot_id, lots[1])
        self.assertEqual(putaway.move_ids.product_uom_qty, 10)
        self.assertEqual(putaway.move_line_ids.lot_id, lots[0])

        self._validate(putaway.with_user(self.storekeeper))
        self._validate(supplier_return.with_user(self.storekeeper))
        self.assertEqual(self._on_hand(lots[0], self.stock_location), 10)
        self.assertEqual(lots[1].product_qty, 0)
        self.assertEqual(lots[1].aero_quality_state, "rejected")

    def test_scrap_removes_the_lot_from_stock(self):
        """R7: scrapping is immediate and cancels a put-away left without goods."""
        receipt, lot = self._receive("BAD")
        putaway = self._putaway(receipt)
        ncr = self._decide(lot, "scrap")
        self.assertEqual(ncr.scrap_ids.state, "done")
        self.assertEqual(ncr.scrap_ids.scrap_qty, 10)
        self.assertEqual(lot.product_qty, 0)
        self.assertEqual(putaway.state, "cancel")

    def test_rework_requires_new_inspection(self):
        """R7: a reworked lot is released by a new inspection, not by the decision."""
        receipt, lot = self._receive("L-1")
        ncr = self._decide(lot, "rework")
        self.assertEqual(lot.aero_quality_state, "quarantine")
        self.assertEqual(ncr.reinspection_ids.picking_id, receipt)
        self.assertEqual(ncr.reinspection_ids.partner_id, self.vendor)
        self._inspect(lot)
        self.assertEqual(lot.aero_quality_state, "released")

    def test_lot_stays_blocked_while_another_ncr_is_open(self):
        _receipt, lot = self._receive("L-1")
        self._inspect(lot, passed=False)
        first = lot.aero_nonconformance_ids
        self.env["aero.nonconformance"].with_user(self.inspector).create(
            {"product_id": self.prepreg.id, "lot_id": lot.id, "description": "Second problem"}
        )
        first = first.with_user(self.manager)
        first.action_review()
        first.write({"disposition": "use_as_is", "root_cause": "Oven temperature"})
        first.action_close()
        self.assertEqual(lot.aero_quality_state, "rejected")

    def test_opening_stock_cannot_be_returned(self):
        lot = self._released_stock(self.prepreg, "OPENING", 5)
        lot.with_user(self.inspector).action_aero_request_inspection()
        with self.assertRaisesRegex(UserError, "not received from a supplier"):
            self._decide(lot, "return")

    def test_manual_ncr_blocks_the_lot(self):
        lot = self._released_stock(self.bolt, "B-1", 10)
        ncr = (
            self.env["aero.nonconformance"]
            .with_user(self.inspector)
            .create({"product_id": self.bolt.id, "lot_id": lot.id, "description": "Cracks"})
        )
        self.assertEqual(lot.aero_quality_state, "rejected")
        with self.assertRaises(AccessError):
            ncr.with_user(self.manager).unlink()

    def test_report_is_printable(self):
        _receipt, lot = self._receive("L-1")
        ncr = self._decide(lot, "use_as_is")
        html = self.env["ir.actions.report"]._render_qweb_html(
            "aero_quality.report_nonconformance", ncr.ids
        )[0].decode()
        for expected in (ncr.name, "L-1", "Oven temperature", "Use As Is"):
            self.assertIn(expected, html)

    def test_workflow_fields_cannot_be_written(self):
        """R6: the lot, the decider and the status come from the workflow, never from a user."""
        _receipt, lots = self._receive("L-1", "L-2")
        self._inspect(lots[0], passed=False)
        ncr = lots[0].aero_nonconformance_ids.with_user(self.manager)
        for vals in ({"lot_id": lots[1].id}, {"decided_by_id": self.inspector.id}):
            with self.assertRaises(AccessError):
                ncr.write(vals)
        with self.assertRaises(AccessError):
            self.env["aero.nonconformance"].with_user(self.inspector).with_context(
                default_state="closed"
            ).create({"product_id": self.prepreg.id, "lot_id": lots[1].id, "description": "Forged"})
        with self.assertRaises(AccessError):
            ncr.with_user(self.buyer).action_review()

    def test_decision_never_removes_more_than_reported(self):
        """R7: a return or a scrap takes the whole lot, so the report has to cover it."""
        _receipt, lot = self._receive("BAD")
        self._inspect(lot, passed=False)
        ncr = lot.aero_nonconformance_ids.with_user(self.manager)
        ncr.action_review()
        ncr.write({"quantity": 2, "disposition": "scrap", "root_cause": "Oven temperature"})
        with self.assertRaisesRegex(UserError, "covers 2 "), self.env.cr.savepoint():
            ncr.action_close()
        self.assertEqual(lot.product_qty, 10)
        ncr.quantity = 10
        ncr.action_close()
        self.assertEqual(lot.product_qty, 0)

    def test_scrap_after_putaway_keeps_the_other_lot_awaited(self):
        """R7: only goods that were still in quarantine are taken off the put-away."""
        receipt, lots = self._receive("FIRST", "SECOND")
        putaway = self._putaway(receipt)
        self._inspect(lots[0])
        putaway.move_line_ids.filtered(lambda line: line.lot_id == lots[1]).unlink()
        self._validate(putaway.with_user(self.storekeeper))
        backorder = self._putaway(receipt) - putaway
        self.assertEqual(backorder.move_ids.product_uom_qty, 10)

        # A defect shows up later in the lot that is already in stock.
        ncr = (
            self.env["aero.nonconformance"]
            .with_user(self.inspector)
            .create({"product_id": self.prepreg.id, "lot_id": lots[0].id, "description": "Voids"})
        )
        self.assertEqual(ncr.quantity, 10)
        ncr = ncr.with_user(self.manager)
        ncr.action_review()
        ncr.write({"disposition": "scrap", "root_cause": "Storage"})
        ncr.action_close()
        self.assertEqual(lots[0].product_qty, 0)
        self.assertEqual(backorder.state, "assigned")
        self.assertEqual(backorder.move_ids.product_uom_qty, 10)
        self.assertEqual(backorder.move_line_ids.lot_id, lots[1])
