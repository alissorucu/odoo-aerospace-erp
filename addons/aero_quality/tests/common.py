from datetime import timedelta

from odoo import fields
from odoo.fields import Command
from odoo.tests import TransactionCase, new_test_user


class AeroCommon(TransactionCase):
    """A small company with one user per role, so that access rights are tested too."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.today = fields.Date.context_today(cls.env.user)
        cls.warehouse = cls.env["stock.warehouse"].search(
            [("company_id", "=", cls.env.company.id)], limit=1
        )
        cls.warehouse.reception_steps = "two_steps"
        cls.input_location = cls.warehouse.wh_input_stock_loc_id
        cls.input_location.aero_quarantine = True
        cls.stock_location = cls.warehouse.lot_stock_id

        cls.buyer = new_test_user(cls.env, "buyer", groups="purchase.group_purchase_user")
        cls.storekeeper = new_test_user(cls.env, "storekeeper", groups="stock.group_stock_user")
        cls.producer = new_test_user(
            cls.env, "producer", groups="mrp.group_mrp_user,stock.group_stock_user"
        )
        cls.inspector = new_test_user(
            cls.env, "inspector", groups="aero_quality.group_aero_quality_user"
        )
        cls.manager = new_test_user(
            cls.env, "manager", groups="aero_quality.group_aero_quality_manager"
        )

        Category = cls.env["product.category"]
        cls.category = Category.create({"name": "Composites"})
        cls.child_category = Category.create({"name": "Prepreg", "parent_id": cls.category.id})
        cls.other_category = Category.create({"name": "Avionics"})
        cls.vendor = cls.env["res.partner"].create({"name": "Approved Ltd", "is_company": True})
        cls.vendor_unknown = cls.env["res.partner"].create(
            {"name": "Unknown Ltd", "is_company": True}
        )
        cls.approval = cls.env["aero.supplier.approval"].create(
            {
                "partner_id": cls.vendor.id,
                "certificate_type": "as9100",
                "date_from": cls.today - timedelta(days=100),
                "date_to": cls.today + timedelta(days=365),
                "category_ids": [Command.set(cls.category.ids)],
                "responsible_id": cls.manager.id,
            }
        )
        cls.plan = cls.env["aero.inspection.template"].create(
            {
                "name": "Prepreg",
                "line_ids": [
                    Command.create({"name": "Packaging", "check_type": "visual"}),
                    Command.create(
                        {
                            "name": "Resin content",
                            "check_type": "measure",
                            "value_min": 33,
                            "value_max": 37,
                            "unit": "%",
                        }
                    ),
                ],
            }
        )
        cls.prepreg = cls._product(
            "Carbon prepreg",
            categ_id=cls.child_category.id,
            tracking="lot",
            aero_part_class="critical",
            aero_requires_inspection=True,
            aero_inspection_template_id=cls.plan.id,
            standard_price=100,
            aero_local_rate=80,
        )
        cls.bolt = cls._product("Bolt", tracking="lot", standard_price=10, aero_local_rate=20)

    @classmethod
    def _product(cls, name, **vals):
        return cls.env["product.product"].create(
            {"name": name, "type": "consu", "is_storable": True, **vals}
        )

    @classmethod
    def _bom(cls, product, components):
        return cls.env["mrp.bom"].create(
            {
                "product_tmpl_id": product.product_tmpl_id.id,
                "product_qty": 1,
                "consumption": "flexible",
                "bom_line_ids": [
                    Command.create({"product_id": component.id, "product_qty": quantity})
                    for component, quantity in components
                ],
            }
        )

    def _order(self, vendor, product, quantity=10):
        return (
            self.env["purchase.order"]
            .with_user(self.buyer)
            .create(
                {
                    "partner_id": vendor.id,
                    "order_line": [
                        Command.create(
                            {"product_id": product.id, "product_qty": quantity, "price_unit": 1}
                        )
                    ],
                }
            )
        )

    def _receive(self, *lot_names, quantity=10, product=None):
        """Order from the approved supplier and receive the given lots."""
        product = product or self.prepreg
        order = self._order(self.vendor, product, quantity * len(lot_names))
        order.button_confirm()
        receipt = order.sudo().picking_ids.with_user(self.storekeeper)
        move = receipt.move_ids
        move.move_line_ids.unlink()
        move.move_line_ids = [
            Command.create(
                {
                    "product_id": product.id,
                    "lot_name": lot_name,
                    "quantity": quantity,
                    "location_id": move.location_id.id,
                    "location_dest_id": move.location_dest_id.id,
                }
            )
            for lot_name in lot_names
        ]
        self._validate(receipt)
        lots = self.env["stock.lot"]
        for lot_name in lot_names:
            lots |= lots.search([("name", "=", lot_name), ("product_id", "=", product.id)])
        return receipt, lots

    def _putaway(self, receipt):
        return receipt.move_ids.move_dest_ids.filtered(
            lambda move: not move.origin_returned_move_id
        ).picking_id

    def _validate(self, picking):
        picking.move_ids.picked = True
        picking._action_done()

    def _fill(self, inspection, resin=35.0, visual="ok", coc="COC-1"):
        for line in inspection.line_ids:
            if line.check_type == "measure":
                line.write({"measured_value": resin, "is_measured": True})
            else:
                line.visual_result = visual
        if coc:
            inspection.coc_number = coc

    def _inspect(self, lot, passed=True):
        inspection = lot.aero_inspection_ids.filtered(lambda i: i.state == "draft").with_user(
            self.inspector
        )
        self._fill(inspection, resin=35 if passed else 41)
        inspection.action_pass() if passed else inspection.action_fail()
        return inspection

    def _decide(self, lot, disposition):
        """Reject the lot, then let the quality manager decide."""
        self._inspect(lot, passed=False)
        ncr = lot.aero_nonconformance_ids.with_user(self.manager)
        ncr.action_review()
        ncr.write({"disposition": disposition, "root_cause": "Oven temperature"})
        ncr.action_close()
        return ncr

    def _released_stock(self, product, name, quantity, **lot_vals):
        lot = self.env["stock.lot"].create(
            {"name": name, "product_id": product.id, "aero_quality_state": "released", **lot_vals}
        )
        self.env["stock.quant"]._update_available_quantity(
            product, self.stock_location, quantity, lot_id=lot
        )
        return lot

    def _on_hand(self, lot, location):
        return self.env["stock.quant"]._get_available_quantity(
            lot.product_id, location, lot_id=lot, strict=True, allow_negative=True
        ) + sum(
            self.env["stock.quant"]
            .search([("lot_id", "=", lot.id), ("location_id", "=", location.id)])
            .mapped("reserved_quantity")
        )

    def _start(self, product, bom, serial):
        order = (
            self.env["mrp.production"]
            .with_user(self.producer)
            .create({"product_id": product.id, "product_qty": 1, "bom_id": bom.id})
        )
        order.action_confirm()
        order.action_assign()
        order.lot_producing_ids = self.env["stock.lot"].create(
            {"name": serial, "product_id": product.id}
        )
        order.qty_producing = 1
        order.set_qty_producing()
        order.move_raw_ids.picked = True
        return order

    def _produce(self, product, bom, serial):
        order = self._start(product, bom, serial)
        order.button_mark_done()
        self.assertEqual(order.state, "done")
        return order.lot_producing_ids.with_env(self.env)
