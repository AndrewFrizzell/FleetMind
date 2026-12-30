import re
from decimal import Decimal

from logic_mods.jobs import move_machines
from logic_mods.company import (
    company_write,
    require_job,
    require_machine,
    require_permissions
)

def _meter_value(value):
    text = str(value).strip()
    if len(text) > 64 or not re.fullmatch(r"(?:[0-9]+(?:[.][0-9]*)?|[.][0-9]+)", text):
        raise ValueError("Enter a non-negative meter reading.")
    reading = float(text)
    if Decimal(text) != Decimal(str(reading)):
        raise ValueError("Meter reading exceeds supported precision.")
    return reading


def _machine_details(conn, company_id, unit_number, department, serial_number, vin_number,
                     machine_type, make, model, year, current=None):
    unit = (unit_number or "").strip().upper()
    serial = (serial_number or "").strip().upper() or None
    vin = (vin_number or "").strip().upper() or None
    department = (department or "").strip()
    machine_type = (machine_type or "").strip().upper()
    if not unit or not department or not machine_type:
        raise ValueError("Unit number, department and machine type are required.")
    for value in (unit, serial, vin):
        if value and (not value.isprintable() or not any(char.isalnum() for char in value)):
            raise ValueError("Machine identifiers must contain letters or numbers.")
    # Existing equipment can have a legacy manufacturer identifier in the VIN field.
    if vin and current and vin == (current["vin_number"] or "").strip().upper():
        vin = current["vin_number"]
    elif vin and not re.fullmatch("[A-HJ-NPR-Z0-9]{17}", vin):
        raise ValueError("Enter a 17-character VIN without I, O or Q, or leave it blank.")
    if year not in (None, ""):
        if not re.fullmatch("[0-9]{4}", str(year)) or not 1900 <= int(year) <= 2100:
            raise ValueError("Year must be between 1900 and 2100.")
        year = int(year)
    else:
        year = None
    cur = conn.cursor()
    cur.execute("""
        SELECT unit_number, serial_number, vin_number FROM Machine
        WHERE company_id = ? AND machine_id IS NOT ?
          AND (upper(trim(unit_number)) = upper(?) OR upper(trim(serial_number)) = upper(?)
               OR upper(trim(vin_number)) = upper(trim(?)))
    """, (company_id, current["machine_id"] if current else None, unit, serial, vin))
    if cur.fetchone():
        raise ValueError("Unit number, serial number or VIN already exists in this company.")
    return unit, department, serial, vin, machine_type, (make or "").strip().upper(), (model or "").strip().upper(), year


@company_write
def edit_machine(conn, machine_id, user_id, fields, *, company_id):
    require_permissions(conn, user_id, "machines.view", "machines.edit", company_id=company_id)
    machine = get_machine_by_id(conn, machine_id, company_id=company_id)
    if machine is None:
        raise LookupError
    if any(key in fields for key in ("current_meter_reading", "meter_type", "operational_state",
                                     "status", "active", "current_job_id")):
        raise ValueError("Meter, status and job changes are separate from profile editing.")
    details = _machine_details(
        conn, company_id, *(fields.get(key, machine[key]) for key in
                            ("unit_number", "department", "serial_number", "vin_number",
                             "type", "make", "model", "year")), current=machine
    )
    conn.execute("""
        UPDATE Machine SET unit_number=?, department=?, serial_number=?, vin_number=?,
            type=?, make=?, model=?, year=?
        WHERE company_id=? AND machine_id=?
    """, (*details, company_id, machine_id))


@company_write
def set_machine_active(conn, machine_id, user_id, active, *, company_id):
    require_permissions(conn, user_id, "machines.view", "machines.edit", company_id=company_id)
    machine = get_machine_by_id(conn, machine_id, company_id=company_id)
    if not machine:
        raise LookupError
    if not active and machine["open_operator_id"] is not None:
        raise ValueError("Close or resolve the open inspection before deactivating this machine.")
    conn.execute("""
        UPDATE Machine SET status=?, active=? WHERE company_id=? AND machine_id=?
    """, ("active" if active else "inactive", int(active), company_id, machine_id))
    refresh_machine_operational_state(conn, machine_id, company_id=company_id)


