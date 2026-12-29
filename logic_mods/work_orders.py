from logic_mods.users import get_mechanics
from logic_mods.company import (
    company_write,
    require_machine,
    require_member,
    require_work_order
)


#open work orders
def get_open_work_orders(conn, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT 
            wo.work_order_id,
            m.serial_number,
            wo.notes,
            wo.priority,
            wo.created_at
        FROM WorkOrder wo
        JOIN Machine m on wo.machine_id = m.machine_id
        WHERE m.company_id = ?
            AND wo.status = 'open'
            AND wo.assigned_to IS NULL
        ORDER BY wo.priority DESC, wo.created_at ASC
    """, (company_id,))

    return cur.fetchall()

def get_all_work_orders(conn, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT
            wo.work_order_id,
            wo.assigned_to,
            wo.notes,
            wo.status,
            wo.priority,
            wo.created_at,
            wo.assigned_to,
            
            m.unit_number,
            m.machine_id,
            m.serial_number,
            m.type,
            m.make,
            m.model,
                   
            u.name AS mechanic_name
                   
        FROM WorkOrder wo
        JOIN Machine m
            ON wo.machine_id = m.machine_id
        LEFT JOIN User u
            ON wo.assigned_to = u.user_id
                   
        WHERE m.company_id = ?
        ORDER BY 
        CASE wo.status
            WHEN 'repair_complete' THEN 1
            WHEN 'waiting_on_parts' THEN 2
            WHEN 'in_progress' THEN 3
            WHEN 'assigned' THEN 4
            WHEN 'open' THEN 5
            WHEN 'closed' THEN 6
        END,
        wo.created_at DESC
    """, (company_id,))

    return cur.fetchall()

def get_work_order_by_id(conn, work_order_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT 
            wo.work_order_id,
            wo.machine_id,
            wo.created_by,
            wo.assigned_to,
            wo.status,
            wo.priority,
            wo.created_at,
            wo.completed_at,
            wo.notes,
            wo.work_order_type,
            wo.maintenance_id,
                
            m.unit_number,
            m.serial_number,
            m.type,
            m.make,
            m.model,

            creator.name AS created_by_name,
            mechanic.name AS assigned_to_name,

            mf.fault_id,
            mf.item_name AS fault_item_name,
            mf.status AS fault_status,
            mf.first_reported_at,
            mf.last_reported_at,
            mf.closed_at AS fault_closed_at,
            
            ms.name AS maintenance_name,
            ms.description AS maintenance_description,
            ms.interval_type AS maintenance_interval_type,
            ms.interval_value AS maintenance_interval_value,
            ms.last_completed_meter AS maintenance_last_completed_meter,
            ms.last_completed_date AS maintenance_last_completed_date,
            ms.next_due_meter AS maintenance_next_due_meter,
            ms.next_due_date AS maintenance_open_work_order_id
                
        FROM WorkOrder wo
        JOIN Machine m
            ON wo.machine_id = m.machine_id
        JOIN User creator 
            ON wo.created_by = creator.user_id
        LEFT JOIN User mechanic
            ON wo.assigned_to = mechanic.user_id
        LEFT JOIN MachineFault mf
            ON mf.work_order_id = wo.work_order_id AND mf.machine_id = wo.machine_id
        LEFT JOIN MaintenanceSchedule ms
            ON wo.maintenance_id = ms.maintenance_id AND ms.machine_id = wo.machine_id
        WHERE m.company_id = ?
            AND wo.work_order_id = ?
    """, (company_id, work_order_id))
    
    return cur.fetchone()


@company_write
def add_work_order_comment(conn, work_order_id, user_id, comment, *, company_id):
    require_member(conn, company_id, user_id)
    require_work_order(conn, company_id, work_order_id)
    cur = conn.cursor()

    cur.execute("""
        INSERT INTO WorkOrderComment (
            work_order_id,
            user_id,
            comment
        )
        SELECT r.work_order_id, ?, ?
        FROM WorkOrder r
        JOIN Machine m ON r.machine_id = m.machine_id
        WHERE m.company_id = ? AND r.work_order_id = ?
    """, (user_id, comment, company_id, work_order_id))


def get_work_order_comments(conn, work_order_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT 
            woc.comment_id,
            woc.comment,
            woc.created_at,
            u.user_id,
            u.name,
            u.role
        FROM WorkOrderComment woc
        JOIN User u
            ON woc.user_id = u.user_id
        WHERE work_order_id IN (
            SELECT wo.work_order_id FROM WorkOrder wo
            JOIN Machine m ON m.machine_id = wo.machine_id
            WHERE m.company_id = ?
        )
            AND woc.work_order_id = ?
        ORDER BY woc.created_at DESC
    """, (company_id, work_order_id))

    return cur.fetchall()

