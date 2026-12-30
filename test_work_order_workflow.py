import re
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

import fleetmind_db
from logic_mods import maintenance, work_orders
from seed import seed_permissions
from web.app import app


class WorkOrderWorkflowTests(unittest.TestCase):
    detail = "/work-orders/1"
    status = detail + "/status"
    assign = detail + "/assign-mechanic"
    request_part = detail + "/parts/add"

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for mock in (patch.object(fleetmind_db, "DB_PATH", Path(directory.name) / "orders.db"),
                     patch.dict(app.config, TESTING=True)):
            mock.start()
            self.addCleanup(mock.stop)
        self.db = fleetmind_db.get_connection()
        self.addCleanup(self.db.close)
        fleetmind_db.create_tables(self.db)
        seed_permissions(self.db.cursor())
        self.db.executescript("""
            INSERT INTO Company(name,access_code) VALUES ('North','N'),('South','S');
            INSERT INTO User(name,email,role,password_hash) VALUES
                ('Lead','lead@example.org','operator','unused'),
                ('Alex','alex@example.org','operator','unused'),
                ('Pat','pat@example.org','operator','unused'),
                ('Former','former@example.org','operator','unused');
            INSERT INTO CompanyUser(company_id,user_id,membership_status,display_role)
                VALUES (1,1,'approved','Technician'),(1,2,'approved','Technician'),
                       (1,3,'approved','Technician'),(2,1,'approved','Technician');
            INSERT INTO Machine(company_id,unit_number,type,department,meter_type,status,current_meter_reading)
                VALUES (1,'N1','Truck','Fleet','hours','active',100),
                       (2,'S1','Truck','Fleet','hours','active',100);
            INSERT INTO WorkOrder(machine_id,created_by,notes) VALUES (1,1,'Repair lift'),(2,1,'Foreign');
        """)
        for membership in (1, 2, 3):
            self.grant(membership, "machines.view", "work_orders.view", "work_orders.change_status",
                       "work_orders.comment", "parts.add", "parts.view", "parts.change_status")
        self.grant(1, "work_orders.create", "work_orders.assign", "work_orders.close", "maintenance.view", "maintenance.create")
        for membership in (2, 3):
            self.grant(membership, "work_orders.receive")
        self.lead, self.alex, self.pat = [self.client(user) for user in (1, 2, 3)]

    def grant(self, member, *keys):
        self.db.executemany("""
            INSERT INTO CompanyUserPermission(company_user_id,permission_id)
            SELECT ?,permission_id FROM Permission WHERE permission_key=?
        """, [(member, key) for key in keys])
        self.db.commit()

    def client(self, uid):
        client = app.test_client()
        with client.session_transaction() as session:
            session.update(user_id=uid, company_id=1)
        from flask import g
        with client:
            client.get(self.detail)
            client.token = g.management_token
        return client

    def rows(self, sql):
        return list(map(tuple, self.db.execute(sql)))

    def assert_status(self, status):
        self.assertEqual(self.rows("SELECT status FROM WorkOrder WHERE work_order_id=1"), [(status,)])

    def manual_form(self):
        page = self.lead.get("/manager/work-orders").data
        self.assertNotIn(b"S1", page)
        token = re.search(rb'name="csrf_token" value="([^"]+)"', page)[1].decode()
        return dict(machine_id=1, description="Oil leak", priority=3, company_id=2, csrf_token=token)

    def test_manual_creation_retries_and_scope(self):
        path = "/work-orders/create"
        form = self.manual_form()
        self.assertEqual(self.alex.post(path, data=form).status_code, 403)
        self.assertEqual(self.lead.post(path, data=dict(form, csrf_token="")).status_code, 400)
        self.assertEqual(self.lead.post(path, data=dict(form, machine_id=2)).status_code, 404)
        for bad in (dict(priority=4), dict(description="   "), dict(priority="1.5")):
            self.assertEqual(self.lead.post(path, data=dict(form, **bad)).location, "/manager/work-orders")
        for _ in range(2):
            self.assertEqual(self.lead.post(path, data=form).location, "/work-orders/3")
        self.assertEqual(self.rows("""
            SELECT machine_id,created_by,notes,priority,work_order_type,status FROM WorkOrder WHERE work_order_id>2
        """), [(1, 1, "Oil leak", 3, "repair", "open")])
        self.assertEqual(self.rows("SELECT event_type,user_id FROM WorkOrderEvents"), [("work_order_created", 1)])
        self.assertFalse(self.rows("SELECT * FROM MachineFault"))

    def test_assignment_repair_and_closure(self):
        self.lead.post(self.assign, data=dict(mechanic_id=2))
        self.assert_status("assigned")
        self.assertNotIn(b'Work Order Status', self.pat.get(self.detail).data)
        self.assertNotIn(b'/parts/add', self.pat.get(self.detail).data)
        self.assertEqual(self.pat.post(self.status, data=dict(csrf_token=self.pat.token, status="in_progress")).status_code, 403)
        self.assertEqual(self.pat.post(self.request_part, data=dict(csrf_token=self.pat.token, description="Seal")).status_code, 403)
        self.pat.post(self.detail + "/comments/add", data=dict(comment="Check seal"))
        self.alex.post(self.status, data=dict(csrf_token=self.alex.token, status="in_progress"))
        self.assert_status("in_progress")
        self.alex.post(self.request_part, data=dict(csrf_token=self.alex.token, description="Seal"))
        self.assert_status("waiting_on_parts")
        self.alex.post(self.status, data=dict(csrf_token=self.alex.token, status="in_progress"))
        self.alex.post(self.status, data=dict(csrf_token=self.alex.token, status="repair_complete"))
        self.assert_status("repair_complete")
        self.assertEqual(self.alex.post(self.status, data=dict(csrf_token=self.alex.token, status="closed")).status_code, 403)
        self.assertIn(b'value="closed"', self.lead.get(self.detail).data)
        self.lead.post(self.status, data=dict(csrf_token=self.lead.token, status="closed"))
        self.assert_status("closed")
        page = self.lead.get(self.detail).data
        for label in (b"Check seal", b"Assigned to Alex", b"Repair marked complete", b"Part requested"):
            self.assertIn(label, page)
        self.assertNotIn(b"Work Order Status", page)

    def test_reassign_inactive_and_former_employees(self):
        self.lead.post(self.assign, data=dict(mechanic_id=2))
        self.lead.post(self.assign, data=dict(mechanic_id=2))
        self.alex.post(self.status, data=dict(csrf_token=self.alex.token, status="in_progress"))
        self.db.execute("UPDATE CompanyUser SET active=0 WHERE user_id=2")
        self.db.commit()
        self.lead.post(self.assign, data=dict(mechanic_id=3))
        self.assert_status("in_progress")
        self.assertEqual(self.rows("SELECT assigned_to FROM WorkOrder WHERE work_order_id=1"), [(3,)])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM WorkOrderEvents WHERE event_type LIKE 'mechanic_%'"), [(2,)])
        self.assertIn(b"Reassigned from Alex (#2) to Pat (#3)", self.lead.get(self.detail).data)
        self.db.execute("UPDATE WorkOrder SET assigned_to=4 WHERE work_order_id=1")
        self.db.commit()
        self.lead.post(self.assign, data=dict(mechanic_id=3))
        self.assertIn(b"Reassigned from Former (#4) to Pat (#3)", self.lead.get(self.detail).data)
        self.assertEqual(self.lead.post(self.assign, data=dict(mechanic_id=2)).status_code, 404)
        self.assertEqual(self.lead.post(self.assign, data=dict(mechanic_id=4)).status_code, 404)

    def test_old_assignee_and_revoked_receiver_lose_access_immediately(self):
        for mechanic in (2, 3):
            self.lead.post(self.assign, data=dict(mechanic_id=mechanic))
        self.assertEqual(self.alex.post(self.status, data=dict(csrf_token=self.alex.token, status="repair_complete")).status_code, 403)
        self.db.execute("UPDATE Permission SET active=0 WHERE permission_key='work_orders.receive'")
        self.db.commit()
        self.assertEqual(self.pat.post(self.status, data=dict(csrf_token=self.pat.token, status="repair_complete")).status_code, 403)
        self.assert_status("assigned")
        self.lead.post(self.status, data=dict(csrf_token=self.lead.token, status="in_progress"))
        self.assert_status("in_progress")

    def test_forbidden_transitions_and_terminal_replays(self):
        for status in ("closed", "assigned", "cancelled", "open"):
            self.lead.post(self.status, data=dict(csrf_token=self.lead.token, status=status))
        self.assert_status("open")
        self.assertFalse(self.rows("SELECT * FROM WorkOrderEvents"))
        self.lead.post(self.status, data=dict(csrf_token=self.lead.token, status="in_progress"))
        self.lead.post(self.status, data=dict(csrf_token=self.lead.token, status="open"))
        self.assert_status("in_progress")
        for terminal in ("repair_complete", "closed"):
            self.lead.post(self.status, data=dict(csrf_token=self.lead.token, status=terminal))
            self.assert_status(terminal)
            before = list(self.db.iterdump())
            for status in ("assigned", "in_progress", "waiting_on_parts", "repair_complete", terminal):
                self.lead.post(self.status, data=dict(csrf_token=self.lead.token, status=status))
            self.lead.post(self.request_part, data=dict(csrf_token=self.lead.token, description="Late part"))
            self.lead.post(self.assign, data=dict(mechanic_id=2))
            self.assertTrue(before == list(self.db.iterdump()))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM WorkOrderEvents WHERE event_type='repair_complete'"), [(1,)])

    def scheduled_order(self):
        mid = maintenance.create_machine_schedule(self.db, 1, "Service", "", "hours", 50, company_id=1, user_id=1)
        return maintenance.create_maintenance_work_order(self.db, mid, 1, company_id=1)

    def test_simultaneous_maintenance_completion_and_late_retry(self):
        order = self.scheduled_order()
        barrier = Barrier(2)

        def finish(_):
            with closing(fleetmind_db.get_connection()) as conn:
                barrier.wait(timeout=5)
                return work_orders.record_status_change(conn, order, "repair_complete", 1, company_id=1)

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(finish, range(2))), 1)
        self.db.execute("UPDATE Machine SET current_meter_reading=120 WHERE machine_id=1")
        self.db.commit()
        next_order = maintenance.create_maintenance_work_order(self.db, 1, 1, company_id=1)
        work_orders.record_status_change(self.db, order, "repair_complete", 1, company_id=1)
        work_orders.record_status_change(self.db, order, "closed", 1, company_id=1)
        self.assertEqual(self.rows("""
            SELECT last_completed_meter,next_due_meter,open_work_order_id FROM MaintenanceSchedule
        """), [(100, 150, next_order)])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM WorkOrderEvents WHERE event_type='maintenance_complete'"), [(1,)])

    def test_event_failure_rolls_back_all_related_writes(self):
        order = self.scheduled_order()
        form = self.manual_form()
        self.db.executescript("""
            CREATE TRIGGER reject_timeline BEFORE INSERT ON WorkOrderEvents
            WHEN NEW.event_type NOT IN ('status_updated')
            BEGIN SELECT RAISE(ABORT, 'event failure'); END;
        """)
        before = list(self.db.iterdump())
        for path, data in (("/work-orders/create", form), (self.assign, dict(mechanic_id=2)),
                           (self.request_part, dict(description="Gasket")),
                           (f"/work-orders/{order}/status", dict(status="repair_complete"))):
            data.setdefault("csrf_token", self.lead.token)
            self.assertEqual(self.lead.post(path, data=data).status_code, 302)
            self.assertTrue(before == list(self.db.iterdump()), path)
        self.assertFalse(self.rows("PRAGMA foreign_key_check"))
        self.assertEqual(self.rows("PRAGMA integrity_check"), [("ok",)])

    def test_day_schedule_and_mismatched_current_order(self):
        mid = maintenance.create_machine_schedule(self.db, 1, "Coolant", "", "days", 14, company_id=1, user_id=1)
        order = maintenance.create_maintenance_work_order(self.db, mid, 1, company_id=1)
        self.db.execute("UPDATE MaintenanceSchedule SET open_work_order_id=NULL WHERE maintenance_id=?", (mid,))
        self.db.commit()
        before = list(self.db.iterdump())
        with self.assertRaises(ValueError):
            work_orders.record_status_change(self.db, order, "repair_complete", 1, company_id=1)
        self.assertTrue(before == list(self.db.iterdump()))
        self.db.execute("UPDATE MaintenanceSchedule SET open_work_order_id=? WHERE maintenance_id=?", (order, mid))
        self.db.commit()
        work_orders.record_status_change(self.db, order, "repair_complete", 1, company_id=1)
        self.assertEqual(self.rows("""
            SELECT datetime(last_completed_date,'+14 days')=next_due_date,open_work_order_id
            FROM MaintenanceSchedule
        """), [(1, None)])

    def test_parts_status_and_timeline_are_atomic(self):
        self.lead.post(self.request_part, data=dict(csrf_token=self.lead.token, description="Gasket"))
        self.db.executescript("""
            CREATE TRIGGER block_part_event BEFORE INSERT ON WorkOrderEvents
            WHEN NEW.event_type='part_status_updated'
            BEGIN SELECT RAISE(ABORT, 'event failure'); END;
        """)
        before = list(self.db.iterdump())
        result = self.lead.post(self.detail + "/parts/1/status", data=dict(csrf_token=self.lead.token, status="ordered"))
        self.assertEqual(result.status_code, 302)
        self.assertTrue(before == list(self.db.iterdump()))
