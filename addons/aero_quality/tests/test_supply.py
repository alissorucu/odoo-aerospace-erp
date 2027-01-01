from datetime import timedelta

from odoo.exceptions import AccessError, UserError
from odoo.fields import Command
from odoo.tests import new_test_user, tagged

from .common import AeroCommon


@tagged("post_install", "-at_install", "aero")
class TestSupply(AeroCommon):
    def test_critical_part_needs_approved_supplier(self):
        """R2: a critical part cannot be ordered from an unknown supplier, a standard one can."""
        order = self._order(self.vendor_unknown, self.prepreg)
        with self.assertRaisesRegex(UserError, "no valid supplier approval"):
            order.button_confirm()
        self.assertEqual(order.state, "draft")

        standard = self._order(self.vendor_unknown, self.bolt)
        standard.button_confirm()
        self.assertEqual(standard.state, "purchase")

    def test_buyer_is_warned_before_confirming(self):
        """R2: the reason is on the draft order and disappears once the problem is solved."""
        order = self._order(self.vendor_unknown, self.prepreg)
        self.assertIn(self.prepreg.name, order.aero_purchase_warning)
        order.partner_id = self.vendor
        self.assertFalse(order.aero_purchase_warning)
        order.button_confirm()
        self.assertEqual(order.state, "purchase")

    def test_expired_or_suspended_approval_blocks(self):
        """R2: the last day still counts, the day after does not."""
        self.approval.date_to = self.today
        self.assertTrue(self.approval._is_approved(self.vendor, self.prepreg))

        self.approval.date_to = self.today - timedelta(days=1)
        self.assertEqual(self.approval.state, "expired")
        with self.assertRaises(UserError):
            self._order(self.vendor, self.prepreg).button_confirm()

        self.approval.write({"date_to": self.today + timedelta(days=90), "suspended": True})
        self.assertEqual(self.approval.state, "suspended")
        with self.assertRaises(UserError):
            self._order(self.vendor, self.prepreg).button_confirm()

    def test_approval_scope(self):
        """R2: an approval covers child categories, not the other ones."""
        self.assertTrue(self.approval._is_approved(self.vendor, self.prepreg))
        self.prepreg.categ_id = self.other_category
        self.assertFalse(self.approval._is_approved(self.vendor, self.prepreg))
        self.approval.category_ids = False
        self.assertTrue(self.approval._is_approved(self.vendor, self.prepreg))

    def test_approval_covers_supplier_contacts(self):
        contact = self.env["res.partner"].create({"name": "Sales", "parent_id": self.vendor.id})
        self.assertTrue(self.approval._is_approved(contact, self.prepreg))

    def test_supplier_shows_its_approval(self):
        self.assertEqual(self.vendor.aero_approval_state, "approved")
        self.assertEqual(self.vendor_unknown.aero_approval_state, "not_approved")
        self.approval.date_to = self.today + timedelta(days=30)
        self.assertEqual(self.vendor.aero_approval_state, "expiring")

    def test_expiring_approval_is_reminded_once(self):
        """R2: the responsible gets one activity, not one per day."""
        self.approval._cron_remind_expiring()
        self.assertFalse(self.approval.activity_ids)
        self.approval.date_to = self.today + timedelta(days=45)
        self.approval._cron_remind_expiring()
        self.approval._cron_remind_expiring()
        self.assertEqual(self.approval.activity_ids.user_id, self.manager)
        self.assertEqual(len(self.approval.activity_ids), 1)

    def test_export_controlled_part_needs_document(self):
        """R3: an export-controlled part cannot be ordered without its document number."""
        self.bolt.aero_export_controlled = True
        order = self._order(self.vendor, self.bolt)
        with self.assertRaisesRegex(UserError, "export licence"):
            order.button_confirm()
        order.aero_export_license = "EUC-2026-001"
        order.button_confirm()
        self.assertEqual(order.state, "purchase")

    def test_rules_hold_after_confirmation(self):
        """R2: a confirmed order cannot be extended with a part its supplier may not deliver."""
        order = self._order(self.vendor_unknown, self.bolt)
        order.button_confirm()
        with self.assertRaisesRegex(UserError, "no valid supplier approval"), self.env.cr.savepoint():
            order.order_line = [
                Command.create({"product_id": self.prepreg.id, "product_qty": 1, "price_unit": 1})
            ]
        with self.assertRaisesRegex(UserError, "no valid supplier approval"), self.env.cr.savepoint():
            order.order_line.product_id = self.prepreg

        approved = self._order(self.vendor, self.prepreg)
        approved.button_confirm()
        with self.assertRaisesRegex(UserError, "no valid supplier approval"), self.env.cr.savepoint():
            approved.partner_id = self.vendor_unknown

    def test_order_cannot_be_approved_around_the_rules(self):
        """R2: approving directly, as the API allows, is checked like confirming."""
        order = self._order(self.vendor_unknown, self.prepreg)
        with self.assertRaisesRegex(UserError, "no valid supplier approval"):
            order.button_approve()
        self.assertEqual(order.state, "draft")

    def test_only_quality_changes_the_classification(self):
        """R1: a critical part cannot be declared standard to get around the rules."""
        engineer = new_test_user(
            self.env, "engineer", groups="mrp.group_mrp_manager,product.group_product_manager"
        )
        product = self.prepreg.with_user(engineer)
        for field, value in (
            ("aero_part_class", "standard"),
            ("aero_requires_inspection", False),
            ("aero_inspection_template_id", False),
        ):
            with self.assertRaises(AccessError):
                product[field] = value
        # The same values again, and everything else, stay editable.
        product.write({"aero_part_class": "critical", "name": "Prepreg, 200 g"})
        self.assertEqual(self.prepreg.name, "Prepreg, 200 g")

        self.manager.group_ids += self.env.ref("product.group_product_manager")
        self.prepreg.with_user(self.manager).aero_part_class = "flight_safety"
        self.assertEqual(self.prepreg.aero_part_class, "flight_safety")
