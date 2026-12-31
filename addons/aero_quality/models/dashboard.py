from dateutil.relativedelta import relativedelta

from odoo import api, fields, models

TREND_MONTHS = 6
RATE_DAYS = 180
WORKLIST_SIZE = 8


class AeroQualityDashboard(models.AbstractModel):
    """Data of the quality dashboard. Read with the user's own access rights."""

    _name = "aero.quality.dashboard"
    _description = "Quality Dashboard"

    @api.model
    def get_data(self):
        return {
            "kpis": self._get_kpis(),
            "suppliers": self._get_suppliers(),
            "trend": self._get_trend(),
            "worklist": self._get_worklist(),
            "rate_days": RATE_DAYS,
        }

    def _get_kpis(self):
        today = fields.Date.context_today(self)
        expiring = [
            ("suspended", "=", False),
            ("date_to", ">=", fields.Date.to_string(today)),
            ("date_to", "<=", fields.Date.to_string(today + relativedelta(days=60))),
        ]
        counters = [
            (self.env._("To Inspect"), "aero.inspection", [("state", "=", "draft")]),
            (self.env._("Open Nonconformances"), "aero.nonconformance", [("state", "!=", "closed")]),
            (
                self.env._("Blocked Lots in Stock"),
                "stock.lot",
                [("aero_quality_state", "in", ("quarantine", "rejected")), ("product_qty", ">", 0)],
            ),
            (
                self.env._("Changes to Approve"),
                "aero.engineering.change",
                [("state", "=", "review")],
            ),
            (self.env._("Approvals Expiring in 60 Days"), "aero.supplier.approval", expiring),
            (
                self.env._("Instruments to Calibrate"),
                "maintenance.equipment",
                self.env["maintenance.equipment"]._aero_calibration_due_domain(),
            ),
        ]
        return [
            {
                "label": label,
                "value": self.env[model].search_count(domain),
                "model": model,
                "domain": domain,
            }
            for label, model, domain in counters
        ]

    def _get_suppliers(self):
        """Rejection rate per supplier, worst first."""
        since = fields.Datetime.now() - relativedelta(days=RATE_DAYS)
        groups = self.env["aero.quality.report"]._read_group(
            [
                ("inspection_type", "=", "incoming"),
                ("inspection_date", ">=", since),
                ("partner_id", "!=", False),
            ],
            groupby=["partner_id"],
            aggregates=["lot_count:sum", "rejected_count:sum"],
        )
        rows = [
            {
                "id": partner.id,
                "name": partner.display_name,
                "lots": lots,
                "rejected": rejected,
                "rate": round(100 * rejected / lots, 1),
            }
            for partner, lots, rejected in groups
        ]
        return sorted(rows, key=lambda row: (-row["rate"], -row["lots"]))[:WORKLIST_SIZE]

    def _get_trend(self):
        """Inspected lots per month, including the months without any."""
        first = fields.Date.context_today(self).replace(day=1) - relativedelta(
            months=TREND_MONTHS - 1
        )
        groups = self.env["aero.quality.report"]._read_group(
            [("inspection_date", ">=", first)],
            groupby=["inspection_date:month"],
            aggregates=["lot_count:sum", "rejected_count:sum"],
        )
        by_month = {
            (month.year, month.month): (lots, rejected) for month, lots, rejected in groups
        }
        trend = []
        for offset in range(TREND_MONTHS):
            month = first + relativedelta(months=offset)
            lots, rejected = by_month.get((month.year, month.month), (0, 0))
            trend.append(
                {
                    "month": fields.Date.to_string(month),
                    "accepted": lots - rejected,
                    "rejected": rejected,
                }
            )
        return trend

    def _get_worklist(self):
        """What has been waiting for the longest time."""
        inspections = self.env["aero.inspection"].search(
            [("state", "=", "draft")], order="create_date", limit=WORKLIST_SIZE
        )
        nonconformances = self.env["aero.nonconformance"].search(
            [("state", "!=", "closed")], order="create_date", limit=WORKLIST_SIZE
        )
        changes = self.env["aero.engineering.change"].search(
            [("state", "=", "review")], order="create_date", limit=WORKLIST_SIZE
        )
        # An engineering change is about a revision of a product, the others about one lot.
        subjects = [
            *((record, record.product_id, record.lot_id.name) for record in inspections),
            *((record, record.product_id, record.lot_id.name) for record in nonconformances),
            *((record, record.product_tmpl_id, record.new_bom_id.code) for record in changes),
        ]
        now = fields.Datetime.now()
        rows = [
            {
                "model": record._name,
                "id": record.id,
                "reference": record.name,
                "status": dict(record._fields["state"]._description_selection(self.env))[
                    record.state
                ],
                "product": product.display_name,
                "lot": lot,
                "days": (now - record.create_date).days,
            }
            for record, product, lot in subjects
        ]
        return sorted(rows, key=lambda row: -row["days"])[:WORKLIST_SIZE]
