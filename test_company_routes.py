import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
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
            page = self.client.get('/work-orders/1').data
            before = list(self.conn.iterdump())
            for other, (suffix, data, label) in actions.items():
                if key != other:
                    with self.subTest(granted=key, denied=other):
                        self.assertNotIn(label, page)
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
        self.check_write('/machines/1/inspect', {'opening_meter': 10, 'item_1': 'fail'})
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
            self.assertEqual(self.client.post(path, data=data).status_code, 403, path)
        self.assertEqual(before, list(self.conn.iterdump()))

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
