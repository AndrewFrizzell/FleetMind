import re
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

import fleetmind_db
from logic_mods.inspections import resolve_abandoned_inspection
from migrate_abandoned_inspections import migrate as migrate_resolution
from logic_mods.work_orders import record_status_change
from migrate_inspection_reliability import migrate
from seed import seed_permissions
from web.app import app


class InspectionTests(unittest.TestCase):
    path = "/machines/1/inspect"

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "inspection.db"
        for mock in (patch.object(fleetmind_db, "DB_PATH", self.database), patch.dict(app.config, TESTING=True)):
            mock.start()
            self.addCleanup(mock.stop)
        self.conn = fleetmind_db.get_connection()
        self.addCleanup(self.conn.close)
        fleetmind_db.create_tables(self.conn)
        seed_permissions(self.conn.cursor())
        self.conn.executescript("""
            INSERT INTO Company(name,access_code) VALUES ('North','N'),('South','S');
            INSERT INTO User(name,email,role,password_hash) VALUES
                ('One','one@example.org','operator','unused'),('Two','two@example.org','operator','unused');
            INSERT INTO CompanyUser(company_id,user_id,membership_status) VALUES
                (1,1,'approved'),(1,2,'approved'),(2,2,'approved');
            INSERT INTO CompanyUserPermission(company_user_id,permission_id)
                SELECT company_user_id,permission_id FROM CompanyUser CROSS JOIN Permission;
            INSERT INTO Machine(company_id,unit_number,type,department,meter_type,status)
                VALUES (1,'A','Truck','Yard','hours','active'),(2,'A','Truck','Yard','hours','active');
            INSERT INTO MasterChecklistItem(company_id,name) VALUES (1,'Horn'),(1,'Lights');
            INSERT INTO MachineChecklistItem(machine_id,master_item_id) VALUES (1,1),(1,2);
        """)
        self.client = self.operator(1)

    def operator(self, user):
        client = app.test_client()
        with client.session_transaction() as session:
            session.update(user_id=user, company_id=1)
        return client

    def rows(self, sql):
        return list(map(tuple, self.conn.execute(sql)))

    def state(self):
        return self.rows("SELECT operational_state FROM Machine WHERE machine_id=1")[0][0]

    def opening(self, **changes):
        latest = self.rows("SELECT COALESCE(MAX(inspection_id),0) FROM Inspections WHERE machine_id=1")[0][0]
        return dict(dict(opening_meter="10.25", last_inspection_id=latest, item_1="fail",
                         decision_1="continue_running", note_1="Loose wire", item_2="pass",
                         notes="Check wiring"), **changes)

    def submit(self, **data):
        result = self.client.post(self.path, data=data)
        self.assertEqual(result.location, "/machines/1")

    def repair(self, order):
        page = self.client.get(f"/work-orders/{order}").data
        token = re.search(rb'name="csrf_token" value="([^"]+)"', page)[1].decode()
        result = self.client.post(f"/work-orders/{order}/status", data={"status": "repair_complete", "csrf_token": token})
        self.assertEqual(result.status_code, 302)
        self.assertEqual(self.rows(f"SELECT status FROM WorkOrder WHERE work_order_id={order}"), [("repair_complete",)])

    def test_resume_decimal_update_close(self):
        self.submit(**self.opening())
        page = self.client.get(self.path).data
        for text in (b'value="fail" checked', b'value="pass" checked', b'value="Loose wire"',
                     b'continue_running" selected', b'Check wiring</textarea>', b'step="any"'):
            self.assertIn(text, page)
        self.submit(inspection_id=1, inspection_action="update", current_meter="10.75", notes="Follow up")
        self.assertEqual(self.rows("SELECT status,notes,opening_meter,closing_meter FROM Inspections"),
                         [("open", "Follow up", 10.25, None)])
        self.assertEqual(self.rows("SELECT current_meter_reading FROM Machine ORDER BY machine_id"), [(10.75,), (0,)])
        self.submit(inspection_id=1, inspection_action="close", current_meter="11.125")
        self.assertEqual(self.rows("SELECT status,notes,closing_meter,passed FROM Inspections"),
                         [("closed", "Follow up", 11.125, 0)])
        self.assertEqual(self.rows("SELECT inspection_item_id,note,created_work_order FROM InspectionItems ORDER BY 1"),
                         [(1, "Loose wire", 1), (2, "", 0)])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM WorkOrder"), [(1,)])
        self.assertEqual(self.state(), "running_with_faults")

    def test_escalation_and_multiple_repairs(self):
        self.submit(**self.opening(item_2="fail", decision_2="continue_running"))
        self.submit(inspection_id=1, inspection_action="update", current_meter=11, decision_1="down")
        self.assertEqual(self.state(), "down")
        self.assertEqual(self.rows("SELECT status,closing_meter FROM Inspections"), [("closed", 11)])
        self.assertEqual(self.rows("SELECT operator_decision,work_order_id FROM MachineFault ORDER BY fault_id"),
                         [("down", 1), ("continue_running", 2)])
        self.submit(**self.opening(opening_meter=12))
        self.assertEqual(self.state(), "down")
        self.assertEqual(self.rows("SELECT COUNT(*) FROM WorkOrder"), [(2,)])
        self.repair(1)
        self.assertEqual(self.state(), "running_with_faults")
        self.repair(2)
        self.assertEqual(self.state(), "running")

    def test_recurrence_preserves_each_completed_repair(self):
        for number in range(1, 4):
            self.submit(**self.opening(decision_1="down"))
            self.assertEqual(self.state(), "down")
            with self.assertRaises(ValueError):
                record_status_change(self.conn, number, "closed", 1, company_id=1)
            self.repair(number)
            self.assertEqual(self.state(), "running")
            record_status_change(self.conn, number, "closed", 1, company_id=1)
            with self.assertRaises(ValueError):
                record_status_change(self.conn, number, "open", 1, company_id=1)
        self.assertEqual(self.rows("SELECT fault_id,work_order_id,status FROM MachineFault ORDER BY fault_id"),
                         [(n, n, "closed") for n in range(1, 4)])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM WorkOrder WHERE status='closed'"), [(3,)])

    def test_reject_bad_meters_and_incomplete_forms(self):
        for value in ("", "nan", "Infinity", "3e309", "-1", "1_2", "abc", "1.2.3", "9" * 100):
            result = self.client.post(self.path, data=self.opening(opening_meter=value))
            self.assertEqual(result.location, self.path)
        for change in (dict(item_2=""), dict(decision_1="invalid"), dict(inspection_action="close")):
            self.client.post(self.path, data=self.opening(**change))
        self.assertFalse(self.rows("SELECT * FROM Inspections"))
        self.submit(**self.opening())
        before = list(self.conn.iterdump())
        for value in ("", "abc", "-0.1", "10.24", "NaN", "inf"):
            self.client.post(self.path, data=dict(current_meter=value, inspection_action="close", inspection_id=1))
        self.assertTrue(before == list(self.conn.iterdump()))

    def test_simultaneous_open_and_update(self):
        def race(data):
            barrier = Barrier(2)

            def post(user):
                client = self.operator(user)
                barrier.wait(timeout=5)
                return client.post(self.path, data=data).location

            with ThreadPoolExecutor(max_workers=2) as pool:
                return list(pool.map(post, [1, 1]))

        self.assertEqual(race(self.opening(item_1="pass")).count("/machines/1"), 1)
        race(dict(inspection_action="update", inspection_id=1, current_meter=11,
                  item_1="fail", decision_1="continue_running"))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM Inspections"), [(1,)])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM MachineFault"), [(1,)])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM WorkOrder"), [(1,)])
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("INSERT INTO Inspections(machine_id,operator_id) VALUES (1,2)")
        self.conn.rollback()
        self.submit(inspection_action="close", inspection_id=1, current_meter=11)
        self.assertEqual(race(self.opening(opening_meter=11, decision_1="down")).count("/machines/1"), 1)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM Inspections"), [(2,)])

    def test_rollback_on_late_failure(self):
        self.conn.execute("""
            CREATE TRIGGER reject_close BEFORE UPDATE OF closed_at ON Inspections
            BEGIN SELECT RAISE(ABORT,'simulated failure'); END
        """)
        before = list(self.conn.iterdump())
        self.assertEqual(self.client.post(self.path, data=self.opening(decision_1="down")).location, self.path)
        self.assertTrue(before == list(self.conn.iterdump()))
        self.submit(**self.opening(item_1="pass"))
        before = list(self.conn.iterdump())
        self.client.post(self.path, data=dict(inspection_id=1, inspection_action="close", current_meter=20,
                                             item_2="fail", notes="Changed"))
        self.assertTrue(before == list(self.conn.iterdump()))

    def test_repair_event_failure_rolls_back(self):
        self.submit(**self.opening(decision_1="down"))
        self.conn.execute("""
            CREATE TRIGGER reject_event BEFORE INSERT ON WorkOrderEvents
            BEGIN SELECT RAISE(ABORT,'simulated failure'); END
        """)
        before = list(self.conn.iterdump())
        with self.assertRaises(sqlite3.IntegrityError):
            record_status_change(self.conn, 1, "repair_complete", 1, company_id=1)
        self.assertTrue(before == list(self.conn.iterdump()))

    def test_owner_scope_revocation_and_stale_close(self):
        self.submit(**self.opening())
        before = list(self.conn.iterdump())
        close = dict(inspection_action="close", current_meter=12, inspection_id=1)
        self.assertEqual(self.operator(2).post(self.path, data=close).status_code, 403)
        self.assertEqual(self.client.post("/machines/2/inspect", data=close).status_code, 404)
        self.client.post(self.path, data=dict(close, inspection_id=2))
        self.assertTrue(before == list(self.conn.iterdump()))
        self.conn.execute("UPDATE Permission SET active=0 WHERE permission_key='inspections.edit_open'")
        self.conn.commit()
        self.assertEqual(self.client.post(self.path, data=close).status_code, 403)
        self.assertEqual(self.rows("SELECT status FROM Inspections"), [("open",)])

    def test_duplicate_legacy_inspections_block_migration(self):
        self.conn.executescript("""
            DROP INDEX one_open_inspection;
            INSERT INTO Inspections(machine_id,operator_id) VALUES(1,1),(1,2);
        """)
        before = list(self.conn.iterdump())
        with self.assertRaises(ValueError):
            migrate(self.database)
        self.assertTrue(before == list(self.conn.iterdump()))

    def test_migrate_old_fault_constraint(self):
        self.submit(**self.opening(decision_1="down"))
        self.repair(1)
        ddl = self.rows("SELECT sql FROM sqlite_master WHERE name='MachineFault'")[0][0]
        triggers = self.rows("SELECT sql FROM sqlite_master WHERE tbl_name='MachineFault' AND type='trigger'")
        self.conn.execute(ddl.replace("MachineFault", "OldFault")[:-1] + ", UNIQUE(machine_id,item_name,status))")
        self.conn.executescript("""
            INSERT INTO OldFault SELECT * FROM MachineFault;
            DROP TABLE MachineFault;
            ALTER TABLE OldFault RENAME TO MachineFault;
            DROP INDEX one_open_inspection;
        """)
        for sql, in triggers:
            self.conn.execute(sql)
        before = self.rows("SELECT * FROM MachineFault")
        self.conn.execute("CREATE INDEX one_open_fault ON MachineFault(status)")
        snapshot = list(self.conn.iterdump())
        with self.assertRaises(ValueError):
            migrate(self.database)
        self.assertTrue(snapshot == list(self.conn.iterdump()))
        self.conn.execute("DROP INDEX one_open_fault")
        migrate(self.database)
        migrate(self.database)
        self.assertEqual(before, self.rows("SELECT * FROM MachineFault"))
        self.assertFalse(self.rows("PRAGMA foreign_key_check"))
        self.assertEqual(self.rows("PRAGMA integrity_check"), [("ok",)])

        self.submit(**self.opening(decision_1="down"))
        self.repair(self.rows("SELECT MAX(work_order_id) FROM WorkOrder")[0][0])
        self.assertEqual(self.state(), "running")

    def test_repaired_prefilled_failure_is_not_a_new_fault(self):
        self.submit(**self.opening())
        self.repair(1)
        self.submit(inspection_action="close", inspection_id=1, current_meter="10.5",
                    item_1="fail", note_1="Loose wire", decision_1="continue_running", item_2="pass")
        self.assertEqual(self.rows("SELECT status FROM MachineFault"), [("closed",)])
        self.assertEqual(self.rows("SELECT status FROM WorkOrder"), [("repair_complete",)])
        self.assertEqual(self.state(), "running")

    def test_zero_meter_and_removed_checklist_item(self):
        self.submit(**self.opening(opening_meter="0"))
        self.conn.execute("UPDATE MachineChecklistItem SET active=0 WHERE master_item_id=1")
        self.conn.commit()
        self.submit(inspection_id=1, inspection_action="close", current_meter=0, item_2="pass")
        self.assertEqual(self.rows("SELECT passed,opening_meter,closing_meter FROM Inspections"), [(0, 0, 0)])
        self.assertEqual(self.rows("SELECT note FROM InspectionItems WHERE item_name='Horn'"), [("Loose wire",)])
        self.assertIn(b"Opening Meter:</strong> 0.0", self.client.get("/inspections/1").data)

    def test_distinct_operators_contend_for_same_machine(self):
        barrier = Barrier(2)
        data = self.opening()

        def start(user):
            client = self.operator(user)
            barrier.wait(timeout=5)
            return client.post(self.path, data=dict(data, notes=str(user))).location

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(start, (1, 2)))
        self.assertEqual(responses.count("/machines/1"), 1)
        winner = responses.index("/machines/1") + 1
        self.assertEqual(self.rows("SELECT operator_id,notes FROM Inspections"), [(winner, str(winner))])
        self.assertEqual(self.rows("SELECT created_by FROM WorkOrder"), [(winner,)])

    def resolution_form(self):
        self.submit(**self.opening())
        self.conn.execute("UPDATE CompanyUser SET active=0 WHERE company_id=1 AND user_id=1")
        self.conn.commit()
        manager = self.operator(2)
        page = manager.get("/inspections/1")
        self.assertIn(b"Mark abandoned", page.data)
        token = re.search(rb'name="csrf_token" value="([^"]+)"', page.data)[1].decode()
        return manager, dict(csrf_token=token, reason=" Operator left the company ", company_id=2, resolved_by=1)

    def test_abandon_preserves_history_and_allows_new_operator(self):
        manager, data = self.resolution_form()
        before = dict(self.conn.execute("SELECT * FROM Inspections").fetchone())
        tables = ("Machine", "InspectionItems", "MachineFault", "WorkOrder", "WorkOrderEvents")
        unchanged = {table: self.rows(f"SELECT * FROM {table}") for table in tables}
        page = manager.post("/inspections/1/resolve-abandoned", data=data, follow_redirects=True)
        self.assertIn(b"Operator left the company", page.data)
        self.assertIn(b"Resolved by Two", page.data)
        self.assertNotIn(b"Mark abandoned", page.data)
        self.assertNotIn(b"<strong>Passed:", page.data)
        self.assertIn(b"Abandoned", manager.get("/inspections").data)
        self.assertIn(b"Abandoned", manager.get("/machines/1").data)
        self.assertEqual(dict(self.conn.execute("SELECT * FROM Inspections").fetchone()),
                         dict(before, status="abandoned"))
        self.assertEqual(unchanged, {table: self.rows(f"SELECT * FROM {table}") for table in tables})
        self.assertEqual(self.rows("""
            SELECT company_id,inspection_id,resolved_by,reason,datetime(resolved_at) IS NOT NULL
            FROM InspectionResolution
        """), [(1, 1, 2, "Operator left the company", 1)])
        manager.post("/inspections/1/resolve-abandoned", data=dict(data, reason="Second request"))
        self.assertEqual(self.rows("SELECT reason FROM InspectionResolution"), [("Operator left the company",)])
        self.assertEqual(manager.post(self.path, data=self.opening(item_1="pass", opening_meter=11)).location,
                         "/machines/1")
        self.assertEqual(self.rows("SELECT operator_id,status FROM Inspections ORDER BY inspection_id"),
                         [(1, "abandoned"), (2, "open")])
        self.assertEqual(self.state(), "running_with_faults")

    def test_resolution_requires_csrf_reason_and_current_grant(self):
        manager, data = self.resolution_form()
        path = "/inspections/1/resolve-abandoned"
        for token in ("", "wrong", "é"):
            self.assertEqual(manager.post(path, data=dict(data, csrf_token=token)).status_code, 400)
        for reason in (None, "   ", "x" * 1001):
            manager.post(path, data=dict(data, reason=reason))
        self.assertFalse(self.rows("SELECT * FROM InspectionResolution"))
        for key in ("inspections.resolve_abandoned", "inspections.view_all"):
            self.conn.execute("UPDATE Permission SET active=(permission_key != ?)", (key,))
            self.conn.commit()
            self.assertNotIn(b"Mark abandoned", manager.get("/inspections/1").data)
            self.assertEqual(manager.post(path, data=data).status_code, 403)
            with self.assertRaises(PermissionError):
                resolve_abandoned_inspection(self.conn, 1, 2, "Left", company_id=1)
        self.assertEqual(self.rows("SELECT status FROM Inspections"), [("open",)])

    def test_resolution_rechecks_eligibility_and_company(self):
        manager, data = self.resolution_form()
        self.conn.execute("UPDATE CompanyUser SET active=1 WHERE user_id=1")
        self.conn.execute("INSERT INTO Inspections(machine_id,operator_id) VALUES(2,1)")
        self.conn.commit()
        self.assertNotIn(b"Mark abandoned", manager.get("/inspections/1").data)
        manager.post("/inspections/1/resolve-abandoned", data=data)
        self.assertEqual(manager.post("/inspections/2/resolve-abandoned", data=data).status_code, 400)
        with self.assertRaises(LookupError):
            resolve_abandoned_inspection(self.conn, 2, 2, "Left", company_id=1)
        self.assertEqual(self.rows("SELECT status FROM Inspections"), [("open",), ("open",)])
        self.assertFalse(self.rows("SELECT * FROM InspectionResolution"))

    def test_resolution_rolls_back_and_supports_missing_membership(self):
        self.conn.executescript("""
            INSERT INTO Inspections(machine_id,operator_id) VALUES(2,1);
            CREATE TRIGGER block_abandon BEFORE UPDATE OF status ON Inspections
            BEGIN SELECT RAISE(ABORT, 'simulated failure'); END;
        """)
        with self.assertRaises(sqlite3.IntegrityError):
            resolve_abandoned_inspection(self.conn, 1, 2, "Left", company_id=2)
        self.assertFalse(self.rows("SELECT * FROM InspectionResolution"))
        self.conn.execute("DROP TRIGGER block_abandon")
        resolve_abandoned_inspection(self.conn, 1, 2, "Left", company_id=2)
        self.assertEqual(self.rows("SELECT status,closed_at,closing_meter FROM Inspections"),
                         [("abandoned", None, None)])

    def test_resolution_migration_does_not_grant_or_resolve(self):
        self.conn.executescript("""
            DROP TABLE InspectionResolution;
            DELETE FROM Permission WHERE permission_key='inspections.resolve_abandoned';
            INSERT INTO Inspections(machine_id,operator_id) VALUES(2,1);
        """)
        grants = self.rows("SELECT * FROM CompanyUserPermission")
        migrate_resolution(self.database)
        migrate_resolution(self.database)
        self.assertEqual(self.rows("SELECT * FROM CompanyUserPermission"), grants)
        self.assertEqual(self.rows("SELECT status FROM Inspections"), [("open",)])
        self.assertFalse(self.rows("SELECT * FROM InspectionResolution"))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM Permission WHERE permission_key='inspections.resolve_abandoned'"),
                         [(1,)])
        self.assertFalse(self.rows("PRAGMA foreign_key_check"))
