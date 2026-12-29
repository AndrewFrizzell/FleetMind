import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from fleetmind_db import create_tables
from migrate_company_ownership import OWNED_TABLES, migrate, record_counts, verify_database


def create_legacy_tables(conn):
    # Reproduce the pre-ownership schema without reading the working database.
    with closing(sqlite3.connect(":memory:")) as fresh:
        create_tables(fresh)
        for sql, in fresh.execute("""
            SELECT sql FROM sqlite_master WHERE type = 'table' AND name != 'sqlite_sequence'
        """):
            sql = sql.replace("company_id INTEGER NOT NULL REFERENCES Company(company_id),", "")
            sql = sql.replace(
                "maintenance_id INTEGER REFERENCES MaintenanceSchedule(maintenance_id)",
                "maintenance_id INTEGER"
            )
            for column in ("unit_number", "serial_number", "vin_number", "name"):
                unique = f"UNIQUE(company_id, {column})"
                if unique in sql:
                    sql = sql.replace(f"{column} TEXT", f"{column} TEXT UNIQUE")
                    sql = sql.replace(unique + ",", "").replace(",\n        " + unique, "")
            conn.execute(sql)


def schema(conn):
    return {
        name: "".join(sql.replace('"', '').split())
        for name, sql in conn.execute("SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL")
    }


class CompanyOwnershipTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "legacy.db"
        self.legacy = sqlite3.connect(self.database)
        self.fresh = sqlite3.connect(":memory:")
        self.addCleanup(self.legacy.close)
        self.addCleanup(self.fresh.close)
        create_legacy_tables(self.legacy)
        create_tables(self.fresh)
        for conn in (self.legacy, self.fresh):
            conn.execute("PRAGMA foreign_keys = ON")
            conn.executescript("""
                INSERT INTO Company (company_id, name, access_code)
                VALUES (1, 'First', 'one'), (2, 'Second', 'two');
                INSERT INTO User (user_id, name, email, role, password_hash)
                VALUES (8, 'Former', 'former@example.test', 'operator', 'unused');
            """)

    def test_history_and_schema(self):
        self.legacy.executescript("""
            INSERT INTO Machine (machine_id, unit_number, serial_number, vin_number,
                                 department, type, meter_type, status)
            VALUES (45, 'A', '', '   ', 'Shop', 'Truck', 'miles', 'active');
            INSERT INTO WorkOrder (work_order_id, machine_id, created_by) VALUES (72, 45, 8);
            INSERT INTO UserShift (user_id) VALUES (8);
            UPDATE sqlite_sequence SET seq = 90 WHERE name = 'Machine';
        """)
        before = record_counts(self.legacy)
        migrate(self.database, 2)
        self.assertEqual(before, record_counts(self.legacy))
        self.assertEqual(schema(self.legacy), schema(self.fresh))
        self.assertEqual(self.legacy.execute("""
            SELECT m.machine_id, m.company_id, serial_number, vin_number,
                   w.work_order_id, w.created_by, s.company_id
            FROM Machine m JOIN WorkOrder w USING(machine_id)
            JOIN UserShift s ON s.user_id = w.created_by
        """).fetchone(), (45, 2, None, None, 72, 8, 2))
        self.assertEqual(self.legacy.execute(
            "SELECT seq FROM sqlite_sequence WHERE name='Machine'"
        ).fetchone(), (90,))
        self.assertEqual(before["CompanyUser"], 0)
        verify_database(self.legacy)

    def test_selection_and_repeat(self):
        for company_id in (None, 99):
            with self.assertRaises(ValueError):
                migrate(self.database, company_id)
        migrate(self.database, 1)
        with self.assertRaises(ValueError):
            migrate(self.database, 2)

    def test_phase_one(self):
        for table in OWNED_TABLES:
            self.legacy.execute(f"ALTER TABLE {table} ADD COLUMN company_id INTEGER REFERENCES Company")
        self.legacy.execute("INSERT INTO Part (name, company_id) VALUES ('Filter', 2)")
        self.legacy.commit()
        with self.assertRaises(ValueError):
            migrate(self.database, 1)
        migrate(self.database, 2)
        self.assertEqual(schema(self.legacy), schema(self.fresh))

    def test_rollback(self):
        self.legacy.execute("CREATE TABLE new_Part (id INTEGER)")
        before = list(self.legacy.iterdump())
        with self.assertRaises(sqlite3.OperationalError):
            migrate(self.database, 2)
        self.assertEqual(list(self.legacy.iterdump()), before)

    def test_two_companies(self):
        migrate(self.database, 2)
        for conn in (self.fresh, self.legacy):
            for company in (1, 2):
                conn.execute("INSERT INTO Job (company_id, name, foreman_id) VALUES (?, 'Site', 8)", (company,))
                conn.execute("""
                    INSERT INTO Machine (company_id, unit_number, serial_number, vin_number,
                                         department, type, meter_type, status, current_job_id)
                    VALUES (?, 'A', 'S', 'V', 'Shop', 'Truck', 'miles', 'active', ?)
                """, (company, company))
                conn.execute("INSERT INTO MasterChecklistItem (company_id, name) VALUES (?, 'Oil')", (company,))
                conn.execute("INSERT INTO Part (company_id, name) VALUES (?, 'Belt')", (company,))
                conn.execute("INSERT INTO WorkOrder (machine_id, created_by) VALUES (?, 8)", (company,))
                conn.execute("""
                    INSERT INTO MaintenanceSchedule (machine_id, name, interval_type, interval_value)
                    VALUES (?, 'Service', 'days', 10)
                """, (company,))
            conn.executescript("""
                INSERT INTO Machine (company_id, unit_number, serial_number, vin_number,
                                     department, type, meter_type, status)
                VALUES (1, 'B', '', ' ', 'Shop', 'Truck', 'miles', 'active'),
                       (1, 'C', '', ' ', 'Shop', 'Truck', 'miles', 'active');
                UPDATE Machine SET serial_number = char(9), vin_number = '' WHERE machine_id = 3;
                INSERT INTO WorkOrderPart (work_order_id, part_id, description) VALUES (1, 1, 'Belt');
                INSERT INTO Inspections (machine_id, operator_id, job_id) VALUES (1, 8, 1);
            """)
            self.assertEqual(conn.execute("""
                SELECT count(*) FROM Machine WHERE serial_number IS NULL AND vin_number IS NULL
            """).fetchone(), (2,))
            for sql in (
                "UPDATE Machine SET unit_number='A' WHERE machine_id=3",
                "UPDATE Machine SET serial_number='S' WHERE machine_id=3",
                "UPDATE Machine SET vin_number='V' WHERE machine_id=3",
                "INSERT INTO MasterChecklistItem (company_id, name) VALUES (1, 'Oil')",
                "INSERT INTO Part (name) VALUES ('Belt')",
                "INSERT INTO Part (company_id, name) VALUES (99, 'Belt')",
                "UPDATE Part SET company_id=2 WHERE part_id=1",
                "UPDATE OR REPLACE Part SET part_id=2 WHERE part_id=1",
                "UPDATE WorkOrderPart SET work_order_id=2",
                "INSERT OR REPLACE INTO Part (part_id, company_id, name) VALUES (1, 2, 'Belt')",
                "UPDATE Machine SET current_job_id=2 WHERE machine_id=1",
                "UPDATE Inspections SET job_id=2",
                "INSERT INTO MachineChecklistItem (machine_id, master_item_id) VALUES (1, 2)",
                "INSERT INTO PartMachineCompatibility (machine_id, part_id) VALUES (1, 2)",
                "UPDATE WorkOrderPart SET part_id=2",
                "UPDATE WorkOrder SET machine_id=2 WHERE work_order_id=1",
                "UPDATE WorkOrder SET maintenance_id=2 WHERE work_order_id=1",
                "UPDATE MaintenanceSchedule SET open_work_order_id=2 WHERE maintenance_id=1",
                "INSERT INTO MachineFault (machine_id, item_name, work_order_id) VALUES (1, 'Oil', 2)"
            ):
                with self.subTest(sql=sql), self.assertRaises(sqlite3.IntegrityError):
                    conn.execute(sql)
            verify_database(conn)


if __name__ == "__main__":
    unittest.main()
