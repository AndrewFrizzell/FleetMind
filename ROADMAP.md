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

- [x] 7. Inspection and machine fault reliability
  - [x] Verify opening, resuming, updating and closing with decimal meter validation and retained responses.
  - [x] Verify atomic submissions, simultaneous operators, rollback, repeated repairs, escalation and machine state.
  - [x] Back up and migrate the working database and verify the approved repair safeguards.
  - [x] Implement and test [abandoned inspection resolution](PERMISSION_MATRIX.md#abandoned-inspection-procedure) on temporary databases.
  - [x] Deploy the resolution table, validation trigger and permission definition with an audited grant exclusively to the verified demo owner.

  On December 29, 2026, the verified backup `~/FleetMindBackups/fleetmind-pre-inspection-20261229-173440.db` preceded the reliability migration. All 387 application rows across 23 tables, 62 grants, 56 triggers and sequence values matched the backup. The legacy fault index was replaced with unique indexes for open inspections, open faults and linked repair orders. All 21 indexes matched the rehearsal. Integrity and foreign keys passed.

  On December 29, 2026, the verified backup `~/FleetMindBackups/fleetmind-pre-abandoned-20261229-174224.db` preceded the abandoned inspection rollout. All 387 original records were preserved. Integrity and foreign keys passed. The database now contains 30 definitions and 63 grants. PermissionChange entry 10 records the migration grant to company 1, membership 1, user 6. All 71 tests passed. Read-only checks across five company accounts showed the resolution control only to the owner. Inspection 5 remained open and unchanged for manual testing.

- [x] 8. Work-order workflow completion
  - [x] Verify manual and inspection-created repairs, assignment, reassignment and independent permissions.
  - [x] Enforce [work-order transitions](PERMISSION_MATRIX.md#work-order-transitions), repair completion before closure and protection against late parts requests.
  - [x] Verify concurrent completion, maintenance resets, event history and rollback.

  On December 29, 2026, all 80 automated tests passed. A temporary database copy passed 60 list and detail access checks across five memberships, including one disabled membership. A manual repair went through assignment, comment, parts request, completion and closure. Existing histories were preserved. No database migration or new grants were needed.

- [x] 9. Machine and job management
  - [x] Verify scoped machine editing, activation, identifier validation, meter safeguards and fault preservation.
  - [x] Verify job editing, eligible reassignment, activation, batch moves, both timelines and historical inspection links.
  - [x] Verify CSRF protection, company isolation, rollback and concurrent deactivation safeguards.
  - [x] Deploy [jobs.edit](PERMISSION_MATRIX.md#machine-and-job-management) exclusively to the verified demo owner and verify assignment eligibility with `jobs.view` and `jobs.assign_machines`.

  On December 29, 2026, all 90 tests passed. The verified backup `~/FleetMindBackups/fleetmind-pre-jobs-edit-20261229-204456.db` preceded deployment. All 391 original records matched the backup, including three machines and one job. Integrity and foreign keys passed. PermissionChange entry 11 records the grant to company 1, membership 1, user 6. Totals reached 31 definitions and 64 grants.

- [x] 10. Parts and preventative maintenance
  - [x] Verify sequential parts fulfillment, catalog search, editing, compatibility and deactivation with request history preserved.
  - [x] Verify hours, miles and calendar schedules, due displays, schedule changes and one reset per completion.
  - [x] Verify concurrent order generation, rollback, CSRF protection, individual permissions and company isolation.
  - [x] Rehearse the migration on a temporary database copy.
  - [x] Deploy [the maintenance migration](PERMISSION_MATRIX.md#parts-and-preventative-maintenance) and audit the initial owner-only grant.
  - [x] Verify fresh creation and replay the complete migration sequence on a temporary copy of the pre-company backup.

  On December 29, 2026, the verified backup `~/FleetMindBackups/fleetmind-pre-maintenance-20261229-211855.db` preceded deployment. All 394 original records were preserved, including 3 schedules, 13 requests and 7 compatibility links. All links remain enabled. Foreign keys and integrity passed. The database contains 32 definitions and 65 grants. PermissionChange entry 12 records the owner grant. Fresh and fully migrated schemas matched. All 99 automated tests passed. Read-only checks across four approved accounts showed schedule editing only to the owner.

- [ ] 11. Security hardening
- [ ] 12. Automated testing
- [ ] 13. Production deployment and database backups
- [ ] 14. Pilot acceptance testing
