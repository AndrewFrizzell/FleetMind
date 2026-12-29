# Company scope and route callers

The Phase 3 functions below keep their old positional arguments and add the required keyword-only argument `company_id`. Each signature below becomes its previous signature by removing the final `, *, company_id`. Links refer to the integrated Phase 4 routes. A dash indicates no direct route call.

## Phase 4 access checks

- Account authentication uses `get_user_by_email(conn, email)` and `get_active_account(conn, user_id)` independently of any company. `get_eligible_companies(conn, user_id)` lists only the signed-in user's eligible companies. One company is selected automatically. Multiple companies require selection at `/select-company`. No eligible company leaves the account signed in without operational access.
- Use `@login_required` on every operational route. It refreshes the account and role, validates the selected membership and company, and allows only trial or active subscriptions. It sets `g.membership` and `g.company_id`. A revoked selection is cleared and denied without silently switching companies. Reserve `@account_required` for account-only pages.
- Use `g.company_id` for data access. Only the selector accepts a company choice and checks it against the current eligible list. The shared navbar links back to that selector.
- Pass the validated ID to every call, including nested reads and event logging. For example, use `get_machine_by_id(conn, machine_id, company_id=company_id)`. An employee ID identifies an assignment or actor, not the company.
- Handle absent rows, empty lists and rejected relationships. Validation raises `ValueError`. Single-table updates scoped to a missing row can affect zero rows. Load the scoped target before reporting success. Supply the session user for attributed events. Reserve a null actor for system events.
- [Work-order completion](web/routes/work_order_routes.py) uses the scoped `get_work_order_by_id` lookup. Route modules contain no direct SQL.
- [Company administration](web/routes/company_admin.py) uses the single membership row validated by `require_member`. `get_company_admin_dashboard` now returns a row or None. The dashboard requires `company.settings` and the user list requires `users.manage` for that membership. Existing operational role checks remain in place.
- Supply a stable, private `FLEETMIND_SECRET_KEY` shared by all workers for deployment. Without it, the app generates a temporary session key per process.
- Guarded writes use savepoints for nested operations. Commit caller-owned transactions explicitly, including `add_work_order_part` and `add_part_machine_compatibilities`. Roll back failed workflows.
- Keep the existing spelling of `add_part_machine_campatibility` when updating callers.

## Changed signatures

### [logic_mods/company.py](logic_mods/company.py)

