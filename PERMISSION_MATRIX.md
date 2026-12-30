# FleetMind company permissions

## Enforcement

Every operational request checks the active account, approved and enabled company membership, enabled company, and trial or active subscription. Only active permission definitions granted to that membership count. An absent or disabled key denies the action. The next request sees changes without another login. The account's legacy role selects a dashboard layout. Display roles are labels only.

Registration and login are public. Company selection and membership requests require an active account. Neither requires an operational grant. The dashboard shell, company selection and logout remain available without grants. The dashboard queries and shows only authorized panels. The shared navigation uses the same checks as the destination routes.

Use `@permission_required(...)` on operational routes. It includes the membership check. Use `has_permission(key)` in request code and Jinja for conditional actions. Never authorize with an ID from a form. The logic layer still requires an explicit company and validates relationships. It does not authenticate an arbitrary script calling a logic function directly.

## Action matrix

All keys in a row are required unless marked as alternatives. The same requirements apply to forms and their submissions. An asterisk marks a new definition.

| Area | Action | Required grants and conditions |
|---|---|---|
| Machines | List and profile, current faults | `machines.view` |
| Machines | Create | `machines.view` + `machines.create` |
| Machines | Edit details, deactivate or activate | `machines.view` + `machines.edit`. An open inspection blocks deactivation. |
| Checklists | Manage, add, reactivate or remove machine items, including new master items | `machines.view` + `checklists.manage`* |
| Inspections | List and detail | `inspections.view_own`* for the current user's records or `inspections.view_all` for all company inspections |
| Inspections | Start on an available machine | `machines.view` + `inspections.create` |
| Inspections | Update or close | `machines.view` + `inspections.edit_open` and ownership of the open inspection |
| Inspections | Resolve an abandoned inspection | `inspections.view_all` + `inspections.resolve_abandoned` and an open inspection whose operator has no eligible membership in this company |
| Inspections | Select a job | Starting an inspection plus `jobs.view`* and a valid company job |
| Work orders | List, detail, timeline and dashboard summaries | `work_orders.view` |
| Work orders | Create a manual repair | `machines.view` + `work_orders.view` + `work_orders.create` |
| Work orders | Comment | `work_orders.view` + `work_orders.comment` |
| Work orders | Assign or reassign an active order | `work_orders.view` + `work_orders.assign` |
| Work orders | Appear in the assignment list and receive an assignment | Eligible membership in the same company with `work_orders.view` + `work_orders.receive`*. Historical assignees remain visible. |
| Work orders | Change active repair or maintenance status, including repair completion | `work_orders.view` + `work_orders.change_status` and either `work_orders.assign` or current assignment with `work_orders.receive` |
| Work orders | Set closed | `work_orders.view` + `work_orders.close`. The general status grant cannot close an order. Every order requires repair completion before closure. An unresolved linked fault blocks closure. |
| Jobs | Detail, timeline and personal job panel | `jobs.view`* |
| Jobs | Create with the current employee as foreman | `jobs.view`* + `jobs.create`* + `jobs.assign_machines`* |
| Jobs | Manage company jobs, edit details, reassign foreman, deactivate or activate | `jobs.view` + `jobs.edit` |
| Jobs | Eligible for foreman assignment | Active approved membership with `jobs.view` + `jobs.assign_machines` |
| Jobs | Assign, move or remove machines | `jobs.view`* + `jobs.assign_machines`* + `machines.view` |
| Jobs | Comment | `jobs.view`* + `jobs.comment`* |
| Parts | Search active catalog and view part details | `parts.view` |
| Parts | Add a work-order part and move the order to waiting on parts | Active order with the same status-change authority as above + `parts.view` + `parts.add`. New requests start at Needed. |
| Parts | Change part status on a work order | `parts.view` + `parts.change_status`* + `work_orders.view` |
| Parts | Open requests list | `parts.view` + `work_orders.view` + `machines.view` |
| Parts | Manage request details or link a catalog part | Open requests grants + `parts.edit`. Changing status here also requires `parts.change_status`*. |
| Parts | Create catalog part and compatibility links | `parts.view` + `parts.add` + `parts.catalog_create`* + `machines.view`. A request context also requires `work_orders.view` and `parts.edit`. |
| Parts | Edit or deactivate catalog entries and edit machine compatibility | `parts.view` + `parts.edit` + `machines.view` |
| Maintenance | Read schedules | `maintenance.view`* |
| Maintenance | Add a schedule | `maintenance.view`* + `maintenance.create`* + `machines.view` |
| Maintenance | Edit or deactivate schedules with no active maintenance order | `maintenance.view` + `maintenance.edit` + `machines.view` |
| Maintenance | Manually generate a scheduled work order | `maintenance.view`* + `work_orders.view` + `work_orders.create` |
| Administration | Company dashboard | `company.settings` |
| Administration | Dashboard member counts and pending requests | `company.settings` + `users.manage` |
| Administration | Company user list | `users.manage` |
| Administration | Review members, approve or reject pending requests, edit employee IDs, activate or deactivate approved memberships | `users.manage` plus the target restrictions below |
| Administration | Edit a display label or individual permissions | `users.manage` + `roles.manage` plus the target restrictions below |
| Administration | Delegate administrative grants or manage another administrator | Protected owner with all three administration grants |

