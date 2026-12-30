from logic_mods.users import get_eligible_employees
from logic_mods.company import (
    company_write,
    require_job,
    require_permissions,
    require_member
)

def get_jobs_for_foreman(conn, foreman_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT 
            job_id,
            name,
            location,
            active
        FROM Job
        WHERE company_id = ?
            AND foreman_id = ?
            AND active = 1
        ORDER BY name ASC
    """, (company_id, foreman_id))

    return cur.fetchall()

def get_job_by_id(conn, job_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT 
            j.job_id,
            j.name,
            j.location,
            j.active,
            j.foreman_id,
            u.name AS foreman_name
        FROM Job j
        JOIN User u
            ON j.foreman_id = u.user_id
        WHERE j.company_id = ?
            AND j.job_id = ?
    """, (company_id, job_id))

    return cur.fetchone()

def get_machines_for_job(conn, job_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT
            machine_id,
            unit_number,
            serial_number,
            type,
            make,
            model,
            current_meter_reading,
            operational_state,
            status, active,
            (SELECT i.operator_id FROM Inspections i
             WHERE i.machine_id = Machine.machine_id AND i.status = 'open'
             ORDER BY i.inspection_date DESC LIMIT 1) AS open_operator_id
        FROM Machine
        WHERE company_id = ?
            AND current_job_id = ?
        ORDER BY unit_number ASC
    """, (company_id, job_id))

    return cur.fetchall()

def get_active_jobs(conn, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT job_id, name, location
        FROM Job
        WHERE company_id = ?
            AND active = 1
        ORDER BY name ASC
    """, (company_id,))

    return cur.fetchall()

@company_write
def create_job(conn, name, location, foreman_id, *, company_id):
    require_permissions(conn, foreman_id, "jobs.view", "jobs.create", "jobs.assign_machines", company_id=company_id)
    if not name.strip():
        raise ValueError("Job name is required.")
    cur = conn.cursor()

    cur.execute("""
        INSERT INTO Job (
            company_id,
            name,
            location,
            foreman_id,
            active    
        )
        VALUES (?, ?, ?, ?, 1)
    """, (company_id, name, location, foreman_id))

    return cur.lastrowid

