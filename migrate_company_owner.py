"""Explicitly designate one existing administrator. Never infer ownership from role labels."""
import argparse
import sqlite3
from contextlib import closing
from pathlib import Path

from fleetmind_db import create_management_tables
from logic_mods.company import get_company_owner


def migrate(database, company_id, company_user_id, email):
    with closing(sqlite3.connect(Path(database).resolve().as_uri() + "?mode=rw", uri=True)) as conn, conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        create_management_tables(conn)
        row = conn.execute("""
            SELECT cu.user_id FROM CompanyUser cu JOIN User u ON u.user_id = cu.user_id
            WHERE cu.company_id = ? AND cu.company_user_id = ? AND u.email = ?
        """, (company_id, company_user_id, email)).fetchone()
        if not row:
            raise ValueError("Confirm the company, membership ID and account email.")
        conn.execute("""
            INSERT INTO CompanyOwner (company_id, user_id) VALUES (?, ?)
            ON CONFLICT(company_id) DO NOTHING
        """, (company_id, row["user_id"]))
        if get_company_owner(conn, company_id=company_id) != row["user_id"]:
            raise ValueError("Owner conflict or ineligible administrator. No changes saved.")
        if conn.execute("PRAGMA foreign_key_check").fetchone() or conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Database validation failed.")
        return row["user_id"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database")
    parser.add_argument("--company-id", type=int, required=True)
    parser.add_argument("--company-user-id", type=int, required=True)
    parser.add_argument("--email", required=True)
    args = parser.parse_args()
    owner = migrate(args.database, args.company_id, args.company_user_id, args.email)
    print(f"Verified company {args.company_id} owner user ID {owner}.")