Related panels require their own read grants. Company-wide recent inspection panels require `inspections.view_all`. Machine data, jobs, parts, work orders and maintenance schedules use their respective view grants. Catalog work-order history requires both machine and work-order visibility. Work-order timelines retain the text of historical events.

A permitted inspection can use its checklist, update the meter and machine state, and generate faults and repair orders without manual work-order creation privileges. Marking a repair complete updates its linked fault or maintenance schedule. These are workflow effects, not independent manual operations.

## Machine and job management

The machine profile separates details and activation from inspection readings, fault severity and job assignment. Unit numbers are required. Blank serial numbers and VINs become NULL. Each identifier is checked within the selected company, including inactive records. VINs are optional. New and changed nonblank VINs require 17 letters or digits excluding I, O and Q. Existing shorter identifiers may be retained. Creation accepts a nonnegative decimal reading in hours or miles. Profile changes cannot replace the reading or meter type.

Inactive machines remain visible with their histories and current job links. They can be removed from jobs. Only active machines can start inspections or be assigned to active jobs. Deactivation is serialized with inspection opening. Activation recomputes operational state from all open faults.

The `jobs.edit` grant separates company-wide job changes from creating jobs and moving machines. The Manage Jobs list lets an editor find inactive jobs and jobs with departed foremen. Assignment requires an active approved membership with `jobs.view` and `jobs.assign_machines`. Creation also requires `jobs.create` because it assigns the creator as foreman. Existing historical users remain visible. An inactive job needs an eligible foreman before activation. All machines, including inactive ones, must be removed or moved before job deactivation. Each batch of movements commits with both job timelines or rolls back in full. Job inspection history follows the recorded inspection job ID even after machines move.

Machine and job management POST forms require a CSRF token bound to the session and selected company. On December 29, 2026, `migrate_jobs_edit.py` installed `jobs.edit` and granted it exclusively to the verified owner of company 1 (membership 1, user 6). PermissionChange entry 11 records the migration source. The database now has 31 definitions and 64 grants. No seed preset grants this permission. The owner cannot self-grant through the editor.

## Parts and preventative maintenance

Part requests advance one step at a time from Needed to Ordered, Received and Installed. Only a new request moves an active order to Waiting on Parts. Installation does not resume or close the order. Installed requests and requests on completed or closed orders are read-only. Linking an active compatible catalog part retains the requested description and number. Deactivating a part or disabling compatibility preserves historical requests. Quantities are positive and optional catalog costs are nonnegative. Both accept up to two decimal places.

Use the machine's meter type or whole calendar days. A blank baseline starts at the current reading or server-local date. Upcoming means the target is ahead, Due means it has been reached exactly, and Overdue means it has passed. Schedule edits retain the interval type and recalculate from the service baseline. An active maintenance order blocks edits and deactivation. Repair Complete records a service event and resets the next target once. Final closure does not reset it again.

All parts and schedule writes and work-order status changes require a session and company-bound CSRF token. The maintenance migration adds the permission, an enabled flag for compatibility links and a unique index on active maintenance orders per schedule. Duplicate active orders stop the migration for review.

On December 29, 2026, `migrate_maintenance.py` granted `maintenance.edit` exclusively to the verified demo owner of company 1, membership 1, user 6 (`admin@fleetmind.test`). PermissionChange entry 12 records the migration source. The verified totals were 32 definitions and 65 grants. The one-time owner grant rejects replays. Standard migrations and fresh seeds do not grant this permission.

## Work-order transitions

