"""Install resolution support. The explicit demo rollout also records an approved owner grant."""
import argparse
import sqlite3
from contextlib import closing
from pathlib import Path

from fleetmind_db import create_inspection_resolution, create_management_tables
from logic_mods.company import get_company_owner
from logic_mods.permissions import RESOLVE_ABANDONED
from migrate_company_ownership import verify_database


def _upgrade_audit(conn):
    columns = [row[1] for row in conn.execute("PRAGMA table_info(PermissionChange)")]
    if "migration_source" in columns:
        return
    fields = "change_id, company_id, actor_user_id, target_user_id, permission_key, action, changed_at"
    rebuild_audit(conn, columns, fields)


def rebuild_audit(conn, columns, fields):
    if columns != fields.split(", ") or conn.execute("""
        SELECT 1 FROM sqlite_master WHERE name != 'PermissionChange'
        AND lower(sql) LIKE '%permissionchange%'
    """).fetchone():
        raise ValueError("Unexpected permission audit schema. Review before migration.")
    previous = conn.execute("SELECT * FROM PermissionChange ORDER BY change_id").fetchall()
    sequence = conn.execute("SELECT seq FROM sqlite_sequence WHERE name='PermissionChange'").fetchone()
    conn.execute("ALTER TABLE PermissionChange RENAME TO PreviousPermissionChange")
    create_management_tables(conn)
    conn.execute(f"INSERT INTO PermissionChange ({fields}) SELECT {fields} FROM PreviousPermissionChange")
    if previous != conn.execute(f"SELECT {fields} FROM PermissionChange ORDER BY change_id").fetchall():
        raise ValueError("Permission history changed.")
    if sequence:
        conn.execute("UPDATE sqlite_sequence SET seq=max(seq, ?) WHERE name='PermissionChange'", (sequence[0],))
    conn.execute("DROP TABLE PreviousPermissionChange")


def grant_verified_owner(conn, key, source):
    owner = conn.execute("""
        SELECT 1 FROM CompanyUser cu JOIN User u ON u.user_id=cu.user_id
        WHERE cu.company_id=1 AND cu.company_user_id=1 AND cu.user_id=6
            AND u.email='admin@fleetmind.test'
    """).fetchone()
    if not owner or get_company_owner(conn, company_id=1) != 6:
        raise ValueError("Demo owner identity or eligibility mismatch.")
    definition = conn.execute("""
        SELECT permission_id FROM Permission WHERE permission_key=? AND active=1
    """, (key,)).fetchone()
    if not definition:
        raise ValueError("Permission is missing or disabled.")
    if conn.execute("SELECT 1 FROM CompanyUserPermission WHERE permission_id=?", (definition[0],)).fetchone():
        raise ValueError("Permission grants already exist. Review before proceeding.")
    conn.execute("""
        INSERT INTO CompanyUserPermission (company_user_id, permission_id) VALUES (1, ?)
    """, (definition[0],))
    conn.execute("""
        INSERT INTO PermissionChange
            (company_id, actor_user_id, target_user_id, permission_key, action, migration_source)
        VALUES (1, NULL, 6, ?, 'grant', ?)
    """, (key, source))


def migrate(database, *, grant_demo_owner=False):
    uri = Path(database).resolve().as_uri() + "?mode=rw"
    with closing(sqlite3.connect(uri, uri=True)) as conn, conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        verify_database(conn)
        create_inspection_resolution(conn)
        conn.execute("""
            INSERT INTO Permission (permission_key, name, description)
            SELECT ?, ?, ? WHERE NOT EXISTS (SELECT 1 FROM Permission WHERE permission_key = ?)
        """, (*RESOLVE_ABANDONED, RESOLVE_ABANDONED[0]))
        if grant_demo_owner:
            _upgrade_audit(conn)
            grant_verified_owner(conn, RESOLVE_ABANDONED[0], "migrate_abandoned_inspections.py")
        verify_database(conn)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--grant-demo-owner", action="store_true", help="One-time audited grant for verified demo owner")
    args = parser.parse_args()
    migrate(args.database, grant_demo_owner=args.grant_demo_owner)
    print("Resolution migration complete. No inspections changed.")
