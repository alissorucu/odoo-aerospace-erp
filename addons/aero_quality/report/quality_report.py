from odoo import fields, models
from odoo.tools import SQL

from ..models.product_template import PART_CLASSES


class AeroQualityReport(models.Model):
    _name = "aero.quality.report"
    _description = "Quality Analysis"
    _auto = False
    _order = "inspection_date desc"
    _depends = {
        "aero.inspection": [
            "company_id", "inspection_date", "inspection_type", "partner_id", "product_id", "state",
        ],
        "product.product": ["product_tmpl_id"],
        "product.template": ["aero_part_class", "categ_id"],
    }

    inspection_date = fields.Datetime(readonly=True)
    inspection_type = fields.Selection(
        [
            ("incoming", "Incoming"),
            ("final", "Final Acceptance"),
            ("return", "Customer Return"),
        ],
        string="Type",
        readonly=True,
    )
    partner_id = fields.Many2one("res.partner", string="Supplier", readonly=True)
    product_id = fields.Many2one("product.product", readonly=True)
    categ_id = fields.Many2one("product.category", string="Product Category", readonly=True)
    company_id = fields.Many2one("res.company", readonly=True)
    part_class = fields.Selection(PART_CLASSES, readonly=True)
    lot_count = fields.Integer(string="Inspected Lots", readonly=True)
    rejected_count = fields.Integer(string="Rejected Lots", readonly=True)
    # Each row is 0 or 100, so the average of any group is its rejection rate.
    reject_rate = fields.Float(string="Rejection Rate (%)", readonly=True, aggregator="avg")

    @property
    def _table_query(self):
        return SQL(
            """
            SELECT i.id,
                   i.inspection_date,
                   i.inspection_type,
                   i.partner_id,
                   i.product_id,
                   t.categ_id,
                   i.company_id,
                   t.aero_part_class AS part_class,
                   1 AS lot_count,
                   CASE WHEN i.state = 'failed' THEN 1 ELSE 0 END AS rejected_count,
                   CASE WHEN i.state = 'failed' THEN 100.0 ELSE 0.0 END AS reject_rate
              FROM aero_inspection i
              JOIN product_product p ON p.id = i.product_id
              JOIN product_template t ON t.id = p.product_tmpl_id
             WHERE i.state IN ('passed', 'failed')
            """
        )