| Signature | Direct route calls |
|---|---|
| `get_company_admin_dashboard(conn, user_id, *, company_id)` | — |
| `get_company_user(conn, company_user_id, *, company_id)` | — |
| `approve_company_user(conn, company_user_id, *, company_id)` | — |
| `reject_company_user(conn, company_user_id, *, company_id)` | — |
| `get_company_user_permissions(conn, company_user_id, *, company_id)` | [company_admin.py L13](web/routes/company_admin.py#L13) |
| `save_company_user_permissions(conn, company_user_id, permission_ids, *, company_id)` | — |

### [logic_mods/inspections.py](logic_mods/inspections.py)

| Signature | Direct route calls |
|---|---|
| `get_all_inspections(conn, *, company_id)` | [inspection_routes.py L211](web/routes/inspection_routes.py#L211) |
| `get_inspections_by_user(conn, user_id, *, company_id)` | [inspection_routes.py L209](web/routes/inspection_routes.py#L209) |
| `get_open_inspection_for_machine(conn, machine_id, *, company_id)` | [inspection_routes.py L56](web/routes/inspection_routes.py#L56) |
| `create_open_inspection(conn, machine_id, operator_id, opening_meter=None, notes=None, job_id=None, *, company_id)` | [inspection_routes.py L106](web/routes/inspection_routes.py#L106) |
| `save_inspection_items(conn, inspection_id, machine_id, operator_id, results, *, company_id)` | [inspection_routes.py L142](web/routes/inspection_routes.py#L142) |
| `close_inspection(conn, inspection_id, closing_meter=None, *, company_id)` | [inspection_routes.py L84](web/routes/inspection_routes.py#L84), [inspection_routes.py L165](web/routes/inspection_routes.py#L165), [inspection_routes.py L172](web/routes/inspection_routes.py#L172) |
| `get_inspections_for_operator(conn, operator_id, *, company_id)` | [dashboard_routes.py L39](web/routes/dashboard_routes.py#L39) |
| `get_operator_machine_list(conn, *, company_id)` | — |
| `get_inspection_by_id(conn, inspection_id, *, company_id)` | [inspection_routes.py L227](web/routes/inspection_routes.py#L227) |
| `get_inspection_items(conn, inspection_id, *, company_id)` | [inspection_routes.py L237](web/routes/inspection_routes.py#L237) |

### [logic_mods/jobs.py](logic_mods/jobs.py)

| Signature | Direct route calls |
|---|---|
| `get_jobs_for_foreman(conn, foreman_id, *, company_id)` | [dashboard_routes.py L67](web/routes/dashboard_routes.py#L67) |
| `get_job_by_id(conn, job_id, *, company_id)` | [job_routes.py L41](web/routes/job_routes.py#L41), [job_routes.py L116](web/routes/job_routes.py#L116), [job_routes.py L165](web/routes/job_routes.py#L165), [job_routes.py L209](web/routes/job_routes.py#L209) |
| `get_machines_for_job(conn, job_id, *, company_id)` | [job_routes.py L50](web/routes/job_routes.py#L50) |
| `get_active_jobs(conn, *, company_id)` | [inspection_routes.py L54](web/routes/inspection_routes.py#L54) |
| `create_job(conn, name, location, foreman_id, *, company_id)` | [job_routes.py L83](web/routes/job_routes.py#L83) |
| `get_machines_available_for_job(conn, job_id, *, company_id)` | [job_routes.py L51](web/routes/job_routes.py#L51) |
| `assign_machine_to_job(conn, machine_id, job_id, *, company_id)` | [job_routes.py L128](web/routes/job_routes.py#L128) |
| `get_open_work_orders_for_job(conn, job_id, *, company_id)` | [job_routes.py L47](web/routes/job_routes.py#L47) |
| `get_recent_inspections_for_job(conn, job_id, *, company_id)` | [job_routes.py L48](web/routes/job_routes.py#L48) |
| `add_job_event(conn, job_id, event_type, description, user_id=None, *, company_id)` | [job_routes.py L135](web/routes/job_routes.py#L135), [job_routes.py L181](web/routes/job_routes.py#L181), [job_routes.py L213](web/routes/job_routes.py#L213) |
| `get_job_events(conn, job_id, *, company_id)` | [job_routes.py L49](web/routes/job_routes.py#L49) |

### [logic_mods/machines.py](logic_mods/machines.py)

| Signature | Direct route calls |
|---|---|
| `create_machine(conn, unit_number, department, serial_number, vin_number, machine_type, make='', model='', year=None, meter_type='hours', current_meter_reading=0, status='active', current_job_id=None, photo_url=None, *, company_id)` | [machine_routes.py L114](web/routes/machine_routes.py#L114) |
| `update_machine_meter(conn, machine_id, new_meter_reading, *, company_id)` | [inspection_routes.py L81](web/routes/inspection_routes.py#L81), [inspection_routes.py L104](web/routes/inspection_routes.py#L104) |
| `get_machine_current_meter(conn, machine_id, *, company_id)` | [inspection_routes.py L66](web/routes/inspection_routes.py#L66) |
| `get_all_machines(conn, include_inactive=True, *, company_id)` | [dashboard_routes.py L52](web/routes/dashboard_routes.py#L52), [dashboard_routes.py L86](web/routes/dashboard_routes.py#L86), [machine_routes.py L45](web/routes/machine_routes.py#L45), [part_routes.py L315](web/routes/part_routes.py#L315) |
| `get_machine_by_id(conn, machine_id, *, company_id)` | [inspection_routes.py L46](web/routes/inspection_routes.py#L46), [job_routes.py L120](web/routes/job_routes.py#L120), [job_routes.py L168](web/routes/job_routes.py#L168), [machine_routes.py L61](web/routes/machine_routes.py#L61), [machine_routes.py L166](web/routes/machine_routes.py#L166), [machine_routes.py L195](web/routes/machine_routes.py#L195), [machine_routes.py L253](web/routes/machine_routes.py#L253), [part_routes.py L309](web/routes/part_routes.py#L309) |
| `get_open_work_orders_for_machine(conn, machine_id, *, company_id)` | [machine_routes.py L69](web/routes/machine_routes.py#L69) |
| `get_recent_inspections_for_machine(conn, machine_id, *, company_id)` | [machine_routes.py L70](web/routes/machine_routes.py#L70) |
| `get_open_faults_for_machine(conn, machine_id, *, company_id)` | [machine_routes.py L63](web/routes/machine_routes.py#L63) |
| `remove_machine_from_job(conn, machine_id, *, company_id)` | [job_routes.py L173](web/routes/job_routes.py#L173) |
| `get_machine_unit_number(conn, machine_id, *, company_id)` | [job_routes.py L126](web/routes/job_routes.py#L126), [job_routes.py L179](web/routes/job_routes.py#L179) |
| `update_machine_operational_state(conn, machine_id, operational_state, *, company_id)` | [inspection_routes.py L157](web/routes/inspection_routes.py#L157), [inspection_routes.py L181](web/routes/inspection_routes.py#L181) |
| `refresh_machine_operational_state(conn, machine_id, *, company_id)` | [work_order_routes.py L251](web/routes/work_order_routes.py#L251) |
| `get_master_checklist_items(conn, *, company_id)` | [machine_routes.py L170](web/routes/machine_routes.py#L170), [machine_routes.py L199](web/routes/machine_routes.py#L199) |
| `create_master_checklist_item(conn, name, description=None, *, company_id)` | [machine_routes.py L208](web/routes/machine_routes.py#L208) |
| `get_machine_checklist(conn, machine_id, *, company_id)` | [inspection_routes.py L52](web/routes/inspection_routes.py#L52), [machine_routes.py L71](web/routes/machine_routes.py#L71), [machine_routes.py L171](web/routes/machine_routes.py#L171), [machine_routes.py L235](web/routes/machine_routes.py#L235) |
| `add_item_to_machine_checklist(conn, machine_id, master_item_id, *, company_id)` | [machine_routes.py L205](web/routes/machine_routes.py#L205), [machine_routes.py L214](web/routes/machine_routes.py#L214) |
| `remove_item_from_machine_checklist(conn, machine_checklist_item_id, *, company_id)` | [machine_routes.py L239](web/routes/machine_routes.py#L239) |
| `get_active_checklist_items(conn, *, company_id)` | — |

### [logic_mods/maintenance.py](logic_mods/maintenance.py)

| Signature | Direct route calls |
|---|---|
| `create_machine_schedule(conn, machine_id, name, description, interval_type, interval_value, last_completed_meter=None, last_completed_date=None, *, company_id)` | [machine_routes.py L273](web/routes/machine_routes.py#L273) |
| `get_maintenance_schedules_for_machine(conn, machine_id, *, company_id)` | [machine_routes.py L72](web/routes/machine_routes.py#L72) |
| `get_maintenance_schedule_by_id(conn, maintenance_id, *, company_id)` | [maintenance_routes.py L50](web/routes/maintenance_routes.py#L50) |
| `get_all_maintenance_schedules(conn, *, company_id)` | [maintenance_routes.py L31](web/routes/maintenance_routes.py#L31) |
| `create_maintenance_work_order(conn, maintenance_id, created_by, *, company_id)` | [maintenance_routes.py L52](web/routes/maintenance_routes.py#L52) |
| `complete_maintenance_schedule(conn, maintenance_id, *, company_id)` | [work_order_routes.py L266](web/routes/work_order_routes.py#L266) |

### [logic_mods/part_catalog.py](logic_mods/part_catalog.py)

| Signature | Direct route calls |
|---|---|
| `create_part(conn, part_number, name, description=None, manufacturer=None, unit_of_measure='each', default_cost=None, *, company_id)` | [part_routes.py L343](web/routes/part_routes.py#L343) |
| `get_part_by_id(conn, part_id, *, company_id)` | [part_routes.py L229](web/routes/part_routes.py#L229), [part_routes.py L447](web/routes/part_routes.py#L447) |
| `get_all_parts(conn, *, company_id)` | [part_routes.py L179](web/routes/part_routes.py#L179) |
| `search_parts(conn, search_term, *, company_id)` | — |
| `find_existing_part(conn, part_number, name, *, company_id)` | — |
| `get_parts_for_machine(conn, machine_id, *, company_id)` | [part_routes.py L220](web/routes/part_routes.py#L220) |

### [logic_mods/parts.py](logic_mods/parts.py)

| Signature | Direct route calls |
|---|---|
| `add_work_order_part(conn, work_order_id, part_number, description, quantity, status, note, part_id=None, *, company_id)` | [part_routes.py L80](web/routes/part_routes.py#L80) |
| `get_work_order_parts(conn, work_order_id, *, company_id)` | [work_order_routes.py L53](web/routes/work_order_routes.py#L53) |
| `update_work_order_part_status(conn, work_order_part_id, status, *, company_id)` | [part_routes.py L146](web/routes/part_routes.py#L146) |
| `get_work_order_part_by_id(conn, work_order_part_id, *, company_id)` | [part_routes.py L141](web/routes/part_routes.py#L141), [part_routes.py L214](web/routes/part_routes.py#L214), [part_routes.py L301](web/routes/part_routes.py#L301), [part_routes.py L439](web/routes/part_routes.py#L439) |
| `get_all_work_order_parts(conn, *, company_id)` | — |
| `get_open_part_requests(conn, *, company_id)` | [part_routes.py L197](web/routes/part_routes.py#L197) |
| `update_work_order_part_details(conn, work_order_part_id, part_number, description, quantity, status, note, *, company_id)` | [part_routes.py L247](web/routes/part_routes.py#L247) |
| `link_catalog_part_to_request(conn, work_order_part_id, catalog_part_id, *, company_id)` | [part_routes.py L451](web/routes/part_routes.py#L451) |
| `add_part_machine_campatibility(conn, part_id, machine_id, *, company_id)` | — |
| `add_part_machine_compatibilities(conn, part_id, machine_ids, *, company_id)` | [part_routes.py L358](web/routes/part_routes.py#L358) |
| `get_catalog_part_by_id(conn, part_id, *, company_id)` | [part_routes.py L497](web/routes/part_routes.py#L497) |
| `get_compatible_machines_for_part(conn, part_id, *, company_id)` | [part_routes.py L502](web/routes/part_routes.py#L502) |
| `get_part_request_history(conn, part_id, *, company_id)` | [part_routes.py L504](web/routes/part_routes.py#L504) |

### [logic_mods/users.py](logic_mods/users.py)

| Signature | Direct route calls |
|---|---|
| `check_in(conn, user_id, note='', *, company_id)` | — |
| `check_out(conn, user_id, note='', *, company_id)` | — |
| `get_checked_in_users(conn, *, company_id)` | — |
| `get_mechanics(conn, *, company_id)` | [dashboard_routes.py L85](web/routes/dashboard_routes.py#L85), [work_order_routes.py L54](web/routes/work_order_routes.py#L54) |
| `get_user_by_id(conn, user_id, *, company_id)` | [work_order_routes.py L92](web/routes/work_order_routes.py#L92) |

### [logic_mods/work_orders.py](logic_mods/work_orders.py)

| Signature | Direct route calls |
|---|---|
| `get_open_work_orders(conn, *, company_id)` | [dashboard_routes.py L84](web/routes/dashboard_routes.py#L84) |
| `get_all_work_orders(conn, *, company_id)` | [work_order_routes.py L170](web/routes/work_order_routes.py#L170) |
| `get_work_order_by_id(conn, work_order_id, *, company_id)` | [part_routes.py L75](web/routes/part_routes.py#L75), [work_order_routes.py L51](web/routes/work_order_routes.py#L51), [work_order_routes.py L87](web/routes/work_order_routes.py#L87), [work_order_routes.py L141](web/routes/work_order_routes.py#L141), [work_order_routes.py L220](web/routes/work_order_routes.py#L220) |
| `add_work_order_comment(conn, work_order_id, user_id, comment, *, company_id)` | [work_order_routes.py L146](web/routes/work_order_routes.py#L146) |
| `get_work_order_comments(conn, work_order_id, *, company_id)` | — |
| `get_work_order_events(conn, work_order_id, *, company_id)` | — |
| `add_work_order_event(conn, work_order_id, event_type, description, user_id=None, *, company_id)` | [part_routes.py L99](web/routes/part_routes.py#L99), [part_routes.py L155](web/routes/part_routes.py#L155), [part_routes.py L258](web/routes/part_routes.py#L258), [part_routes.py L458](web/routes/part_routes.py#L458), [work_order_routes.py L105](web/routes/work_order_routes.py#L105), [work_order_routes.py L233](web/routes/work_order_routes.py#L233), [work_order_routes.py L256](web/routes/work_order_routes.py#L256), [work_order_routes.py L271](web/routes/work_order_routes.py#L271) |
| `get_work_order_timeline(conn, work_order_id, *, company_id)` | [work_order_routes.py L52](web/routes/work_order_routes.py#L52) |
| `update_work_order_status(conn, work_order_id, new_status, *, company_id)` | [part_routes.py L92](web/routes/part_routes.py#L92), [work_order_routes.py L226](web/routes/work_order_routes.py#L226) |
| `close_machine_fault_for_work_order(conn, work_order_id, *, company_id)` | [work_order_routes.py L246](web/routes/work_order_routes.py#L246) |
| `get_work_order_status_counts(conn, *, company_id)` | [dashboard_routes.py L87](web/routes/dashboard_routes.py#L87) |
| `assign_work_order_mechanic(conn, work_order_id, mechanic_id, *, company_id)` | [work_order_routes.py L98](web/routes/work_order_routes.py#L98) |
| `get_work_orders_for_mechanic(conn, mechanic_id, *, company_id)` | [dashboard_routes.py L106](web/routes/dashboard_routes.py#L106) |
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
