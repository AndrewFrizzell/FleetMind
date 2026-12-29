"""Assign a single company's legacy dataset to an explicitly selected company.

Run on a backup copy first. Existing writers must supply company_id after migration.
This step establishes ownership, not read filtering or membership enforcement.
"""

import argparse
import sqlite3
from contextlib import closing
from pathlib import Path


from fleetmind_db import (
    INVALID_LINKS, OWNED_TABLES, create_company_constraints, create_tables,
    normalized_identifier
)

REBUILD_TABLES = OWNED_TABLES + ("WorkOrder",)
INHERITED_TABLES = (
    "JobEvent", "MachineChecklistItem", "Inspections", "InspectionItems",
    "MachineFault", "MaintenanceSchedule", "WorkOrder", "WorkOrderComment",
    "WorkOrderEvents", "WorkOrderPart", "PartMachineCompatibility"
)
SHARED_TABLES = ("Company", "User", "Permission", "CompanyUser", "CompanyUserPermission")


def record_counts(conn):
    return {
        table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in OWNED_TABLES + INHERITED_TABLES + SHARED_TABLES
    }


def verify_database(conn):
    if conn.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("Foreign key violations found.")
    if [row[0] for row in conn.execute("PRAGMA integrity_check")] != ["ok"]:
        raise ValueError("Database integrity check failed.")

    # WorkOrder.maintenance_id has no declared foreign key in the legacy schema.
    if conn.execute("""
        SELECT 1 FROM WorkOrder w
        LEFT JOIN MaintenanceSchedule s ON s.maintenance_id = w.maintenance_id
        WHERE w.maintenance_id IS NOT NULL
          AND (s.machine_id IS NULL OR s.machine_id != w.machine_id)
        LIMIT 1
    """).fetchone():
        raise ValueError("Invalid work order maintenance link.")


def rebuild_table(conn, schema, table, company_id):
    # Use the fresh schema so CHECK, UNIQUE and foreign keys stay identical.
    ddl = schema.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
    ).fetchone()[0]
    conn.execute(ddl.replace(f"CREATE TABLE {table}", f"CREATE TABLE new_{table}", 1))
    columns = [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]
    target = [row[1] for row in schema.execute(f"PRAGMA table_info({table})")]
    values = []
    params = []
    if table in OWNED_TABLES and "company_id" not in columns:
        columns.append("company_id")
        params.append(company_id)
    if set(columns) != set(target):
        raise ValueError(f"Unexpected columns on {table}.")
    for column in target:
        if column == "company_id" and params:
            values.append("?")
        elif column in ("serial_number", "vin_number"):
            values.append(normalized_identifier(column))
        else:
            values.append(column)

    sequence = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = ?", (table,)).fetchone()
    conn.execute(f"""
        INSERT INTO new_{table} ({", ".join(target)})
        SELECT {", ".join(values)} FROM {table}
    """, params)
    conn.execute(f"DROP TABLE {table}")
    conn.execute(f"ALTER TABLE new_{table} RENAME TO {table}")
    if sequence:
        conn.execute("UPDATE sqlite_sequence SET seq = max(seq, ?) WHERE name = ?",
                     (sequence[0], table))


def check_source(conn, company_id):
    owned = []
    for table in REBUILD_TABLES:
        # Never silently discard custom indexes or triggers during the rebuild.
        known = {f"idx_{table}_company_id", f"require_{table}_company",
                 f"preserve_{table}_company"}
        for name, in conn.execute("""
            SELECT name FROM sqlite_master WHERE tbl_name = ?
            AND type IN ('index', 'trigger') AND sql IS NOT NULL
        """, (table,)):
            if name not in known:
                raise ValueError(f"Unexpected schema object {name}. Check migration state.")
        for column in conn.execute(f"PRAGMA table_info({table})"):
            if column[1] == "company_id":
                if column[3]:
                    raise ValueError(f"{table} already migrated.")
                owned.append(table)
                if conn.execute(
                    f"SELECT 1 FROM {table} WHERE company_id IS NOT ? LIMIT 1",
                    (company_id,)
                ).fetchone():
                    raise ValueError(f"Conflicting existing ownership on {table}.")
    if owned and set(owned) != set(OWNED_TABLES):
        raise ValueError("Incomplete ownership schema.")


def migrate(database, company_id):
    # mode=rw prevents a mistyped path from creating an empty database.
    uri = Path(database).resolve().as_uri() + "?mode=rw"
    with closing(sqlite3.connect(uri, uri=True)) as conn, conn:
        # SQLite table rebuilds require disabling FK actions on this private
        # connection before BEGIN. Check all references before committing.
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("BEGIN IMMEDIATE")
        if not conn.execute(
            "SELECT 1 FROM Company WHERE company_id = ?", (company_id,)
        ).fetchone():
            raise ValueError("Select an existing company.")

        check_source(conn, company_id)
        verify_database(conn)
        before = record_counts(conn)
        with closing(sqlite3.connect(":memory:")) as schema:
            create_tables(schema)
            for table in REBUILD_TABLES:
                rebuild_table(conn, schema, table, company_id)
        create_company_constraints(conn)
        for table, invalid in INVALID_LINKS.items():
            if conn.execute(f"SELECT 1 FROM {table} AS NEW WHERE {invalid} LIMIT 1").fetchone():
                raise ValueError(f"Incompatible relationship on {table}.")
        for table in OWNED_TABLES:
            if conn.execute(
                f"SELECT 1 FROM {table} WHERE company_id IS NOT ? LIMIT 1",
                (company_id,)
            ).fetchone():
                raise ValueError(f"Ownership verification failed for {table}.")
        if record_counts(conn) != before:
            raise ValueError("Record counts changed.")
        verify_database(conn)
        return before


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--company-id", required=True, type=int,
                        help="Existing company that owns ALL legacy operational data")
    args = parser.parse_args()
    try:
        counts = migrate(args.database, args.company_id)
    except (sqlite3.Error, ValueError, OverflowError) as error:
        parser.error(str(error))
    print(f"Verified {sum(counts.values())} records across {len(counts)} tables.")
    print(f"Assigned legacy operational data to company {args.company_id}.")


if __name__ == "__main__":
    main()
