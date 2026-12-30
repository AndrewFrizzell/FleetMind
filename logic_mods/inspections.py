from logic_mods.company import (
    company_write,
    get_company_admin_dashboard,
    get_company_user_permissions,
    require_job,
    require_machine,
    require_member
)

from logic_mods.jobs import get_active_jobs
from logic_mods.machines import get_machine_checklist, refresh_machine_operational_state, update_machine_meter
from logic_mods.work_orders import (
    get_open_machine_fault,
    create_machine_fault,
    update_machine_fault_last_reported,
    add_work_order_event,
    link_fault_to_work_order
)

#get all inspections
def get_all_inspections(conn, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT
            i.inspection_id,
            i.machine_id,
            i.inspection_date,
            i.status,
            i.passed,
            i.notes,
            u.name AS operator_name,
            m.serial_number,
            m.type,
            m.make,
            m.model
        FROM Inspections i 
        JOIN User u
            ON i.operator_id = u.user_id
        JOIN Machine m
            ON i.machine_id = m.machine_id
        WHERE m.company_id = ?
        ORDER BY i.inspection_date DESC
    """, (company_id,))

    return cur.fetchall()

def get_inspections_by_user(conn, user_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT 
            i.inspection_id,
            i.machine_id,
            i.inspection_date,
            i.status,
            i.passed,
            i.notes,
            m.serial_number,
            m.type,
            m.make,
            m.model
        FROM Inspections i
        JOIN Machine m
            ON i.machine_id = m.machine_id
        WHERE m.company_id = ?
            AND i.operator_id = ?
        ORDER BY i.inspection_date DESC
    """, (company_id, user_id))

    return cur.fetchall()

def get_open_inspection_for_machine(conn, machine_id, *, company_id):
    cur = conn.cursor()
    cur.execute("""
        SELECT *
        FROM Inspections
        WHERE machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
            AND machine_id = ?
            AND status = 'open'
        ORDER BY inspection_date DESC
        LIMIT 1
    """, (company_id, machine_id))

    return cur.fetchone()

@company_write
def create_open_inspection(conn, machine_id, operator_id, opening_meter=None, notes=None, job_id=None, *, company_id):
    require_member(conn, company_id, operator_id)
    require_machine(conn, company_id, machine_id)
    if not conn.execute("""
        SELECT 1 FROM Machine WHERE company_id=? AND machine_id=? AND active=1 AND status='active'
    """, (company_id, machine_id)).fetchone():
        raise ValueError("Activate the machine before opening an inspection.")
    if job_id is not None:
        require_job(conn, company_id, job_id)
    existing_inspection = get_open_inspection_for_machine(conn, machine_id, company_id=company_id)

    if existing_inspection:
        raise ValueError("An inspection is already open for this machine.")
    if opening_meter is not None:
        opening_meter = update_machine_meter(conn, machine_id, opening_meter, company_id=company_id)

    cur = conn.cursor()
    cur.execute("""
        INSERT INTO Inspections (
            machine_id,
            operator_id,
            job_id,
            opening_meter,
            notes,
            status,
            passed    
            )
        SELECT machine_id, ?, ?, ?, ?, 'open', 1
        FROM Machine
        WHERE company_id = ? AND machine_id = ?
    """, (
        operator_id,
        job_id,
        opening_meter,
        notes,
        company_id,
        machine_id
    ))

    inspection_id = cur.lastrowid

    cur.execute("""
        SELECT *
        FROM Inspections
        WHERE machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
            AND inspection_id = ?
    """, (company_id, inspection_id))

    return cur.fetchone()

def latest_inspection_id(conn, machine_id, *, company_id):
    cur = conn.cursor()
    cur.execute("""
        SELECT COALESCE(MAX(i.inspection_id), 0) FROM Inspections i
        JOIN Machine m ON m.machine_id = i.machine_id
        WHERE m.company_id = ? AND i.machine_id = ?
    """, (company_id, machine_id))
    return cur.fetchone()[0]


