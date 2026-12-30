import inspect
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import seed
from fleetmind_db import create_tables
from logic_mods import (
    company, inspections, jobs, machines, maintenance, part_catalog, parts, users, work_orders
)


class CompanyIsolationTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        create_tables(self.conn)
        self.conn.execute("""
            INSERT INTO Permission (permission_key, name) VALUES
                ('work_orders.view', 'View'), ('work_orders.receive', 'Receive'),
                ('users.manage', 'Users'), ('company.settings', 'Settings'), ('roles.manage', 'Roles'),
                ('work_orders.assign', 'Assign'), ('work_orders.change_status', 'Status'),
                ('work_orders.close', 'Close'), ('work_orders.comment', 'Comment'),
                ('jobs.view','Jobs'), ('jobs.create','Create'), ('jobs.assign_machines','Assign machines'),
                ('parts.view','View parts'), ('parts.add','Add parts'), ('parts.catalog_create','Catalog'),
                ('maintenance.create','Schedule'), ('maintenance.view','Maintenance'), ('work_orders.create','New order'),
                ('machines.view','Machines'), ('machines.create','Create machine')
        """)
        for number in (1, 2):
            self.populate(number)

    def populate(self, number):
        # Company IDs deliberately differ from employee, machine and order IDs.
        conn = self.conn
        scope = {"company_id": number * 11}
        name = f"Team {number}"
        conn.execute("INSERT INTO Company (company_id, name, access_code) VALUES (?, ?, ?)",
                     (number * 11, name, name))
        conn.execute("""
            INSERT INTO User (name, email, role, password_hash) VALUES (?, ?, 'mechanic', 'unused')
        """, (name, name))
        conn.execute("""
            INSERT INTO CompanyUser (company_id, user_id, membership_status)
            VALUES (?, ?, 'approved')
        """, (number * 11, number))
        conn.commit()
        conn.execute("INSERT INTO CompanyOwner VALUES (?, ?)", (number * 11, number))
        conn.execute("""
            INSERT INTO CompanyUserPermission (company_user_id, permission_id)
            SELECT ?, permission_id FROM Permission
        """, (number,))
        conn.commit()
        users.check_in(conn, number, **scope)
        job = jobs.create_job(conn, name, 'Shop', number, **scope)
        jobs.add_job_event(conn, job, 'created', name, number, **scope)
        machine = machines.create_machine(conn, 'A', name, '', '', 'Truck', current_job_id=job, user_id=number, **scope)
        item = machines.create_master_checklist_item(conn, 'Brakes', **scope)
        machines.add_item_to_machine_checklist(conn, machine, item['item_id'], **scope)
        inspection = inspections.create_open_inspection(conn, machine, number, job_id=job, **scope)
        inspections.save_inspection_items(conn, inspection['inspection_id'], machine, number,
                                          {'Brakes': {'passed': False}}, **scope)
        order = work_orders.get_open_work_orders(conn, **scope)[0]['work_order_id']
        work_orders.add_work_order_comment(conn, order, number, name, **scope)
        maintenance.create_machine_schedule(conn, machine, name, '', 'hours', 10, user_id=number, **scope)
        part = part_catalog.create_part(conn, 'ABC', name, user_id=number, **scope)
        parts.add_part_machine_campatibility(conn, part, machine, **scope)
        parts.add_work_order_part(conn, order, 'ABC', name, 1, 'needed', '', part, **scope)
        conn.commit()

    def test_explicit_scope(self):
        for module in (company, inspections, jobs, machines, maintenance,
                       part_catalog, parts, users, work_orders):
            for name, func in inspect.getmembers(module, inspect.isfunction):
                if func.__module__ != module.__name__ or name.startswith('_'):
                    continue
                # Identity and company selection happen before a company is available.
                if name in ('company_write', 'pending_company_write', 'get_all_permissions',
                            'get_user_by_email', 'get_active_account', 'get_eligible_companies'):
                    continue
                argument = inspect.signature(func).parameters['company_id']
                self.assertIs(argument.default, inspect.Parameter.empty)
        with self.assertRaises(TypeError):
            machines.get_all_machines(self.conn)
        with self.assertRaises(TypeError):
            jobs.create_job(self.conn, 'a', 'b', 1)

    def test_lists_and_aggregates(self):
        for own in (1, 2):
            scope = {"company_id": own * 11}
            for func, key in (
                (company.get_company_users, 'company_user_id'),
                (users.get_mechanics, 'user_id'), (users.get_checked_in_users, 'user_id'),
                (jobs.get_active_jobs, 'job_id'), (machines.get_all_machines, 'machine_id'),
                (machines.get_master_checklist_items, 'item_id'),
                (machines.get_active_checklist_items, 'item_id'),
                (inspections.get_all_inspections, 'inspection_id'),
                (inspections.get_operator_machine_list, 'machine_id'),
                (work_orders.get_all_work_orders, 'work_order_id'),
                (work_orders.get_open_work_orders, 'work_order_id'),
                (maintenance.get_all_maintenance_schedules, 'maintenance_id'),
                (part_catalog.get_all_parts, 'part_id'),
                (parts.get_all_work_order_parts, 'part_id'),
                (parts.get_open_part_requests, 'work_order_part_id')
            ):
                with self.subTest(function=func.__name__, own=own):
                    self.assertEqual([row[key] for row in func(self.conn, **scope)], [own])
            self.assertEqual(work_orders.get_work_order_status_counts(self.conn, **scope)['open'], 1)
            self.assertEqual(part_catalog.find_existing_part(self.conn, 'ABC', '', **scope)['part_id'], own)
            self.assertEqual(part_catalog.search_parts(self.conn, 'Team', **scope)[0]['part_id'], own)
            self.assertEqual(len(machines.get_all_machines(self.conn, False, **scope)), 1)

    def test_reads_both_directions(self):
        for own, other in ((1, 2), (2, 1)):
            scope = {"company_id": own * 11}
            for func in (
                company.get_company_admin_dashboard, company.get_company_user,
                company.get_company_user_permissions, users.get_user_by_id,
                jobs.get_jobs_for_foreman, jobs.get_job_by_id, jobs.get_job_events,
                jobs.get_machines_for_job, jobs.get_open_work_orders_for_job,
                jobs.get_recent_inspections_for_job, machines.get_machine_current_meter,
                machines.get_machine_by_id, machines.get_open_work_orders_for_machine,
                machines.get_recent_inspections_for_machine, machines.get_open_faults_for_machine,
                machines.get_machine_checklist, inspections.get_inspections_by_user,
                inspections.get_open_inspection_for_machine, inspections.get_inspection_by_id,
                inspections.get_inspections_for_operator, inspections.get_inspection_items,
                maintenance.get_maintenance_schedule_by_id, maintenance.get_maintenance_schedules_for_machine,
                work_orders.get_work_order_by_id, work_orders.get_work_order_comments,
                work_orders.get_work_order_events, work_orders.get_work_order_timeline,
                parts.get_work_order_parts, parts.get_work_order_part_by_id,
                parts.get_catalog_part_by_id, parts.get_compatible_machines_for_part,
                parts.get_part_request_history, part_catalog.get_part_by_id, part_catalog.get_parts_for_machine
            ):
                with self.subTest(function=func.__name__, own=own):
                    self.assertTrue(func(self.conn, own, **scope))
                    self.assertFalse(func(self.conn, other, **scope))
            self.assertFalse(jobs.get_machines_available_for_job(self.conn, other, **scope))
            self.assertFalse(work_orders.get_open_machine_fault(self.conn, other, 'Brakes', **scope))
            self.assertFalse(part_catalog.find_existing_part(self.conn, '', f'Team {other}', **scope))

    def snapshot(self):
        return list(self.conn.iterdump())

    def test_writes_both_directions(self):
        before = self.snapshot()
        for own, other in ((1, 2), (2, 1)):
            scope = {"company_id": own * 11}
            for machine, job, remove in ((own, other, False), (other, own, False), (other, own, True)):
                with self.assertRaises(LookupError):
                    jobs.move_machines(self.conn, [machine], job, own, remove=remove, **scope)
                self.assertEqual(self.snapshot(), before)
            for action in ("approve", "reject", "permissions"):
                with self.assertRaises(LookupError):
                    company.manage_company_user(self.conn, other, own, action, **scope)
                self.assertEqual(self.snapshot(), before)
            for func, args in (
                (machines.update_machine_meter, (other, 500)),

                (machines.refresh_machine_operational_state, (other,)),
                (machines.remove_item_from_machine_checklist, (other,)),
                (inspections.close_inspection, (other,)),
                (work_orders.close_machine_fault_for_work_order, (other,)),
                (work_orders.update_machine_fault_last_reported, (other,)),
                (parts.update_work_order_part_details, (other, 'X', 'Changed', 5, 'installed', '')),
                (parts.update_work_order_part_status, (other, 'installed')),
                (parts.link_catalog_part_to_request, (other, own))
            ):
                with self.subTest(function=func.__name__, own=own):
                    func(self.conn, *args, **scope)
                    self.assertEqual(self.snapshot(), before)

            for func, args in (

                (jobs.create_job, ('X', 'Y', other)),

                (jobs.add_job_event, (other, 'test', 'test', own)),
                (jobs.add_job_event, (own, 'test', 'test', other)),
                (machines.add_item_to_machine_checklist, (own, other)),
                (inspections.create_open_inspection, (other, own)),
                (inspections.create_open_inspection, (own, other)),
                (inspections.create_open_inspection, (own, own, None, None, other)),
                (inspections.save_inspection_items, (other, own, own, {})),
                (inspections.save_inspection_items, (own, other, own, {})),
                (inspections.save_inspection_items, (own, own, other, {})),
                (maintenance.create_machine_schedule, (other, 'X', '', 'hours', 1)),
                (maintenance.create_maintenance_work_order, (other, own)),
                (maintenance.create_maintenance_work_order, (own, other)),
                (work_orders.record_status_change, (other, 'closed', own)),
                (maintenance.complete_maintenance_schedule, (other, other)),
                (work_orders.assign_work_order_mechanic, (own, other, own)),
                (work_orders.assign_work_order_mechanic, (other, own, own)),
                (work_orders.add_work_order_comment, (other, own, 'test')),
                (work_orders.add_work_order_event, (other, 'test', 'test')),
                (work_orders.add_work_order_event, (own, 'test', 'test', other)),
                (work_orders.create_machine_fault, (other, 'Lights')),
                (work_orders.link_fault_to_work_order, (other, own)),
                (parts.add_work_order_part, (other, 'X', 'X', 1, 'needed', '')),
                (parts.add_work_order_part, (own, 'X', 'X', 1, 'needed', '', other)),
                (parts.link_catalog_part_to_request, (own, other)),
                (parts.add_part_machine_campatibility, (other, own)),
                (parts.add_part_machine_compatibilities, (own, [own, other])),
                (users.check_in, (other,)), (users.check_out, (other,))
            ):
                with self.subTest(function=func.__name__, own=own):
                    with self.assertRaises(ValueError):
                        actor = {"user_id": own} if func is maintenance.create_machine_schedule else {}
                        func(self.conn, *args, **actor, **scope)
                    self.assertEqual(self.snapshot(), before)

    def test_history_and_membership(self):
        conn = self.conn
        for change in ("UPDATE CompanyUser SET membership_status='pending'",
                       "UPDATE CompanyUser SET membership_status='rejected'",
                       "UPDATE CompanyUser SET active=0", "UPDATE User SET active=0",
                       "UPDATE Company SET active=0"):
            conn.execute(change)
            with self.assertRaises(ValueError):
                work_orders.add_work_order_comment(conn, 1, 1, 'New', company_id=11)
            self.assertFalse(users.get_mechanics(conn, company_id=11))
            self.assertEqual(work_orders.get_work_order_comments(conn, 1, company_id=11)[0]['name'], 'Team 1')
            conn.rollback()

    def test_atomic_inspection(self):
        before = self.snapshot()
        with self.assertRaises(KeyError):
            inspections.save_inspection_items(self.conn, 1, 1, 1,
                                              {'Lights': {'passed': False}, 'Bad': {}}, company_id=11)
        self.assertEqual(before, self.snapshot())

    def test_repeat_fault_preserves_inspection_transaction(self):
        results = {'Brakes': {'passed': False, 'note': 'Still failing'}}
        before = self.snapshot()
        with self.assertRaises(KeyError):
            inspections.save_inspection_items(
                self.conn, 1, 1, 1, {**results, 'Bad': {}}, company_id=11
            )
        self.assertEqual(before, self.snapshot())
        inspections.save_inspection_items(self.conn, 1, 1, 1, results, company_id=11)
        items = inspections.get_inspection_items(self.conn, 1, company_id=11)
        self.assertEqual([item['note'] for item in items], ['Still failing'])
        self.assertEqual(len(machines.get_open_faults_for_machine(self.conn, 1, company_id=11)), 1)
        self.assertEqual(len(work_orders.get_all_work_orders(self.conn, company_id=11)), 1)

    def test_local_workflows(self):
        conn = self.conn
        jobs.move_machines(conn, [1], 1, 1, company_id=11)
        work_orders.assign_work_order_mechanic(conn, 1, 1, 1, company_id=11)
        self.assertTrue(work_orders.get_work_orders_for_mechanic(conn, 1, company_id=11))
        self.assertFalse(work_orders.get_work_orders_for_mechanic(conn, 1, company_id=22))
        work_orders.record_status_change(conn, 1, 'repair_complete', 1, company_id=11)
        work_orders.record_status_change(conn, 1, 'closed', 1, company_id=11)
        work_orders.close_machine_fault_for_work_order(conn, 1, company_id=11)
        order = maintenance.create_maintenance_work_order(conn, 1, 1, company_id=11)
        self.assertIsNone(work_orders.get_work_order_by_id(conn, order, company_id=22))
        work_orders.record_status_change(conn, order, 'repair_complete', 1, company_id=11)
        self.assertTrue(users.check_out(conn, 1, company_id=11))
        self.assertTrue(users.check_in(conn, 1, company_id=11))
        self.assertFalse(conn.execute('PRAGMA foreign_key_check').fetchall())
        self.assertEqual(conn.execute('PRAGMA integrity_check').fetchone()[0], 'ok')

    def test_shared_user_shifts_and_permissions(self):
        conn = self.conn
        conn.execute("""
            INSERT INTO CompanyUser (company_id, user_id, membership_status)
            VALUES (22, 1, 'pending')
        """)
        conn.commit()
        self.assertFalse(company.get_pending_company_users(conn, 11))
        self.assertEqual(len(company.get_pending_company_users(conn, 22)), 1)
        company.manage_company_user(conn, 3, 2, "approve", company_id=22)
        self.assertTrue(users.check_in(conn, 1, company_id=22))
        self.assertTrue(users.check_out(conn, 1, company_id=22))
        self.assertFalse(users.check_in(conn, 1, company_id=11))
        self.assertFalse(company.get_company_user_permissions(conn, 3, company_id=22))
        company.manage_company_user(conn, 3, 2, "disable", company_id=22)
        self.assertTrue(company.get_company_user_permissions(conn, 1, company_id=11))
        self.assertTrue(users.get_user_by_id(conn, 1, company_id=11))
        self.assertIsNone(users.get_user_by_id(conn, 1, company_id=22))

    def test_related_records_and_optional_links(self):
        conn = self.conn
        with self.assertRaises(ValueError):
            machines.create_machine(conn, 'B', 'Fleet', '', '', 'Truck', current_job_id=2, company_id=11, user_id=1)
        machine = machines.create_machine(conn, 'B', 'Fleet', '', '', 'Truck', company_id=11, user_id=1)
        with self.assertRaises(ValueError):
            inspections.save_inspection_items(conn, 1, machine, 1, {}, company_id=11)
        part = part_catalog.create_part(conn, 'DEF', 'Unlinked', company_id=11, user_id=1)
        self.assertEqual(len(part_catalog.get_all_parts(conn, company_id=11)), 2)
        self.assertEqual(len(part_catalog.get_all_parts(conn, company_id=22)), 1)
        with self.assertRaises(ValueError):
            parts.add_part_machine_compatibilities(conn, part, [machine, 2], company_id=11)
        self.assertFalse(parts.get_compatible_machines_for_part(conn, part, company_id=11))
        parts.add_part_machine_compatibilities(conn, part, [machine], company_id=11)
        conn.commit()
        with self.assertRaises(ValueError):
            parts.link_catalog_part_to_request(conn, 1, part, company_id=11)
        parts.add_part_machine_campatibility(conn, part, 1, company_id=11)
        parts.link_catalog_part_to_request(conn, 1, part, company_id=11)
        self.assertEqual(parts.get_work_order_part_by_id(conn, 1, company_id=11)['part_id'], part)
        self.assertFalse(parts.get_part_request_history(conn, part, company_id=22))


class SeedIsolationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'seed.db'
        self.conn = self.connect()
        self.addCleanup(self.conn.close)
        create_tables(self.conn)
        self.conn.execute("INSERT INTO Company (company_id, name, access_code) VALUES (7, 'Other', 'other')")
        self.conn.commit()

    def connect(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def run_seed(self):
        with patch.object(seed, 'get_connection', self.connect), patch('builtins.print'):
            seed.seed_database()

    def test_repeat_seed_and_permission_scope(self):
        self.run_seed()
        self.run_seed()
        self.assertEqual(self.conn.execute("SELECT count(*) FROM CompanyUser").fetchone()[0], 4)
        self.assertFalse(self.conn.execute("""
            SELECT 1 FROM CompanyUserPermission JOIN Permission USING(permission_id)
            WHERE permission_key IN ('inspections.resolve_abandoned', 'jobs.edit', 'maintenance.edit')
        """).fetchone())
        self.assertFalse(company.get_company_users(self.conn, 7))
        self.assertEqual(len(company.get_company_users(self.conn, 8)), 4)
        seed.assign_permission(self.conn.cursor(), 2, 'users.manage', company_id=7)
        keys = [p['permission_key'] for p in company.get_company_user_permissions(self.conn, 2, company_id=8)]
        self.assertNotIn('users.manage', keys)
        self.assertIn('machines.view', keys)

    def test_reseed_preserves_revocation(self):
        self.run_seed()
        self.conn.execute("""
            DELETE FROM CompanyUserPermission WHERE company_user_id=2 AND permission_id IN
                (SELECT permission_id FROM Permission WHERE permission_key='inspections.create')
        """)
        self.conn.commit()
        before = list(self.conn.execute('SELECT * FROM CompanyUserPermission'))
        self.run_seed()
        self.assertEqual(before, list(self.conn.execute('SELECT * FROM CompanyUserPermission')))

    def test_existing_email_does_not_grant_membership(self):
        self.conn.execute("""
            INSERT INTO User (name, email, role, password_hash)
            VALUES ('Existing', 'admin@fleetmind.test', 'operator', 'unused')
        """)
        self.conn.commit()
        with self.assertRaises(RuntimeError):
            self.run_seed()
        self.assertFalse(self.conn.execute("SELECT 1 FROM CompanyUser").fetchone())
        self.assertEqual(self.conn.execute("SELECT count(*) FROM Company").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
