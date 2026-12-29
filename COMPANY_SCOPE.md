# Company scope and route callers

The Phase 3 functions below keep their old positional arguments and add the required keyword-only argument `company_id`. Each signature below becomes its previous signature by removing the final `, *, company_id`. Links refer to current route callers. A dash indicates no direct route call.

## Phase 4 access checks

- Account authentication uses `get_user_by_email(conn, email)` and `get_active_account(conn, user_id)` independently of any company. `get_eligible_companies(conn, user_id)` lists only the signed-in user's eligible companies. One company is selected automatically. Multiple companies require selection at `/select-company`. No eligible company leaves the account signed in without operational access.
- Use `@permission_required` on operational routes. It includes `@login_required` and loads the current membership’s active grants into `g.permissions`. The dashboard uses `@login_required` and checks grants per panel. It refreshes the account and role, validates the selected membership and company, and allows only trial or active subscriptions. It sets `g.membership` and `g.company_id`. A revoked selection is cleared and denied without silently switching companies. Reserve `@account_required` for account-only pages.
- Use `g.company_id` for data access. Only the selector accepts a company choice and checks it against the current eligible list. The shared navbar links back to that selector.
- Pass the validated ID to every call, including nested reads and event logging. For example, use `get_machine_by_id(conn, machine_id, company_id=company_id)`. An employee ID identifies an assignment or actor, not the company.
- Handle absent rows, empty lists and rejected relationships. Validation raises `ValueError`. Single-table updates scoped to a missing row can affect zero rows. Load the scoped target before reporting success. Supply the session user for attributed events. Reserve a null actor for system events.
- [Work-order completion](web/routes/work_order_routes.py) uses the scoped `get_work_order_by_id` lookup. Route modules contain no direct SQL.
- [Company administration](web/routes/company_admin.py) uses the single membership row validated by `require_member`. `get_company_admin_dashboard` now returns a row or None. The dashboard requires `company.settings` and the user list requires `users.manage` for that membership. See the [permission matrix](PERMISSION_MATRIX.md) for the individual checks that replaced role restrictions.
- Supply a stable, private `FLEETMIND_SECRET_KEY` shared by all workers for deployment. Without it, the app generates a temporary session key per process.
- Guarded writes use savepoints for nested operations. Commit caller-owned transactions explicitly, including `add_work_order_part` and `add_part_machine_compatibilities`. Roll back failed workflows.
- Keep the existing spelling of `add_part_machine_campatibility` when updating callers.

## Changed signatures

### [logic_mods/company.py](logic_mods/company.py)