@company_write
def submit_inspection(conn, machine_id, operator_id, form, *, company_id):
    """Resolve the current form and its authorization under the same lock as all writes."""
    member = require_member(conn, company_id, operator_id)
    grants = get_company_user_permissions(conn, member["company_user_id"], company_id=company_id)
    keys = {row["permission_key"] for row in grants}
    require_machine(conn, company_id, machine_id)
    existing = get_open_inspection_for_machine(conn, machine_id, company_id=company_id)
    action = form.get("inspection_action", "open")
    if "machines.view" not in keys:
        raise PermissionError
    if existing:
        if existing["operator_id"] != operator_id or "inspections.edit_open" not in keys:
            raise PermissionError
        if action not in ("update", "close") or "opening_meter" in form:
            raise ValueError("An inspection is already open. Reload before updating it.")
        if form.get("inspection_id") != str(existing["inspection_id"]):
            raise ValueError("The open inspection changed. Reload before continuing.")
    elif action != "open" or "current_meter" in form:
        raise ValueError("This inspection is no longer open.")
    elif "inspections.create" not in keys:
        raise PermissionError

    job_id = form.get("job_id") or None
    if not existing and job_id:
        if "jobs.view" not in keys:
            raise PermissionError
        if not any(str(job["job_id"]) == job_id for job in get_active_jobs(conn, company_id=company_id)):
            raise LookupError("Job not found")
    if not existing:
        latest = latest_inspection_id(conn, machine_id, company_id=company_id)
        if form.get("last_inspection_id", "0") != str(latest):
            raise ValueError("This inspection form has already been submitted. Reload it.")

    meter = form.get("current_meter" if existing else "opening_meter")
    if meter is None:
        raise ValueError("Enter a meter reading.")
    if existing:
        inspection_id = existing["inspection_id"]
        if "notes" in form:
            conn.execute("""
                UPDATE Inspections SET notes = ?
                WHERE inspection_id = ? AND operator_id = ? AND status = 'open'
                    AND machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
            """, (form["notes"], inspection_id, operator_id, company_id))
    else:
        inspection = create_open_inspection(
            conn, machine_id, operator_id, meter, form.get("notes", ""), job_id, company_id=company_id
        )
        inspection_id = inspection["inspection_id"]

    saved = {row["item_name"]: row for row in get_inspection_items(conn, inspection_id, company_id=company_id)}
    results = {}
    for item in get_machine_checklist(conn, machine_id, company_id=company_id):
        item_id = item["master_item_id"]
        previous = saved.get(item["name"])
        answer = form.get(f"item_{item_id}")
        if answer is None and previous:
            answer = "pass" if previous["passed"] else "fail"
        if answer not in ("pass", "fail"):
            raise ValueError("Choose Pass or Fail for each checklist item.")
        decision = form.get(f"decision_{item_id}", previous["operator_decision"] if previous else None)
        if decision not in (None, "", "continue_running", "down"):
            raise ValueError("Invalid operating decision.")
        note = form.get(f"note_{item_id}", previous["note"] if previous else "")
        # Resubmitting a prefilled failure after its repair is not a new report.
        if (previous and not previous["passed"] and answer == "fail"
                and (previous["note"] or "") == (note or "")
                and (previous["operator_decision"] or "") == (decision or "")
                and not get_open_machine_fault(conn, machine_id, item["name"], company_id=company_id)):
            continue
        results[item["name"]] = {
            "passed": answer == "pass",
            "note": note,
            "operator_decision": (decision or None) if answer == "fail" else None
        }
    save_inspection_items(conn, inspection_id, machine_id, operator_id, results, company_id=company_id)
    if action == "close" or any(item["operator_decision"] == "down" for item in results.values()):
        close_inspection(conn, inspection_id, meter, company_id=company_id)
    elif existing:
        update_machine_meter(conn, machine_id, meter, company_id=company_id)
    return inspection_id


