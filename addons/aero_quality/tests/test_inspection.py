from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .common import AeroCommon


@tagged("post_install", "-at_install", "aero")
class TestInspection(AeroCommon):
    def test_receipt_opens_inspection(self):
        """R4: a receipt quarantines each lot and opens its inspection from the plan."""
        receipt, lots = self._receive("L-1", "L-2")
        self.assertEqual(lots.mapped("aero_quality_state"), ["quarantine", "quarantine"])
        self.assertEqual(receipt.aero_inspection_count, 2)
        inspection = lots[0].aero_inspection_ids
        self.assertEqual(inspection.inspection_type, "incoming")
        self.assertEqual(inspection.partner_id, self.vendor)
        self.assertEqual(inspection.quantity, 10)
        self.assertEqual(inspection.line_ids.mapped("name"), ["Packaging", "Resin content"])

    def test_unchecked_lot_cannot_leave_quarantine(self):
        """R5: the put-away is blocked until the lot is released."""
        receipt, lot = self._receive("L-1")
        putaway = self._putaway(receipt)
        self.assertEqual(putaway.location_dest_id, self.stock_location)
        with self.assertRaisesRegex(UserError, "Quarantine"):
            self._validate(putaway)
        self._inspect(lot)
        self.assertEqual(lot.aero_quality_state, "released")
        self._validate(putaway)
        self.assertEqual(putaway.state, "done")

    def test_pass_needs_all_checks_and_certificate(self):
        _receipt, lot = self._receive("L-1")
        inspection = lot.aero_inspection_ids.with_user(self.inspector)
        with self.assertRaisesRegex(UserError, "every check"):
            inspection.action_pass()
        self._fill(inspection, coc=False)
        with self.assertRaisesRegex(UserError, "certificate of conformity"):
            inspection.action_pass()
        self.assertEqual(lot.aero_quality_state, "quarantine")

    def test_empty_inspection_cannot_pass(self):
        self.prepreg.aero_inspection_template_id = False
        _receipt, lot = self._receive("L-1")
        inspection = lot.aero_inspection_ids.with_user(self.inspector)
        inspection.coc_number = "COC-1"
        with self.assertRaisesRegex(UserError, "at least one check"):
            inspection.action_pass()

    def test_failure_needs_a_reason(self):
        _receipt, lot = self._receive("L-1")
        inspection = lot.aero_inspection_ids.with_user(self.inspector)
        with self.assertRaisesRegex(UserError, "explain the problem"):
            inspection.action_fail()
        inspection.note = "Wrong part number on the label"
        inspection.action_fail()
        self.assertEqual(lot.aero_nonconformance_ids.description, "Wrong part number on the label")

    def test_measurement_limits(self):
        """Limits are included, and an empty measurement is not a zero."""
        _receipt, lot = self._receive("L-1")
        line = lot.aero_inspection_ids.line_ids[1]
        self.assertEqual(line.result, "pending")
        for value, expected in [(33, "pass"), (37, "pass"), (32.99, "fail"), (0, "fail")]:
            line.write({"measured_value": value, "is_measured": True})
            self.assertEqual(line.result, expected, value)

    def test_plan_change_does_not_rewrite_evidence(self):
        _receipt, lot = self._receive("L-1")
        self.plan.line_ids[1].value_max = 99
        self.assertEqual(lot.aero_inspection_ids.line_ids[1].value_max, 37)

    def test_inspector_cannot_change_criteria(self):
        """R5: nobody passes a bad part by moving the limits or removing the check."""
        _receipt, lot = self._receive("L-1")
        line = lot.aero_inspection_ids.line_ids[1].with_user(self.inspector)
        with self.assertRaises(AccessError):
            line.write({"value_max": 99})
        with self.assertRaises(AccessError):
            line.unlink()
        line.with_user(self.manager).write({"value_max": 38})

    def test_status_cannot_be_written_directly(self):
        """R5: neither the lot nor the inspection can be released outside the workflow."""
        _receipt, lot = self._receive("L-1")
        for user in (self.storekeeper, self.manager):
            with self.assertRaises(AccessError):
                lot.with_user(user).aero_quality_state = "released"
        with self.assertRaises(AccessError):
            self.env["stock.lot"].with_user(self.storekeeper).create(
                {"name": "X", "product_id": self.prepreg.id, "aero_quality_state": "released"}
            )
        with self.assertRaises(AccessError):
            self.env["stock.lot"].with_user(self.storekeeper).with_context(
                default_aero_quality_state="released"
            ).create({"name": "Y", "product_id": self.prepreg.id})
        with self.assertRaises(AccessError):
            lot.aero_inspection_ids.with_user(self.manager).state = "passed"

    def test_completed_inspection_is_locked(self):
        """R6: evidence cannot be edited afterwards, not even by a manager."""
        _receipt, lot = self._receive("L-1")
        inspection = self._inspect(lot).with_user(self.manager)
        with self.assertRaises(UserError):
            inspection.coc_number = "OTHER"
        with self.assertRaises(UserError):
            inspection.line_ids[0].visual_result = "nok"
        with self.assertRaises(UserError):
            inspection.unlink()
        with self.assertRaises(UserError):
            inspection.action_fail()
        inspection.message_post(body="A comment is still possible")

    def test_storekeeper_cannot_inspect(self):
        _receipt, lot = self._receive("L-1")
        self._fill(lot.aero_inspection_ids)
        with self.assertRaises(AccessError):
            lot.aero_inspection_ids.with_user(self.storekeeper).action_pass()

    def test_released_lot_can_be_inspected_again(self):
        """R4: a doubt sends a released lot back to quarantine, without duplicates."""
        lot = self._released_stock(self.prepreg, "OPENING", 5)
        action = lot.with_user(self.inspector).action_aero_request_inspection()
        self.assertEqual(lot.aero_quality_state, "quarantine")
        again = lot.with_user(self.inspector).action_aero_request_inspection()
        self.assertEqual(again["res_id"], action["res_id"])
        with self.assertRaises(AccessError):
            lot.with_user(self.storekeeper).action_aero_request_inspection()

    def test_inspected_product_must_be_tracked(self):
        with self.assertRaises(ValidationError):
            self._product("Untracked", aero_requires_inspection=True)

    def test_analysis_and_dashboard(self):
        """R9: pending inspections do not count, the rate is per inspected lot."""
        _receipt, lots = self._receive("L-1", "L-2", "L-3")
        self._inspect(lots[0])
        self._inspect(lots[1], passed=False)
        [(inspected, rejected, rate)] = self.env["aero.quality.report"]._read_group(
            [("partner_id", "=", self.vendor.id)],
            aggregates=["lot_count:sum", "rejected_count:sum", "reject_rate:avg"],
        )
        self.assertEqual((inspected, rejected, rate), (2, 1, 50))

        data = self.env["aero.quality.dashboard"].with_user(self.inspector).get_data()
        supplier = next(row for row in data["suppliers"] if row["id"] == self.vendor.id)
        self.assertEqual((supplier["lots"], supplier["rejected"], supplier["rate"]), (2, 1, 50))
        self.assertEqual(len(data["trend"]), 6)
        self.assertGreaterEqual(data["trend"][-1]["rejected"], 1)
        for kpi in data["kpis"]:
            self.assertEqual(kpi["value"], self.env[kpi["model"]].search_count(kpi["domain"]))
        self.assertTrue(data["worklist"])

    def test_lot_received_twice_waits_for_both_inspections(self):
        """R5: one passed inspection does not release units that nobody has looked at."""
        _receipt, lot = self._receive("L-1")
        self._receive("L-1")
        first, second = lot.aero_inspection_ids.sorted("id").with_user(self.inspector)
        self._fill(first)
        first.action_pass()
        self.assertEqual(lot.aero_quality_state, "quarantine")
        self._fill(second)
        second.action_pass()
        self.assertEqual(lot.aero_quality_state, "released")

    def test_inspection_does_not_lift_a_nonconformance(self):
        """R6: an open nonconformance keeps the lot rejected, whatever an inspection says."""
        _receipt, lot = self._receive("L-1")
        self.env["aero.nonconformance"].with_user(self.inspector).create(
            {"product_id": self.prepreg.id, "lot_id": lot.id, "description": "Damaged roll"}
        )
        self._inspect(lot)
        self.assertEqual(lot.aero_quality_state, "rejected")
        with self.assertRaisesRegex(UserError, "open nonconformance"):
            lot.with_user(self.inspector).action_aero_request_inspection()

    def test_evidence_cannot_be_supplied_by_hand(self):
        """R5: a result, another lot or a ready-made inspection are refused, from the API too."""
        _receipt, lots = self._receive("L-1", "L-2")
        inspection = lots[0].aero_inspection_ids.with_user(self.inspector)
        line = inspection.line_ids[1]
        line.write({"measured_value": 41, "is_measured": True})
        with self.assertRaises(AccessError):
            line.result = "pass"
        self.assertEqual(line.result, "fail")
        for vals in ({"lot_id": lots[1].id}, {"inspection_type": "final"}):
            with self.assertRaises(AccessError):
                inspection.write(vals)
        with self.assertRaises(AccessError):
            self.env["aero.inspection"].with_user(self.manager).create(
                {"product_id": self.prepreg.id, "lot_id": lots[1].id, "inspection_type": "final"}
            )