| Signature | Direct route calls |
|---|---|
| `get_company_admin_dashboard(conn, user_id, *, company_id)` | — |
| `get_company_user(conn, company_user_id, *, company_id)` | — |
| `member_editor(conn, company_user_id, actor_id, *, company_id)` | [company_admin.py](web/routes/company_admin.py) |
| `manage_company_user(conn, company_user_id, actor_id, action, *, company_id, employee_id="", display_role=None, permission_ids=(), revision=None)` | [company_admin.py](web/routes/company_admin.py) |
| `get_company_user_permissions(conn, company_user_id, *, company_id)` | [auth_helpers.py L38](web/routes/auth_helpers.py#L38) |

Milestone 6 replaced the separate approve, reject and permission save functions with the actor-checked management transaction. Pass the authenticated account ID as `actor_id` and the selected company membership ID as the target. Permission changes require the revision displayed in the editor.

### [logic_mods/inspections.py](logic_mods/inspections.py)

| Signature | Direct route calls |
|---|---|
| `get_all_inspections(conn, *, company_id)` | [inspection_routes.py L215](web/routes/inspection_routes.py#L215) |
| `get_inspections_by_user(conn, user_id, *, company_id)` | [inspection_routes.py L213](web/routes/inspection_routes.py#L213) |
| `get_open_inspection_for_machine(conn, machine_id, *, company_id)` | [inspection_routes.py L52](web/routes/inspection_routes.py#L52) |
| `create_open_inspection(conn, machine_id, operator_id, opening_meter=None, notes=None, job_id=None, *, company_id)` | [inspection_routes.py L110](web/routes/inspection_routes.py#L110) |
| `save_inspection_items(conn, inspection_id, machine_id, operator_id, results, *, company_id)` | [inspection_routes.py L146](web/routes/inspection_routes.py#L146) |
| `close_inspection(conn, inspection_id, closing_meter=None, *, company_id)` | [inspection_routes.py L85](web/routes/inspection_routes.py#L85), [inspection_routes.py L169](web/routes/inspection_routes.py#L169), [inspection_routes.py L176](web/routes/inspection_routes.py#L176) |
| `get_inspections_for_operator(conn, operator_id, *, company_id)` | [dashboard_routes.py L31](web/routes/dashboard_routes.py#L31) |
| `get_operator_machine_list(conn, *, company_id)` | [dashboard_routes.py L37](web/routes/dashboard_routes.py#L37) |
| `get_inspection_by_id(conn, inspection_id, *, company_id)` | [inspection_routes.py L231](web/routes/inspection_routes.py#L231) |
| `get_inspection_items(conn, inspection_id, *, company_id)` | [inspection_routes.py L245](web/routes/inspection_routes.py#L245) |

### [logic_mods/jobs.py](logic_mods/jobs.py)

| Signature | Direct route calls |
|---|---|
| `get_jobs_for_foreman(conn, foreman_id, *, company_id)` | [dashboard_routes.py L39](web/routes/dashboard_routes.py#L39) |
| `get_job_by_id(conn, job_id, *, company_id)` | [job_routes.py L41](web/routes/job_routes.py#L41), [job_routes.py L119](web/routes/job_routes.py#L119), [job_routes.py L166](web/routes/job_routes.py#L166), [job_routes.py L208](web/routes/job_routes.py#L208) |
| `get_machines_for_job(conn, job_id, *, company_id)` | [job_routes.py L56](web/routes/job_routes.py#L56) |
| `get_active_jobs(conn, *, company_id)` | [inspection_routes.py L62](web/routes/inspection_routes.py#L62) |
| `create_job(conn, name, location, foreman_id, *, company_id)` | [job_routes.py L89](web/routes/job_routes.py#L89) |
| `get_machines_available_for_job(conn, job_id, *, company_id)` | [job_routes.py L59](web/routes/job_routes.py#L59) |
| `assign_machine_to_job(conn, machine_id, job_id, *, company_id)` | [job_routes.py L131](web/routes/job_routes.py#L131) |
| `get_open_work_orders_for_job(conn, job_id, *, company_id)` | [job_routes.py L49](web/routes/job_routes.py#L49) |
| `get_recent_inspections_for_job(conn, job_id, *, company_id)` | [job_routes.py L52](web/routes/job_routes.py#L52) |
| `add_job_event(conn, job_id, event_type, description, user_id=None, *, company_id)` | [job_routes.py L138](web/routes/job_routes.py#L138), [job_routes.py L182](web/routes/job_routes.py#L182), [job_routes.py L212](web/routes/job_routes.py#L212) |
| `get_job_events(conn, job_id, *, company_id)` | [job_routes.py L53](web/routes/job_routes.py#L53) |

### [logic_mods/machines.py](logic_mods/machines.py)

| Signature | Direct route calls |
|---|---|
| `create_machine(conn, unit_number, department, serial_number, vin_number, machine_type, make='', model='', year=None, meter_type='hours', current_meter_reading=0, status='active', current_job_id=None, photo_url=None, *, company_id)` | [machine_routes.py L116](web/routes/machine_routes.py#L116) |
| `update_machine_meter(conn, machine_id, new_meter_reading, *, company_id)` | [inspection_routes.py L82](web/routes/inspection_routes.py#L82), [inspection_routes.py L108](web/routes/inspection_routes.py#L108) |
| `get_machine_current_meter(conn, machine_id, *, company_id)` | [inspection_routes.py L67](web/routes/inspection_routes.py#L67) |
| `get_all_machines(conn, include_inactive=True, *, company_id)` | [machine_routes.py L45](web/routes/machine_routes.py#L45), [part_routes.py L304](web/routes/part_routes.py#L304) |
| `get_machine_by_id(conn, machine_id, *, company_id)` | [inspection_routes.py L46](web/routes/inspection_routes.py#L46), [job_routes.py L123](web/routes/job_routes.py#L123), [job_routes.py L169](web/routes/job_routes.py#L169), [machine_routes.py L61](web/routes/machine_routes.py#L61), [machine_routes.py L166](web/routes/machine_routes.py#L166), [machine_routes.py L193](web/routes/machine_routes.py#L193), [machine_routes.py L246](web/routes/machine_routes.py#L246), [part_routes.py L298](web/routes/part_routes.py#L298) |
| `get_open_work_orders_for_machine(conn, machine_id, *, company_id)` | [machine_routes.py L71](web/routes/machine_routes.py#L71) |
| `get_recent_inspections_for_machine(conn, machine_id, *, company_id)` | [machine_routes.py L74](web/routes/machine_routes.py#L74) |
| `get_open_faults_for_machine(conn, machine_id, *, company_id)` | [machine_routes.py L63](web/routes/machine_routes.py#L63) |
| `remove_machine_from_job(conn, machine_id, *, company_id)` | [job_routes.py L174](web/routes/job_routes.py#L174) |
| `get_machine_unit_number(conn, machine_id, *, company_id)` | [job_routes.py L129](web/routes/job_routes.py#L129), [job_routes.py L180](web/routes/job_routes.py#L180) |
| `update_machine_operational_state(conn, machine_id, operational_state, *, company_id)` | [inspection_routes.py L161](web/routes/inspection_routes.py#L161), [inspection_routes.py L185](web/routes/inspection_routes.py#L185) |
| `refresh_machine_operational_state(conn, machine_id, *, company_id)` | [work_order_routes.py L247](web/routes/work_order_routes.py#L247) |
| `get_master_checklist_items(conn, *, company_id)` | [machine_routes.py L170](web/routes/machine_routes.py#L170), [machine_routes.py L197](web/routes/machine_routes.py#L197) |
| `create_master_checklist_item(conn, name, description=None, *, company_id)` | [machine_routes.py L206](web/routes/machine_routes.py#L206) |
| `get_machine_checklist(conn, machine_id, *, company_id)` | [inspection_routes.py L58](web/routes/inspection_routes.py#L58), [machine_routes.py L171](web/routes/machine_routes.py#L171), [machine_routes.py L231](web/routes/machine_routes.py#L231) |
| `add_item_to_machine_checklist(conn, machine_id, master_item_id, *, company_id)` | [machine_routes.py L203](web/routes/machine_routes.py#L203), [machine_routes.py L212](web/routes/machine_routes.py#L212) |
| `remove_item_from_machine_checklist(conn, machine_checklist_item_id, *, company_id)` | [machine_routes.py L235](web/routes/machine_routes.py#L235) |
| `get_active_checklist_items(conn, *, company_id)` | — |

### [logic_mods/maintenance.py](logic_mods/maintenance.py)

| Signature | Direct route calls |
|---|---|
| `create_machine_schedule(conn, machine_id, name, description, interval_type, interval_value, last_completed_meter=None, last_completed_date=None, *, company_id)` | [machine_routes.py L266](web/routes/machine_routes.py#L266) |
| `get_maintenance_schedules_for_machine(conn, machine_id, *, company_id)` | [machine_routes.py L77](web/routes/machine_routes.py#L77) |
| `get_maintenance_schedule_by_id(conn, maintenance_id, *, company_id)` | [maintenance_routes.py L44](web/routes/maintenance_routes.py#L44) |
| `get_all_maintenance_schedules(conn, *, company_id)` | [maintenance_routes.py L28](web/routes/maintenance_routes.py#L28) |
| `create_maintenance_work_order(conn, maintenance_id, created_by, *, company_id)` | [maintenance_routes.py L46](web/routes/maintenance_routes.py#L46) |
| `complete_maintenance_schedule(conn, maintenance_id, *, company_id)` | [work_order_routes.py L262](web/routes/work_order_routes.py#L262) |

### [logic_mods/part_catalog.py](logic_mods/part_catalog.py)

| Signature | Direct route calls |
|---|---|
| `create_part(conn, part_number, name, description=None, manufacturer=None, unit_of_measure='each', default_cost=None, *, company_id)` | [part_routes.py L332](web/routes/part_routes.py#L332) |
| `get_part_by_id(conn, part_id, *, company_id)` | [part_routes.py L216](web/routes/part_routes.py#L216), [part_routes.py L433](web/routes/part_routes.py#L433) |
| `get_all_parts(conn, *, company_id)` | [part_routes.py L172](web/routes/part_routes.py#L172) |
| `search_parts(conn, search_term, *, company_id)` | — |
| `find_existing_part(conn, part_number, name, *, company_id)` | — |
| `get_parts_for_machine(conn, machine_id, *, company_id)` | [part_routes.py L207](web/routes/part_routes.py#L207) |

### [logic_mods/parts.py](logic_mods/parts.py)

| Signature | Direct route calls |
|---|---|
| `add_work_order_part(conn, work_order_id, part_number, description, quantity, status, note, part_id=None, *, company_id)` | [part_routes.py L79](web/routes/part_routes.py#L79) |
| `get_work_order_parts(conn, work_order_id, *, company_id)` | [work_order_routes.py L54](web/routes/work_order_routes.py#L54) |
| `update_work_order_part_status(conn, work_order_part_id, status, *, company_id)` | [part_routes.py L142](web/routes/part_routes.py#L142) |
| `get_work_order_part_by_id(conn, work_order_part_id, *, company_id)` | [part_routes.py L137](web/routes/part_routes.py#L137), [part_routes.py L201](web/routes/part_routes.py#L201), [part_routes.py L290](web/routes/part_routes.py#L290), [part_routes.py L425](web/routes/part_routes.py#L425) |
| `get_all_work_order_parts(conn, *, company_id)` | — |
| `get_open_part_requests(conn, *, company_id)` | [part_routes.py L187](web/routes/part_routes.py#L187) |
| `update_work_order_part_details(conn, work_order_part_id, part_number, description, quantity, status, note, *, company_id)` | [part_routes.py L237](web/routes/part_routes.py#L237) |
| `link_catalog_part_to_request(conn, work_order_part_id, catalog_part_id, *, company_id)` | [part_routes.py L437](web/routes/part_routes.py#L437) |
| `add_part_machine_campatibility(conn, part_id, machine_id, *, company_id)` | — |
| `add_part_machine_compatibilities(conn, part_id, machine_ids, *, company_id)` | [part_routes.py L347](web/routes/part_routes.py#L347) |
| `get_catalog_part_by_id(conn, part_id, *, company_id)` | [part_routes.py L481](web/routes/part_routes.py#L481) |
| `get_compatible_machines_for_part(conn, part_id, *, company_id)` | [part_routes.py L488](web/routes/part_routes.py#L488) |
| `get_part_request_history(conn, part_id, *, company_id)` | [part_routes.py L492](web/routes/part_routes.py#L492) |

### [logic_mods/users.py](logic_mods/users.py)

| Signature | Direct route calls |
|---|---|
| `check_in(conn, user_id, note='', *, company_id)` | — |
| `check_out(conn, user_id, note='', *, company_id)` | — |
| `get_checked_in_users(conn, *, company_id)` | — |
| `get_mechanics(conn, *, company_id)` | [dashboard_routes.py L43](web/routes/dashboard_routes.py#L43), [work_order_routes.py L57](web/routes/work_order_routes.py#L57), [work_order_routes.py L92](web/routes/work_order_routes.py#L92) |
| `get_user_by_id(conn, user_id, *, company_id)` | — |

### [logic_mods/work_orders.py](logic_mods/work_orders.py)

| Signature | Direct route calls |
|---|---|
| `get_open_work_orders(conn, *, company_id)` | — |
| `get_all_work_orders(conn, *, company_id)` | [work_order_routes.py L167](web/routes/work_order_routes.py#L167) |
| `get_work_order_by_id(conn, work_order_id, *, company_id)` | [part_routes.py L74](web/routes/part_routes.py#L74), [work_order_routes.py L50](web/routes/work_order_routes.py#L50), [work_order_routes.py L87](web/routes/work_order_routes.py#L87), [work_order_routes.py L142](web/routes/work_order_routes.py#L142), [work_order_routes.py L216](web/routes/work_order_routes.py#L216) |
| `add_work_order_comment(conn, work_order_id, user_id, comment, *, company_id)` | [work_order_routes.py L147](web/routes/work_order_routes.py#L147) |
| `get_work_order_comments(conn, work_order_id, *, company_id)` | — |
| `get_work_order_events(conn, work_order_id, *, company_id)` | — |
| `add_work_order_event(conn, work_order_id, event_type, description, user_id=None, *, company_id)` | [part_routes.py L98](web/routes/part_routes.py#L98), [part_routes.py L151](web/routes/part_routes.py#L151), [part_routes.py L248](web/routes/part_routes.py#L248), [part_routes.py L444](web/routes/part_routes.py#L444), [work_order_routes.py L106](web/routes/work_order_routes.py#L106), [work_order_routes.py L229](web/routes/work_order_routes.py#L229), [work_order_routes.py L252](web/routes/work_order_routes.py#L252), [work_order_routes.py L267](web/routes/work_order_routes.py#L267) |
| `get_work_order_timeline(conn, work_order_id, *, company_id)` | [work_order_routes.py L51](web/routes/work_order_routes.py#L51) |
| `update_work_order_status(conn, work_order_id, new_status, *, company_id)` | [part_routes.py L91](web/routes/part_routes.py#L91), [work_order_routes.py L222](web/routes/work_order_routes.py#L222) |
| `close_machine_fault_for_work_order(conn, work_order_id, *, company_id)` | [work_order_routes.py L242](web/routes/work_order_routes.py#L242) |
| `get_work_order_status_counts(conn, *, company_id)` | [dashboard_routes.py L41](web/routes/dashboard_routes.py#L41) |
| `assign_work_order_mechanic(conn, work_order_id, mechanic_id, *, company_id)` | [work_order_routes.py L99](web/routes/work_order_routes.py#L99) |
| `get_work_orders_for_mechanic(conn, mechanic_id, *, company_id)` | [dashboard_routes.py L45](web/routes/dashboard_routes.py#L45) |
| `get_open_machine_fault(conn, machine_id, item_name, *, company_id)` | — |
| `create_machine_fault(conn, machine_id, item_name, operator_decision=None, *, company_id)` | — |
| `update_machine_fault_last_reported(conn, fault_id, *, company_id)` | — |
| `link_fault_to_work_order(conn, fault_id, work_order_id, *, company_id)` | — |

### [seed.py](seed.py)

| Signature | Direct route calls |
|---|---|
| `seed_user(cursor, user_data, *, company_id)` | — |
| `assign_permission(cursor, company_user_id, permission_key, *, company_id)` | — |
| `assign_user_permissions(cursor, company_user_id, user_data, *, company_id)` | — |
