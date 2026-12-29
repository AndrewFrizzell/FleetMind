from logic_mods.company import (
    company_write,
    pending_company_write,
    require_machine,
    require_work_order
)

@pending_company_write
def add_work_order_part(
    conn,
    work_order_id,
    part_number,
    description,
    quantity,
    status,
    note,
    part_id=None,
    *, company_id
):
    require_work_order(conn, company_id, work_order_id)
    if part_id is not None and get_catalog_part_by_id(conn, part_id, company_id=company_id) is None:
        raise ValueError("Catalog part not found.")
    cur = conn.cursor()

    cur.execute("""
        INSERT INTO WorkOrderPart (
            work_order_id,
            part_id,
            part_number,
            description,
            quantity,
            status,
            note
        )
        SELECT r.work_order_id, ?, ?, ?, ?, ?, ?
        FROM WorkOrder r
        JOIN Machine m ON r.machine_id = m.machine_id
        WHERE m.company_id = ? AND r.work_order_id = ?
    """, (
        part_id,
        part_number,
        description,
        quantity,
        status,
        note,
        company_id,
        work_order_id
    ))

    return cur.lastrowid

def get_work_order_parts(conn, work_order_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT *
        FROM WorkOrderPart
        WHERE work_order_id IN (
            SELECT wo.work_order_id FROM WorkOrder wo
            JOIN Machine m ON m.machine_id = wo.machine_id
            WHERE m.company_id = ?
        )
            AND work_order_id = ?
        ORDER BY created_at DESC
    """, (company_id, work_order_id))

    return cur.fetchall()

def update_work_order_part_status(conn, work_order_part_id, status, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        UPDATE WorkOrderPart
        SET status = ?
        WHERE work_order_id IN (
            SELECT wo.work_order_id FROM WorkOrder wo
            JOIN Machine m ON m.machine_id = wo.machine_id
            WHERE m.company_id = ?
        )
            AND work_order_part_id = ?
    """, (status, company_id, work_order_part_id))

    conn.commit()

def get_work_order_part_by_id(conn, work_order_part_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT 
            wop.*,
            wo.machine_id,
            m.unit_number,
            m.make,
            m.model,
            m.year,
            m.serial_number,
            m.vin_number
        FROM WorkOrderPart wop
                
        JOIN WorkOrder wo
            ON wop.work_order_id = wo.work_order_id
        
        JOIN Machine m
            ON wo.machine_id = m.machine_id
                
        WHERE m.company_id = ?
            AND work_order_part_id = ?
    """, (company_id, work_order_part_id))

    return cur.fetchone()

def get_all_work_order_parts(conn, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT 
            p.part_id,
            p.work_order_id,
            p.part_number,
            p.description,
            p.quantity,
            p.status,
            p.note,
            p.created_at,
                
            wo.status AS work_order_status,
                
            m.machine_id,
            m.unit_number,
            m.make,
            m.model
                
        FROM WorkOrderPart p 
        JOIN WorkOrder wo
            ON p.work_order_id = wo.work_order_id
        JOIN Machine m
            ON wo.machine_id = m.machine_id
        WHERE m.company_id = ?
        ORDER BY 
            wo.created_at DESC,
            CASE p.status
                WHEN 'needed' THEN 1
                WHEN 'ordered' THEN 2
                WHEN 'received' THEN 3
                WHEN 'installed' then 4
                ELSE 5
            END,
            p.created_at DESC
    """, (company_id,))

    return cur.fetchall()