#add machine
@company_write
def create_machine(conn,
                    unit_number,
                    department,
                    serial_number, 
                    vin_number,
                    machine_type, 
                    make="", 
                    model="", 
                    year=None,
                    meter_type="hours",
                    current_meter_reading=0, 
                    status="active", 
                    current_job_id=None,
                    photo_url=None,
                    *, company_id, user_id
                    ):
    require_permissions(conn, user_id, "machines.view", "machines.create", company_id=company_id)
    if current_job_id is not None:
        require_job(conn, company_id, current_job_id)
    cur = conn.cursor()

    current_meter_reading = _meter_value(current_meter_reading)
    if meter_type not in ("hours", "miles") or status not in ("active", "inactive", "out_of_service"):
        raise ValueError("Invalid meter type or machine status.")
    details = _machine_details(conn, company_id, unit_number, department, serial_number, vin_number,
                               machine_type, make, model, year)

    cur.execute("""
        INSERT INTO Machine (
            company_id,
            unit_number,
            department,
            serial_number,
            vin_number,
            type,
            make,
            model,
            year,
            meter_type,
            current_meter_reading,
            status,
            active,
            photo_url
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        company_id,
        *details,
        meter_type,
        current_meter_reading,
        status,
        int(status != "inactive"),
        photo_url
    ))

    machine_id = cur.lastrowid
    if current_job_id is not None:
        move_machines(conn, [machine_id], current_job_id, user_id, company_id=company_id)
    return machine_id


@company_write
def update_machine_meter(conn, machine_id, new_meter_reading, *, company_id):
    reading = _meter_value(new_meter_reading)
    cur = conn.cursor()
    cur.execute("""
        UPDATE Machine SET current_meter_reading = ?
        WHERE company_id = ? AND machine_id = ? AND current_meter_reading <= ?
    """, (reading, company_id, machine_id, reading))
    if not cur.rowcount and get_machine_current_meter(conn, machine_id, company_id=company_id):
        raise ValueError("Meter reading cannot be lower than the machine's current meter reading.")
    return reading


def get_machine_current_meter(conn, machine_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT current_meter_reading
        FROM Machine
        WHERE company_id = ?
            AND machine_id = ?
    """, (company_id, machine_id))

    return cur.fetchone()


#get machine list 
def get_all_machines(conn, include_inactive=True, *, company_id):
    cur = conn.cursor()
    
    if include_inactive:
        cur.execute("""
            SELECT
                m.machine_id,
                m.unit_number,
                m.department,
                m.serial_number,
                m.vin_number,
                m.type,
                m.make,
                m.model,
                m.year,
                m.meter_type,
                m.current_meter_reading,
                m.status,
                m.operational_state,
                m.photo_url,
                m.current_job_id,
                j.name AS job_name
            FROM Machine m
            LEFT JOIN Job j ON m.current_job_id = j.job_id AND j.company_id = m.company_id
            WHERE m.company_id = ?
            ORDER BY m.serial_number ASC
        """, (company_id,))
    else:
        cur.execute("""
            SELECT
                m.machine_id,
                m.unit_number,
                m.department,
                m.serial_number,
                m.type,
                m.make,
                m.model,
                m.year,
                m.meter_type,
                m.current_meter_reading,
                m.status,
                m.operational_state,
                m.photo_url,
                m.current_job_id,
                j.name
            FROM Machine m
            LEFT JOIN Job j ON m.current_job_id = j.job_id AND j.company_id = m.company_id
            WHERE m.company_id = ?
                AND m.status = 'active' AND m.active = 1
            ORDER BY m.serial_number ASC
        """, (company_id,))

    return cur.fetchall()

def get_machine_by_id(conn, machine_id, *, company_id):
    cur = conn.cursor()
    cur.execute("""
        SELECT
            m.machine_id,
            m.vin_number,
            m.department,
            m.meter_type,
            m.active,
            m.unit_number,
            m.serial_number,
            m.type,
            m.make,
            m.model,
            m.year,
            m.status,
            m.operational_state,
            m.current_meter_reading,
            m.current_job_id,
            j.name AS job_name,
            j.location AS job_location,
            (SELECT i.operator_id FROM Inspections i
             WHERE i.machine_id = m.machine_id AND i.status = 'open'
             ORDER BY i.inspection_date DESC LIMIT 1) AS open_operator_id
        FROM Machine m
        LEFT JOIN Job j ON m.current_job_id = j.job_id AND j.company_id = m.company_id
        WHERE m.company_id = ?
            AND m.machine_id = ?
    """, (company_id, machine_id))
    return cur.fetchone()

def get_open_work_orders_for_machine(conn, machine_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT
            wo.work_order_id,
            wo.status,
            wo.priority,
            wo.created_at,
            wo.completed_at,
            wo.notes,
            u.name AS assigned_to_name
        FROM WorkOrder wo
        LEFT JOIN User u
            ON wo.assigned_to = u.user_id
        WHERE wo.machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
            AND wo.machine_id = ?
            AND wo.status != 'closed'
        ORDER BY wo.priority DESC, wo.created_at ASC
    """, (company_id, machine_id))

    return cur.fetchall()

def get_recent_inspections_for_machine(conn, machine_id, *, company_id):
    cur = conn.cursor()
    cur.execute("""
        SELECT 
            i.inspection_id,
            i.inspection_date,
            i.status,
            i.passed,
            i.notes,
            u.name AS operator_name
        FROM Inspections i 
        JOIN User u ON i.operator_id = u.user_id
        WHERE machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
            AND i.machine_id = ?
        ORDER BY i.inspection_date DESC
        LIMIT 10
    """, (company_id, machine_id))
    return cur.fetchall()

def get_open_faults_for_machine(conn, machine_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT 
            fault_id,
            item_name,
            first_reported_at,
            last_reported_at,
            work_order_id
        FROM MachineFault
        WHERE machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
            AND machine_id = ?
            AND status = 'open'
        ORDER BY first_reported_at DESC
    """, (company_id, machine_id))

    return cur.fetchall()