All actions require current company access. The application treats the combination of assignment and status-change grants as manager authority for active work orders. Neither grant alone provides both actions. The assigned employee needs receipt and status-change grants. Display labels confer no privileges. Closing requires the separate closure grant and does not require assignment. Comments remain available with the comment grant, including after closure.

| Current state | Allowed next states |
|---|---|
| Open | Assigned through employee selection, In Progress, Waiting on Parts, Repair Complete |
| Assigned | In Progress, Waiting on Parts, Repair Complete |
| In Progress | Waiting on Parts, Repair Complete |
| Waiting on Parts | In Progress, Repair Complete |
| Repair Complete | Closed |
| Closed | None |

Reassignment preserves progress and records the previous and new employees. Only the new assignee must currently be eligible. A new parts request moves active work to Waiting on Parts. Parts status edits do not change work-order status. Repeated status and assignment submissions have no effect. The active maintenance schedule must point to the order being completed. Completion clears the link once and updates due readings or dates. Closure preserves the completion timestamp. A new repair after completion requires a new order.

Manual repairs accept a company machine, nonblank description and priority 1, 2 or 3. An active manual repair with the same machine and exact trimmed description is reused without changing its priority. Inspection-generated repairs remain linked to their faults and follow the inspection permission rules.

## Approved demo grants for company 1

The working database received these 19 additions on December 29, 2026. The migration installs definitions only. New demo memberships receive the approved presets through `seed.py`. Reseeding existing memberships does not restore revoked grants.

| Membership | Account | Before → after | Approved additions |
|---|---|---|---|
| 1 | admin@fleetmind.test | 18 → 28 | All starred keys except `work_orders.receive` |
| 2 | operator@fleetmind.test | 4 → 6 | `inspections.view_own`, `jobs.view` |
| 3 | mechanic@fleetmind.test | 7 → 10 | `work_orders.receive`, `parts.change_status`, `maintenance.view` |
| 4 | foreman@fleetmind.test | 5 → 9 | `jobs.view`, `jobs.create`, `jobs.assign_machines`, `jobs.comment` |

Only the demo mechanic has `work_orders.receive`. All four accounts retain company-wide work-order visibility through `work_orders.view`.

## Rollout verification

The working database has 29 active definitions and 53 grants. All prior definitions, grants, memberships and historical rows were preserved. The four accounts passed read-only Flask checks. The operator could see all 11 work orders without status controls. All six status submissions on each order returned HTTP 403.

Run `venv/bin/python -B -m unittest discover -v` for the isolated regression suite.


## Registration and company requests

Registration trims names and lowercases trimmed email addresses using the login convention. It accepts common ASCII mailbox addresses with a dotted domain. A single conditional insert checks existing accounts including inactive accounts and mixed-case addresses. The response is identical for new and duplicate emails. Passwords must match and contain 15–256 characters. Werkzeug stores a salted scrypt hash. Email ownership is unverified, so administrators should verify identity independently before approval.

The legacy User.role column requires a value. Registration always writes `operator` for dashboard layout. It ignores submitted roles, permissions and company IDs. Registration creates no memberships. A signed-in account can request access to multiple active companies on trial or active subscriptions. Each successful request creates one enabled, pending membership with no display role or grants. No request can overwrite an existing membership, including a disabled or rejected one. The account sees its pending count without company details.

Both forms validate separate session CSRF tokens. Access codes are case-sensitive after trimming, submitted by POST and never echoed or saved in the session. Invalid, unavailable and duplicate requests share one error. Successful submission necessarily confirms that a code accepts requests. Existing unique codes remain plaintext in Company.access_code. Protect the database and backups, use HTTPS, avoid logging request bodies, and replace predictable demo codes with long random codes before pilot use. Rotate exposed codes. A code alone cannot approve a membership.

Over a rolling 15 minutes, registration allows five submissions per source address. Joining allows ten per account and thirty per address. Limits count CSRF-valid submissions including successful attempts. Workers sharing the database directory use a writable SQLite file beside the application database (`fleetmind.db.limits.db` by default). It stores timestamps with address digests or account IDs and expires old attempts on subsequent submissions. Flask uses the direct peer address. Configure trusted proxy handling before deploying behind a proxy to avoid pooling unrelated users under one limit.

## Company management and protected ownership

The application requires an eligible owner with active `users.manage`, `roles.manage` and `company.settings` grants before allowing any management changes. CompanyOwner pins one existing account to its membership through the unique company and user pair. Ownership confers no operational permissions. There is no ownership field on a form and no web transfer or removal action. The owner and the acting user's own membership are read-only. This preserves at least one administrator. If the owner's account, membership or required grants become unavailable outside the application, management fails closed until explicit recovery.

