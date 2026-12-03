"""Search of the fields of the readable models, for the agent's model discovery."""
from odoo import api, models

from ..engine.core.text import fold


class IrModel(models.Model):
    _inherit = 'ir.model'

    @api.model
    def miro_ai_search_fields(self, query):
        """Fields whose label or technical name holds every word of the query, case and accents ignored.

        Schema only, like fields_get: the models the user may read and, on them, the fields of the user's groups.
        A concept is often a field (the Drive folders of the settings), not a model: list_models finds it here.
        """
        words = fold(query or '').split()
        if not words:
            return []
        labels = {row['model']: row['display_name'] for row in self.get_available_models()}
        found = []
        for row in self.env['ir.model.fields'].sudo().search_read(
                [('model', 'in', list(labels))], ['model', 'name', 'field_description'], order='model, name'):
            field = self.env[row['model']]._fields.get(row['name'])
            text = fold(f"{row['name']} {row['field_description']}")
            if field and all(word in text for word in words) and (not field.groups or self.user_has_groups(field.groups)):
                found.append({'model': row['model'], 'model_label': labels[row['model']],
                              'field': row['name'], 'field_label': row['field_description']})
        return found