def get_machines_available_for_job(conn, job_id, *, company_id):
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
            m.current_job_id,
            j.name AS current_job_name
        FROM Machine m
        LEFT JOIN Job j
            ON m.current_job_id = j.job_id AND j.company_id = m.company_id
        WHERE m.company_id = ? AND EXISTS (SELECT 1 FROM Job WHERE company_id = ? AND job_id = ? AND active = 1)
            AND m.status = 'active' AND m.active = 1
            AND (
                    current_job_id IS NULL
                    OR current_job_id != ?
                )
        ORDER BY unit_number ASC
    """, (company_id, company_id, job_id, job_id))

    return cur.fetchall()

def get_company_jobs(conn, *, company_id):
    cur = conn.cursor()
    cur.execute("""
        SELECT j.job_id, j.name, j.location, j.active, u.name AS foreman_name
        FROM Job j JOIN User u ON u.user_id = j.foreman_id
        WHERE j.company_id = ? ORDER BY j.active DESC, j.name
    """, (company_id,))
    return cur.fetchall()


def get_job_leads(conn, *, company_id):
    return get_eligible_employees(conn, ("jobs.view", "jobs.assign_machines"), company_id=company_id)


@company_write
def edit_job(conn, job_id, user_id, name, location, foreman_id, *, company_id):
    require_permissions(conn, user_id, "jobs.view", "jobs.edit", company_id=company_id)
    job = get_job_by_id(conn, job_id, company_id=company_id)
    if not job:
        raise LookupError
    name, location = name.strip(), location.strip()
    if not name:
        raise ValueError("Job name is required.")
    new_id = job["foreman_id"]
    if foreman_id and str(foreman_id) != str(new_id):
        leads = get_job_leads(conn, company_id=company_id)
        lead = next((row for row in leads if str(row["user_id"]) == str(foreman_id)), None)
        if not lead:
            raise ValueError("Select an eligible employee in this company.")
        new_id = lead["user_id"]
        add_job_event(conn, job_id, "job_reassigned",
                      f"Reassigned from {job['foreman_name']} (#{job['foreman_id']}) to {lead['name']} (#{new_id}).",
                      user_id, company_id=company_id)
    if (name, location) != (job["name"], job["location"] or ""):
        add_job_event(conn, job_id, "job_edited",
                      f"Changed {job['name']} ({job['location'] or 'No location'}) to {name} ({location or 'No location'}).",
                      user_id, company_id=company_id)
    conn.execute("""
        UPDATE Job SET name=?, location=?, foreman_id=? WHERE company_id=? AND job_id=?
    """, (name, location, new_id, company_id, job_id))


@company_write
def set_job_active(conn, job_id, user_id, active, *, company_id):
    require_permissions(conn, user_id, "jobs.view", "jobs.edit", company_id=company_id)
    job = get_job_by_id(conn, job_id, company_id=company_id)
    if not job:
        raise LookupError
    if job["active"] == active:
        return
    if not active and get_machines_for_job(conn, job_id, company_id=company_id):
        raise ValueError("Move or remove all assigned machines before deactivating this job.")
    if active and not any(row["user_id"] == job["foreman_id"] for row in get_job_leads(conn, company_id=company_id)):
        raise ValueError("Assign an eligible employee before activating this job.")
    conn.execute("UPDATE Job SET active=? WHERE company_id=? AND job_id=?", (int(active), company_id, job_id))
    action = "activated" if active else "deactivated"
    add_job_event(conn, job_id, f"job_{action}", f"Job {action}.", user_id, company_id=company_id)


@company_write
def move_machines(conn, machine_ids, job_id, user_id, *, company_id, remove=False):
    require_permissions(conn, user_id, "jobs.view", "machines.view", "jobs.assign_machines", company_id=company_id)
    job = get_job_by_id(conn, job_id, company_id=company_id)
    if not job:
        raise LookupError("Job not found")
    if not remove and not job["active"]:
        raise ValueError("Activate the job before assigning machines.")
    if not machine_ids:
        raise ValueError("Select at least one machine.")
    cur = conn.cursor()
    for machine_id in dict.fromkeys(machine_ids):
        cur.execute("""
            SELECT machine_id, unit_number, current_job_id, status, active
            FROM Machine WHERE company_id = ? AND machine_id = ?
        """, (company_id, machine_id))
        machine = cur.fetchone()
        if not machine or (remove and machine["current_job_id"] != job_id):
            raise LookupError("Machine not found for this job")
        previous = machine["current_job_id"]
        if not remove and (not machine["active"] or machine["status"] != "active"):
            raise ValueError("Only active machines can be assigned.")
        if not remove and previous == job_id:
            continue
        destination = None if remove else job_id
        cur.execute("""
            UPDATE Machine SET current_job_id = ? WHERE company_id = ? AND machine_id = ?
        """, (destination, company_id, machine["machine_id"]))
        unit = machine["unit_number"]
        if remove:
            message = f"Machine #{unit} removed from {job['name']} (job #{job_id})."
        elif previous is None:
            message = f"Machine #{unit} assigned to {job['name']} (job #{job_id})."
        else:
            source = get_job_by_id(conn, previous, company_id=company_id)
            if not source:
                raise ValueError("Previous job unavailable.")
            message = (f"Machine #{unit} moved from {source['name']} (job #{previous}) "
                       f"to {job['name']} (job #{job_id}).")
            add_job_event(conn, previous, "machine_removed", message, user_id, company_id=company_id)
        add_job_event(conn, job_id, "machine_removed" if remove else "machine_assigned",
                      message, user_id, company_id=company_id)


def get_open_work_orders_for_job(conn, job_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT
            wo.work_order_id,
            wo.machine_id,
            wo.status,
            wo.priority,
            wo.created_at,
            wo.notes,
            m.unit_number,
            m.make,
            m.model
        FROM WorkOrder wo
        JOIN Machine m
            ON wo.machine_id = m.machine_id
        WHERE m.company_id = ?
            AND m.current_job_id = ?
            AND wo.status != 'closed'
        ORDER BY wo.priority DESC, wo.created_at ASC
    """, (company_id, job_id))

    return cur.fetchall()

def get_recent_inspections_for_job(conn, job_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT 
            i.inspection_id,
            i.machine_id,
            i.inspection_date,
            i.status,
            i.passed,
            i.notes,
                
            m.unit_number,
            m.make,
            m.model,

            u.name AS operator_name
        FROM Inspections i
        JOIN Machine m
            ON i.machine_id = m.machine_id
        JOIN User u
            ON i.operator_id = u.user_id
        WHERE m.company_id = ?
            AND i.job_id = ?
        ORDER BY i.inspection_date DESC
        LIMIT 10
    """, (company_id, job_id))

    return cur.fetchall()

@company_write
def add_job_event(
        conn,
        job_id,
        event_type,
        description,
        user_id=None,
        *, company_id
):
    require_job(conn, company_id, job_id)
    if event_type == "foreman_comment":
        require_permissions(conn, user_id, "jobs.view", "jobs.comment", company_id=company_id)
    elif user_id is not None:
        require_member(conn, company_id, user_id)
    cur = conn.cursor()

    cur.execute("""
        INSERT INTO JobEvent (
            job_id,
            user_id,
            event_type,
            description        
        )
        SELECT job_id, ?, ?, ?
        FROM Job
        WHERE company_id = ? AND job_id = ?
    """, (user_id, event_type, description, company_id, job_id))


def get_job_events(conn, job_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT
            je.*,
            u.name AS user_name
        FROM JobEvent je
        LEFT JOIN User u
            ON je.user_id = u.user_id
        WHERE je.job_id IN (SELECT job_id FROM Job WHERE company_id = ?)
            AND je.job_id = ?
        ORDER BY je.created_at DESC, je.event_id DESC
    """, (company_id, job_id))

    return cur.fetchall()
