from datetime import timedelta

from psycopg2 import IntegrityError

from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import AeroCommon


@tagged("post_install", "-at_install", "aero")
class TestCalibration(AeroCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.scale = cls.env["maintenance.equipment"].create(
            {"name": "Scale", "serial_no": "SCL-1", "aero_measuring": True}
        )
        cls.plan.line_ids[1].write({"requires_instrument": True, "equipment_id": cls.scale.id})

    def _calibrate(self, result="pass", days_ago=0, valid=365, **vals):
        calibration = (
            self.env["aero.calibration"]
            .with_user(self.inspector)
            .create(
                {
                    "equipment_id": self.scale.id,
                    "date": self.today - timedelta(days=days_ago),
                    "date_due": False
                    if result == "fail"
                    else self.today - timedelta(days=days_ago - valid),
                    "result": result,
                    "certificate_number": f"CERT-{days_ago}",
                    "deviation": False if result == "pass" else "Reads 2 % too low",
                    **vals,
                }
            )
        )
        calibration.action_confirm()
        return calibration

    def _filled_inspection(self, name="L-1"):
        _receipt, lot = self._receive(name)
        inspection = lot.aero_inspection_ids.with_user(self.inspector)
        self._fill(inspection)
        return inspection

    def test_only_a_calibrated_instrument_counts(self):
        """R11: no lot is accepted or rejected on a reading nobody can rely on."""
        inspection = self._filled_inspection()
        self.assertEqual(inspection.line_ids[1].equipment_id, self.scale)
        for prepare in (
            lambda: None,
            lambda: self._calibrate(days_ago=400),
            lambda: self._calibrate("fail", days_ago=1),
        ):
            prepare()
            for action in (inspection.action_pass, inspection.action_fail):
                inspection.note = "Reason"
                with self.assertRaisesRegex(UserError, "cannot be used"), self.env.cr.savepoint():
                    action()
        self.assertEqual(inspection.lot_id.aero_quality_state, "quarantine")
        good = self._calibrate()
        inspection.action_pass()
        self.assertEqual(inspection.lot_id.aero_quality_state, "released")
        self.assertEqual(inspection.line_ids.calibration_id, good)

    def test_required_instrument_cannot_be_left_out(self):
        self._calibrate()
        inspection = self._filled_inspection()
        inspection.line_ids[1].equipment_id = False
        with self.assertRaisesRegex(UserError, "choose the instrument"):
            inspection.action_pass()
        with self.assertRaises(AccessError):
            inspection.line_ids[1].requires_instrument = False

    def test_calibration_status(self):
        self.assertEqual(self.scale.aero_calibration_state, "none")
        for result, days_ago, valid, expected in (
            ("pass", 400, 365, "expired"),
            ("pass", 350, 365, "expiring"),
            ("pass", 100, 365, "valid"),
            ("fail", 50, 0, "out_of_tolerance"),
            ("adjusted", 40, 365, "valid"),
        ):
            self._calibrate(result, days_ago, valid)
            self.assertEqual(self.scale.aero_calibration_state, expected)
        # An older certificate filed late does not replace the current one.
        self._calibrate("fail", days_ago=60)
        self.assertEqual(self.scale.aero_calibration_state, "valid")

    def test_out_of_tolerance_traces_back_to_lots_and_products(self):
        """R12: from the instrument to the accepted lots, and to what contains them."""
        self._calibrate(days_ago=300)
        old = self._filled_inspection("OLD")
        old.action_pass()
        self._calibrate(days_ago=100)
        rejected = self._filled_inspection("BAD")
        self._fill(rejected, resin=41)
        rejected.action_fail()
        used, stocked = self._filled_inspection("USED"), self._filled_inspection("STOCKED")
        (used | stocked).action_pass()
        for lot in (used.lot_id, stocked.lot_id):
            self._validate(self._putaway(lot.aero_inspection_ids.picking_id))
        wing = self._product("Wing", tracking="serial")
        order = self._start(wing, self._bom(wing, [(self.prepreg, 10)]), "W-1")
        order.move_raw_ids.move_line_ids.lot_id = used.lot_id
        order.button_mark_done()

        found = self._calibrate("adjusted")
        # Neither what the calibration in between had confirmed, nor what was rejected anyway.
        self.assertEqual(found.suspect_inspection_ids, used | stocked)
        self.assertEqual(found.affected_lot_count, 1)
        products = self.env["stock.lot"].search(found.action_affected_lots()["domain"])
        self.assertEqual(products.mapped("name"), ["W-1"])

        with self.assertRaises(AccessError):
            found.action_reinspect()
        found.with_user(self.manager).action_reinspect()
        self.assertEqual(stocked.lot_id.aero_quality_state, "quarantine")
        self.assertEqual(found.reinspection_ids.lot_id, stocked.lot_id)
        # The used lot is no longer in stock: its wing is decided on, not the empty lot.
        self.assertEqual(used.lot_id.aero_quality_state, "released")
        with self.assertRaisesRegex(UserError, "still in stock"):
            found.with_user(self.manager).action_reinspect()

    def test_later_calibration_does_not_hide_the_suspects(self):
        """R12: the finding stays on record after the instrument was calibrated again."""
        self._calibrate(days_ago=100)
        inspection = self._filled_inspection()
        inspection.action_pass()
        found = self._calibrate("fail", days_ago=1)
        self._calibrate(days_ago=0)
        self._calibrate(days_ago=30)
        self.assertEqual(found.suspect_inspection_ids, inspection)

    def test_confirmed_calibration_is_evidence(self):
        calibration = self._calibrate()
        with self.assertRaises(UserError):
            calibration.date_due = self.today + timedelta(days=900)
        with self.assertRaises(AccessError):
            calibration.state = "draft"
        with self.assertRaises(UserError):
            calibration.with_user(self.manager).unlink()
        with self.assertRaises(AccessError):
            self._filled_inspection().line_ids[1].calibration_id = calibration

    def test_incomplete_calibration_is_refused(self):
        for result, vals, message in (
            ("pass", {"certificate_number": False}, "certificate"),
            ("pass", {"date_due": False}, "valid"),
            ("fail", {"deviation": False}, "deviation"),
            ("pass", {"date": self.today + timedelta(days=1)}, "future"),
        ):
            with self.assertRaisesRegex(UserError, message), self.env.cr.savepoint():
                self._calibrate(result, **vals)
        with self.assertRaises(IntegrityError), mute_logger("odoo.sql_db"), self.env.cr.savepoint():
            self._calibrate(valid=-1)

    def test_storekeeper_cannot_confirm(self):
        calibration = self.env["aero.calibration"].create(
            {
                "equipment_id": self.scale.id,
                "date_due": self.today + timedelta(days=1),
                "certificate_number": "C",
            }
        )
        with self.assertRaises(AccessError):
            calibration.with_user(self.storekeeper).action_confirm()

    def test_inspector_only_sees_measuring_instruments(self):
        laptop = self.env["maintenance.equipment"].create({"name": "Laptop"})
        visible = self.env["maintenance.equipment"].with_user(self.inspector).search([])
        self.assertIn(self.scale, visible)
        self.assertNotIn(laptop, visible)

    def test_due_calibration_is_reminded_once(self):
        """R11: the reminder is closed by the calibration itself."""
        Equipment = self.env["maintenance.equipment"]
        self.scale.technician_user_id = self.inspector
        self._calibrate(days_ago=350)
        for _run in range(2):
            Equipment._cron_remind_calibration()
        self.assertEqual(len(self.scale.activity_ids), 1)
        self.assertEqual(self.scale.activity_ids.user_id, self.inspector)
        self._calibrate()
        self.assertFalse(self.scale.activity_ids)
        Equipment._cron_remind_calibration()
        self.assertFalse(self.scale.activity_ids)
