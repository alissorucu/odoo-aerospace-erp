from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """The inspection sequence now also numbers final acceptances.

    Documents already issued keep their reference, only the next ones use the new prefix.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    sequence = env.ref("aero_quality.seq_inspection", raise_if_not_found=False)
    if sequence and sequence.prefix == "GKK/%(year)s/":
        sequence.write({"prefix": "QC/%(year)s/", "name": "Quality Inspection"})
