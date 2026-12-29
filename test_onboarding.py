import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from werkzeug.security import check_password_hash

import fleetmind_db
from logic_mods.onboarding import normalize_email, retry_after
from web.app import app


class OnboardingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        db = patch.object(fleetmind_db, "DB_PATH", str(Path(folder.name) / "test.db"))
        db.start()
        self.addCleanup(db.stop)
        self.conn = fleetmind_db.get_connection()
        self.addCleanup(self.conn.close)
        fleetmind_db.create_tables(self.conn)
        self.conn.executemany("INSERT INTO Company(name, access_code) VALUES (?, ?)",
                              [("Private Alpha", "SecretA"), ("Private Beta", "SecretB")])
        self.conn.commit()
        self.client = app.test_client()
        self.form = dict(name=" New User ", email=" Test+1@Example.COM ",
                         password="a long test password", confirm_password="a long test password",
                         role="equipment_manager", permissions="users.manage", company_id=2)

    def token(self, path):
        page = self.client.get(path)
        self.assertEqual(page.status_code, 200)
        return re.search(rb'name="csrf_token" value="([^"]+)"', page.data)[1].decode()

    def submit(self, path, **fields):
        return self.client.post(path, data=dict(fields, csrf_token=self.token(path)),
                                follow_redirects=True)

    def login(self):
        self.submit("/register", **self.form)
        return self.client.post("/login", data=self.form, follow_redirects=True)

    def test_registration(self):
        self.assertIn(b"Join a company", self.login().data)
        self.submit("/register", **dict(self.form, email="test+1@example.com", name="Other"))
        user, = self.conn.execute("SELECT * FROM User")
        self.assertEqual((user["name"], user["email"], user["role"]),
                         ("New User", "test+1@example.com", "operator"))
        self.assertTrue(user["password_hash"].startswith("scrypt:"))
        self.assertTrue(check_password_hash(user["password_hash"], self.form["password"]))
        self.assertFalse(self.conn.execute("SELECT 1 FROM CompanyUser").fetchall())

    def test_invalid_registration(self):
        for field, value in [("name", " "), ("password", "short"), ("email", "x@bad"),
                             ("confirm_password", ""), ("confirm_password", "something else")]:
            self.submit("/register", **dict(self.form, **{field: value}))
        self.assertFalse(self.conn.execute("SELECT 1 FROM User").fetchall())
        for email in ("", "a..b@example.com", "a@-bad.org", "a@@bad.org", "a@b..com", "a b@b.com"):
            with self.assertRaises(ValueError):
                normalize_email(email)

    def test_csrf_and_account_required(self):
        self.assertEqual(self.client.get("/join-company").status_code, 302)
        token = self.token("/register")
        self.assertEqual(app.test_client().post("/register", data=dict(self.form, csrf_token=token)).status_code, 400)
        self.assertEqual(self.client.post("/register", data=self.form).status_code, 400)
        self.login()
        self.token("/join-company")
        for bad in ("", self.token("/register"), "é"):
            response = self.client.post("/join-company", data=dict(access_code="SecretA", csrf_token=bad))
            self.assertEqual(response.status_code, 400)
        self.assertFalse(self.conn.execute("SELECT 1 FROM CompanyUser").fetchall())

    def test_pending_and_additional_companies(self):
        self.login()
        page = self.submit("/join-company", access_code=" SecretA ", user_id=88, company_id=2,
                           membership_status="approved", display_role="Admin", permissions="users.manage")
        self.assertIn(b"Pending approval (1)", page.data)
        self.assertNotIn(b"Private", page.data)
        self.assertNotIn(b"SecretA", page.data)
        self.submit("/join-company", access_code="SecretA")
        self.assertIn(b"Pending approval (1)", self.client.get("/select-company").data)
        self.assertEqual(self.client.get("/dashboard").status_code, 403)
        self.assertEqual(self.client.post("/select-company", data=dict(company_id=1)).status_code, 403)
        self.submit("/join-company", access_code="SecretB")
        self.assertIn(b"Pending approval (2)", self.client.get("/select-company").data)
        rows = self.conn.execute("SELECT company_id,user_id,membership_status,display_role FROM CompanyUser")
        self.assertEqual(list(map(tuple, rows)), [(1, 1, "pending", None), (2, 1, "pending", None)])
        self.assertFalse(self.conn.execute("SELECT 1 FROM CompanyUserPermission").fetchall())
        self.assertFalse(self.conn.execute("PRAGMA foreign_key_check").fetchall())

    def test_existing_memberships_and_selected_company(self):
        self.login()
        self.conn.execute("INSERT INTO CompanyUser(company_id,user_id,membership_status) VALUES(1,1,'approved')")
        self.conn.commit()
        self.client.get("/select-company")
        self.submit("/join-company", access_code="SecretB")
        with self.client.session_transaction() as session:
            self.assertEqual(session["company_id"], 1)
        for status, active in [("approved", 1), ("approved", 0), ("rejected", 1), ("pending", 0)]:
            self.conn.execute("UPDATE CompanyUser SET membership_status=?, active=? WHERE company_id=1",
                              (status, active))
            self.conn.commit()
            before = self.conn.execute("SELECT * FROM CompanyUser").fetchall()
            self.submit("/join-company", access_code="SecretA")
            self.assertEqual(before, self.conn.execute("SELECT * FROM CompanyUser").fetchall())

    def test_unavailable_company_and_account(self):
        self.login()
        self.conn.execute("UPDATE Company SET active=0 WHERE company_id=1")
        self.conn.execute("UPDATE Company SET subscription_status='suspended' WHERE company_id=2")
        self.conn.commit()
        for code in ("SecretA", "SecretB", "unknown", ""):
            page = self.submit("/join-company", access_code=code)
            self.assertIn(b"Unable to submit", page.data)
            self.assertNotIn(b"Private", page.data)
        token = self.token("/join-company")
        self.conn.execute("UPDATE Company SET active=1")
        self.conn.execute("UPDATE User SET active=0")
        self.conn.commit()
        response = self.client.post("/join-company", data=dict(access_code="SecretA", csrf_token=token))
        self.assertTrue(response.location.endswith("/login"))
        self.assertFalse(self.conn.execute("SELECT 1 FROM CompanyUser").fetchall())

    def test_attempt_limits(self):
        self.login()
        signed_in = self.client
        for _ in range(4):
            self.client = app.test_client()
            self.submit("/register", name="")
        self.assertEqual(self.submit("/register", **self.form).status_code, 429)
        self.client = signed_in
        for _ in range(10):
            self.assertEqual(self.submit("/join-company", access_code="bad").status_code, 200)
        response = self.client.post("/join-company", data=dict(csrf_token=self.token("/join-company"),
                                    access_code="SecretA"), environ_overrides={"REMOTE_ADDR": "10.0.0.2"})
        self.assertEqual(response.status_code, 429)
        self.assertIn("Retry-After", response.headers)
        self.assertFalse(self.conn.execute("SELECT 1 FROM CompanyUser").fetchall())

    def test_shared_address_limit_and_expiry(self):
        with patch("logic_mods.onboarding.time.time", return_value=1000):
            for user_id in range(1, 31):
                self.assertEqual(retry_after("same", user_id), 0)
            self.assertEqual(retry_after("same", 31), 900)
        with patch("logic_mods.onboarding.time.time", return_value=1900):
            self.assertEqual(retry_after("same", 31), 0)
