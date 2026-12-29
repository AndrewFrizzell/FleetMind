import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from werkzeug.security import generate_password_hash

import fleetmind_db
from web.app import app


class CompanyRouteTests(unittest.TestCase):
    password_hash = generate_password_hash("test", method="pbkdf2:sha256:1000")

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        database = patch.object(fleetmind_db, "DB_PATH", str(Path(directory.name) / "routes.db"))
        database.start()
        self.addCleanup(database.stop)
        config = patch.dict(app.config, TESTING=True)
        config.start()
        self.addCleanup(config.stop)
        self.client = app.test_client()
        self.conn = fleetmind_db.get_connection()
        self.addCleanup(self.conn.close)
        fleetmind_db.create_tables(self.conn)
        self.conn.executescript("""
            INSERT INTO Company (company_id, name, access_code, subscription_status)
            VALUES (11, 'North', 'N', 'trial'), (22, 'South', 'S', 'active');
            INSERT INTO Permission (permission_key, name)
            VALUES ('company.settings', 'Admin'), ('users.manage', 'Users');
        """)
        for user_id, role in enumerate(('equipment_manager', 'equipment_manager', 'foreman',
                                        'mechanic', 'operator', 'operator', 'equipment_manager'), 1):
            self.conn.execute("""
                INSERT INTO User (name, email, role, password_hash) VALUES (?, ?, ?, ?)
            """, (f'User {user_id}', f'{user_id}@test.invalid', role, self.password_hash))
        self.conn.executescript("""
            INSERT INTO CompanyUser (company_id, user_id, membership_status)
            VALUES (11, 1, 'approved'), (22, 2, 'approved'), (11, 3, 'approved'),
                   (11, 4, 'approved'), (11, 5, 'approved'), (11, 7, 'approved'), (22, 7, 'approved');
            INSERT INTO CompanyUserPermission (company_user_id, permission_id)
            VALUES (1, 1), (1, 2), (2, 1), (2, 2), (6, 2);
            INSERT INTO Job (company_id, name, foreman_id) VALUES (11, 'North job', 3), (22, 'South job', 2);
            INSERT INTO Machine (company_id, unit_number, type, department, meter_type, status, current_job_id)
            VALUES (11, 'N-101', 'Truck', 'North', 'hours', 'active', 1),
                   (22, 'S-202', 'Truck', 'South', 'hours', 'active', 2);
            INSERT INTO MasterChecklistItem (company_id, name) VALUES (11, 'Lights'), (22, 'Belts');
            INSERT INTO MachineChecklistItem (machine_id, master_item_id) VALUES (1, 1), (2, 2);
            INSERT INTO Inspections (machine_id, operator_id, status) VALUES (1, 5, 'closed'), (2, 2, 'closed');
            INSERT INTO WorkOrder (machine_id, created_by, notes) VALUES (1, 1, 'North repair'), (2, 2, 'South repair');
            INSERT INTO MaintenanceSchedule (machine_id, name, interval_type, interval_value)
            VALUES (1, 'North service', 'hours', 100), (2, 'South service', 'hours', 100);
            INSERT INTO Part (company_id, name) VALUES (11, 'North part'), (22, 'South part');
            INSERT INTO WorkOrderPart (work_order_id, description) VALUES (1, 'North item'), (2, 'South item');
        """)

    def login(self, user=1):
        response = self.client.post('/login', data={'email': f'{user}@test.invalid', 'password': 'test'})
        self.assertEqual(response.status_code, 302)
        return response.location

    def change(self, sql, args=()):
        self.conn.execute(sql, args)
        self.conn.commit()

    def test_account_and_company_selection(self):
        self.assertEqual(self.client.get('/').location, '/login')
        self.assertEqual(self.client.get('/login').status_code, 200)
        self.assertEqual(self.login(6), '/select-company')
        self.assertIn(b'Company access unavailable', self.client.get('/select-company').data)
        self.assertEqual(self.client.get('/dashboard').status_code, 403)
        with self.client.session_transaction() as session:
            self.assertEqual(session['user_id'], 6)
            self.assertNotIn('company_id', session)
        self.assertEqual(self.client.post('/select-company', data={'company_id': 11}).status_code, 403)
        self.assertEqual(self.login(7), '/select-company')
        page = self.client.get('/select-company')
        self.assertIn(b'North', page.data)
        self.assertIn(b'South', page.data)
        self.assertEqual(self.client.get('/machines').status_code, 403)
        self.assertEqual(self.client.post('/select-company', data={'company_id': 999}).status_code, 403)
        for selected, unit, other in ((11, b'N-101', b'S-202'), (22, b'S-202', b'N-101')):
            response = self.client.post('/select-company', data={'company_id': selected})
            self.assertEqual(response.location, '/dashboard')
            page = self.client.get('/machines')
            self.assertIn(unit, page.data)
            self.assertNotIn(other, page.data)
        self.assertEqual(self.login(), '/dashboard')
        self.assertEqual(self.client.post('/select-company', data={'company_id': 22}).status_code, 403)
        self.assertIn(b'N-101', self.client.get('/machines?company_id=22').data)
        self.assertEqual(self.client.post('/logout').location, '/login')
        self.assertEqual(self.client.get('/dashboard').location, '/login')

    def test_revocation_and_subscription(self):
        for change in ("UPDATE CompanyUser SET membership_status='pending' WHERE user_id=1",
                       "UPDATE CompanyUser SET membership_status='rejected' WHERE user_id=1",
                       "UPDATE CompanyUser SET active=0 WHERE user_id=1",
                       "UPDATE Company SET active=0 WHERE company_id=11",
                       "UPDATE Company SET subscription_status='past_due' WHERE company_id=11",
                       "UPDATE Company SET subscription_status='cancelled' WHERE company_id=11",
                       "UPDATE Company SET subscription_status='suspended' WHERE company_id=11"):
            with self.subTest(change=change):
                self.login()
                self.assertEqual(self.client.get('/machines').status_code, 200)
                self.change(change)
                self.assertEqual(self.client.post('/work-orders/1/comments/add', data={'comment': 'x'}).status_code, 403)
                self.assertEqual(self.client.get('/machines/1').status_code, 403)
                self.assertEqual(self.login(), '/select-company')
                self.assertEqual(self.client.post('/select-company', data={'company_id': 11}).status_code, 403)
                self.change("UPDATE CompanyUser SET membership_status='approved', active=1 WHERE user_id=1")
                self.change("UPDATE Company SET active=1, subscription_status='trial' WHERE company_id=11")
        self.assertFalse(self.conn.execute('SELECT 1 FROM WorkOrderComment').fetchone())
        self.login(7)
        self.client.post('/select-company', data={'company_id': 11})
        self.change("UPDATE CompanyUser SET active=0 WHERE company_id=11")
        self.assertEqual(self.client.get('/machines').status_code, 403)
        self.assertEqual(self.login(7), '/dashboard')
        self.assertIn(b'S-202', self.client.get('/machines').data)
        self.change("UPDATE User SET active=0 WHERE user_id=7")
        self.assertEqual(self.client.get('/machines').location, '/login')

    def test_session_cannot_select_a_foreign_company(self):
        self.login()
        with self.client.session_transaction() as session:
            session['company_id'] = 22
        self.assertEqual(self.client.get('/machines/2').status_code, 403)
        with self.client.session_transaction() as session:
            self.assertNotIn('company_id', session)
        self.assertEqual(self.client.get('/select-company').location, '/dashboard')
        self.change("UPDATE CompanyUser SET membership_status='pending' WHERE company_id=22")
        self.assertEqual(self.login(7), '/dashboard')
        self.assertEqual(self.client.post('/select-company', data={'company_id': 22}).status_code, 403)

    def test_role_and_permission_refresh(self):
        self.login(7)
        self.client.post('/select-company', data={'company_id': 11})
        self.assertEqual(self.client.get('/company-admin/').status_code, 403)
        self.assertEqual(self.client.get('/company-admin/users').status_code, 200)
        self.client.post('/select-company', data={'company_id': 22})
        self.assertEqual(self.client.get('/company-admin/users').status_code, 403)
        self.login()
        self.change("UPDATE Permission SET active=0 WHERE permission_key='users.manage'")
        self.assertEqual(self.client.get('/company-admin/users').status_code, 403)
        self.change("UPDATE User SET role='operator' WHERE user_id=1")
        self.assertEqual(self.client.get('/manager/parts').status_code, 403)
        self.assertEqual(self.client.post('/work-orders/1/status', data={'status': 'closed'}).status_code, 403)

    def test_every_protected_method_requires_access(self):
        for user in (None, 6):
            if user:
                self.login(user)
            for rule in app.url_map.iter_rules():
                if rule.endpoint.startswith('auth.') or rule.endpoint == 'static':
                    continue
                path = rule.build({key: 1 for key in rule.arguments})[1]
                for method in rule.methods & {'GET', 'POST'}:
                    with self.subTest(path=path, method=method, user=user):
                        result = self.client.open(path, method=method)
                        self.assertEqual(result.status_code, 403 if user else 302)
                        if not user:
                            self.assertEqual(result.location, '/login')

    def test_all_pages(self):
        self.login()
        for rule in app.url_map.iter_rules():
            if 'GET' not in rule.methods or rule.endpoint == 'static' or rule.endpoint.startswith('auth.'):
                continue
            path = rule.build({key: 1 for key in rule.arguments})[1]
            with self.subTest(path=path):
                self.login(3 if path == '/foreman/jobs/add' else 1)
                result = self.client.get(path)
                self.assertEqual(result.status_code, 200)
                self.assertNotIn(b'S-202', result.data)
                self.assertNotIn(b'South', result.data)
        for user in (3, 4, 5):
            self.login(user)
            self.assertEqual(self.client.get('/dashboard').status_code, 200)

    def test_direct_foreign_urls(self):
        for user, other in ((1, 2), (2, 1)):
            self.login(user)
            for rule in app.url_map.iter_rules():
                if rule.arguments and rule.endpoint != 'static' and 'GET' in rule.methods:
                    path = rule.build({key: other for key in rule.arguments})[1]
                    with self.subTest(user=user, path=path):
                        self.assertEqual(self.client.get(path).status_code, 404)
            self.assertEqual(self.client.get(f'/manager/parts/add?work_order_part_id={other}').status_code, 404)

    def test_foreign_writes_and_mixed_forms(self):
        before = list(self.conn.iterdump())
        for user, own, other in ((1, 1, 2), (2, 2, 1)):
            self.login(user)
            for path, data in (
                (f'/manager/machines/{other}/checklist/add', {'new_item_name': 'X'}),
                (f'/manager/machines/{own}/checklist/add', {'master_item_ids': [own, other]}),
                ('/manager/machine-checklist/remove', {'machine_id': own, 'machine_checklist_item_id': other}),
                (f'/machines/{other}/maintenance/add', {'name': 'X', 'interval_type': 'days', 'interval_value': 2}),
                (f'/machines/{other}/inspect', {'opening_meter': 200}),
                (f'/machines/{own}/inspect', {'opening_meter': 200, 'job_id': other}),
                (f'/work-orders/{other}/assign-mechanic', {'mechanic_id': 4}),
                (f'/work-orders/{own}/assign-mechanic', {'mechanic_id': other}),
                (f'/work-orders/{other}/comments/add', {'comment': 'X'}),
                (f'/work-orders/{other}/status', {'status': 'repair_complete'}),
                (f'/work-orders/{other}/parts/add', {'description': 'X'}),
                (f'/work-orders/{other}/parts/{own}/status', {'status': 'installed'}),
                (f'/work-orders/{own}/parts/{other}/status', {'status': 'installed'}),
                (f'/part-requests/{other}', {'description': 'X'}),
                ('/manager/parts/add', {'machine_ids': [own, other], 'name': 'X'}),
                ('/manager/parts/add', {'work_order_part_id': other, 'name': 'X'}),
                (f'/part-request/{other}/link-catalog', {'catalog_part_id': own}),
                (f'/part-request/{own}/link-catalog', {'catalog_part_id': other}),
                (f'/maintenance/{other}/create-work-order', {})
            ):
                with self.subTest(user=user, path=path):
                    data['company_id'] = other * 11
                    self.assertEqual(self.client.post(path, data=data).status_code, 404)
                    self.assertEqual(before, list(self.conn.iterdump()))

        self.login(3)
        for path, data in (
            ('/jobs/2/assign-machine', {'machine_ids': [1]}),
            ('/jobs/1/assign-machine', {'machine_ids': [1, 2]}),
            ('/jobs/2/remove-machine', {'machine_id': 1}),
            ('/jobs/1/remove-machine', {'machine_id': 2}),
            ('/jobs/2/comments/add', {'comment': 'X'})
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.post(path, data=data).status_code, 404)
                self.assertEqual(before, list(self.conn.iterdump()))

    def test_local_post_workflows(self):
        self.login()
        calls = [
            ('/manager/machines/add', {'unit_number': 'X', 'type': 'Truck', 'department': 'Fleet'}),
            ('/manager/machines/1/checklist/add', {'new_item_name': 'Horn'}),
            ('/manager/machine-checklist/remove', {'machine_id': 1, 'machine_checklist_item_id': 1}),
            ('/machines/1/maintenance/add', {'name': 'Oil', 'interval_type': 'days', 'interval_value': 20}),
            ('/maintenance/1/create-work-order', {}),
            ('/work-orders/1/assign-mechanic', {'mechanic_id': 4}),
            ('/work-orders/1/comments/add', {'comment': 'Ready'}),
            ('/work-orders/1/parts/add', {'description': 'Gasket'}),
            ('/work-orders/1/parts/1/status', {'status': 'ordered'}),
            ('/part-requests/1', {'description': 'New belt'}),
            ('/manager/parts/add', {'name': 'Bolt', 'machine_ids': [1], 'work_order_part_id': 1}),
            ('/part-request/1/link-catalog', {'catalog_part_id': 1}),
            ('/work-orders/1/status', {'status': 'repair_complete'}),
            ('/work-orders/3/status', {'status': 'repair_complete'})
        ]
        self.assertEqual(self.client.get('/manager/parts/add?work_order_part_id=1').status_code, 200)
        with self.client.get('/static/style.css') as response:
            self.assertEqual(response.status_code, 200)
        for path, data in calls:
            self.check_write(path, data)
        self.assertEqual(self.conn.execute("SELECT company_id FROM Machine WHERE unit_number='X'").fetchone()[0], 11)
        self.assertEqual(self.conn.execute("SELECT company_id FROM Part WHERE name='Bolt'").fetchone()[0], 11)
        self.login(3)
        self.check_write('/foreman/jobs/add', {'name': 'New job'})
        self.check_write('/jobs/1/remove-machine', {'machine_id': 1})
        self.check_write('/jobs/1/assign-machine', {'machine_ids': [1]})
        self.check_write('/jobs/1/comments/add', {'comment': 'Done'})
        self.login(5)
        self.check_write('/machines/1/inspect', {'job_id': 1, 'opening_meter': 10, 'item_3': 'pass'})
        self.check_write('/machines/1/inspect', {'inspection_action': 'close', 'current_meter': 15, 'item_3': 'pass'})
        self.assertFalse(self.conn.execute('PRAGMA foreign_key_check').fetchall())
        self.assertEqual(self.conn.execute('PRAGMA integrity_check').fetchone()[0], 'ok')

    def check_write(self, path, data):
        with self.subTest(path=path):
            before = list(self.conn.iterdump())
            response = self.client.post(path, data={**data, 'company_id': 22})
            self.assertEqual(response.status_code, 302)
            self.assertNotEqual(before, list(self.conn.iterdump()), path)
            with self.client.session_transaction() as session:
                self.assertEqual(session['company_id'], 11)


if __name__ == '__main__':
    unittest.main()
