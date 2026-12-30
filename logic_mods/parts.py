import math

from logic_mods.company import (
    company_write,
    pending_company_write,
    require_machine,
    require_work_order
)

NEXT_PART_STATUS = {"needed": "ordered", "ordered": "received", "received": "installed"}


def _validate_request(description, quantity):
    if not description.strip() or not math.isfinite(quantity) or quantity <= 0 or round(quantity, 2) != quantity:
        raise ValueError("Enter a description and a positive quantity with at most two decimal places.")


def _validate_change(conn, request_id, status, company_id):
    part = get_work_order_part_by_id(conn, request_id, company_id=company_id)
    if part is None:
        return
    if part["status"] == "installed" or part["work_order_status"] in ("repair_complete", "closed"):
        raise ValueError("Completed requests are read-only.")
    if status != part["status"] and status != NEXT_PART_STATUS.get(part["status"]):
        raise ValueError("Advance the part request one step at a time.")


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
    _validate_request(description, quantity)
    if status != "needed":
        raise ValueError("New requests must start at Needed.")
    if conn.execute("""
        SELECT 1 FROM WorkOrder w JOIN Machine m ON m.machine_id = w.machine_id
        WHERE m.company_id = ? AND w.work_order_id = ? AND w.status IN ('repair_complete', 'closed')
    """, (company_id, work_order_id)).fetchone():
        raise ValueError("Cannot request parts for completed or closed work orders.")
    if part_id is not None:
        machine = conn.execute("""
            SELECT w.machine_id FROM WorkOrder w JOIN Machine m USING(machine_id)
            WHERE m.company_id=? AND w.work_order_id=?
        """, (company_id, work_order_id)).fetchone()
        _require_compatible(conn, part_id, machine[0], company_id)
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

@company_write
def update_work_order_part_status(conn, work_order_part_id, status, *, company_id):
    _validate_change(conn, work_order_part_id, status, company_id)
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


def get_work_order_part_by_id(conn, work_order_part_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT 
            wop.*,
            wo.status AS work_order_status,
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
            AND wop.status != 'installed' AND wo.status NOT IN ('repair_complete','closed')
        ORDER BY wop.created_at DESC
    """, (company_id,))

    return cur.fetchall()

@company_write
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
    _validate_request(description, quantity)
    _validate_change(conn, work_order_part_id, status, company_id)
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
    request = get_work_order_part_by_id(conn, work_order_part_id, company_id=company_id)
    if not request:
        return
    _validate_change(conn, work_order_part_id, request["status"], company_id)
    _require_compatible(conn, catalog_part_id, request["machine_id"], company_id)
    cur.execute("""
        UPDATE WorkOrderPart SET part_id = ?
        WHERE work_order_id IN (
            SELECT wo.work_order_id FROM WorkOrder wo
            JOIN Machine m ON m.machine_id = wo.machine_id
            WHERE m.company_id = ?
        )
            AND work_order_part_id = ?
    """, (
        catalog_part["part_id"],
        company_id,
        work_order_part_id
    ))


def _require_compatible(conn, part_id, machine_id, company_id):
    if not conn.execute("""
        SELECT 1 FROM PartMachineCompatibility pmc JOIN Part p USING(part_id)
        WHERE pmc.machine_id=? AND pmc.part_id=? AND pmc.enabled=1 AND p.company_id=? AND p.active=1
    """, (machine_id, part_id, company_id)).fetchone():
        raise ValueError("Select an active compatible part.")


@company_write
def add_part_machine_campatibility(conn, part_id, machine_id, *, company_id):
    add_part_machine_compatibilities(conn, part_id, [machine_id], company_id=company_id)


@pending_company_write
def add_part_machine_compatibilities(conn, part_id, machine_ids, *, company_id):
    part = get_catalog_part_by_id(conn, part_id, company_id=company_id)
    if not part or not part["active"]:
        raise ValueError("Catalog part not found.")
    machine_ids = list(machine_ids)
    for machine_id in machine_ids:
        require_machine(conn, company_id, machine_id)
    cur = conn.cursor()

    for machine_id in machine_ids:
        cur.execute("""
            INSERT INTO PartMachineCompatibility (
                part_id,
                machine_id        
            )
            SELECT part_id, ?
            FROM Part
            WHERE company_id = ? AND part_id = ?
            ON CONFLICT(part_id,machine_id) DO UPDATE SET enabled=1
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
            AND pmc.enabled = 1
                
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
            wop.created_at,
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
