"""Add the maintenance editor definition and prevent duplicate active orders. Optional audited demo grant."""
import argparse
import sqlite3
from contextlib import closing
from pathlib import Path

from fleetmind_db import create_maintenance_index
from migrate_abandoned_inspections import grant_verified_owner, rebuild_audit
from migrate_permissions import install_definitions
from migrate_company_ownership import verify_database


def install(conn, *, grant_demo_owner=False):
    if not conn.in_transaction or not conn.execute("PRAGMA foreign_keys").fetchone()[0]:
        raise ValueError("An explicit transaction with foreign keys enabled is required.")
    verify_database(conn)
    create_maintenance_index(conn)
    if "enabled" not in [row[1] for row in conn.execute("PRAGMA table_info(PartMachineCompatibility)")]:
        conn.execute("""
            ALTER TABLE PartMachineCompatibility ADD COLUMN enabled INTEGER NOT NULL
            DEFAULT 1 CHECK(enabled IN (0,1))
        """)
    install_definitions(conn, only="maintenance.edit")
    schema = conn.execute("SELECT sql FROM sqlite_master WHERE name='PermissionChange'").fetchone()[0]
    if "migrate_maintenance.py" not in schema:
        columns = [row[1] for row in conn.execute("PRAGMA table_info(PermissionChange)")]
        fields = "change_id, company_id, actor_user_id, target_user_id, permission_key, action, changed_at, migration_source"
        rebuild_audit(conn, columns, fields)
    if grant_demo_owner:
        grant_verified_owner(conn, "maintenance.edit", "migrate_maintenance.py")
    verify_database(conn)


def migrate(database, *, grant_demo_owner=False):
    uri = Path(database).resolve().as_uri() + "?mode=rw"
    with closing(sqlite3.connect(uri, uri=True)) as conn, conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("BEGIN IMMEDIATE")
        install(conn, grant_demo_owner=grant_demo_owner)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--grant-demo-owner", action="store_true")
    args = parser.parse_args()
    migrate(args.database, grant_demo_owner=args.grant_demo_owner)
