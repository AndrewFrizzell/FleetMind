from logic_mods.parts import (
    add_work_order_part, get_work_order_part_by_id, update_work_order_part_details,
    update_work_order_part_status, link_catalog_part_to_request, get_catalog_part_by_id
)
from logic_mods.permissions import can_change_work_order, work_order_status_options
from logic_mods.maintenance import complete_maintenance_schedule
from logic_mods.machines import refresh_machine_operational_state
from logic_mods.users import get_mechanics
from logic_mods.company import (
    company_write,
    get_company_user_permissions,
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
            ms.next_due_date AS maintenance_next_due_date,
            ms.open_work_order_id AS maintenance_open_work_order_id
                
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
    _order_grants(conn, company_id, user_id, "work_orders.comment")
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
                
        ORDER BY created_at DESC, record_id DESC
    """, (work_order_id, company_id, work_order_id, company_id))

    return cur.fetchall()

def _order_grants(conn, company_id, user_id, *required):
    member = require_member(conn, company_id, user_id)
    permissions = get_company_user_permissions(conn, member["company_user_id"], company_id=company_id)
    grants = {row["permission_key"] for row in permissions}
    if "work_orders.view" not in grants or not grants.issuperset(required):
        raise PermissionError
    return grants


@company_write
def create_repair_work_order(conn, machine_id, description, priority, user_id, *, company_id):
    _order_grants(conn, company_id, user_id, "machines.view", "work_orders.create")
    description = (description or "").strip()
    if not description or str(priority) not in ("1", "2", "3"):
        raise ValueError("Enter a description and select priority 1, 2 or 3.")
    cur = conn.cursor()
    cur.execute("""
        SELECT machine_id FROM Machine WHERE company_id = ? AND machine_id = ?
    """, (company_id, machine_id))
    if not cur.fetchone():
        raise LookupError("Machine not found.")
    # Serialize duplicate submissions without combining distinct faults or maintenance orders.
    cur.execute("""
        SELECT w.work_order_id FROM WorkOrder w JOIN Machine m ON m.machine_id = w.machine_id
        WHERE m.company_id = ? AND w.machine_id = ? AND w.work_order_type = 'repair'
            AND w.status NOT IN ('repair_complete', 'closed') AND w.notes = ?
            AND NOT EXISTS (SELECT 1 FROM MachineFault f WHERE f.work_order_id = w.work_order_id)
        ORDER BY w.work_order_id LIMIT 1
    """, (company_id, machine_id, description))
    duplicate = cur.fetchone()
    if duplicate:
        return duplicate["work_order_id"], False
    cur.execute("""
        INSERT INTO WorkOrder (machine_id, created_by, priority, notes, work_order_type, status)
        SELECT machine_id, ?, ?, ?, 'repair', 'open'
        FROM Machine WHERE company_id = ? AND machine_id = ?
    """, (user_id, int(priority), description, company_id, machine_id))
    order_id = cur.lastrowid
    add_work_order_event(conn, order_id, "work_order_created",
                         f"Manual repair created with priority {priority}.", user_id, company_id=company_id)
    return order_id, True


@company_write
def record_status_change(conn, work_order_id, new_status, user_id, *, company_id):
    grants = _order_grants(conn, company_id, user_id)
    row = get_work_order_by_id(conn, work_order_id, company_id=company_id)
    if not row:
        raise ValueError("Work order not found.")
    if new_status == "closed":
        if "work_orders.close" not in grants:
            raise PermissionError
    elif not can_change_work_order(row, user_id, grants):
        raise PermissionError
    if new_status == row["status"]:
        return False
    if new_status not in work_order_status_options(row, user_id, grants):
        raise ValueError("This status transition is not allowed.")

    cur = conn.cursor()
    cur.execute("""
        UPDATE WorkOrder SET status = ?,
            completed_at = CASE WHEN ? = 'repair_complete' THEN datetime('now') ELSE completed_at END
        WHERE machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
            AND work_order_id = ? AND status = ?
    """, (new_status, new_status, company_id, work_order_id, row["status"]))
    if cur.rowcount != 1:
        raise ValueError("The work order changed. Reload and try again.")
    add_work_order_event(conn, work_order_id, "status_updated",
                         f"Work order status changed from {row['status']} to {new_status}.",
                         user_id, company_id=company_id)
    if new_status == "repair_complete":
        if row["work_order_type"] == "repair":
            message = "Repair marked complete."
            if row["fault_id"] is not None:
                close_machine_fault_for_work_order(conn, work_order_id, company_id=company_id)
                message += " Linked fault closed and machine status refreshed."
            add_work_order_event(conn, work_order_id, "repair_complete", message, user_id, company_id=company_id)
        elif row["work_order_type"] == "maintenance":
            service = complete_maintenance_schedule(conn, row["maintenance_id"], work_order_id, company_id=company_id)
            add_work_order_event(conn, work_order_id, "maintenance_complete",
                                 service,
                                 user_id, company_id=company_id)
    return True


@company_write
def request_work_order_part(conn, work_order_id, user_id, part_number, description,
                            quantity, status, note, *, company_id):
    grants = _order_grants(conn, company_id, user_id, "parts.view", "parts.add")
    row = get_work_order_by_id(conn, work_order_id, company_id=company_id)
    if not row:
        raise ValueError("Work order not found.")
    if not can_change_work_order(row, user_id, grants):
        raise PermissionError
    if status != "needed" and "parts.change_status" not in grants:
        raise PermissionError
    if status not in ("needed", "ordered", "received", "installed"):
        raise ValueError("Invalid part status.")
    add_work_order_part(conn, work_order_id, part_number, description, quantity, status, note,
                        company_id=company_id)
    if row["status"] != "waiting_on_parts":
        record_status_change(conn, work_order_id, "waiting_on_parts", user_id, company_id=company_id)
    add_work_order_event(conn, work_order_id, "part_added",
                         f"Part requested: {description} | Qty: {quantity} | Status: {status}",
                         user_id, company_id=company_id)


@company_write
def record_part_change(conn, work_order_id, part_id, user_id, status, *, company_id, details=None):
    grants = _order_grants(conn, company_id, user_id, "parts.view")
    part = get_work_order_part_by_id(conn, part_id, company_id=company_id)
    if not part or part["work_order_id"] != work_order_id:
        raise ValueError("Part request not found.")
    if status not in ("needed", "ordered", "received", "installed"):
        raise ValueError("Invalid part status.")
    if (details is None or status != part["status"]) and "parts.change_status" not in grants:
        raise PermissionError
    if details is None:
        if status == part["status"]:
            return False
        update_work_order_part_status(conn, part_id, status, company_id=company_id)
        event = "part_status_updated"
        message = f"Part {part['part_number'] or part['description']} status updated to {status}."
    else:
        if not {"machines.view", "parts.edit"} <= grants:
            raise PermissionError
        number, description, quantity, note = details
        update_work_order_part_details(conn, part_id, number, description, quantity, status, note,
                                       company_id=company_id)
        event = "part_request_updated"
        message = f"Part request updated: {description} | status: {status}"
    add_work_order_event(conn, work_order_id, event, message, user_id, company_id=company_id)
    return True


@company_write
def record_catalog_link(conn, part_id, catalog_id, user_id, *, company_id):
    _order_grants(conn, company_id, user_id, "parts.view", "machines.view", "parts.edit")
    part = get_work_order_part_by_id(conn, part_id, company_id=company_id)
    catalog = get_catalog_part_by_id(conn, catalog_id, company_id=company_id)
    if not part or not catalog:
        raise LookupError("Part not found")
    if part["part_id"] == catalog["part_id"]:
        return
    link_catalog_part_to_request(conn, part_id, catalog_id, company_id=company_id)
    add_work_order_event(conn, part["work_order_id"], "catalog_part_linked",
                         f"Part request linked to catalog part: {catalog['part_number'] or 'No part number'} - {catalog['name']}",
                         user_id, company_id=company_id)


@company_write
def close_machine_fault_for_work_order(conn, work_order_id, *, company_id):
    cur = conn.cursor()
    cur.execute("""
        UPDATE MachineFault SET status = 'closed', closed_at = datetime('now')
        WHERE machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
            AND work_order_id = ? AND status = 'open'
            AND EXISTS (SELECT 1 FROM WorkOrder w WHERE w.work_order_id = MachineFault.work_order_id
                        AND w.machine_id = MachineFault.machine_id AND w.status = 'repair_complete')
        RETURNING machine_id
    """, (company_id, work_order_id))
    for row in cur.fetchall():
        refresh_machine_operational_state(conn, row["machine_id"], company_id=company_id)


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
def assign_work_order_mechanic(conn, work_order_id, mechanic_id, user_id, *, company_id):
    _order_grants(conn, company_id, user_id, "work_orders.assign")
    row = get_work_order_by_id(conn, work_order_id, company_id=company_id)
    if not row:
        raise ValueError("Work order not found.")
    if row["status"] in ("repair_complete", "closed"):
        raise ValueError("Completed or closed work orders cannot be reassigned.")
    eligible = get_mechanics(conn, company_id=company_id)
    mechanic = next((person for person in eligible if person["user_id"] == mechanic_id), None)
    if not mechanic:
        raise ValueError("Employee is not eligible for this assignment.")
    if row["assigned_to"] == mechanic_id:
        return False

    cur = conn.cursor()
    cur.execute("""
        UPDATE WorkOrder SET assigned_to = ?,
            status = CASE WHEN status = 'open' THEN 'assigned' ELSE status END
        WHERE machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
            AND work_order_id = ?
    """, (mechanic_id, company_id, work_order_id))
    previous = row["assigned_to"]
    description = f"Assigned to {mechanic['name']} (#{mechanic_id})."
    if previous is not None:
        description = (f"Reassigned from {row['assigned_to_name']} (#{previous}) "
                       f"to {mechanic['name']} (#{mechanic_id}).")
    add_work_order_event(conn, work_order_id, "mechanic_reassigned" if previous else "mechanic_assigned",
                         description, user_id, company_id=company_id)
    return True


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
def update_machine_fault_last_reported(conn, fault_id, operator_decision=None, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        UPDATE MachineFault
        SET last_reported_at = datetime('now'),
            operator_decision = CASE WHEN ? = 'down' THEN 'down' ELSE operator_decision END
        WHERE machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
            AND fault_id = ? AND status = 'open'
    """, (operator_decision, company_id, fault_id))


@company_write
def link_fault_to_work_order(conn, fault_id, work_order_id, *, company_id):
    require_work_order(conn, company_id, work_order_id)
    cur = conn.cursor()
    cur.execute("""
        SELECT 1 FROM MachineFault mf
        JOIN Machine m ON m.machine_id = mf.machine_id
        JOIN WorkOrder wo ON wo.machine_id = m.machine_id
        WHERE m.company_id = ? AND mf.fault_id = ? AND wo.work_order_id = ?
            AND mf.status = 'open' AND mf.work_order_id IS NULL
            AND wo.status = 'open' AND wo.work_order_type = 'repair'
    """, (company_id, fault_id, work_order_id))
    if cur.fetchone() is None:
        raise ValueError("Fault and work order must belong to the same machine.")

    cur.execute("""
        UPDATE MachineFault
        SET work_order_id = ?
        WHERE machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
            AND fault_id = ?
    """, (work_order_id, company_id, fault_id))
