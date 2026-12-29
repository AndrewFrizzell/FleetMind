from logic_mods.company import (
    company_write,
    require_machine,
    require_member
)

@company_write
def create_machine_schedule(
        conn,
        machine_id,
        name,
        description,
        interval_type,
        interval_value,
        last_completed_meter=None,
        last_completed_date=None,
        *, company_id
):
    require_machine(conn, company_id, machine_id)
    cur = conn.cursor()

    next_due_meter = None
    next_due_date = None

    if interval_type in ["hours", "miles"] and last_completed_meter is not None:
        next_due_meter = float(last_completed_meter) + float(interval_value)

    cur.execute("""
        INSERT INTO MaintenanceSchedule (
            machine_id,
            name,
            description,
            interval_type,
            interval_value,
            last_completed_meter,
            last_completed_date,
            next_due_meter,
            next_due_date,
            enabled
        )
        SELECT machine_id, ?, ?, ?, ?, ?, ?, ?, ?, 1
        FROM Machine
        WHERE company_id = ? AND machine_id = ?
    """, (
        name,
        description,
        interval_type,
        interval_value,
        last_completed_meter,
        last_completed_date,
        next_due_meter,
        next_due_date,
        company_id,
        machine_id
    ))

    return cur.lastrowid

def get_maintenance_schedules_for_machine(conn, machine_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT
            ms.*,
            m.current_meter_reading,
            m.meter_type
        FROM MaintenanceSchedule ms
        JOIN Machine m
            ON ms.machine_id = m.machine_id
        WHERE m.company_id = ?
            AND ms.machine_id = ?
            AND ms.enabled = 1
        ORDER BY ms.name ASC
    """, (company_id, machine_id))

    return cur.fetchall()

def get_maintenance_schedule_by_id(conn, maintenance_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT 
            ms.*,
            m.unit_number,
            m.current_meter_reading,
            m.meter_type
        FROM MaintenanceSchedule ms
        JOIN Machine m
            ON ms.machine_id = m.machine_id
        WHERE m.company_id = ?
            AND ms.maintenance_id = ?
    """, (company_id, maintenance_id))

    return cur.fetchone()

def get_all_maintenance_schedules(conn, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT
            ms.*,
            m.machine_id,
            m.unit_number,
            m.make,
            m.model,
            m.current_meter_reading,
            m.meter_type,
                
            CASE
                WHEN ms.interval_type IN ('hours', 'miles')
                    AND ms.next_due_meter is NOT NULL
                THEN ms.next_due_meter - m.current_meter_reading
                ELSE NULL
            END AS remaining_meter
        FROM MaintenanceSchedule ms
        JOIN Machine m
            ON ms.machine_id = m.machine_id
        WHERE m.company_id = ?
            AND ms.enabled = 1
        ORDER BY 
            CASE
                WHEN remaining_meter IS NULL THEN 999999
                ELSE remaining_meter
            END ASC
        
    """, (company_id,))

    return cur.fetchall()

@company_write
def create_maintenance_work_order(conn, maintenance_id, created_by, *, company_id):
    require_member(conn, company_id, created_by)
    cur = conn.cursor()

    cur.execute("""
        SELECT *
        FROM MaintenanceSchedule
        WHERE machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
            AND maintenance_id = ?
            AND enabled = 1
    """, (company_id, maintenance_id))

    schedule = cur.fetchone()

    if schedule is None:
        raise ValueError("Maintenance schedule not found.")
    
    if schedule["open_work_order_id"]:
        return schedule["open_work_order_id"]
    
    cur.execute("""
        INSERT INTO WorkOrder (
            machine_id,
            created_by,
            status,
            priority,
            notes,
            work_order_type,
            maintenance_id    
        )
        SELECT machine_id, ?, 'open', 2, ?, 'maintenance', ?
        FROM Machine
        WHERE company_id = ? AND machine_id = ?
    """, (
        created_by,
        f"Scheduled maintenance: {schedule['name']}",
        maintenance_id,
        company_id,
        schedule["machine_id"]
    ))

    work_order_id = cur.lastrowid

    cur.execute("""
        UPDATE MaintenanceSchedule
        SET open_work_order_id = ?
        WHERE machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
            AND maintenance_id = ?
    """, (work_order_id, company_id, maintenance_id))

    return work_order_id

@company_write
def complete_maintenance_schedule(conn, maintenance_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT 
            ms.*,
            m.current_meter_reading
        FROM MaintenanceSchedule ms
        JOIN Machine m
            ON ms.machine_id = m.machine_id
        WHERE m.company_id = ?
            AND ms.maintenance_id = ?
    """, (company_id, maintenance_id))

    schedule = cur.fetchone()

    if schedule is None:
        raise ValueError("Maintenance schedule not found.")
    
    current_meter = schedule["current_meter_reading"]

    next_due_meter = None
    next_due_date = None

    if schedule["interval_type"] in ["hours", "miles"]:
        next_due_meter = float(current_meter) + float(schedule["interval_value"])

    #add date based calculations later

    cur.execute("""
        UPDATE MaintenanceSchedule
        SET last_completed_meter = ?,
            last_completed_date = datetime('now'),
            next_due_meter = ?,
            next_due_date = ?,
            open_work_order_id = null
        WHERE machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
            AND maintenance_id = ?
    """, (
        current_meter,
        next_due_meter,
        next_due_date,
        company_id,
        maintenance_id
    ))