Only the owner may manage other administrators or assign the three administration keys or `inspections.resolve_abandoned`. The resolution permission is separate from the three required owner grants. The owner can assign any active definition to another member, including work-order receipt without receiving work orders personally. Delegates can manage only members without administration keys whose active grants are a subset of their own. They can assign only operational permissions they hold. Labels, including “Administrator”, never affect authorization.

Verify applicant identity independently before approval. Approval accepts an enabled pending request with no active grants. Rejection is terminal. Deactivation affects only the selected company's membership and preserves history and grants. Review saved grants before reactivation. A disabled global account cannot be reactivated here. Blank employee IDs and labels become NULL. Employee IDs are unique within a company.

Every administrative POST checks a session token bound to the actor, company and target membership. A write transaction rechecks authority and the target state. Permission saves reject stale revisions and change only active definitions whose selection changed. Each grant or revocation records the actor and target account IDs, company, key, action and UTC timestamp in PermissionChange within the same transaction. Existing grants have no fabricated audit history.

### Verified demo owner migration

The delegation policy and migration were approved and applied on December 29, 2026. Company 1 membership 1 belongs to user 6 (`admin@fleetmind.test`). The checklist labels `roles.manage` as “Manage individual permissions and display roles”. The following procedure records the completed migration.

1. Stop Flask and verify a timestamped SQLite backup outside the repository. Verify company 1, membership 1, account 6 and `admin@fleetmind.test` independently. Confirm the three administration grants.
2. From the repository root, run the following command.

```sh
venv/bin/python migrate_company_owner.py fleetmind.db --company-id 1 --company-user-id 1 --email admin@fleetmind.test
```

3. Verify the single CompanyOwner pair (1, 6), an empty PermissionChange table, 29 definitions, 53 grants, unchanged historical rows, SQLite integrity and foreign keys. Restart Flask and verify the owner's protected view and ordinary member restrictions. On validation failure keep Flask stopped and recover from the verified backup before accepting writes.

The migration creates both tables transactionally, validates eligibility, refuses a different existing owner and allows an identical rerun. It creates no memberships or grants. New databases include empty management tables. Designate an eligible administrator explicitly for each company, including newly seeded databases. Ownership transfer and emergency recovery require separate review.

## Inspection reliability and abandoned inspections

The inspection form submits the latest machine inspection ID on opening and the exact open inspection ID on updates and closure. The write transaction checks the current membership, grants, machine, job and operator again. A Down report closes the inspection. A passing answer cannot clear a reported fault. Only repair completion clears it, using the separate work-order status grant. Closing the order still requires the closure grant. A repaired fault's order cannot return to active repair through status editing.

The machine remains Down while any open fault is Down. Other open faults yield Running with Faults. No open faults yield Running. An unchanged prefilled failure on the same inspection after repair retains the historical response without generating a second order. To report a recurrence, submit a new inspection or record a changed failure note or decision on the open inspection.

### Abandoned inspection procedure

On December 29, 2026, the approved one-time `migrate_abandoned_inspections.py --database fleetmind.db --grant-demo-owner` rollout installed the resolution table, validation trigger and definition. Only the verified demo owner (company 1, membership 1, user 6) received the grant. The database reached 30 definitions and 63 grants. Fresh demo seeds exclude this grant. The migration without the flag installs resolution support without granting permissions.

PermissionChange entry 10 records the grant with the migration filename as its source and a NULL actor. This exception is limited to the migration grant of this specific permission to company 1 user 6. Ordinary changes require an actor distinct from the target. The protected owner remains read-only in the web editor.

Open the inspection detail page with both required permissions. The form is available only while the inspection is open and its original operator lacks an eligible membership in the selected company. Loss of inspection permissions alone does not qualify. Check the operator's departure independently, enter a reason of 1–1000 characters and select **Mark abandoned**. CSRF validation binds the action to the session, company and inspection. The transaction rechecks authorization and eligibility and records the resolver account, UTC time, reason and company exactly once.

Only the inspection status changes to `abandoned`. The original operator, readings, notes, checklist results and stored pass flag remain historical data. Reports show Abandoned in place of a pass or failure. Resolution details require company-wide inspection visibility. No closing reading or completion timestamp is added. Existing faults, machine state and repair orders remain unchanged. An eligible operator may start a fresh inspection under the normal rules.
