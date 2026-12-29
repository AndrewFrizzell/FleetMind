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

- [ ] 3. Individual permission enforcement
- [ ] 4. Company Admin dashboard
- [ ] 5. User registration and company onboarding
- [ ] 6. User management and permission editing
- [ ] 7. Inspection and machine fault reliability
- [ ] 8. Work-order workflow completion
- [ ] 9. Machine and job management
- [ ] 10. Parts and preventative maintenance
- [ ] 11. Security hardening
- [ ] 12. Automated testing
- [ ] 13. Production deployment and database backups
- [ ] 14. Pilot acceptance testing
