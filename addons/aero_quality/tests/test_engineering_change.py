from psycopg2 import IntegrityError

from odoo.exceptions import AccessError, UserError
from odoo.fields import Command
from odoo.tests import new_test_user, tagged
from odoo.tools import mute_logger

from .common import AeroCommon


@tagged("post_install", "-at_install", "aero")
class TestEngineeringChange(AeroCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.engineer = new_test_user(cls.env, "engineer", groups="mrp.group_mrp_manager")
        cls.both_roles = new_test_user(
            cls.env, "both", groups="mrp.group_mrp_manager,aero_quality.group_aero_quality_manager"
        )
        cls.wing = cls._product(
            "Wing",
            tracking="serial",
            aero_part_class="flight_safety",
            aero_requires_inspection=True,
            aero_inspection_template_id=cls.plan.id,
        )
        cls.bom = cls._bom(cls.wing, [(cls.prepreg, 4), (cls.bolt, 24)])
        cls.bom.code = "WNG Rev.A"
        cls._released_stock(cls, cls.prepreg, "P-1", 100)
        cls._released_stock(cls, cls.bolt, "B-1", 1000)

    def _change(self, user=None, **vals):
        """An engineering change whose new revision uses 28 bolts instead of 24."""
        change = (
            self.env["aero.engineering.change"]
            .with_user(user or self.engineer)
            .create(
                {
                    "title": "Reinforce the root joint",
                    "bom_id": self.bom.id,
                    "description": "Cracks at the root",
                    **vals,
                }
            )
        )
        change.action_create_revision()
        change.new_bom_id.bom_line_ids[1].product_qty = 28
        return change

    def _approve(self, change):
        change.action_submit()
        change.with_user(self.manager).action_approve()
        return change.new_bom_id

    def _open_order(self, state="confirmed"):
        order = (
            self.env["mrp.production"]
            .with_user(self.producer)
            .create({"product_id": self.wing.id, "product_qty": 1, "bom_id": self.bom.id})
        )
        if state != "draft":
            order.action_confirm()
        if state == "progress":
            order.qty_producing = 1
            order.set_qty_producing()
        return order

    def test_used_revision_is_locked(self):
        """R13: what was built stays what the bill of materials says."""
        bom = self.bom.with_user(self.engineer)
        bom.bom_line_ids[1].product_qty = 24
        self.assertFalse(bom.aero_locked)
        self._produce(self.wing, self.bom, "W-1")
        bom.invalidate_recordset(["aero_locked"])
        self.assertTrue(bom.aero_locked)
        line = bom.bom_line_ids[1]
        for attempt in (
            lambda: line.write({"product_qty": 30}),
            lambda: line.unlink(),
            lambda: bom.write({"code": "WNG Rev.X"}),
            lambda: bom.write({"bom_line_ids": [Command.create({"product_id": self.bolt.id})]}),
            lambda: line.create({"bom_id": bom.id, "product_id": self.bolt.id}),
            lambda: bom.unlink(),
            lambda: bom.copy(),
            lambda: bom.create({"product_tmpl_id": bom.product_tmpl_id.id, "code": "Other"}),
        ):
            # The message names the revision as it is, not as somebody tried to rename it.
            with self.assertRaisesRegex(UserError, r"^WNG Rev\.A: .* engineering change"), self.env.cr.savepoint():
                attempt()
        # Saving the same content again, as an import does, is no change.
        bom.write({"code": bom.code, "bom_line_ids": [Command.update(line.id, {"product_qty": 24})]})

    def test_standard_product_is_not_locked(self):
        bracket = self._product("Bracket", tracking="serial")
        bom = self._bom(bracket, [(self.bolt, 2)])
        self._produce(bracket, bom, "BR-1")
        bom.with_user(self.engineer).bom_line_ids.product_qty = 3

    def test_approval_replaces_the_revision(self):
        """R14: the approver sees the differences and their cost, then the revisions swap."""
        self._produce(self.wing, self.bom, "W-1")
        change = self._change()
        revision = change.new_bom_id
        self.assertEqual(revision.code, "WNG Rev.B")
        self.assertFalse(revision.active)
        change.action_submit()
        [line] = change.line_ids
        self.assertEqual(
            (line.product_id, line.quantity_before, line.quantity_after, line.kind),
            (self.bolt, 24, 28, "changed"),
        )
        self.assertEqual((change.cost_before, change.cost_after, change.cost_change), (640, 680, 40))
        self.assertAlmostEqual(change.local_rate_before, 57.5)
        self.assertLess(change.local_rate_after, change.local_rate_before)

        change.with_user(self.manager).action_approve()
        self.assertEqual(change.decided_by_id, self.manager)
        self.assertEqual((self.bom.active, revision.active), (False, True))
        self.assertEqual(self.env["mrp.bom"]._bom_find(self.wing)[self.wing], revision)
        # Released before anything was built with it, and already locked.
        with self.assertRaisesRegex(UserError, "engineering change"):
            revision.bom_line_ids[1].product_qty = 30
        with self.assertRaisesRegex(UserError, "engineering change"):
            self.bom.with_user(self.engineer).action_unarchive()

    def test_components_added_and_removed(self):
        change = self._change()
        rivet = self._product("Rivet")
        change.new_bom_id.write(
            {
                "bom_line_ids": [
                    Command.delete(change.new_bom_id.bom_line_ids[1].id),
                    Command.create({"product_id": rivet.id, "product_qty": 50}),
                ]
            }
        )
        change.action_submit()
        self.assertCountEqual(
            [(line.product_id, line.kind) for line in change.line_ids],
            [(self.bolt, "removed"), (rivet, "added")],
        )

    def test_four_eyes(self):
        """R14: nobody approves a change that was requested by the same person."""
        change = self._change(self.both_roles, requester_id=self.manager.id)
        self.assertEqual(change.requester_id, self.both_roles)
        change.action_submit()
        with self.assertRaisesRegex(UserError, "someone other"):
            change.action_approve()
        with self.assertRaises(AccessError):
            change.with_user(self.engineer).action_approve()
        change.with_user(self.manager).action_approve()

    def test_submitted_change_is_frozen(self):
        """R14: what is approved is what was submitted, unless it is sent back."""
        change = self._change()
        change.action_submit()
        with self.assertRaises(UserError):
            change.open_order_policy = "update"
        with self.assertRaisesRegex(UserError, "engineering change"):
            change.new_bom_id.bom_line_ids[1].product_qty = 99
        change.with_user(self.manager).action_send_back()
        change.new_bom_id.bom_line_ids[1].product_qty = 32
        change.action_submit()
        self.assertEqual(change.line_ids.quantity_after, 32)

    def test_incomplete_change_cannot_be_submitted(self):
        change = self._change()
        change.new_bom_id.bom_line_ids[1].product_qty = 24
        with self.assertRaisesRegex(UserError, "identical"):
            change.action_submit()
        change.new_bom_id.bom_line_ids[1].product_qty = 28
        change.description = False
        with self.assertRaisesRegex(UserError, "why"):
            change.action_submit()
        with self.assertRaises(AccessError):
            change.with_user(self.producer).action_submit()

    def test_open_orders_follow_the_decision(self):
        """R15: started orders finish as planned, the others move when the change says so."""
        for policy, moved in (("keep", ["draft"]), ("update", ["draft", "confirmed"])):
            orders = {state: self._open_order(state) for state in ("draft", "confirmed", "progress")}
            before = self.bom
            change = self._change(open_order_policy=policy)
            self.assertEqual(change.open_order_count, 3)
            revision = self._approve(change)
            for state, order in orders.items():
                bolts = order.move_raw_ids.filtered(lambda move: move.product_id == self.bolt)
                self.assertEqual(order.bom_id, revision if state in moved else before, state)
                self.assertEqual(bolts.product_uom_qty, 28 if state in moved else 24, state)
            for order in orders.values():
                order.action_cancel()
            # Second round: from revision B, with 24 bolts again, to revision C.
            self.bom = self._reset_bolts(revision)

    def _reset_bolts(self, revision):
        change = self.env["aero.engineering.change"].with_user(self.engineer).create(
            {"title": "Back to 24", "bom_id": revision.id, "description": "Test"}
        )
        change.action_create_revision()
        change.new_bom_id.bom_line_ids[1].product_qty = 24
        return self._approve(change).with_env(self.env)

    def test_unreleased_revision_cannot_be_built(self):
        """R13: a draft or superseded revision is refused, from the API too."""
        change = self._change()
        order = self.env["mrp.production"].with_user(self.producer).create(
            {"product_id": self.wing.id, "product_qty": 1, "bom_id": change.new_bom_id.id}
        )
        with self.assertRaisesRegex(UserError, "not a released revision"):
            order.action_confirm()

    def test_one_open_change_per_revision(self):
        change = self._change()
        with self.assertRaises(IntegrityError), mute_logger("odoo.sql_db"), self.env.cr.savepoint():
            self._change()
        revision = change.new_bom_id
        change.unlink()
        self.assertFalse(revision.exists())

    def test_rejected_change_never_applies(self):
        change = self._change()
        change.action_submit()
        change.with_user(self.manager).action_reject()
        self.assertEqual((self.bom.active, change.new_bom_id.active), (True, False))
        with self.assertRaises(UserError):
            change.with_user(self.manager).action_approve()
        with self.assertRaises(UserError):
            change.unlink()

    def test_next_revision_letter(self):
        next_code = self.env["aero.engineering.change"]._get_next_code
        for code, expected in (
            ("KNT Rev.A", "KNT Rev.B"),
            ("KNT Rev.H", "KNT Rev.J"),
            ("KNT Rev.Y", "KNT Rev.AA"),
            ("KNT Rev.AA", "KNT Rev.AB"),
            ("KNT", "KNT Rev.B"),
            (False, "Rev.B"),
        ):
            self.assertEqual(next_code(code), expected)

    def test_nonconformance_leads_to_a_change(self):
        _receipt, lot = self._receive("L-1")
        ncr = self._decide(lot, "scrap")
        context = ncr.with_user(self.both_roles).action_engineering_changes()["context"]
        change = self.env["aero.engineering.change"].with_context(**context).create(
            {"title": "Other resin", "bom_id": self.bom.id}
        )
        self.assertEqual(change.reason, "nonconformance")
        self.assertEqual(ncr.engineering_change_ids, change)

    def test_first_article_of_each_revision(self):
        """R16: the first product of a revision needs the quality manager, the next one does not."""
        first = self._produce(self.wing, self.bom, "W-1")
        inspection = first.aero_inspection_ids.with_user(self.inspector)
        self.assertTrue(inspection.first_article)
        self._fill(inspection, coc=False)
        with self.assertRaisesRegex(AccessError, "first article"):
            inspection.action_pass()
        inspection.with_user(self.manager).action_pass()

        second = self._produce(self.wing, self.bom, "W-2")
        self.assertFalse(second.aero_inspection_ids.first_article)

        change = self._change()
        revision = self._approve(change)
        third = self._produce(self.wing, revision, "W-3")
        self.assertTrue(third.aero_inspection_ids.first_article)
        self.assertEqual(third._aero_as_built()["changes"], change.with_env(self.env))
        for report, record, expected in (
            ("aero_quality.report_first_article", third.aero_inspection_ids,
             ("WNG Rev.B", change.name, "P-1", "B-1", "Resin content")),
            ("aero_quality.report_as_built", third, (change.name, "Reinforce the root joint")),
        ):
            html = self.env["ir.actions.report"]._render_qweb_html(report, record.ids)[0].decode()
            for text in expected:
                self.assertIn(text, html)

    def test_first_article_lists_each_material_once(self):
        """R16: a lot used in the product and in its sub-assembly is one line of evidence."""
        wing = self._produce(self.wing, self.bom, "W-1")
        acceptance = wing.aero_inspection_ids.with_user(self.manager)
        self._fill(acceptance, coc=False)
        acceptance.action_pass()
        aircraft = self._product(
            "Aircraft",
            tracking="serial",
            aero_part_class="flight_safety",
            aero_requires_inspection=True,
            aero_inspection_template_id=self.plan.id,
        )
        bom = self._bom(aircraft, [(self.wing, 1), (self.bolt, 8)])
        lot = self._produce(aircraft, bom, "A-1")
        html = self.env["ir.actions.report"]._render_qweb_html(
            "aero_quality.report_first_article", lot.aero_inspection_ids.ids
        )[0].decode()
        materials = html.split("2. Materials and Purchased Parts")[1].split("3. Characteristics")[0]
        self.assertEqual(materials.count(">B-1<"), 1)
        self.assertEqual(materials.count(">P-1<"), 1)
        self.assertNotIn(">W-1<", materials)

    def test_change_starts_from_a_nonconformance(self):
        """R14: the engineer starts the change, the quality manager only follows it."""
        _receipt, lot = self._receive("N-1")
        self._inspect(lot, passed=False)
        ncr = lot.aero_nonconformance_ids
        self.assertEqual(ncr.with_user(self.manager).action_engineering_changes()["view_mode"], "list,form")

        action = ncr.with_user(self.engineer).action_engineering_changes()
        self.assertEqual(action["view_mode"], "form")
        change = (
            self.env["aero.engineering.change"]
            .with_user(self.engineer)
            .with_context(action["context"])
            .create({"title": "Other resin", "bom_id": self.bom.id, "description": "Too much resin"})
        )
        self.assertEqual(change.nonconformance_id, ncr)
        self.assertEqual(change.reason, "nonconformance")
        self.assertEqual(ncr.with_user(self.manager).action_engineering_changes()["view_mode"], "list,form")
        self.assertEqual(ncr.engineering_change_count, 1)
