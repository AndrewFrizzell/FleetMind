"""Allow repeat repairs without discarding any historical fault or inspection."""
import argparse
import sqlite3
from contextlib import closing
from pathlib import Path

from fleetmind_db import create_inspection_indexes, create_tables
from migrate_company_ownership import rebuild_table, verify_database


def _fault_schema(conn):
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='MachineFault'").fetchone()
    if not sql:
        raise ValueError("Missing MachineFault table.")
    return "".join(sql[0].replace('"', '').lower().split())


def migrate(database):
    uri = Path(database).resolve().as_uri() + "?mode=rw"
    with closing(sqlite3.connect(uri, uri=True)) as conn, conn, closing(sqlite3.connect(":memory:")) as fresh:
        create_tables(fresh)
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        verify_database(conn)
        if conn.execute("""
            SELECT machine_id FROM Inspections WHERE status = 'open'
            GROUP BY machine_id HAVING COUNT(*) > 1
        """).fetchone():
            raise ValueError("Duplicate open inspections require individual review.")
        expected = _fault_schema(fresh)
        original = _fault_schema(conn)
        legacy = expected[:-1] + ",unique(machine_id,item_name,status))"
        if original not in (expected, legacy):
            raise ValueError("Unexpected MachineFault schema. Review before migration.")
        if original == legacy:
            # DROP TABLE must never cascade into a custom dependent table.
            if conn.execute("""
                SELECT 1 FROM sqlite_master s, pragma_foreign_key_list(s.name) fk
                WHERE s.type = 'table' AND lower(fk."table") = 'machinefault'
            """).fetchone():
                raise ValueError("Unexpected references to MachineFault. Review before migration.")
            # Preserve existing triggers and explicit indexes, including company isolation.
            objects = conn.execute("""
                SELECT sql FROM sqlite_master WHERE tbl_name='MachineFault'
                AND type IN ('trigger','index') AND sql IS NOT NULL ORDER BY rowid
            """).fetchall()
            before = conn.execute("SELECT * FROM MachineFault ORDER BY fault_id").fetchall()
            rebuild_table(conn, fresh, "MachineFault", None)
            for sql, in objects:
                conn.execute(sql)
            if conn.execute("SELECT * FROM MachineFault ORDER BY fault_id").fetchall() != before:
                raise ValueError("Fault history changed.")
        create_inspection_indexes(conn)
        for name, sql in fresh.execute("""
            SELECT name, sql FROM sqlite_master WHERE type='index'
            AND tbl_name IN ('MachineFault','Inspections') AND sql IS NOT NULL
        """):
            if conn.execute("SELECT sql FROM sqlite_master WHERE name=?", (name,)).fetchone() != (sql,):
                raise ValueError(f"Unexpected index definition for {name}.")
        verify_database(conn)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    migrate(parser.parse_args().database)
    print("Inspection and fault constraints verified.")
