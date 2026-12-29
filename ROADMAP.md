# FleetMind pilot deployment roadmap

**Target date** — January 28, 2027

## Milestones in priority order

Check off each milestone only after completing and verifying it. Record the verification date and a brief summary of the results beneath the milestone.

- [x] 1. Company data isolation
  - [x] Map direct and inherited ownership and verify the migration on a temporary copy.
  - [x] Match fresh and migrated constraints, scope uniqueness and guard related records.
  - [x] Require explicit company scope throughout the business logic and demo seed helpers.
  - [x] Validate assignments and attributed actions while preserving historical references.
  - [x] Verify two-company reads, writes and rollback in automated tests.
  - [x] Document changed signatures and [route callers](COMPANY_SCOPE.md).
  - [x] Select and validate company context at login and on each request.
  - [x] Update route callers and replace the direct work-order lookup.
  - [x] Verify isolation through end-to-end tests with two companies.
  - [x] Rehearse migration and Flask workflows on a fresh development database copy.
  - [x] Apply and verify the approved migration on the target database.

  On December 29, 2026, direct URL and mixed-company form tests on temporary databases verified that denied writes left the data unchanged.

  On December 29, 2026, the company 1 rehearsal passed live Flask checks after fixing repeated fault reporting. The approved working database migration to FleetMind Demo Company (ID 1) preserved all 336 original records across 21 tables, including all primary keys, nine users and four memberships. The verified backup is named `fleetmind-pre-company-20261229-115123.db`. SQLite integrity passed with zero foreign key violations. All 26 automated tests passed and all four seeded accounts passed read-only login, dashboard and machine list checks on the migrated database.

  Inspection 5, work orders 6 and 7, and job 1 retain their original assignments to users without memberships. No additional access was granted.

- [x] 2. Company membership validation

  On December 29, 2026, Flask tests verified account-only login, company selection, inactive accounts and companies, pending, rejected and disabled memberships, subscription restrictions and revocation during a session.

- [x] 3. Individual permission enforcement
  - [x] Document the [permission matrix and approved demo grants](PERMISSION_MATRIX.md).
  - [x] Check current membership grants on protected requests, route actions, navigation and dashboard panels.
  - [x] Check employee eligibility, separate work-order actions and preserve automatic repair creation.
  - [x] Rehearse the definitions-only migration and proposed grants on a temporary copy.
  - [x] Review grant decisions, install approved definitions and grants, and verify access on the target database.

  On December 29, 2026, all 34 tests passed. Tests covered denied direct requests, live revocation, matching labels with different grants and automatic repair creation. The rehearsal added 11 definitions without changing grants and added zero on repeat. The rehearsal left the working database unchanged.

  On December 29, 2026, the verified backup `fleetmind-pre-permissions-20261229-132307.db` preceded installation of 11 definitions and 19 approved company 1 grants. All original rows were preserved. Integrity and foreign key checks passed. The working database has 29 active definitions and 53 grants. Only the demo mechanic can receive assignments. All four accounts could view all 11 work orders. The operator saw no status controls and all 66 direct status submissions returned HTTP 403. All 34 automated tests passed after rollout.

- [x] 4. Company Admin dashboard

  On December 29, 2026, all 36 tests passed. Two-company tests verified subscription status, member counts, pending requests, navigation and permission revocation. Read-only checks confirmed four active demo members, no disabled members and no pending requests. Only the demo administrator could open the dashboard and Company Users page.

- [x] 5. User registration and company onboarding

  On December 29, 2026, all 44 tests passed using temporary databases. Eight onboarding tests covered registration, password hashing, duplicate prevention, CSRF, rate limits, pending requests across companies and protection of existing memberships. See PERMISSION_MATRIX.md for legacy role and access-code decisions.

- [x] 6. User management and permission editing
  - [x] Verify requests, approval, rejection, employee details, activation and deactivation.
  - [x] Verify scoped permission editing, audit rollback, revocation, CSRF and owner protection.
  - [x] Rehearse the explicit owner migration on a temporary development database copy.
  - [x] Apply the approved owner migration and verify working database administration pages.

  On December 29, 2026, the approved [owner migration](PERMISSION_MATRIX.md#verified-demo-owner-migration) designated company 1 membership 1 (user 6) as the protected owner. The verified backup is `~/FleetMindBackups/fleetmind-pre-owner-20261229-140907.db`. All 366 original application records, including 29 definitions and 53 grants, matched the backup. Integrity and foreign keys passed. The audit table started empty. All 52 automated tests and 24 read-only administration page checks passed across the four demo accounts.

- [ ] 7. Inspection and machine fault reliability
- [ ] 8. Work-order workflow completion
- [ ] 9. Machine and job management
- [ ] 10. Parts and preventative maintenance
- [ ] 11. Security hardening
- [ ] 12. Automated testing
- [ ] 13. Production deployment and database backups
- [ ] 14. Pilot acceptance testing