def get_open_part_requests(conn, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT 
            wop.*,
            wo.work_order_id,
            wo.status AS work_order_status,
            wo.work_order_type,
            m.machine_id,
            m.unit_number,
            m.make,
            m.model
        FROM WorkOrderPart wop
        JOIN WorkOrder wo
            ON wop.work_order_id = wo.work_order_id
        JOIN Machine m
            ON wo.machine_id = m.machine_id
        WHERE m.company_id = ?
            AND wop.status != 'installed'
        ORDER BY wop.created_at DESC
    """, (company_id,))

    return cur.fetchall()

def update_work_order_part_details(
        conn,
        work_order_part_id,
        part_number,
        description,
        quantity,
        status,
        note,
        *, company_id
):
    cur = conn.cursor()

    cur.execute("""
        UPDATE WorkOrderPart
        SET part_number = ?,
            description = ?,
            quantity = ?,
            status = ?,
            note = ?
        WHERE work_order_id IN (
            SELECT wo.work_order_id FROM WorkOrder wo
            JOIN Machine m ON m.machine_id = wo.machine_id
            WHERE m.company_id = ?
        )
            AND work_order_part_id = ?
    """, (
        part_number,
        description,
        quantity,
        status,
        note,
        company_id,
        work_order_part_id
    ))

    conn.commit()

@company_write
def link_catalog_part_to_request(
    conn,
    work_order_part_id,
    catalog_part_id,
    *, company_id
):
    cur = conn.cursor()

    cur.execute("""
        SELECT *
        FROM Part
        WHERE company_id = ?
            AND part_id = ?
            AND active = 1
    """, (company_id, catalog_part_id))

    catalog_part = cur.fetchone()

    if catalog_part is None:
        raise ValueError("Catalog part not found.")
    
    cur.execute("""
        UPDATE WorkOrderPart
        SET part_id = ?,
            part_number = ?,
            description = ?
        WHERE work_order_id IN (
            SELECT wo.work_order_id FROM WorkOrder wo
            JOIN Machine m ON m.machine_id = wo.machine_id
            WHERE m.company_id = ?
        )
            AND work_order_part_id = ?
    """, (
        catalog_part["part_id"],
        catalog_part["part_number"],
        catalog_part["name"],
        company_id,
        work_order_part_id
    ))


@company_write
def add_part_machine_campatibility(conn, part_id, machine_id, *, company_id):
    require_machine(conn, company_id, machine_id)
    if get_catalog_part_by_id(conn, part_id, company_id=company_id) is None:
        raise ValueError("Catalog part not found.")
    cur = conn.cursor()

    cur.execute("""
        INSERT OR IGNORE INTO PartMachineCompatibility(
            part_id,
            machine_id        
        )
        SELECT part_id, ?
        FROM Part
        WHERE company_id = ? AND part_id = ?
    """, (machine_id, company_id, part_id))


@pending_company_write
def add_part_machine_compatibilities(conn, part_id, machine_ids, *, company_id):
    if get_catalog_part_by_id(conn, part_id, company_id=company_id) is None:
        raise ValueError("Catalog part not found.")
    machine_ids = list(machine_ids)
    for machine_id in machine_ids:
        require_machine(conn, company_id, machine_id)
    cur = conn.cursor()

    for machine_id in machine_ids:
        cur.execute("""
            INSERT OR IGNORE INTO PartMachineCompatibility (
                part_id,
                machine_id        
            )
            SELECT part_id, ?
            FROM Part
            WHERE company_id = ? AND part_id = ?
        """, (machine_id, company_id, part_id))

def get_catalog_part_by_id(conn, part_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT
            p.*
        FROM Part p
        WHERE p.company_id = ?
            AND p.part_id = ?
    """, (company_id, part_id))

    return cur.fetchone()

def get_compatible_machines_for_part(conn, part_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT
            m.machine_id,
            m.unit_number,
            m.year,
            m.make,
            m.model,
            m.serial_number,
            m.vin_number,
            m.status,
            m.operational_state
        FROM PartMachineCompatibility pmc
                
        JOIN Machine m
            ON pmc.machine_id = m.machine_id
        JOIN Part p ON p.part_id = pmc.part_id AND p.company_id = m.company_id

        WHERE m.company_id = ?
            AND pmc.part_id = ?
            AND m.active = 1
                
        ORDER BY 
            m.unit_number
    """, (company_id, part_id))

    return cur.fetchall()

def get_part_request_history(conn, part_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT
            wop.work_order_part_id,
            wop.work_order_id,
            wop.description,
            wop.quantity,
            wop.status,
            wop.part_number,
            wop.note,
                
            wo.status AS work_order_status,
            wo.priority,
            wo.created_at,
            wo.completed_at,
                
            m.machine_id,
            m.unit_number,
            m.make,
            m.model,
            m.serial_number
                
        FROM WorkOrderPart wop
                
        JOIN WorkOrder wo
            ON wop.work_order_id = wo.work_order_id
                
        JOIN Machine m
            ON wo.machine_id = m.machine_id
        JOIN Part p ON p.part_id = wop.part_id AND p.company_id = m.company_id

        WHERE m.company_id = ?
            AND wop.part_id = ?
                
        ORDER BY 
            wo.created_at DESC,
            wop.work_order_part_id DESC
    """, (company_id, part_id))

    return cur.fetchall()
