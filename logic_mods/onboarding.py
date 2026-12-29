import re
import sqlite3
import time
from contextlib import closing
from hashlib import sha256

from werkzeug.security import generate_password_hash

import fleetmind_db


WINDOW_SECONDS = 15 * 60


def retry_after(address, user_id=None):
    """Count attempts across sessions and Flask workers in a separate SQLite file."""
    address_key = sha256(address.encode()).hexdigest()
    limits = [("register:" + address_key, 5)]
    if user_id is not None:
        limits = [("join:" + address_key, 30), (f"account:{user_id}", 10)]

    with closing(sqlite3.connect(str(fleetmind_db.DB_PATH) + ".limits.db")) as conn, conn:
        cur = conn.cursor()
        cur.execute("BEGIN IMMEDIATE")
        now = int(time.time())
        cur.execute("CREATE TABLE IF NOT EXISTS Attempt (bucket TEXT, attempted_at INTEGER)")
        cur.execute("DELETE FROM Attempt WHERE attempted_at <= ?", (now - WINDOW_SECONDS,))
        wait = 0
        for bucket, limit in limits:
            cur.execute("SELECT COUNT(*), MIN(attempted_at) FROM Attempt WHERE bucket = ?", (bucket,))
            count, oldest = cur.fetchone()
            if count >= limit:
                wait = max(wait, oldest + WINDOW_SECONDS - now)
        if not wait:
            cur.executemany("INSERT INTO Attempt VALUES (?, ?)", [(key, now) for key, _ in limits])
        return wait


def normalize_email(email):
    email = email.strip().lower()
    local, _, domain = email.partition("@")
    labels = domain.split(".")
    if (len(email) > 254 or not 1 <= len(local) <= 64
            or not re.fullmatch(r"[a-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[a-z0-9!#$%&'*+/=?^_`{|}~-]+)*", local)
            or len(labels) < 2 or labels[-1].isdigit()
            or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                   for label in labels)):
        raise ValueError("Enter a valid email address.")
    return email


def register_account(conn, name, email, password, confirmation):
    name = name.strip()
    if not 1 <= len(name) <= 100 or not name.isprintable():
        raise ValueError("Enter a name of up to 100 characters.")
    email = normalize_email(email)
    if not 15 <= len(password) <= 256:
        raise ValueError("Use a password of 15 to 256 characters.")
    if password != confirmation:
        raise ValueError("Passwords must match.")

    # The legacy role is required for dashboard layout only.
    password_hash = generate_password_hash(password, method="scrypt")
    with conn:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO User (name, email, role, password_hash)
            SELECT ?, ?, 'operator', ?
            WHERE NOT EXISTS (SELECT 1 FROM User WHERE lower(trim(email)) = ?)
        """, (name, email, password_hash, email))


def request_membership(conn, user_id, access_code):
    access_code = access_code.strip()
    if not access_code or len(access_code) > 256:
        return False
    with conn:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO CompanyUser (company_id, user_id, membership_status)
            SELECT c.company_id, u.user_id, 'pending'
            FROM Company c JOIN User u ON u.user_id = ?
            WHERE u.active = 1 AND c.access_code = ? AND c.active = 1
                AND c.subscription_status IN ('trial', 'active')
            ON CONFLICT(company_id, user_id) DO NOTHING
        """, (user_id, access_code))
        return cur.rowcount == 1


def pending_requests(conn, user_id):
    cur = conn.cursor()
    cur.execute("""
        SELECT COUNT(*) FROM CompanyUser
        WHERE user_id = ? AND membership_status = 'pending' AND active = 1
    """, (user_id,))
    return cur.fetchone()[0]
