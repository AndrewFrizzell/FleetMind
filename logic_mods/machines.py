from logic_mods.company import (
    company_write,
    require_job,
    require_machine
)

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
                    *, company_id
                    ):
    if current_job_id is not None:
        require_job(conn, company_id, current_job_id)
    cur = conn.cursor()

    unit_number = (unit_number or "").strip().upper()
    serial_number = (serial_number or "").strip().upper() or None
    vin_number = (vin_number or "").strip() or None
    machine_type = (machine_type or "").strip().upper()
    make = (make or "").strip().upper()
    model = (model or "").strip().upper()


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
            photo_url,
            current_job_id
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        company_id,
        unit_number,
        department,
        serial_number,
        vin_number,
        machine_type,
        make,
        model,
        year,
        meter_type,
        current_meter_reading,
        status,
        photo_url,
        current_job_id
    ))

    return cur.lastrowid


def update_machine_meter(conn, machine_id, new_meter_reading, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        UPDATE Machine
        SET current_meter_reading = ?
        WHERE company_id = ?
            AND machine_id = ?
    """, (new_meter_reading, company_id, machine_id))

    conn.commit()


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
                AND m.status = 'active'
            ORDER BY m.serial_number ASC
        """, (company_id,))

    return cur.fetchall()

def get_machine_by_id(conn, machine_id, *, company_id):
    cur = conn.cursor()
    cur.execute("""
        SELECT
            m.machine_id,
            m.vin_number,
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
            work_order_id
        FROM MachineFault
        WHERE machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
            AND machine_id = ?
            AND status = 'open'
        ORDER BY first_reported_at DESC
    """, (company_id, machine_id))

    return cur.fetchall()

def remove_machine_from_job(conn, machine_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        UPDATE Machine
        SET current_job_id = NULL
        WHERE company_id = ?
            AND machine_id = ?
    """, (company_id, machine_id))

    conn.commit()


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

def update_machine_operational_state(conn, machine_id, operational_state, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        UPDATE Machine
        SET operational_state = ?
        WHERE company_id = ?
            AND machine_id = ?
    """, (operational_state, company_id, machine_id))

    conn.commit()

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

    conn.commit()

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


def create_master_checklist_item(conn, name, description=None, *, company_id):
    cur = conn.cursor()
    cur.execute("""
        INSERT OR IGNORE INTO MasterChecklistItem(company_id, name, description)
        VALUES (?, ?, ?)
    """, (company_id, name, description))

    conn.commit()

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

def remove_item_from_machine_checklist(conn, machine_checklist_item_id, *, company_id):
    cur = conn.cursor()
    cur.execute("""
        UPDATE MachineChecklistItem
        SET active = 0
        WHERE machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
            AND machine_checklist_item_id = ?
    """, (company_id, machine_checklist_item_id))
    conn.commit()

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
