import re
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from werkzeug.security import generate_password_hash

import fleetmind_db
from seed import USERS, seed_permissions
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

        seed_permissions(self.conn.cursor())
        for membership, demo in ((1, 0), (2, 0), (3, 3), (4, 2), (5, 1)):
            keys = USERS[demo].get('permissions')
            if keys is None:
                keys = [row[0] for row in self.conn.execute('SELECT permission_key FROM Permission')]
            self.grant(membership, *keys)
        for membership in (1, 2):
            self.grant(membership, 'jobs.edit')
        for membership in (6, 7):
            self.grant(membership, 'machines.view')

    def grant(self, membership, *keys):
        self.conn.executemany("""
            INSERT OR IGNORE INTO CompanyUserPermission (company_user_id, permission_id)
            SELECT ?, permission_id FROM Permission WHERE permission_key = ?
        """, [(membership, key) for key in keys])
        self.conn.commit()

    def login(self, user=1):
        response = self.client.post('/login', data={'email': f'{user}@test.invalid', 'password': 'test'})
        self.assertEqual(response.status_code, 302)
        return response.location

    def management_token(self, path):
        page = self.client.get(path)
        self.assertEqual(page.status_code, 200)
        return re.search(rb'name="csrf_token" value="([^"]+)"', page.data)[1].decode()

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

    def test_company_admin_counts_follow_selected_membership(self):
        self.change("UPDATE CompanyUser SET active=0 WHERE company_id=11 AND user_id=4")
        self.change("UPDATE User SET active=0 WHERE user_id=5")
        self.change("""
            INSERT INTO CompanyUser (company_id, user_id, membership_status)
            VALUES (11, 2, 'pending'), (11, 6, 'rejected')
        """)
        self.grant(6, 'company.settings')
        self.grant(7, 'company.settings', 'users.manage')
        self.login(7)
        for selected, other, name, status, counts in (
            (11, 22, 'North', 'Trial', (5, 3, 2, 1)),
            (22, 11, 'South', 'Active', (2, 2, 0, 0))
        ):
            with self.subTest(company=selected):
                self.client.post('/select-company', data={'company_id': selected})
                page = self.client.get(f'/company-admin/?company_id={other}')
                self.assertEqual(page.status_code, 200)
                html = page.get_data(as_text=True)
                self.assertIn(f'<h1>{name}</h1>', html)
                self.assertIn(f'<strong>Subscription:</strong> {status}', html)
                self.assertIn('href="/company-admin/users"', html)
                cards = re.findall(r'<h3>([^<]+)</h3>\s*<p>(\d+)</p>', html)
                self.assertEqual(dict(cards), dict(zip(
                    ('Total Members', 'Active Members', 'Disabled Members', 'Pending Requests'),
                    map(str, counts)
                )))
                users = self.client.get(f'/company-admin/users?company_id={other}')
                self.assertEqual(users.status_code, 200)
                self.assertEqual(users.data.count(b'<td>Yes</td>'), counts[1])
                self.assertEqual(b'1@test.invalid' in users.data, selected == 11)

    def test_admin_navigation_and_counts_require_separate_grants(self):
        self.login(7)
        self.client.post('/select-company', data={'company_id': 11})
        nav = self.client.get('/dashboard').data
        self.assertIn(b'href="/company-admin/users"', nav)
        self.assertNotIn(b'href="/company-admin/"', nav)
        self.assertEqual(self.client.get('/company-admin/').status_code, 403)
        self.grant(6, 'company.settings')
        self.assertIn(b'View Company Users', self.client.get('/company-admin/').data)
        self.change("""
            DELETE FROM CompanyUserPermission WHERE company_user_id=6 AND permission_id IN
                (SELECT permission_id FROM Permission WHERE permission_key='users.manage')
        """)
        with patch('routes.company_admin.get_company_member_counts') as counts:
            page = self.client.get('/company-admin/')
            counts.assert_not_called()
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'href="/company-admin/"', page.data)
        self.assertIn(b'<h1>North</h1>', page.data)
        self.assertNotIn(b'summary-grid', page.data)
        self.assertNotIn(b'/company-admin/users', page.data)
        self.assertEqual(self.client.get('/company-admin/users').status_code, 403)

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
        self.assertEqual(self.client.get('/manager/parts').status_code, 200)
        self.change("UPDATE Permission SET active=0 WHERE permission_key IN ('parts.view','work_orders.close')")
        self.assertEqual(self.client.get('/manager/parts').status_code, 403)
        self.assertEqual(self.client.post('/work-orders/1/status', data={'status': 'closed', 'csrf_token': self.management_token('/manager/machines/add')}).status_code, 403)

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
                    if path.startswith(('/manager/machine', '/manager/parts', '/part-', '/maintenance/', '/work-orders/')) or path.endswith('/maintenance/add'):
                        data['csrf_token'] = self.management_token('/manager/machines/add')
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
                data['csrf_token'] = self.management_token('/jobs/1')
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
            ('/part-request/1/link-catalog', {'catalog_part_id': 3}),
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
        self.check_write('/machines/1/inspect', {'job_id': 1, 'opening_meter': 10, 'last_inspection_id': 1, 'item_3': 'pass'})
        inspection_id = self.conn.execute("SELECT inspection_id FROM Inspections WHERE machine_id=1 AND status='open'").fetchone()[0]
        self.check_write('/machines/1/inspect', {'inspection_action': 'close', 'inspection_id': inspection_id,
                                                  'current_meter': 15, 'item_3': 'pass'})
        self.assertFalse(self.conn.execute('PRAGMA foreign_key_check').fetchall())
        self.assertEqual(self.conn.execute('PRAGMA integrity_check').fetchone()[0], 'ok')

    def check_write(self, path, data):
        with self.subTest(path=path):
            before = list(self.conn.iterdump())
            if path.startswith(('/manager/machine', '/manager/parts', '/part-', '/maintenance/')) or path.endswith('/maintenance/add'):
                data['csrf_token'] = self.management_token('/manager/machines/add')
            if path.startswith('/work-orders/'):
                if path.endswith('/status') or '/parts/' in path:
                    data['csrf_token'] = self.management_token('/work-orders/1')
            elif path.startswith(('/jobs/', '/foreman/jobs/')):
                data['csrf_token'] = self.management_token('/jobs/1')
            response = self.client.post(path, data={**data, 'company_id': 22})
            self.assertEqual(response.status_code, 302)
            self.assertNotEqual(before, list(self.conn.iterdump()), path)
            with self.client.session_transaction() as session:
                self.assertEqual(session['company_id'], 11)


    def test_no_grants_deny_every_operational_route(self):
        self.login()
        self.change('DELETE FROM CompanyUserPermission WHERE company_user_id=1')
        before = list(self.conn.iterdump())
        for rule in app.url_map.iter_rules():
            if rule.endpoint.startswith('auth.') or rule.endpoint in ('static', 'dashboard.dashboard'):
                continue
            path = rule.build({key: 1 for key in rule.arguments})[1]
            for method in rule.methods & {'GET', 'POST'}:
                with self.subTest(path=path, method=method):
                    self.assertEqual(self.client.open(path, method=method).status_code, 403)
        page = self.client.get('/dashboard')
        self.assertEqual(page.status_code, 200)
        for content in (b'Work Order Summary', b'Mechanics', b'/machines', b'/company-admin/',
                        b'/manager/', b'/inspections', b'/foreman/'):
            self.assertNotIn(content, page.data)
        self.assertEqual(before, list(self.conn.iterdump()))

    def test_same_labels_and_live_grants(self):
        self.change("UPDATE CompanyUser SET display_role='Supervisor' WHERE company_id=11")
        self.login()
        self.assertIn(b'/manager/machines/add', self.client.get('/machines').data)
        self.login(7)  # Same company, account role and display label, different grants.
        self.client.post('/select-company', data={'company_id': 11})
        path = '/manager/machines/add'
        self.assertNotIn(path.encode(), self.client.get('/machines').data)
        self.assertEqual(self.client.get(path).status_code, 403)
        self.assertEqual(self.client.post(path, data={'unit_number': 'NEW'}).status_code, 403)
        self.grant(6, 'machines.create')
        self.assertEqual(self.client.get(path).status_code, 200)
        self.client.post('/select-company', data={'company_id': 22})
        self.assertEqual(self.client.get(path).status_code, 403)
        self.client.post('/select-company', data={'company_id': 11})
        self.change("""
            DELETE FROM CompanyUserPermission WHERE company_user_id=6 AND permission_id IN
            (SELECT permission_id FROM Permission WHERE permission_key='machines.create')
        """)
        self.assertEqual(self.client.get(path).status_code, 403)
        self.assertNotIn(path.encode(), self.client.get('/machines').data)
        self.assertEqual(self.client.post(path, data={'unit_number': 'NEW'}).status_code, 403)

    def test_maintenance_rollout_preserves_history(self):
        from migrate_maintenance import migrate

        self.conn.executescript("""
            DROP INDEX one_active_maintenance_order;
            ALTER TABLE PartMachineCompatibility DROP COLUMN enabled;
            INSERT INTO PartMachineCompatibility(part_id,machine_id) VALUES(1,1);
            DELETE FROM Permission WHERE permission_key='maintenance.edit';
        """)
        grants = list(self.conn.execute('SELECT * FROM CompanyUserPermission'))
        original = tuple(self.conn.execute('SELECT * FROM PartMachineCompatibility').fetchone())
        migrate(fleetmind_db.DB_PATH)
        self.assertEqual(tuple(self.conn.execute('SELECT * FROM PartMachineCompatibility').fetchone()), original + (1,))
        self.assertEqual(grants, list(self.conn.execute('SELECT * FROM CompanyUserPermission')))
        self.assertTrue(self.conn.execute("SELECT active FROM Permission WHERE permission_key='maintenance.edit'").fetchone()[0])
        before = list(self.conn.iterdump())
        migrate(fleetmind_db.DB_PATH)
        self.assertEqual(before, list(self.conn.iterdump()))
        self.conn.executescript("""
            DROP INDEX one_active_maintenance_order;
            INSERT INTO WorkOrder(machine_id,created_by,work_order_type,maintenance_id)
            VALUES(1,1,'maintenance',1),(1,1,'maintenance',1);
        """)
        before = list(self.conn.iterdump())
        with self.assertRaises(sqlite3.IntegrityError):
            migrate(fleetmind_db.DB_PATH)
        self.assertEqual(before, list(self.conn.iterdump()))

    def test_concurrent_schedule_generation(self):
        from logic_mods.maintenance import create_maintenance_work_order

        ready = Barrier(2)

        def generate(_):
            with closing(fleetmind_db.get_connection()) as conn:
                ready.wait(timeout=5)
                return create_maintenance_work_order(conn, 1, 1, company_id=11)

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(list(pool.map(generate, range(2))), [3, 3])
        self.assertEqual(self.conn.execute('SELECT count(*) FROM WorkOrder WHERE maintenance_id=1').fetchone()[0], 1)
        with self.assertRaises(sqlite3.IntegrityError), self.conn:
            self.conn.execute("""
                INSERT INTO WorkOrder(machine_id,created_by,work_order_type,maintenance_id)
                VALUES(1,1,'maintenance',1)
            """)
        self.change("UPDATE MaintenanceSchedule SET open_work_order_id=NULL WHERE maintenance_id=1")
        with self.assertRaises(ValueError):
            create_maintenance_work_order(self.conn, 1, 1, company_id=11)

    def test_catalog_and_schedule_write_rollback(self):
        self.login()
        token = self.management_token('/manager/parts/add')
        self.conn.executescript("""
            CREATE TRIGGER reject_link BEFORE INSERT ON PartMachineCompatibility
            BEGIN SELECT RAISE(ABORT,'link failed'); END;
            CREATE TRIGGER reject_order_link BEFORE UPDATE ON MaintenanceSchedule
            BEGIN SELECT RAISE(ABORT,'order link failed'); END;
        """)
        before = list(self.conn.iterdump())
        for path in ('/manager/parts/add', '/manager/parts/1/edit', '/maintenance/1/create-work-order'):
            response = self.client.post(path, data=dict(csrf_token=token, machine_ids=[1], name='Changed'))
            self.assertIn(response.status_code, (200, 302))
            self.assertEqual(before, list(self.conn.iterdump()))

    def test_parts_progression_and_terminal_history(self):
        self.login()
        token = self.management_token('/work-orders/1')
        add = '/work-orders/1/parts/add'
        status = '/work-orders/1/parts/3/status'
        form = dict(description='Seal', csrf_token=token, quantity='1.25')
        before = list(self.conn.iterdump())
        for amount in ('', 'nan', 'inf', '-1', '0', 'xx'):
            self.client.post(add, data=dict(form, quantity=amount))
        self.client.post(add, data=dict(form, status='ordered'))
        self.assertEqual(before, list(self.conn.iterdump()))
        self.client.post(add, data=form)
        for value, expected in [('received','needed'), ('ordered','ordered'), ('needed','ordered'),
                                ('ordered','ordered'), ('received','received'), ('installed','installed'),
                                ('needed','installed')]:
            self.client.post(status, data=dict(csrf_token=token, status=value))
            row = self.conn.execute('SELECT quantity,status FROM WorkOrderPart WHERE work_order_part_id=3').fetchone()
            self.assertEqual(tuple(row), (1.25, expected))
        self.assertEqual(self.conn.execute("""
            SELECT count(*) FROM WorkOrderEvents WHERE event_type='part_status_updated'
        """).fetchone()[0], 3)
        self.client.post('/work-orders/1/status', data=dict(csrf_token=token, status='repair_complete'))
        before = list(self.conn.iterdump())
        self.client.post(add, data=form)
        self.client.post('/work-orders/1/parts/1/status', data=dict(csrf_token=token, status='ordered'))
        self.client.post('/part-requests/1', data=form)
        self.assertEqual(before, list(self.conn.iterdump()))

    def test_catalog_search_edit_and_retirement(self):
        self.login()
        token = self.management_token('/manager/parts/add')
        form = dict(csrf_token=token, name='Bearing', part_number='AX', manufacturer='Acme',
                    default_cost='0.00', machine_ids=[1])
        path = '/manager/parts/add'
        before = list(self.conn.iterdump())
        for cost in ('-1', 'inf', 'nan', '1.222', 'bad'):
            self.client.post(path, data=dict(form, default_cost=cost))
        self.assertEqual(before, list(self.conn.iterdump()))
        self.client.post(path, data=form)
        for query in ('ax', 'bearing', 'acme'):
            page = self.client.get('/manager/parts?q=' + query).data
            self.assertIn(b'Bearing', page)
            self.assertIn(b'$0.00', page)
            self.assertIn(b'N-101', page)
            self.assertNotIn(b'North part', page)
        link = '/part-request/1/link-catalog'
        self.assertEqual(self.client.post(link, data=dict(csrf_token=token, catalog_part_id=1)).status_code, 404)
        self.client.post(link, data=dict(csrf_token=token, catalog_part_id=3))
        request = self.conn.execute('SELECT * FROM WorkOrderPart WHERE work_order_part_id=1').fetchone()
        self.assertEqual((request['part_id'], request['description']), (3, 'North item'))
        edit = '/manager/parts/3/edit'
        self.assertIn(b'checked', self.client.get(edit).data)
        self.client.post(edit, data=dict(form, name='Renamed', machine_ids=[]))
        self.assertNotIn(b'N-101', self.client.get('/manager/parts?q=renamed').data)
        self.client.post(edit, data=form)
        self.assertIn(b'N-101', self.client.get('/manager/parts?q=bearing').data)
        self.client.post(edit, data=dict(csrf_token=token, action='deactivate'))
        self.assertNotIn(b'Bearing', self.client.get('/manager/parts').data)
        self.assertIn(b'North item', self.client.get('/manager/parts/3').data)
        self.assertEqual(self.conn.execute('SELECT * FROM WorkOrderPart WHERE work_order_part_id=1').fetchone(), request)

    def test_service_calendar_and_meter_boundaries(self):
        from datetime import date, timedelta

        self.login()
        self.change("UPDATE Machine SET current_meter_reading=100 WHERE machine_id=1")
        path = '/machines/1/maintenance/add'
        token = self.management_token(path)
        form = dict(csrf_token=token, name='Oil', interval_type='hours', interval_value='10')
        before = list(self.conn.iterdump())
        for bad in (dict(interval_type='miles'), dict(interval_type='weeks'), dict(start_meter='-1'),
                    dict(start_meter='101'), dict(interval_type='days', interval_value='1.5'),
                    dict(interval_type='days', start_date='2026-02-29'), dict(interval_value=0),
                    dict(interval_value='inf'), dict(interval_value='NaN'), dict(interval_value=-10)):
            self.client.post(path, data=dict(form, **bad))
        self.assertEqual(before, list(self.conn.iterdump()))
        self.client.post(path, data=form)
        self.client.post(path, data=dict(form, name='Calendar', interval_type='days',
                                         start_date=(date.today()-timedelta(days=10)).isoformat()))
        for url in ('/manager/maintenance', '/machines/1'):
            page = self.client.get(url).data
            self.assertIn(b'Upcoming in 10.0 hours', page)
            self.assertIn(date.today().isoformat().encode(), page)
            self.assertIn(b'    Due', page)
        self.change("UPDATE Machine SET current_meter_reading=110.5 WHERE machine_id=1")
        self.assertIn(b'Overdue by 0.5 hours', self.client.get('/manager/maintenance').data)
        self.change("UPDATE MaintenanceSchedule SET next_due_date=date('now','localtime','-2 days') WHERE name='Calendar'")
        self.assertIn(b'Overdue by 2.0 days', self.client.get('/machines/1').data)

    def test_mileage_completion_and_schedule_history(self):
        self.login()
        self.grant(1, 'maintenance.edit')
        self.change("UPDATE Machine SET meter_type='miles',current_meter_reading=101.5 WHERE machine_id=1")
        path = '/machines/1/maintenance/add'
        token = self.management_token(path)
        self.client.post(path, data=dict(csrf_token=token, name='Tires', interval_type='miles', interval_value=1000))
        edit = '/maintenance/3/edit'
        order = '/maintenance/3/create-work-order'
        self.assertIn(edit.encode(), self.client.get('/manager/maintenance').data)
        form = dict(csrf_token=token, name='Rotate', interval_value='1500')
        self.client.post(order, data=form)
        before = list(self.conn.iterdump())
        self.client.post(order, data=form)
        self.client.post(edit, data=form)
        self.client.post(edit, data=dict(form, action='deactivate'))
        self.assertEqual(before, list(self.conn.iterdump()))
        self.change("UPDATE Machine SET current_meter_reading=123.25 WHERE machine_id=1")
        self.client.post('/work-orders/3/status', data=dict(csrf_token=token, status='repair_complete'))
        def schedule():
            return tuple(self.conn.execute("""
                SELECT last_completed_meter,next_due_meter,enabled FROM MaintenanceSchedule WHERE maintenance_id=3
            """).fetchone())
        self.assertEqual(schedule(), (123.25, 1123.25, 1))
        self.client.post(edit, data=form)
        self.assertEqual(schedule(), (123.25, 1623.25, 1))
        self.client.post(edit, data=dict(form, action='deactivate'))
        self.client.post(order, data=form)
        self.assertEqual(schedule(), (123.25, 1623.25, 0))
        self.assertIn(b'Tires completed at 123.25 miles', self.client.get('/work-orders/3').data)
        self.assertEqual(self.conn.execute('SELECT count(*) FROM WorkOrder WHERE maintenance_id=3').fetchone()[0], 1)

    def test_parts_and_service_scope_csrf_and_revocation(self):
        self.login()
        self.grant(1, 'maintenance.edit')
        token = self.management_token('/manager/maintenance')
        before = list(self.conn.iterdump())
        for path in ('/manager/parts/add', '/manager/parts/1/edit', '/part-requests/1',
                     '/part-request/1/link-catalog','/maintenance/1/create-work-order','/maintenance/1/edit',
                     '/work-orders/1/parts/add','/work-orders/1/parts/1/status','/work-orders/1/status'):
            self.assertEqual(self.client.post(path, data=dict(csrf_token='bad')).status_code, 400)
        form = dict(csrf_token=token, name='Wrong', action='deactivate')
        for path in ('/manager/parts/2/edit','/maintenance/2/edit'):
            self.assertEqual(self.client.post(path, data=form).status_code, 404)
        self.assertEqual(before, list(self.conn.iterdump()))
        self.change("UPDATE Permission SET active=0 WHERE permission_key IN ('maintenance.edit','parts.edit')")
        for path in ('/manager/parts/1/edit','/maintenance/1/edit'):
            self.assertEqual(self.client.post(path, data=form).status_code, 403)

    def test_work_order_actions_are_independent(self):
        self.login(5)
        actions = {
            'work_orders.comment': ('comments/add', {'comment': 'Test'}, b'Add Comment'),
            'work_orders.assign': ('assign-mechanic', {'mechanic_id': 4}, b'Assign Mechanic'),
            'work_orders.change_status': ('status', {'status': 'in_progress'}, b'value="in_progress"'),
            'work_orders.close': ('status', {'status': 'closed'}, b'value="closed"')
        }
        for key in actions:
            self.change('DELETE FROM CompanyUserPermission WHERE company_user_id=5')
            self.grant(5, 'work_orders.view', key)
            if key == 'work_orders.change_status':
                self.grant(5, 'work_orders.receive')
                self.change('UPDATE WorkOrder SET assigned_to=5 WHERE work_order_id=1')
            elif key == 'work_orders.close':
                self.change("UPDATE WorkOrder SET status='repair_complete' WHERE work_order_id=1")
            page = self.client.get('/work-orders/1').data
            before = list(self.conn.iterdump())
            for other, (suffix, data, label) in actions.items():
                if key != other:
                    with self.subTest(granted=key, denied=other):
                        self.assertNotIn(label, page)
                        if suffix == 'status' and key in ('work_orders.change_status','work_orders.close'):
                            data['csrf_token'] = self.management_token('/work-orders/1')
                        response = self.client.post('/work-orders/1/' + suffix, data=data)
                        self.assertEqual(response.status_code, 403)
                        self.assertEqual(before, list(self.conn.iterdump()))
            suffix, data, label = actions[key]
            self.assertIn(label, page)
            self.check_write('/work-orders/1/' + suffix, data)

    def test_assignment_eligibility_uses_current_company_grants(self):
        self.login()
        self.change("UPDATE CompanyUser SET display_role='Mechanic' WHERE company_user_id=5")
        self.grant(3, 'work_orders.receive')
        path = '/work-orders/1/assign-mechanic'
        page = self.client.get('/work-orders/1').data
        self.assertIn(b'User 3', page)
        self.assertNotIn(b'User 5', page)
        self.check_write(path, {'mechanic_id': 3})
        self.assertEqual(self.client.post(path, data={'mechanic_id': 5}).status_code, 404)
        self.change("UPDATE CompanyUser SET active=0 WHERE company_user_id=3")
        page = self.client.get('/work-orders/1').data
        self.assertIn(b'Assigned to:</strong> User 3', page)
        selector = page.split(b'<select name="mechanic_id">')[1].split(b'</select>')[0]
        self.assertNotIn(b'User 3', selector)
        self.assertEqual(self.client.post(path, data={'mechanic_id': 3}).status_code, 404)
        self.change("UPDATE Permission SET active=0 WHERE permission_key='work_orders.receive'")
        self.assertEqual(self.client.post(path, data={'mechanic_id': 4}).status_code, 404)

    def test_inspection_ownership_and_automatic_order(self):
        self.login(5)
        self.change("INSERT INTO Inspections (machine_id, operator_id, status) VALUES (1, 1, 'closed')")
        self.assertEqual(self.client.get('/inspections/1').status_code, 200)
        self.assertEqual(self.client.get('/inspections/3').status_code, 403)
        self.assertNotIn(b'/inspections/3', self.client.get('/inspections').data)
        self.assertNotIn(b'Recent Inspections', self.client.get('/machines/1').data)
        self.assertEqual(self.client.post('/maintenance/1/create-work-order').status_code, 403)
        self.check_write('/machines/1/inspect', {'opening_meter': 10, 'last_inspection_id': 3, 'item_1': 'fail'})
        self.assertEqual(self.conn.execute("""
            SELECT count(*) FROM WorkOrder WHERE created_by=5 AND work_order_type='repair'
        """).fetchone()[0], 1)
        self.change("UPDATE Permission SET active=0 WHERE permission_key='inspections.edit_open'")
        before = list(self.conn.iterdump())
        self.assertNotIn(b'/machines/1/inspect', self.client.get('/machines/1').data)
        self.assertEqual(self.client.get('/machines/1/inspect').status_code, 403)
        self.assertEqual(self.client.post('/machines/1/inspect', data={'current_meter': 17}).status_code, 403)
        self.assertEqual(before, list(self.conn.iterdump()))

    def test_partial_grants_hide_related_data_and_deny_writes(self):
        self.login(7)
        self.client.post('/select-company', data={'company_id': 11})
        page = self.client.get('/machines/1').data
        for hidden in (b'North job', b'North service', b'Open Work Orders', b'checklist', b'/inspect'):
            self.assertNotIn(hidden, page)
        self.grant(6, 'work_orders.view', 'parts.view', 'parts.add', 'parts.edit', 'jobs.view', 'maintenance.view')
        self.assertNotIn(b'Add Part', self.client.get('/work-orders/1').data)
        self.assertNotIn(b'Create Work Order', self.client.get('/manager/maintenance').data)
        self.assertNotIn(b'/assign-machine', self.client.get('/jobs/1').data)
        before = list(self.conn.iterdump())
        for path, data in (
            ('/work-orders/1/parts/add', {'description': 'test'}),
            ('/work-orders/1/parts/1/status', {'status': 'installed'}),
            ('/part-requests/1', {'description': 'Test', 'status': 'ordered'}),
            ('/manager/parts/add', {'name': 'test'}),
            ('/manager/machines/1/checklist/add', {'new_item_name': 'test'}),
            ('/maintenance/1/create-work-order', {}),
            ('/jobs/1/assign-machine', {'machine_ids': [1]}),
            ('/jobs/1/comments/add', {'comment': 'test'})
        ):
            if path == '/part-requests/1':
                data['csrf_token'] = self.management_token(path)
            self.assertEqual(self.client.post(path, data=data).status_code, 403, path)
        self.assertEqual(before, list(self.conn.iterdump()))

    def test_machine_edit_validation_and_company_identifiers(self):
        self.login()
        path = '/machines/1/edit'
        token = self.management_token(path)
        form = dict(csrf_token=token, unit_number=' n-102 ', department='Road', type='Truck',
                    serial_number=' abc ', vin_number='1hgcm82633a004352', year='2020', company_id=22)
        self.assertEqual(self.client.post(path, data=form).location, '/machines/1')
        self.assertEqual(tuple(self.conn.execute("""
            SELECT unit_number,serial_number,vin_number,year,company_id FROM Machine WHERE machine_id=1
        """).fetchone()), ('N-102', 'ABC', '1HGCM82633A004352', 2020, 11))
        self.assertEqual(self.client.post('/machines/2/edit', data=form).status_code, 404)
        self.assertEqual(self.client.post('/machines/2/active', data=dict(csrf_token=token, active=0)).status_code, 404)
        self.change("UPDATE Machine SET vin_number='OLD42' WHERE machine_id=1")
        self.assertEqual(self.client.post(path, data=dict(form, vin_number='OLD42')).location, '/machines/1')
        self.change("""
            INSERT INTO Machine(company_id,unit_number,serial_number,vin_number,type,department,meter_type,status)
            VALUES(11,'local','S99','1HGCM82633A004353','Truck','Shop','hours','inactive')
        """)
        before = list(self.conn.iterdump())
        for field, value in [('unit_number','   '), ('unit_number',' LOCAL '), ('type',''), ('department',''),
                             ('year','not a year'), ('year','2101'), ('vin_number','ACTUAL'),
                             ('vin_number','1hgcm82633a004353'), ('serial_number','s99'),
                             ('meter_type','miles'), ('current_meter_reading','999'), ('active',0),
                             ('operational_state','running'), ('status','inactive'), ('current_job_id',2)]:
            with self.subTest(field=field, value=value):
                self.client.post(path, data=dict(form, **{field: value}))
                self.assertTrue(before == list(self.conn.iterdump()))
        self.assertEqual(self.client.post(path, data=dict(form, unit_number='S-202', serial_number=' ',
                                                          vin_number='')).location, '/machines/1')
        self.assertEqual(tuple(self.conn.execute("""
            SELECT unit_number,serial_number,vin_number FROM Machine WHERE machine_id=1
        """).fetchone()), ('S-202', None, None))

    def test_new_machine_meter_and_status_validation(self):
        self.login()
        path = '/manager/machines/add'
        data = dict(csrf_token=self.management_token(path), unit_number='X', type='Truck', department='Yard',
                    current_meter_reading='12.75', meter_type='miles', status='inactive')
        for fields in [dict(meter_type='days'), dict(current_meter_reading='nan'),
                       dict(current_meter_reading='-1'), dict(status='down'), dict(year='xx')]:
            self.client.post(path, data=dict(data, **fields))
        self.assertFalse(self.conn.execute("SELECT 1 FROM Machine WHERE unit_number='X'").fetchone())
        self.assertEqual(self.client.post(path, data=data).location, '/machines/3')
        self.assertEqual(tuple(self.conn.execute("""
            SELECT meter_type,current_meter_reading,status,active FROM Machine WHERE machine_id=3
        """).fetchone()), ('miles', 12.75, 'inactive', 0))

    def test_machine_lifecycle_preserves_history_and_open_faults(self):
        self.login()
        token = self.management_token('/machines/1')
        path = '/machines/1/active'
        self.conn.executescript("""
            INSERT INTO Inspections(machine_id,operator_id) VALUES(1,1);
            INSERT INTO MachineFault(machine_id,item_name,operator_decision,work_order_id)
                VALUES(1,'Brakes','down',1);
            UPDATE Machine SET operational_state='down',current_meter_reading=14.5 WHERE machine_id=1;
        """)
        data = dict(csrf_token=token, active=0)
        self.client.post(path, data=data)
        self.assertEqual(self.conn.execute('SELECT active FROM Machine WHERE machine_id=1').fetchone()[0], 1)
        self.assertNotIn(b'Deactivate Machine', self.client.get('/machines/1').data)
        self.change("UPDATE Inspections SET status='closed' WHERE inspection_id=3")
        def history():
            return [self.conn.execute(f'SELECT * FROM {table}').fetchall() for table in
                    ('MachineFault','WorkOrder','MaintenanceSchedule','Inspections','JobEvent')]
        before = history()
        self.client.post('/machines/1/edit', data=dict(csrf_token=token, model='Loader'))
        self.client.post(path, data=data)
        self.assertEqual(self.client.get('/machines/1/inspect').status_code, 409)
        self.assertEqual(self.client.post('/machines/1/inspect', data=dict(opening_meter=15)).status_code, 409)
        self.assertNotIn(b'Inspect Machine', self.client.get('/machines/1').data)
        self.client.post(path, data=dict(data, active=1))
        self.assertEqual(tuple(self.conn.execute("""
            SELECT active,status,operational_state,current_meter_reading,current_job_id FROM Machine WHERE machine_id=1
        """).fetchone()), (1, 'active', 'down', 14.5, 1))
        self.assertEqual(history(), before)

    def test_job_management_eligibility_and_history(self):
        self.login()
        self.change("INSERT INTO User(name,email,role,password_hash) VALUES('Former','former@example.org','foreman','x')")
        self.change("UPDATE Job SET foreman_id=8 WHERE job_id=1")
        self.change("""DELETE FROM CompanyUserPermission WHERE company_user_id=3
                       AND permission_id=(SELECT permission_id FROM Permission WHERE permission_key='jobs.create')""")
        self.grant(4, 'jobs.view', 'jobs.create')
        self.change("UPDATE User SET role='operator' WHERE user_id=3")
        token = self.management_token('/jobs/1')
        self.assertNotIn(b'South job', self.client.get('/jobs').data)
        page = self.client.get('/jobs/1').data
        self.assertIn(b'Former', page)
        self.assertIn(b'User 3 (#3)', page)
        self.assertNotIn(b'User 4 (#4)', page)
        form = dict(csrf_token=token, name='Site A', location='West', foreman_id=3)
        self.assertEqual(self.client.post('/jobs/2/edit', data=form).status_code, 404)
        self.assertEqual(self.client.post('/jobs/2/active', data=dict(csrf_token=token, active=0)).status_code, 404)
        for employee in (2, 4, 999):
            self.client.post('/jobs/1/edit', data=dict(form, foreman_id=employee))
        self.assertEqual(self.conn.execute('SELECT foreman_id FROM Job WHERE job_id=1').fetchone()[0], 8)
        self.client.post('/jobs/1/edit', data=form)
        self.assertEqual(tuple(self.conn.execute('SELECT name,location,foreman_id FROM Job WHERE job_id=1').fetchone()),
                         ('Site A', 'West', 3))
        self.assertIn(b'Reassigned from Former', self.client.get('/jobs/1').data)
        self.change("UPDATE CompanyUser SET active=0 WHERE user_id=3")
        self.assertNotIn(b'<option value="3">User 3', self.client.get('/jobs/1').data)
        self.client.post('/jobs/1/edit', data=dict(form, foreman_id=1))
        self.assertEqual(self.conn.execute('SELECT foreman_id FROM Job WHERE job_id=1').fetchone()[0], 1)

    def test_machine_movement_and_job_activation(self):
        self.login()
        token = self.management_token('/jobs/1')
        self.change("INSERT INTO Job(company_id,name,location,foreman_id) VALUES(11,'West','Site',1)")
        self.change("UPDATE Inspections SET job_id=1 WHERE inspection_id=1")
        off = dict(csrf_token=token, active=0)
        move = dict(csrf_token=token, machine_ids=[1,1])
        self.client.post('/jobs/1/active', data=off)
        self.assertEqual(self.conn.execute('SELECT active FROM Job WHERE job_id=1').fetchone()[0], 1)
        self.client.post('/jobs/3/assign-machine', data=move)
        self.client.post('/jobs/3/assign-machine', data=move)
        events = self.conn.execute('SELECT job_id,event_type,description,user_id FROM JobEvent ORDER BY event_id').fetchall()
        self.assertEqual([(r[0],r[1],r[3]) for r in events], [(1,'machine_removed',1),(3,'machine_assigned',1)])
        self.assertEqual(events[0][2], events[1][2])
        self.assertIn('North job', events[0][2])
        self.assertIn('West', events[0][2])
        self.assertIn(b'/inspections/1', self.client.get('/jobs/1').data)
        self.assertNotIn(b'/inspections/1', self.client.get('/jobs/3').data)
        self.client.post('/jobs/1/active', data=off)
        self.client.post('/jobs/1/assign-machine', data=move)
        self.assertEqual(self.conn.execute('SELECT current_job_id FROM Machine WHERE machine_id=1').fetchone()[0], 3)
        self.assertIn(b'Activate Job', self.client.get('/jobs/1').data)
        self.client.post('/jobs/1/active', data=dict(off, active=1))
        self.client.post('/jobs/3/remove-machine', data=dict(csrf_token=token, machine_id=1))
        self.assertIsNone(self.conn.execute('SELECT current_job_id FROM Machine WHERE machine_id=1').fetchone()[0])
        self.client.post('/jobs/1/assign-machine', data=move)
        self.assertEqual(self.conn.execute('SELECT current_job_id FROM Machine WHERE machine_id=1').fetchone()[0], 1)
        self.assertEqual(self.conn.execute('SELECT job_id FROM Inspections WHERE inspection_id=1').fetchone()[0], 1)

    def test_management_csrf_and_revocation(self):
        self.login()
        token = self.management_token('/jobs/1')
        before = list(self.conn.iterdump())
        for path in ('/jobs/1/active','/jobs/1/edit','/jobs/1/assign-machine','/jobs/1/remove-machine',
                     '/jobs/1/comments/add','/foreman/jobs/add','/machines/1/edit','/machines/1/active',
                     '/manager/machines/add','/manager/machines/1/checklist/add',
                     '/manager/machine-checklist/remove','/machines/1/maintenance/add'):
            for bad in ('','invalid','é'):
                self.assertEqual(self.client.post(path, data=dict(csrf_token=bad)).status_code, 400, path)
        self.assertTrue(before == list(self.conn.iterdump()))
        self.change("UPDATE Permission SET active=0 WHERE permission_key IN ('jobs.edit','machines.edit')")
        for path in ('/jobs/1/active','/jobs/1/edit','/machines/1/edit','/machines/1/active'):
            self.assertEqual(self.client.post(path, data=dict(csrf_token=token, active=0)).status_code, 403)
        self.assertNotIn(b'Edit Job', self.client.get('/jobs/1').data)
        self.assertNotIn(b'Edit Machine', self.client.get('/machines/1').data)
        self.assertEqual(self.client.get('/jobs').status_code, 403)

    def test_job_move_batch_rollback(self):
        self.login()
        token = self.management_token('/jobs/1')
        self.conn.executescript("""
            INSERT INTO Job(company_id,name,location,foreman_id) VALUES(11,'West','Site',1);
            INSERT INTO Machine(company_id,unit_number,type,department,meter_type,status)
                VALUES(11,'N-2','Loader','Shop','hours','inactive');
        """)
        form = dict(csrf_token=token, machine_ids=[1,3])
        before = list(self.conn.iterdump())
        self.client.post('/jobs/3/assign-machine', data=form)
        self.assertTrue(before == list(self.conn.iterdump()))
        self.conn.executescript("""
            UPDATE Machine SET status='active' WHERE machine_id=3;
            CREATE TRIGGER fail_move BEFORE INSERT ON JobEvent
            WHEN NEW.job_id=3 AND NEW.description LIKE '%N-2%'
            BEGIN SELECT RAISE(ABORT, 'simulated event failure'); END;
        """)
        before = list(self.conn.iterdump())
        self.client.post('/jobs/3/assign-machine', data=form)
        self.assertTrue(before == list(self.conn.iterdump()))
        self.assertFalse(self.conn.execute('PRAGMA foreign_key_check').fetchall())

    def test_concurrent_machine_and_job_deactivation(self):
        from logic_mods import inspections, jobs, machines

        def race(left, right):
            barrier = Barrier(2)

            def attempt(action):
                with closing(fleetmind_db.get_connection()) as conn:
                    barrier.wait(timeout=5)
                    try:
                        action(conn)
                    except ValueError:
                        return False
                    return True

            with ThreadPoolExecutor(max_workers=2) as pool:
                self.assertEqual(sum(pool.map(attempt, (left, right))), 1)

        self.change("INSERT INTO Job(company_id,name,foreman_id,location) VALUES(11,'New',1,'Yard')")
        race(lambda c: jobs.move_machines(c, [1], 3, 1, company_id=11),
             lambda c: jobs.set_job_active(c, 3, 1, False, company_id=11))
        self.assertFalse(self.conn.execute("""
            SELECT 1 FROM Machine m JOIN Job j ON j.job_id=m.current_job_id WHERE j.active=0
        """).fetchone())
        race(lambda c: inspections.submit_inspection(c, 1, 5, dict(opening_meter='1.5', item_1='pass',
                                                                   last_inspection_id='1'), company_id=11),
             lambda c: machines.set_machine_active(c, 1, 1, False, company_id=11))
        self.assertFalse(self.conn.execute("""
            SELECT 1 FROM Machine m JOIN Inspections i USING(machine_id) WHERE m.active=0 AND i.status='open'
        """).fetchone())

    def test_management_token_cannot_cross_companies(self):
        for member in (6, 7):
            self.grant(member, 'machines.edit')
        self.login(7)
        self.client.post('/select-company', data={'company_id': 11})
        token = self.management_token('/machines/1/edit')
        self.client.post('/select-company', data={'company_id': 22})
        self.assertEqual(self.client.post('/machines/2/edit', data=dict(csrf_token=token, model='Wrong')).status_code, 400)
        self.assertIsNone(self.conn.execute("SELECT model FROM Machine WHERE machine_id=2").fetchone()[0])

    def test_permission_migration_preserves_grants(self):
        from migrate_permissions import migrate
        from logic_mods.permissions import PERMISSIONS

        self.change("UPDATE Permission SET active=0 WHERE permission_key='machines.view'")
        self.change("INSERT INTO Permission (permission_key, name) VALUES ('custom', 'Custom')")
        self.change("DELETE FROM CompanyUserPermission WHERE permission_id IN (SELECT permission_id FROM Permission WHERE permission_key='jobs.comment')")
        self.change("DELETE FROM Permission WHERE permission_key='jobs.comment'")
        grants = list(self.conn.execute('SELECT * FROM CompanyUserPermission'))
        existing = list(self.conn.execute('SELECT * FROM Permission'))
        self.assertEqual(migrate(fleetmind_db.DB_PATH), 1)
        self.assertEqual(migrate(fleetmind_db.DB_PATH), 0)
        self.assertEqual(grants, list(self.conn.execute('SELECT * FROM CompanyUserPermission')))
        current = list(self.conn.execute('SELECT * FROM Permission'))
        self.assertTrue(set(existing).issubset(current))
        self.assertEqual(len(current), len(PERMISSIONS) + 1)


if __name__ == '__main__':
    unittest.main()