def get_work_order_events(conn, work_order_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT
            woe.event_id,
            woe.event_type,
            woe.description,
            woe.created_at,
            u.name,
            u.role
        FROM WorkOrderEvents woe
        LEFT JOIN User u
            ON woe.user_id = u.user_id
        WHERE work_order_id IN (
            SELECT wo.work_order_id FROM WorkOrder wo
            JOIN Machine m ON m.machine_id = wo.machine_id
            WHERE m.company_id = ?
        )
            AND woe.work_order_id = ?
        ORDER BY woe.created_at DESC
    """, (company_id, work_order_id))

    return cur.fetchall()

@company_write
def add_work_order_event(conn, work_order_id, event_type, description, user_id=None, *, company_id):
    require_work_order(conn, company_id, work_order_id)
    if user_id is not None:
        require_member(conn, company_id, user_id)
    cur = conn.cursor()

    cur.execute("""
        INSERT INTO WorkOrderEvents (
            work_order_id,
            user_id,
            event_type,
            description    
        )
        SELECT r.work_order_id, ?, ?, ?
        FROM WorkOrder r
        JOIN Machine m ON r.machine_id = m.machine_id
        WHERE m.company_id = ? AND r.work_order_id = ?
    """, (user_id, event_type, description, company_id, work_order_id))


def get_work_order_timeline(conn, work_order_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT 
            'comment' AS timeline_type,
            woc.comment_id AS record_id,
            woc.comment AS description,
            woc.created_at,
            u.name AS user_name,
            u.role AS user_role,
            NULL AS event_type
        FROM WorkOrderComment woc
        JOIN User u
            ON woc.user_id = u.user_id
        WHERE woc.work_order_id = ? AND work_order_id IN (
            SELECT wo.work_order_id FROM WorkOrder wo
            JOIN Machine m ON m.machine_id = wo.machine_id
            WHERE m.company_id = ?
        )
        
        UNION ALL
                
        SELECT 
            'event' AS timeline_type,
            woe.event_id AS record_id,
            woe.description AS description,
            woe.created_at,
            u.name AS user_name,
            u.role AS user_role,
            woe.event_type AS event_type
        FROM WorkOrderEvents woe
        LEFT JOIN User u
            ON woe.user_id = u.user_id
        WHERE woe.work_order_id = ? AND work_order_id IN (
            SELECT wo.work_order_id FROM WorkOrder wo
            JOIN Machine m ON m.machine_id = wo.machine_id
            WHERE m.company_id = ?
        )
                
        ORDER BY created_at DESC
    """, (work_order_id, company_id, work_order_id, company_id))

    return cur.fetchall()

def update_work_order_status(conn, work_order_id, new_status, *, company_id):
    allowed_statuses = [
        "open",
        "assigned",
        "in_progress",
        "waiting_on_parts",
        "repair_complete",
        "closed"
    ]

    if new_status not in allowed_statuses:
        raise ValueError("Invalid work order status.")
    
    cur = conn.cursor()

    if new_status in ["repair_complete", "closed"]:
        cur.execute("""
            UPDATE WorkOrder
            SET status = ?,
                completed_at = datetime('now')
            WHERE machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
                AND work_order_id = ?
        """, (new_status, company_id, work_order_id))
    else:
        cur.execute("""
            UPDATE WorkOrder
            SET status = ?,
                    completed_at = NULL
            WHERE machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
                AND work_order_id = ?
        """, (new_status, company_id, work_order_id))

    conn.commit()

