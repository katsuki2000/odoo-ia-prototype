"""The connector against a real Odoo: each call opens its own cursor and Odoo applies the requester's rights.

The calls read committed data only (base records), since they do not share the transaction of the test.
"""
from odoo import SUPERUSER_ID
from odoo.tests import TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger

from ..engine.erp_data.connector.odoo_connector import OdooConnector, OdooConnectorError


@tagged('post_install', '-at_install')
class TestOdooConnector(TransactionCase):

    def setUp(self):
        super().setUp()
        self.connector = OdooConnector(db=self.env.cr.dbname)
        self.admin = self.env.ref('base.user_admin').id

    def test_a_user_reads_what_odoo_lets_them_read(self):
        rows = self.connector.search_read(self.admin, 'res.company', [], fields=['name'], limit=1)

        self.assertEqual(len(rows), 1)
        self.assertIn('name', rows[0])

    @mute_logger('odoo.addons.miro_ai.engine.erp_data.connector.odoo_connector')
    def test_odoo_refuses_a_model_the_requester_may_not_read(self):
        public = self.env.ref('base.public_user').id

        with self.assertRaises(OdooConnectorError):
            self.connector.search_read(public, 'ir.config_parameter', [], fields=['key'])

    def test_the_superuser_is_never_a_requester(self):
        with self.assertRaises(OdooConnectorError):
            self.connector.search_count(SUPERUSER_ID, 'res.company')

    def test_only_read_methods_are_allowed(self):
        with self.assertRaises(OdooConnectorError):
            self.connector._execute_kw(self.admin, 'res.company', 'write', [[1], {'name': 'x'}])

    def test_dates_come_back_in_their_json_form(self):
        [row] = self.connector.read(self.admin, 'res.users', [self.admin], fields=['create_date'])

        self.assertIsInstance(row['create_date'], str)

    def test_a_concept_held_by_a_field_is_found_through_the_field_label(self):
        found = self.connector.matching_fields(self.admin, 'Google Drive')

        self.assertIn(('miro.ai.settings', 'drive_folder_ids'), {(row['model'], row['field']) for row in found})

    def test_the_fields_of_a_model_the_user_may_not_read_are_not_listed(self):
        user = new_test_user(self.env, login='miro_fields_user')

        found = self.env['ir.model'].with_user(user).miro_ai_search_fields('Drive')

        self.assertFalse([row for row in found if row['model'] == 'miro.ai.settings'])
        self.assertEqual(self.env['ir.model'].with_user(user).miro_ai_search_fields('  '), [])

    def test_the_agent_of_an_administrator_never_reads_the_system_parameters(self):
        with self.assertRaises(OdooConnectorError):
            self.connector.search_read(self.admin, 'ir.config_parameter', [], fields=['value'])
        self.assertNotIn('ir.config_parameter', {row['model'] for row in self.connector.available_models(self.admin)})
