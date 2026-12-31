from odoo import api, models
from odoo.exceptions import AccessError, UserError


class AeroAuditMixin(models.AbstractModel):
    """Makes a quality record trustworthy as evidence.

    Users cannot write ``state`` directly, only the workflow buttons change it (in sudo),
    and a record in one of ``_closed_states`` can no longer be edited.
    """

    _name = "aero.audit.mixin"
    _description = "Audit-Protected Record"

    _closed_states = ()

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and any("state" in vals for vals in vals_list):
            self._raise_state_is_protected()
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su:
            # Chatter and activities stay available on closed records.
            fields_written = {f for f in vals if not f.startswith(("message_", "activity_"))}
            if "state" in fields_written:
                self._raise_state_is_protected()
            closed = self.filtered(lambda record: record.state in self._closed_states)
            if fields_written and closed:
                raise UserError(
                    self.env._("%s is closed and can no longer be changed.", closed[0].display_name)
                )
        return super().write(vals)

    def _raise_state_is_protected(self):
        raise AccessError(self.env._("The status can only be changed with the workflow buttons."))