@company_write
def save_inspection_items(conn, inspection_id, machine_id, operator_id, results, *, company_id):
    require_member(conn, company_id, operator_id)
    current = get_open_inspection_for_machine(conn, machine_id, company_id=company_id)
    if not current or current["inspection_id"] != inspection_id or current["operator_id"] != operator_id:
        raise ValueError("Open inspection not found for this operator and machine.")

    cur = conn.cursor()
    for item_name, data in results.items():
        passed = data["passed"]
        decision = data.get("operator_decision") if not passed else None
        note = data.get("note", "")
        created = False
        if not passed:
            fault = get_open_machine_fault(conn, machine_id, item_name, company_id=company_id)
            if fault:
                fault_id = fault["fault_id"]
                update_machine_fault_last_reported(conn, fault_id, decision, company_id=company_id)
            else:
                fault_id = create_machine_fault(conn, machine_id, item_name, decision, company_id=company_id)
            if not fault or fault["work_order_id"] is None:
                cur.execute("""
                    INSERT INTO WorkOrder (machine_id, created_by, status, priority, work_order_type, notes)
                    SELECT machine_id, ?, 'open', 2, 'repair', ?
                    FROM Machine WHERE company_id = ? AND machine_id = ?
                """, (operator_id, f"Auto-created from inspection: {item_name}", company_id, machine_id))
                order_id = cur.lastrowid
                add_work_order_event(
                    conn, order_id, "work_order_created",
                    f"Work order #{order_id} created from failed inspection item: {item_name}",
                    operator_id, company_id=company_id
                )
                link_fault_to_work_order(conn, fault_id, order_id, company_id=company_id)
                created = True

        cur.execute("""
            UPDATE InspectionItems SET passed = ?, note = ?, operator_decision = ?,
                created_work_order = MAX(created_work_order, ?)
            WHERE item_name = ? AND inspection_id = ? AND inspection_id IN (
                SELECT i.inspection_id FROM Inspections i JOIN Machine m ON m.machine_id = i.machine_id
                WHERE m.company_id = ? AND i.machine_id = ? AND i.status = 'open'
            )
        """, (int(passed), note, decision, int(created), item_name, inspection_id, company_id, machine_id))
        if not cur.rowcount:
            cur.execute("""
                INSERT INTO InspectionItems
                    (inspection_id, item_name, passed, note, operator_decision, created_work_order)
                SELECT i.inspection_id, ?, ?, ?, ?, ?
                FROM Inspections i JOIN Machine m ON m.machine_id = i.machine_id
                WHERE m.company_id = ? AND i.inspection_id = ? AND i.status = 'open'
            """, (item_name, int(passed), note, decision, int(created), company_id, inspection_id))

    cur.execute("""
        UPDATE Inspections SET passed = NOT EXISTS (
            SELECT 1 FROM InspectionItems WHERE inspection_id = Inspections.inspection_id AND passed = 0
        )
        WHERE machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
            AND inspection_id = ? AND status = 'open'
    """, (company_id, inspection_id))
    refresh_machine_operational_state(conn, machine_id, company_id=company_id)


@company_write
def close_inspection(conn, inspection_id, closing_meter=None, *, company_id):
    cur = conn.cursor()
    cur.execute("""
        SELECT i.machine_id, i.opening_meter FROM Inspections i
        JOIN Machine m ON m.machine_id = i.machine_id
        WHERE m.company_id = ? AND i.inspection_id = ? AND i.status = 'open'
    """, (company_id, inspection_id))
    row = cur.fetchone()
    if not row:
        return
    closing_meter = update_machine_meter(conn, row["machine_id"], closing_meter, company_id=company_id)
    if row["opening_meter"] is not None and closing_meter < row["opening_meter"]:
        raise ValueError("Closing meter cannot be lower than the opening reading.")
    cur.execute("""
        UPDATE Inspections SET status = 'closed', closing_meter = ?, closed_at = datetime('now')
        WHERE machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
            AND inspection_id = ? AND status = 'open'
    """, (closing_meter, company_id, inspection_id))


def get_inspections_for_operator(conn, operator_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT 
            i.inspection_id,
            i.machine_id,
            i.inspection_date,
            i.status,
            i.opening_meter,
            i.closing_meter,
            i.closed_at,
            i.passed,
            i.notes,
                
            m.unit_number,
            m.serial_number,
            m.type,
            m.make,
            m.model,
            m.current_meter_reading
                
        FROM Inspections i 
        JOIN Machine m
            ON i.machine_id = m.machine_id
        WHERE m.company_id = ?
            AND i.operator_id = ?
        ORDER BY i.inspection_date DESC
    """, (company_id, operator_id))

    return cur.fetchall()

def get_operator_machine_list(conn, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT 
            m.machine_id,
            m.unit_number,
            m.serial_number,
            m.type,
            m.make,
            m.model,
            m.current_meter_reading,
            m.operational_state,
                
            i.inspection_id AS open_inspection_id,
            i.operator_id AS open_operator_id,
            u.name AS open_operator_name
            
        FROM Machine m
        
        LEFT JOIN Inspections i 
            ON m.machine_id = i.machine_id
            AND i.status = 'open'
                
        LEFT JOIN User u 
            ON i.operator_id = u.user_id

        WHERE m.company_id = ?
            AND m.status = 'active' AND m.active = 1

        ORDER BY m.unit_number ASC 
    """, (company_id,))

    return cur.fetchall()

