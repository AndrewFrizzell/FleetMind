import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import fleetmind_db
from logic_mods.company import manage_company_user
from migrate_company_owner import migrate
from seed import seed_permissions
from web.app import app


class ManagementTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "management.db"
        for mock in (patch.object(fleetmind_db, "DB_PATH", self.path), patch.dict(app.config, TESTING=True)):
            mock.start()
            self.addCleanup(mock.stop)
        self.db = fleetmind_db.get_connection()
        self.addCleanup(self.db.close)
        fleetmind_db.create_tables(self.db)
        seed_permissions(self.db.cursor())
        self.db.executescript("""
            INSERT INTO Company (name, access_code) VALUES ('North', 'N'), ('South', 'S');
            INSERT INTO User (user_id, name, email, role, password_hash) VALUES
                (6, 'Owner','admin@fleetmind.test','operator','unused'),
                (7, 'Delegate','lead@example.org','operator','unused'),
                (8, 'Staff','staff@example.org','operator','unused');
            INSERT INTO CompanyUser (company_id, user_id, membership_status, display_role, company_employee_id)
            VALUES (1,6,'approved','Driver','A'), (1,7,'approved','Driver','B'),
                   (1,8,'approved','Administrator','C'), (2,8,'approved','South only','D');
            INSERT INTO CompanyUserPermission (company_user_id, permission_id)
            SELECT 1, permission_id FROM Permission WHERE permission_key != 'work_orders.receive';
            INSERT INTO CompanyUserPermission (company_user_id, permission_id)
            SELECT 2, permission_id FROM Permission
            WHERE permission_key IN ('users.manage','roles.manage','machines.view');
        """)
        self.ids = dict(self.db.execute("SELECT permission_key, permission_id FROM Permission"))
        self.assertEqual(migrate(self.path, 1, 1, "admin@fleetmind.test"), 6)
        self.admin = self.client(6)

    def client(self, user_id):
        client = app.test_client()
        with client.session_transaction() as session:
            session.update(user_id=user_id, company_id=1)
        return client

    def path_for(self, member):
        return f"/company-admin/users/{member}"

    def token(self, client, path):
        page = client.get(path)
        self.assertEqual(page.status_code, 200)
        return re.search(rb'name="csrf_token" value="([^"]+)"', page.data)[1].decode()

    def change(self, member, action, client=None, **fields):
        client = client or self.admin
        path = self.path_for(member)
        page = client.get(path).data
        revision = re.search(rb'name="revision" value="([0-9]+)"', page)
        data = dict(csrf_token=self.token(client, path), action=action,
                    revision=revision[1].decode() if revision else "0", **fields)
        return client.post(path, data=data)

    def test_registration_to_deactivation(self):
        applicant = app.test_client()
        password = "a long test password"
        email = "new@example.org"
        applicant.post("/register", data=dict(csrf_token=self.token(applicant, "/register"),
                       name="New", email=email, password=password, confirm_password=password))
        applicant.post("/login", data=dict(email=email, password=password))
        applicant.post("/join-company", data=dict(csrf_token=self.token(applicant, "/join-company"),
                       access_code="N"))
        member, user = self.db.execute("SELECT company_user_id,user_id FROM CompanyUser WHERE membership_status='pending'").fetchone()
        self.assertIn(b"Pending", self.admin.get("/company-admin/users").data)
        self.assertEqual(self.change(member, "permissions", permission_ids=[1]).status_code, 403)
        self.assertEqual(self.change(member, "approve").status_code, 302)
        applicant.get("/select-company")
        self.assertEqual(applicant.get("/machines").status_code, 403)
        pid = self.ids["machines.view"]
        self.assertEqual(self.change(member, "permissions", permission_ids=[pid], actor_id=7).status_code, 302)
        self.assertEqual(applicant.get("/machines").status_code, 200)
        page = self.admin.get(self.path_for(member)).data
        self.assertIn(b"<h3>Work Orders</h3>", page)
        self.assertIn(b"Manage individual permissions and display roles", page)
        self.assertRegex(page, fr'value="{pid}"\s+checked'.encode())
        self.assertEqual(self.change(member, "permissions").status_code, 302)
        self.assertEqual(applicant.get("/machines").status_code, 403)
        audit = self.db.execute("""
            SELECT company_id, actor_user_id, target_user_id, permission_key, action
            FROM PermissionChange ORDER BY change_id
        """)
        self.assertEqual(list(map(tuple, audit)), [(1, 6, user, "machines.view", a) for a in ("grant", "revoke")])
        self.change(member, "disable")
        self.assertIn(b"Disabled", self.admin.get("/company-admin/users").data)
        self.assertEqual(applicant.get("/dashboard").status_code, 403)
        self.change(member, "enable")
        applicant.get("/select-company")
        self.assertEqual(applicant.get("/dashboard").status_code, 200)
        self.assertEqual(applicant.get("/machines").status_code, 403)

    def test_role_suggestions_and_company_scope(self):
        page = self.admin.get(self.path_for(3)).data
        self.assertIn(b'<option value="Driver">', page)
        self.assertNotIn(b"South only", page)
        self.change(3, "profile", company_employee_id="A", display_role="Changed")
        self.assertEqual(self.db.execute("SELECT display_role FROM CompanyUser WHERE company_user_id=3").fetchone()[0],
                         "Administrator")
        self.change(3, "profile", company_employee_id=" D ", display_role=" Yard lead ", company_id=2)
        self.assertEqual(list(map(tuple, self.db.execute("""
            SELECT company_employee_id,display_role FROM CompanyUser WHERE user_id=8 ORDER BY company_id
        """))), [("D", "Yard lead"), ("D", "South only")])
        self.assertEqual(self.admin.get(self.path_for(4)).status_code, 404)
        self.assertEqual(self.admin.post(self.path_for(4), data=self.payload(self.admin, 4, "disable")).status_code, 404)
        self.assertEqual(self.client(8).get("/company-admin/users").status_code, 403)

    def payload(self, client, member, action):
        # Sign a deliberately forbidden target with a valid session nonce to exercise authorization.
        import hmac
        client.get(self.path_for(3))
        with client.session_transaction() as session:
            context = f"{session['user_id']}:1:{member}".encode()
            token = hmac.new(session["admin_nonce"].encode(), context, "sha256").hexdigest()
        return dict(csrf_token=token, action=action, revision=0)

    def test_csrf_owner_self_and_delegation(self):
        delegate = self.client(7)
        before = list(self.db.iterdump())
        path = self.path_for(3)
        for token in ("", self.token(delegate, path), self.token(self.admin, self.path_for(2))):
            self.assertEqual(self.admin.post(path, data=dict(action="disable", csrf_token=token)).status_code, 400)
        for actor, target in ((delegate, 1), (delegate, 2), (self.admin, 1)):
            for action in ("disable", "permissions", "reject", "profile"):
                data = self.payload(actor, target, action)
                self.assertEqual(actor.post(self.path_for(target), data=data).status_code, 403)
        for key in ("users.manage", "roles.manage", "company.settings", "parts.view"):
            self.assertEqual(self.change(3, "permissions", delegate, permission_ids=[self.ids[key]]).status_code, 403)
        self.assertEqual(self.change(3, "permissions", permission_ids=["bad"]).status_code, 400)
        self.assertEqual(self.change(3, "permissions", permission_ids=[999]).status_code, 403)
        self.assertEqual(before, list(self.db.iterdump()))
        self.assertEqual(self.change(3, "permissions", delegate, permission_ids=[self.ids["machines.view"]]).status_code, 302)
        self.assertEqual(self.change(2, "permissions", permission_ids=[]).status_code, 302)
        self.assertEqual(delegate.post(path, data=dict(action="disable")).status_code, 403)
        self.assertEqual(delegate.get(path).status_code, 403)

    def test_reject_is_terminal(self):
        self.db.execute("UPDATE CompanyUser SET membership_status='pending' WHERE company_user_id=3")
        self.db.commit()
        self.assertEqual(self.change(3, "reject").status_code, 302)
        self.assertIn(b"Rejected", self.admin.get("/company-admin/users").data)
        for action in ("approve", "enable"):
            with self.assertRaises(PermissionError):
                manage_company_user(self.db, 3, 6, action, company_id=1)
        self.assertEqual(self.client(8).get("/dashboard").status_code, 403)

    def test_atomic_audit_failure(self):
        self.db.execute("""
            CREATE TRIGGER fail_audit BEFORE INSERT ON PermissionChange
            WHEN (SELECT COUNT(*) FROM PermissionChange) > 0
            BEGIN SELECT RAISE(ABORT, 'audit failure'); END
        """)
        before = list(self.db.iterdump())
        with self.assertRaises(sqlite3.IntegrityError):
            manage_company_user(self.db, 3, 6, "permissions", company_id=1, permission_ids=[1, 2], revision=0)
        self.assertEqual(before, list(self.db.iterdump()))

    def test_migration_and_last_admin(self):
        self.assertEqual(migrate(self.path, 1, 1, "admin@fleetmind.test"), 6)
        with self.assertRaises(ValueError):
            migrate(self.path, 1, 2, "lead@example.org")
        self.db.executescript("""
            DROP TABLE CompanyOwner;
            DROP TABLE PermissionChange;
            DELETE FROM CompanyUserPermission WHERE company_user_id=2;
        """)
        self.assertIn(b"read-only", self.admin.get("/company-admin/users").data)
        with self.assertRaises(PermissionError):
            manage_company_user(self.db, 3, 6, "disable", company_id=1)
        before = list(self.db.iterdump())
        for member, email in [(4, "staff@example.org"), (1, "wrong@example.org"), (2, "lead@example.org")]:
            with self.assertRaises(ValueError):
                migrate(self.path, 1, member, email)
            self.assertEqual(before, list(self.db.iterdump()))
        self.assertEqual(migrate(self.path, 1, 1, "admin@fleetmind.test"), 6)
        for action in ("disable", "permissions"):
            with self.assertRaises(PermissionError):
                manage_company_user(self.db, 1, 6, action, company_id=1)
        self.assertFalse(self.db.execute("PRAGMA foreign_key_check").fetchall())

    def test_stale_checklist_cannot_restore_revoked_access(self):
        path = self.path_for(3)
        pid = self.ids["machines.view"]
        self.change(3, "permissions", permission_ids=[pid])
        page = self.admin.get(path).data
        old_revision = re.search(rb'name="revision" value="([0-9]+)"', page)[1].decode()
        self.change(3, "permissions")
        result = self.admin.post(path, data=dict(csrf_token=self.token(self.admin, path),
                                 action="permissions", revision=old_revision, permission_ids=[pid]),
                                 follow_redirects=True)
        self.assertIn(b"Permissions changed", result.data)
        self.assertEqual(self.client(8).get("/machines").status_code, 403)

    def test_only_owner_delegates_admin_and_role_editing_is_separate(self):
        self.change(3, "permissions", permission_ids=[self.ids["users.manage"]])
        manager = self.client(8)
        self.assertEqual(manager.get("/company-admin/users").status_code, 200)
        self.assertEqual(manager.post(self.path_for(2), data=self.payload(manager, 2, "disable")).status_code, 403)
        self.change(2, "permissions", permission_ids=[])
        self.assertEqual(self.change(2, "profile", manager, display_role="Supervisor").status_code, 403)
        self.assertEqual(self.change(2, "permissions", manager, permission_ids=[1]).status_code, 403)
        self.assertEqual(self.change(2, "profile", manager, company_employee_id="E").status_code, 302)
        self.assertEqual(self.change(2, "disable", manager).status_code, 302)
        self.assertEqual(self.client(7).get("/dashboard").status_code, 403)

    def test_audited_owner_resolution_rollout(self):
        from migrate_abandoned_inspections import migrate as rollout

        self.db.executescript("""
            DROP TABLE PermissionChange;
            CREATE TABLE PermissionChange (
                change_id INTEGER PRIMARY KEY AUTOINCREMENT, company_id INTEGER NOT NULL,
                actor_user_id INTEGER NOT NULL, target_user_id INTEGER NOT NULL,
                permission_key TEXT NOT NULL, action TEXT NOT NULL,
                changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CHECK(actor_user_id != target_user_id)
            );
            INSERT INTO PermissionChange(company_id,actor_user_id,target_user_id,permission_key,action)
            VALUES(1,6,7,'users.manage','grant');
            DELETE FROM Permission WHERE permission_key='inspections.resolve_abandoned';
            UPDATE User SET email='wrong@example.org' WHERE user_id=6;
        """)
        before = list(self.db.iterdump())
        with self.assertRaises(ValueError):
            rollout(self.path, grant_demo_owner=True)
        self.assertEqual(before, list(self.db.iterdump()))
        self.db.execute("UPDATE User SET email='admin@fleetmind.test' WHERE user_id=6")
        self.db.commit()
        rollout(self.path, grant_demo_owner=True)
        grants = self.db.execute("""
            SELECT company_user_id FROM CompanyUserPermission JOIN Permission USING(permission_id)
            WHERE permission_key='inspections.resolve_abandoned'
        """)
        self.assertEqual([row[0] for row in grants], [1])
        self.assertEqual(list(map(tuple, self.db.execute("""
            SELECT actor_user_id,target_user_id,migration_source FROM PermissionChange ORDER BY change_id
        """))), [(6, 7, None), (None, 6, "migrate_abandoned_inspections.py")])
        with self.assertRaises(ValueError):
            rollout(self.path, grant_demo_owner=True)
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("""
                INSERT INTO PermissionChange(company_id,actor_user_id,target_user_id,permission_key,action)
                VALUES(1,6,6,'users.manage','grant')
            """)

    def test_jobs_edit_owner_rollout(self):
        from migrate_jobs_edit import install_owner_grant

        self.db.executescript("""
            DELETE FROM CompanyUserPermission WHERE permission_id =
                (SELECT permission_id FROM Permission WHERE permission_key='jobs.edit');
            DELETE FROM Permission WHERE permission_key='jobs.edit';
            UPDATE User SET email='wrong@example.org' WHERE user_id=6;
        """)
        before = list(self.db.iterdump())
        with self.assertRaises(ValueError), self.db:
            self.db.execute("BEGIN IMMEDIATE")
            install_owner_grant(self.db)
        self.assertEqual(before, list(self.db.iterdump()))
        with self.db:
            self.db.execute("UPDATE User SET email='admin@fleetmind.test' WHERE user_id=6")
            install_owner_grant(self.db)
        self.assertEqual([r[0] for r in self.db.execute("""
            SELECT company_user_id FROM CompanyUserPermission JOIN Permission USING(permission_id)
            WHERE permission_key='jobs.edit'
        """)], [1])
        self.assertEqual(list(map(tuple, self.db.execute("""
            SELECT target_user_id, action, migration_source FROM PermissionChange WHERE permission_key='jobs.edit'
        """))), [(6, 'grant', 'migrate_jobs_edit.py')])
        with self.assertRaises(ValueError), self.db:
            self.db.execute("BEGIN IMMEDIATE")
            install_owner_grant(self.db)

    def test_owner_grants_after_general_permission_install(self):
        from migrate_jobs_edit import install_owner_grant
        from migrate_maintenance import migrate as maintenance

        self.db.executescript("""
            DELETE FROM CompanyUserPermission WHERE permission_id IN
                (SELECT permission_id FROM Permission WHERE permission_key IN ('jobs.edit','maintenance.edit'));
        """)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            install_owner_grant(self.db)
        self.db.execute("UPDATE User SET email='wrong@example.org' WHERE user_id=6")
        self.db.commit()
        before = list(self.db.iterdump())
        with self.assertRaises(ValueError):
            maintenance(self.path, grant_demo_owner=True)
        self.assertEqual(before, list(self.db.iterdump()))
        self.db.execute("UPDATE User SET email='admin@fleetmind.test' WHERE user_id=6")
        self.db.commit()
        maintenance(self.path, grant_demo_owner=True)
        self.assertEqual([row[0] for row in self.db.execute("""
            SELECT company_user_id FROM CompanyUserPermission JOIN Permission USING(permission_id)
            WHERE permission_key='maintenance.edit'
        """)], [1])
        self.assertEqual(list(map(tuple, self.db.execute("""
            SELECT company_id, actor_user_id, target_user_id, action, migration_source
            FROM PermissionChange WHERE permission_key='maintenance.edit'
        """))), [(1, None, 6, 'grant', 'migrate_maintenance.py')])
        before = list(self.db.iterdump())
        with self.assertRaises(ValueError):
            maintenance(self.path, grant_demo_owner=True)
        self.assertEqual(before, list(self.db.iterdump()))
