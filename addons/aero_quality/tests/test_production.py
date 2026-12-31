from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tests import tagged

from .common import AeroCommon


@tagged("post_install", "-at_install", "aero")
class TestProduction(AeroCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.motor = cls._product(
            "Engine", tracking="serial", standard_price=600, aero_part_class="flight_safety",
            aero_requires_inspection=True,
        )
        cls.wing = cls._product("Wing", tracking="serial")
        cls.uav = cls._product("UAV", tracking="serial")
        cls.wing_bom = cls._bom(cls.wing, [(cls.prepreg, 4)])
        cls.uav_bom = cls._bom(cls.uav, [(cls.wing, 2), (cls.motor, 1)])
        cls.acceptance_plan = cls.env["aero.inspection.template"].create(
            {
                "name": "Acceptance",
                "line_ids": [
                    Command.create(
                        {"name": "Weight", "check_type": "measure", "value_min": 33, "value_max": 37}
                    )
                ],
            }
        )

    def _build_uav(self):
        prepreg = self._released_stock(self.prepreg, "P-1", 20)
        motor = self._released_stock(self.motor, "M-1", 1)
        wings = self._produce(self.wing, self.wing_bom, "W-1")
        wings |= self._produce(self.wing, self.wing_bom, "W-2")
        return prepreg, motor, wings, self._produce(self.uav, self.uav_bom, "UAV-1")

    def _require_acceptance(self):
        self.uav.write(
            {
                "aero_requires_inspection": True,
                "aero_inspection_template_id": self.acceptance_plan.id,
            }
        )

    def _delivery(self, lot, source=None):
        source = source or self.stock_location
        picking = self.env["stock.picking"].create(
            {
                "picking_type_id": self.warehouse.out_type_id.id,
                "location_id": source.id,
                "location_dest_id": self.env.ref("stock.stock_location_customers").id,
                "move_ids": [
                    Command.create(
                        {
                            "product_id": lot.product_id.id,
                            "product_uom_qty": 1,
                            "location_id": source.id,
                            "location_dest_id": self.env.ref("stock.stock_location_customers").id,
                        }
                    )
                ],
            }
        )
        picking.action_confirm()
        picking.action_assign()
        return picking.with_user(self.storekeeper)

    def test_unreleased_lot_cannot_be_consumed(self):
        """R5: a lot blocked after it was reserved is refused at the moment of use."""
        lot = self._released_stock(self.prepreg, "P-1", 10)
        order = self._start(self.wing, self.wing_bom, "W-1")
        self.assertEqual(order.move_raw_ids.lot_ids, lot)
        for state in ("quarantine", "rejected", "none"):
            lot.aero_quality_state = state
            with self.assertRaisesRegex(UserError, "cannot be used"), self.env.cr.savepoint():
                order.button_mark_done()
        lot.aero_quality_state = "released"
        order.button_mark_done()
        self.assertEqual(order.state, "done")

    def test_only_usable_lots_are_reserved(self):
        """R5: the oldest lot is skipped when quality has not released it."""
        for state in ("quarantine", "rejected", "none"):
            blocked = self._released_stock(self.prepreg, f"P-{state}", 10)
            blocked.aero_quality_state = state
        usable = self._released_stock(self.prepreg, "P-released", 5)
        orders = self.env["mrp.production"].with_user(self.producer)
        for expected in (4, 1):
            order = orders.create(
                {"product_id": self.wing.id, "product_qty": 1, "bom_id": self.wing_bom.id}
            )
            order.action_confirm()
            order.action_assign()
            # 5 in stock, 4 per wing: the second order gets the last one and no blocked lot.
            self.assertEqual(order.move_raw_ids.lot_ids, usable)
            self.assertEqual(order.move_raw_ids.quantity, expected)
        # A move fed by another move asks for one lot in particular: refused as well.
        _vals, taken = order.move_raw_ids._update_reserved_quantity_vals(
            1, self.stock_location, lot_id=blocked
        )
        self.assertFalse(taken)

    def test_expired_lot_cannot_be_consumed(self):
        """R5: shelf life is checked at the moment of use."""
        lot = self._released_stock(self.prepreg, "P-1", 10)
        lot.expiration_date = fields.Datetime.now() - timedelta(days=1)
        with self.assertRaisesRegex(UserError, "shelf life"), self.env.cr.savepoint():
            self._produce(self.wing, self.wing_bom, "W-1")
        lot.expiration_date = fields.Datetime.now() + timedelta(days=1)
        self._produce(self.wing, self.wing_bom, "W-1")

    def test_product_needs_final_acceptance_before_delivery(self):
        """R4, R5: the finished product is quarantined until its acceptance passes."""
        self._require_acceptance()
        *_components, uav = self._build_uav()
        inspection = uav.aero_inspection_ids
        self.assertEqual(inspection.inspection_type, "final")
        self.assertEqual(inspection.production_id.lot_producing_ids, uav)
        self.assertFalse(inspection.coc_required)
        delivery = self._delivery(uav)
        self.assertFalse(delivery.move_line_ids)
        # Choosing the serial number by hand does not help either.
        delivery.move_ids.move_line_ids = [
            Command.create(
                {
                    "product_id": uav.product_id.id,
                    "lot_id": uav.id,
                    "quantity": 1,
                    "location_id": delivery.location_id.id,
                    "location_dest_id": delivery.location_dest_id.id,
                }
            )
        ]
        with self.assertRaisesRegex(UserError, "Quarantine"), self.env.cr.savepoint():
            self._validate(delivery)
        self._inspect(uav)
        self._validate(delivery)
        self.assertEqual(delivery.state, "done")

    def test_as_built_lists_every_level(self):
        """R8: the record of the aircraft goes down to the prepreg inside its wings."""
        prepreg, motor, wings, uav = self._build_uav()
        record = uav._aero_as_built()
        self.assertCountEqual(
            [(row["level"], row["lot"]) for row in record["rows"]],
            [(1, motor), (1, wings[0]), (1, wings[1]), (2, prepreg), (2, prepreg)],
        )
        self.assertFalse(record["deviations"])
        self.assertTrue(uav.aero_is_manufactured)
        self.assertFalse(prepreg.aero_is_manufactured)
        html = self.env["ir.actions.report"]._render_qweb_html(
            "aero_quality.report_as_built", uav.ids
        )[0].decode()
        for expected in ("UAV-1", "W-1", "W-2", "M-1", "P-1"):
            self.assertIn(expected, html)

    def test_as_built_shows_deviations(self):
        """R8: extra, missing and substituted components are reported at every level."""
        self._released_stock(self.prepreg, "P-1", 20)
        self._released_stock(self.motor, "M-1", 1)
        bolts = self._released_stock(self.bolt, "B-1", 10)
        self._produce(self.wing, self.wing_bom, "W-1")
        order = self._start(self.wing, self.wing_bom, "W-2")
        order.move_raw_ids.move_line_ids.quantity = 6
        order.move_raw_ids = [
            Command.create(
                {
                    "product_id": self.bolt.id,
                    "product_uom_qty": 2,
                    "location_id": self.stock_location.id,
                    "location_dest_id": order.production_location_id.id,
                    "picked": True,
                    "move_line_ids": [
                        Command.create(
                            {
                                "product_id": self.bolt.id,
                                "lot_id": bolts.id,
                                "quantity": 2,
                                "location_id": self.stock_location.id,
                                "location_dest_id": order.production_location_id.id,
                            }
                        )
                    ],
                }
            )
        ]
        order.button_mark_done()
        self.assertEqual(order.state, "done")
        uav = self._produce(self.uav, self.uav_bom, "UAV-1")
        deviations = uav._aero_as_built()["deviations"]
        self.assertCountEqual(
            [(d["production"], d["product"], d["planned"], d["actual"]) for d in deviations],
            [
                (order.with_env(self.env), self.prepreg, 4, 6),
                (order.with_env(self.env), self.bolt, 0, 2),
            ],
        )

    def test_as_built_supplier_without_inspection(self):
        """R8: a part that needs no inspection still shows who supplied it."""
        receipt, lot = self._receive("B-1", product=self.bolt)
        self.assertFalse(lot.aero_inspection_ids)
        self._validate(self._putaway(receipt))
        bracket = self._product("Bracket", tracking="serial")
        serial = self._produce(bracket, self._bom(bracket, [(self.bolt, 2)]), "BR-1")
        [row] = serial._aero_as_built()["rows"]
        self.assertEqual(row["lot"], lot)
        self.assertEqual(row["supplier"], self.vendor)

    def test_recall_scope(self):
        """R8: from a raw material lot up to the aircraft, and shown on a late NCR."""
        prepreg, motor, wings, uav = self._build_uav()
        self.assertEqual(prepreg._aero_where_used(), wings | uav)
        self.assertEqual(motor._aero_where_used(), uav)
        self.assertFalse(uav._aero_where_used())
        ncr = (
            self.env["aero.nonconformance"]
            .with_user(self.inspector)
            .create({"product_id": self.prepreg.id, "lot_id": prepreg.id, "description": "Voids"})
        )
        self.assertEqual(ncr.affected_lot_count, 3)
        affected = self.env["stock.lot"].search(ncr.action_affected_lots()["domain"])
        self.assertEqual(affected, wings | uav)

    def test_local_content_uses_all_levels(self):
        """R10: 2 wings x 4 prepreg x 100 = 800 (80% local) + engine 600 (0%) = 640 / 1400."""
        self.assertAlmostEqual(self.wing_bom.aero_local_rate, 80)
        self.assertAlmostEqual(self.uav_bom.aero_material_cost, 1400)
        self.assertAlmostEqual(self.uav_bom.aero_local_rate, 100 * 640 / 1400, places=4)

    def test_local_content_without_cost(self):
        self.prepreg.standard_price = 0
        self.assertEqual(self.wing_bom.aero_local_rate, 0)

    def test_blocked_lot_cannot_be_slipped_in(self):
        """R5: typing the lot by name, or changing it after completion, does not get around."""
        good = self._released_stock(self.prepreg, "P-1", 10)
        blocked = self._released_stock(self.prepreg, "P-2", 10)
        blocked.aero_quality_state = "quarantine"
        order = self._start(self.wing, self.wing_bom, "W-1")
        line = order.move_raw_ids.move_line_ids
        self.assertEqual(line.lot_id, good)

        line.write({"lot_id": False, "lot_name": "P-2"})
        with self.assertRaisesRegex(UserError, "Quarantine"), self.env.cr.savepoint():
            order.button_mark_done()

        line.write({"lot_id": good.id, "lot_name": False})
        order.button_mark_done()
        self.assertEqual(order.state, "done")
        with self.assertRaisesRegex(UserError, "Quarantine"), self.env.cr.savepoint():
            order.move_raw_ids.move_line_ids.lot_id = blocked

    def test_scrapped_lot_cannot_be_delivered(self):
        """R5: what left the stock as scrap does not come back as a delivery."""
        scrap = self.env["stock.location"].create({"name": "Scrap yard", "usage": "inventory"})
        lot = self.env["stock.lot"].create(
            {"name": "UAV-9", "product_id": self.uav.id, "aero_quality_state": "rejected"}
        )
        self.env["stock.quant"]._update_available_quantity(self.uav, scrap, 1, lot_id=lot)
        delivery = self._delivery(lot, source=scrap)
        move = delivery.move_ids
        move.move_line_ids.unlink()
        move.move_line_ids = [
            Command.create(
                {
                    "product_id": self.uav.id,
                    "lot_id": lot.id,
                    "quantity": 1,
                    "location_id": scrap.id,
                    "location_dest_id": delivery.location_dest_id.id,
                }
            )
        ]
        with self.assertRaisesRegex(UserError, "Rejected"), self.env.cr.savepoint():
            self._validate(delivery)

    def test_one_serial_number_per_order(self):
        """R8: two serial numbers on one order would list each other's components."""
        self._released_stock(self.prepreg, "P-1", 20)
        order = (
            self.env["mrp.production"]
            .with_user(self.producer)
            .create({"product_id": self.wing.id, "product_qty": 2, "bom_id": self.wing_bom.id})
        )
        order.action_confirm()
        order.action_assign()
        order.lot_producing_ids = self.env["stock.lot"].create(
            [{"name": name, "product_id": self.wing.id} for name in ("W-1", "W-2")]
        )
        order.qty_producing = 2
        order.set_qty_producing()
        order.move_raw_ids.picked = True
        with self.assertRaisesRegex(UserError, "own manufacturing order"):
            order.button_mark_done()
