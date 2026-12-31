from odoo import api, models
from odoo.exceptions import AccessError, UserError


class AeroAuditMixin(models.AbstractModel):
    """Makes a quality record trustworthy as evidence.

    Users cannot write ``state`` or a field of ``_workflow_fields``: only the workflow fills
    them in (in sudo). A record in one of ``_locked_states`` cannot be edited at all.
    """

    _name = "aero.audit.mixin"
    _description = "Audit-Protected Record"

    _initial_state = None
    _locked_states = ()
    _workflow_fields = frozenset()

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        # Checked on the result, because a status can also arrive as a context default.
        if not self.env.su and any(record.state != self._initial_state for record in records):
            self._raise_state_is_protected()
        return records

    def write(self, vals):
        if not self.env.su:
            # Chatter and activities stay available on locked records.
            fields_written = {f for f in vals if not f.startswith(("message_", "activity_"))}
            if "state" in fields_written:
                self._raise_state_is_protected()
            protected = fields_written & self._workflow_fields
            if protected:
                labels = sorted(self._fields[f]._description_string(self.env) for f in protected)
                raise AccessError(
                    self.env._(
                        "These fields are filled in by the workflow and cannot be changed by hand: %s",
                        ", ".join(labels),
                    )
                )
            locked = self.filtered(lambda record: record.state in self._locked_states)[:1]
            if fields_written and locked:
                states = dict(self._fields["state"]._description_selection(self.env))
                raise UserError(
                    self.env._(
                        "%(record)s cannot be changed in the status %(state)s.",
                        record=locked.display_name,
                        state=states[locked.state],
                    )
                )
        return super().write(vals)

    def _raise_state_is_protected(self):
        raise AccessError(self.env._("The status can only be changed with the workflow buttons."))