def close_machine_fault_for_work_order(conn, work_order_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        UPDATE MachineFault
        SET status = 'closed',
            closed_at = datetime('now')
        WHERE machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
            AND work_order_id = ?
            AND status = 'open'
    """, (company_id, work_order_id))

    conn.commit()

def get_work_order_status_counts(conn, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT
            status,
            COUNT(*) AS count
        FROM WorkOrder
        WHERE machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
        GROUP BY status
    """, (company_id,))

    rows = cur.fetchall()

    counts = {
        "open": 0,
        "assigned": 0,
        "in_progress": 0,
        "waiting_on_parts": 0,
        "repair_complete": 0,
        "closed": 0
    }

    for row in rows:
        counts[row["status"]] = row["count"]

    return counts

@company_write
def assign_work_order_mechanic(conn, work_order_id, mechanic_id, *, company_id):
    if not any(row["user_id"] == mechanic_id for row in get_mechanics(conn, company_id=company_id)):
        raise ValueError("Employee is not eligible for this assignment.")
    require_work_order(conn, company_id, work_order_id)
    cur = conn.cursor()

    cur.execute("""
        UPDATE WorkOrder
        SET assigned_to = ?,
            status = CASE
                WHEN status = 'open' Then 'assigned'
                ELSE status
            END
        WHERE machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
            AND work_order_id = ?
    """, (mechanic_id, company_id, work_order_id))


def get_work_orders_for_mechanic(conn, mechanic_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT 
            wo.work_order_id,
            wo.machine_id,
            wo.status,
            wo.priority,
            wo.notes,
            wo.created_at,
                
            m.unit_number,
            m.make,
            m.model
        FROM WorkOrder wo
        JOIN Machine m
            ON wo.machine_id = m.machine_id
        WHERE m.company_id = ?
            AND wo.assigned_to = ?
            AND wo.status != 'closed'
        ORDER BY 
            CASE wo.status
                WHEN 'assigned' THEN 1
                WHEN 'in_progress' THEN 2
                WHEN 'waiting_on_parts' THEN 3
                WHEN 'repair_complete' THEN 4
                ELSE 5
            END,
            wo.created_at DESC
    """, (company_id, mechanic_id))

    return cur.fetchall()

def get_open_machine_fault(conn, machine_id, item_name, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT *
        FROM MachineFault
        WHERE machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
            AND machine_id = ?
            AND item_name = ?
            AND status = 'open'
        LIMIT 1
    """, (company_id, machine_id, item_name))

    return cur.fetchone()

@company_write
def create_machine_fault(conn, machine_id, item_name, operator_decision=None, *, company_id):
    require_machine(conn, company_id, machine_id)
    cur = conn.cursor()

    cur.execute("""
        INSERT INTO MachineFault (
            machine_id,
            item_name,
            operator_decision,
            status,
            last_reported_at        
        )
        SELECT machine_id, ?, ?, 'open', datetime('now')
        FROM Machine
        WHERE company_id = ? AND machine_id = ?
    """, (item_name, operator_decision, company_id, machine_id))


    return cur.lastrowid

@company_write
def update_machine_fault_last_reported(conn, fault_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        UPDATE MachineFault
        SET last_reported_at = datetime('now')
        WHERE machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
            AND fault_id = ?
    """, (company_id, fault_id))

@company_write
def link_fault_to_work_order(conn, fault_id, work_order_id, *, company_id):
    require_work_order(conn, company_id, work_order_id)
    cur = conn.cursor()
    cur.execute("""
        SELECT 1 FROM MachineFault mf
        JOIN Machine m ON m.machine_id = mf.machine_id
        JOIN WorkOrder wo ON wo.machine_id = m.machine_id
        WHERE m.company_id = ? AND mf.fault_id = ? AND wo.work_order_id = ?
    """, (company_id, fault_id, work_order_id))
    if cur.fetchone() is None:
        raise ValueError("Fault and work order must belong to the same machine.")

    cur.execute("""
        UPDATE MachineFault
        SET work_order_id = ?
        WHERE machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
            AND fault_id = ?
    """, (work_order_id, company_id, fault_id))