def get_inspection_by_id(conn, inspection_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT 
            i.inspection_id,
            i.machine_id,
            i.operator_id,
            i.job_id,
            i.inspection_date,
            i.status,
            i.opening_meter,
            i.closing_meter,
            i.closed_at,
            i.notes,
            i.passed,

            m.unit_number,
            m.serial_number,
            m.make,
            m.model,
            m.type,
                
            u.name AS operator_name,
                
            j.name AS job_name
        FROM Inspections i 
        JOIN Machine m
            ON i.machine_id = m.machine_id
        JOIN User u
            ON i.operator_id = u.user_id
        LEFT JOIN Job j
            ON i.job_id = j.job_id AND j.company_id = m.company_id
        WHERE m.company_id = ?
            AND i.inspection_id = ?
    """, (company_id, inspection_id))

    return cur.fetchone()

def get_inspection_items(conn, inspection_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT
            inspection_item_id,
            item_name,
            passed,
            operator_decision,
            inspection_phase,
            created_work_order,
            note
        FROM InspectionItems
        WHERE inspection_id IN (
            SELECT i.inspection_id FROM Inspections i
            JOIN Machine m ON m.machine_id = i.machine_id
            WHERE m.company_id = ?
        )
            AND inspection_id = ?
        ORDER BY item_name ASC
    """, (company_id, inspection_id))

    return cur.fetchall()


def can_resolve_inspection(conn, inspection, *, company_id):
    if inspection["status"] != "open":
        return False
    if not conn.execute("""
        SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'InspectionResolution'
    """).fetchone():
        return False
    return get_company_admin_dashboard(conn, inspection["operator_id"], company_id=company_id) is None


def get_inspection_resolution(conn, inspection_id, *, company_id):
    cur = conn.cursor()
    cur.execute("""
        SELECT r.resolved_by, u.name AS resolver_name, r.resolved_at, r.reason
        FROM InspectionResolution r
        JOIN Inspections i ON i.inspection_id = r.inspection_id
        JOIN Machine m ON m.machine_id = i.machine_id AND m.company_id = r.company_id
        JOIN User u ON u.user_id = r.resolved_by
        WHERE r.company_id = ? AND r.inspection_id = ? AND i.status = 'abandoned'
    """, (company_id, inspection_id))
    return cur.fetchone()


@company_write
def resolve_abandoned_inspection(conn, inspection_id, actor_id, reason, *, company_id):
    member = require_member(conn, company_id, actor_id)
    grants = get_company_user_permissions(conn, member["company_user_id"], company_id=company_id)
    if not {"inspections.view_all", "inspections.resolve_abandoned"}.issubset(
        {grant["permission_key"] for grant in grants}
    ):
        raise PermissionError
    inspection = get_inspection_by_id(conn, inspection_id, company_id=company_id)
    if not inspection:
        raise LookupError
    if not can_resolve_inspection(conn, inspection, company_id=company_id):
        raise ValueError("The inspection must be open and the operator must lack eligible company membership.")
    reason = (reason or "").strip()
    if not 1 <= len(reason) <= 1000 or "\x00" in reason:
        raise ValueError("Enter a resolution reason of 1 to 1000 characters.")

    cur = conn.cursor()
    cur.execute("""
        INSERT INTO InspectionResolution (inspection_id, company_id, resolved_by, reason)
        VALUES (?, ?, ?, ?)
    """, (inspection_id, company_id, actor_id, reason))
    cur.execute("""
        UPDATE Inspections SET status = 'abandoned'
        WHERE inspection_id = ? AND status = 'open'
            AND machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
    """, (inspection_id, company_id))
    if cur.rowcount != 1:
        raise ValueError("Inspection is no longer open.")
