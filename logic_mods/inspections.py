from logic_mods.company import (
    company_write,
    require_job,
    require_machine,
    require_member
)

from logic_mods.work_orders import(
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
    if job_id is not None:
        require_job(conn, company_id, job_id)
    existing_inspection = get_open_inspection_for_machine(conn, machine_id, company_id=company_id)

    if existing_inspection:
        return existing_inspection
    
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

@company_write
def save_inspection_items(conn, inspection_id, machine_id, operator_id, results, *, company_id):
    require_member(conn, company_id, operator_id)
    cur = conn.cursor()
    cur.execute("""
        SELECT 1 FROM Inspections i
        JOIN Machine m ON i.machine_id = m.machine_id
        WHERE m.company_id = ? AND i.inspection_id = ? AND i.machine_id = ?
    """, (company_id, inspection_id, machine_id))
    if cur.fetchone() is None:
        raise ValueError("Inspection not found for this machine.")

    cur.execute("""
        DELETE FROM InspectionItems
        WHERE inspection_id IN (
            SELECT i.inspection_id FROM Inspections i
            JOIN Machine m ON m.machine_id = i.machine_id
            WHERE m.company_id = ?
        )
            AND inspection_id = ?
    """, (company_id, inspection_id))

    for item_name, data in results.items():
        passed = data["passed"]
        note = data.get("note", "")
        operator_decision = data.get("operator_decision")

        cur.execute("""
            INSERT INTO InspectionItems (
                inspection_id,
                item_name,
                passed,
                operator_decision,
                note
            )
            SELECT r.inspection_id, ?, ?, ?, ?
            FROM Inspections r
            JOIN Machine m ON r.machine_id = m.machine_id
            WHERE m.company_id = ? AND r.inspection_id = ?
        """, (
            item_name,
            int(passed),
            operator_decision,
            note,
            company_id,
            inspection_id
        ))
        if not passed:
            existing_fault = get_open_machine_fault(
                conn,
                machine_id,
                item_name,
                company_id=company_id
            )
            if existing_fault:
                update_machine_fault_last_reported(
                    conn,
                    existing_fault["fault_id"],
                    company_id=company_id
                )
            else:
                fault_id = create_machine_fault(
                    conn,
                    machine_id,
                    item_name,
                    operator_decision,
                    company_id=company_id
                )
                cur.execute("""
                    INSERT INTO WorkOrder (
                        machine_id,
                        created_by,
                        status,
                        priority,
                        work_order_type,
                        notes        
                    )
                    SELECT machine_id, ?, 'open', 2, 'repair', ?
                    FROM Machine
                    WHERE company_id = ? AND machine_id = ?
                """, (
                    operator_id,
                    f"Auto-created from inspection: {item_name}",
                    company_id,
                    machine_id
                ))

                work_order_id = cur.lastrowid

                add_work_order_event(
                    conn,
                    work_order_id,
                    "work_order_created",
                    f"Work order #{work_order_id} created from failed inspection item: {item_name}",
                    operator_id,
                    company_id=company_id
                )

                link_fault_to_work_order(
                    conn,
                    fault_id,
                    work_order_id,
                    company_id=company_id
                )

    
    cur.execute("""
        UPDATE Inspections
        SET passed = ?
        WHERE machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
            AND inspection_id = ?
    """, (
        int(all(data["passed"] for data in results.values())),
        company_id,
        inspection_id
    ))
        

def close_inspection(conn, inspection_id, closing_meter=None, *, company_id):
    cur = conn.cursor()
    cur.execute("""
        UPDATE Inspections
        SET status = 'closed',
            closing_meter = ?,
            closed_at = datetime('now')
        WHERE machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
            AND inspection_id = ?
    """, (closing_meter, company_id, inspection_id))

    conn.commit()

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
            AND m.status = 'active'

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
