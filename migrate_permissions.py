"""Install missing permission definitions without changing grants or existing definitions."""

import argparse
import sqlite3
from contextlib import closing
from pathlib import Path

from logic_mods.permissions import PERMISSIONS


def install_definitions(conn, *, only=None):
    """Use the caller’s transaction so approved grants can be verified before commit."""
    cur = conn.cursor()
    cur.executemany("""
        INSERT INTO Permission (permission_key, name, description, active)
        SELECT ?, ?, ?, 1
        WHERE NOT EXISTS (SELECT 1 FROM Permission WHERE permission_key = ?)
    """, [(key, name, description, key) for key, name, description in PERMISSIONS if only is None or key == only])
    return cur.rowcount


def migrate(database):
    uri = Path(database).resolve().as_uri() + "?mode=rw"
    with closing(sqlite3.connect(uri, uri=True)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        added = install_definitions(conn)
        if conn.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Foreign key validation failed.")
        if conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("Database integrity check failed.")
        return added


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    args = parser.parse_args()
    print(f"Added {migrate(args.database)} definitions. No grants changed.")