def get_machine_unit_number(conn, machine_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT unit_number
        FROM Machine
        WHERE company_id = ?
            AND machine_id = ?
    """, (company_id, machine_id))

    row = cur.fetchone()

    if row is None:
        return f"Machine #{machine_id}"
    
    return row["unit_number"]

@company_write
def refresh_machine_operational_state(conn, machine_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT operator_decision
        FROM MachineFault
        WHERE machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
            AND machine_id = ?
            AND status = 'open'
    """, (company_id, machine_id))

    open_faults = cur.fetchall()

    if not open_faults:
        new_state = "running"
    elif any(fault["operator_decision"] == "down" for fault in open_faults):
        new_state = 'down'
    else: 
        new_state = "running_with_faults"

    cur.execute("""
        UPDATE Machine
        SET operational_state = ?
        WHERE company_id = ?
            AND machine_id = ?
    """, (new_state, company_id, machine_id))

    return new_state

def get_master_checklist_items(conn, *, company_id):
    cur = conn.cursor()
    cur.execute("""
        SELECT item_id, name, description, active
        FROM MasterChecklistItem
        WHERE company_id = ?
            AND active = 1
        ORDER BY name ASC
    """, (company_id,))
    return cur.fetchall()


@company_write
def create_master_checklist_item(conn, name, description=None, *, company_id):
    cur = conn.cursor()
    cur.execute("""
        INSERT OR IGNORE INTO MasterChecklistItem(company_id, name, description)
        VALUES (?, ?, ?)
    """, (company_id, name, description))


    cur.execute("""
        SELECT item_id
        FROM MasterChecklistItem
        WHERE company_id = ?
            AND name = ?
    """, (company_id, name))

    return cur.fetchone()

def get_machine_checklist(conn, machine_id, *, company_id):
    cur = conn.cursor()
    cur.execute("""
        SELECT
            mci.machine_checklist_item_id,
            mci.machine_id,
            mci.master_item_id,
            mci.required,
            mci.active,
            mci_item.name,
            mci_item.description
        FROM MachineChecklistItem mci
        JOIN MasterChecklistItem mci_item
            ON mci.master_item_id = mci_item.item_id
        WHERE mci_item.company_id = ? AND mci.machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
            AND mci.machine_id = ?
            AND mci.active = 1
        ORDER BY mci_item.name ASC
    """, (company_id, company_id, machine_id))
    return cur.fetchall()

@company_write
def add_item_to_machine_checklist(conn, machine_id, master_item_id, *, company_id):
    require_machine(conn, company_id, machine_id)
    cur = conn.cursor()
    cur.execute("""
        SELECT 1 FROM MasterChecklistItem WHERE company_id = ? AND item_id = ?
    """, (company_id, master_item_id))
    if cur.fetchone() is None:
        raise ValueError("Checklist item not found.")

    cur.execute("""
        INSERT OR IGNORE INTO MachineChecklistItem (
            machine_id,
            master_item_id,
            required,
            active        
        )
        SELECT machine_id, ?, 1, 1
        FROM Machine
        WHERE company_id = ? AND machine_id = ?
    """, (master_item_id, company_id, machine_id))

    cur.execute("""
        UPDATE MachineChecklistItem
        SET active = 1
        WHERE machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
            AND machine_id = ?
            AND master_item_id = ?
    """, (company_id, machine_id, master_item_id))

@company_write
def remove_item_from_machine_checklist(conn, machine_checklist_item_id, *, company_id):
    cur = conn.cursor()
    cur.execute("""
        UPDATE MachineChecklistItem
        SET active = 0
        WHERE machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
            AND machine_checklist_item_id = ?
    """, (company_id, machine_checklist_item_id))

def get_active_checklist_items(conn, *, company_id):
    cur = conn.cursor()
    cur.execute("""
        SELECT item_id, name, description
        FROM MasterChecklistItem
        WHERE company_id = ?
            AND active = 1
        ORDER BY item_id ASC
    """, (company_id,))
    return cur.fetchall()


@company_write
def add_checklist_items(conn, machine_id, item_ids, name, description, *, company_id):
    for item_id in item_ids:
        add_item_to_machine_checklist(conn, machine_id, item_id, company_id=company_id)
    if name:
        item = create_master_checklist_item(conn, name, description, company_id=company_id)
        add_item_to_machine_checklist(conn, machine_id, item["item_id"], company_id=company_id)
