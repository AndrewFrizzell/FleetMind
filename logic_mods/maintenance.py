import math
from datetime import date, datetime, timedelta
from decimal import Decimal

from logic_mods.company import company_write, require_permissions


def _service_values(machine, kind, interval, meter=None, start=None):
    try:
        value = float(interval)
        if not math.isfinite(value) or value <= 0 or round(value, 2) != value:
            raise ValueError
        if kind == "days":
            if not value.is_integer() or meter is not None:
                raise ValueError
            baseline = date.fromisoformat(start) if start else date.today()
            if baseline > date.today():
                raise ValueError
            due = baseline + timedelta(days=int(value))
            return value, None, baseline.isoformat(), None, due.isoformat()
        if kind != machine["meter_type"]:
            raise ValueError
        current = machine["current_meter_reading"]
        baseline = current if meter is None else float(meter)
        due = float(Decimal(str(baseline)) + Decimal(str(value)))
        if not 0 <= baseline <= current or not math.isfinite(due) or due <= baseline:
            raise ValueError
        return value, baseline, None, due, None
    except (ValueError, TypeError, OverflowError):
        raise ValueError("Use a positive matching meter interval or whole days and a valid past or current baseline.")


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
        *, company_id, user_id
):
    require_permissions(conn, user_id, "maintenance.view", "maintenance.create", "machines.view",
                        company_id=company_id)
    cur = conn.cursor()

    machine = cur.execute("""
        SELECT current_meter_reading, meter_type FROM Machine WHERE machine_id=? AND company_id=?
    """, (machine_id, company_id)).fetchone()
    if machine is None:
        raise ValueError("Machine not found.")
    if interval_type != "days" and last_completed_date:
        raise ValueError("Enter a start date only for day intervals.")
    name = name.strip()
    if not name:
        raise ValueError("Enter a maintenance name.")
    interval_value, last_completed_meter, last_completed_date, next_due_meter, next_due_date = _service_values(
        machine, interval_type, interval_value, last_completed_meter, last_completed_date
    )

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
    return get_all_maintenance_schedules(conn, machine_id=machine_id, company_id=company_id)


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

def get_all_maintenance_schedules(conn, *, company_id, machine_id=None):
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
                WHEN ms.interval_type = 'days'
                THEN julianday(date(ms.next_due_date)) - julianday(date('now', 'localtime'))
                WHEN ms.interval_type = m.meter_type
                THEN round(ms.next_due_meter - m.current_meter_reading, 9)
            END AS remaining_meter
        FROM MaintenanceSchedule ms
        JOIN Machine m ON ms.machine_id = m.machine_id
        WHERE m.company_id = ? AND ms.enabled = 1
            AND (? IS NULL OR ms.machine_id = ?)
        ORDER BY remaining_meter, ms.name
    """, (company_id, machine_id, machine_id))

    return cur.fetchall()

@company_write
def create_maintenance_work_order(conn, maintenance_id, created_by, *, company_id):
    require_permissions(conn, created_by, "maintenance.view", "work_orders.view", "work_orders.create",
                        company_id=company_id)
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
    
    existing = _outstanding(conn, schedule)
    if existing:
        return existing
    if schedule["open_work_order_id"]:
        raise ValueError("Review the schedule's inconsistent work order link.")
    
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
def complete_maintenance_schedule(conn, maintenance_id, work_order_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT 
            ms.*,
            m.current_meter_reading, m.meter_type
        FROM MaintenanceSchedule ms
        JOIN Machine m
            ON ms.machine_id = m.machine_id
        WHERE m.company_id = ?
            AND ms.maintenance_id = ? AND ms.open_work_order_id = ?
            AND EXISTS (SELECT 1 FROM WorkOrder w WHERE w.work_order_id = ms.open_work_order_id
                        AND w.machine_id = ms.machine_id AND w.maintenance_id = ms.maintenance_id
                        AND w.status = 'repair_complete' AND w.work_order_type = 'maintenance')
    """, (company_id, maintenance_id, work_order_id))

    schedule = cur.fetchone()

    if schedule is None or not schedule["enabled"]:
        raise ValueError("This work order is not the current order for the schedule.")
    
    current_meter = schedule["current_meter_reading"]
    completed = datetime.now().replace(microsecond=0)
    _, _, _, next_due_meter, next_due_date = _service_values(
        schedule, schedule["interval_type"], schedule["interval_value"], start=completed.date().isoformat()
    )
    cur.execute("""
        UPDATE MaintenanceSchedule
        SET last_completed_meter = ?, last_completed_date = ?,
            next_due_meter = ?, next_due_date = ?,
            open_work_order_id = NULL
        WHERE machine_id IN (SELECT machine_id FROM Machine WHERE company_id = ?)
            AND maintenance_id = ?
    """, (
        current_meter,
        completed.isoformat(" "),
        next_due_meter,
        f"{next_due_date} {completed.time()}" if next_due_date else None,
        company_id,
        maintenance_id
    ))
    return (f"{schedule['name']} completed at {current_meter} {schedule['meter_type']}. "
            f"Interval {schedule['interval_value']} {schedule['interval_type']}. "
            f"Next due {next_due_date or next_due_meter}.")


def _outstanding(conn, schedule):
    # Both identifiers come from a company-scoped schedule inside the write lock.
    row = conn.execute("""
        SELECT work_order_id FROM WorkOrder WHERE maintenance_id=? AND machine_id=?
        AND status NOT IN ('repair_complete','closed')
    """, (schedule["maintenance_id"], schedule["machine_id"])).fetchone()
    if row and row[0] != schedule["open_work_order_id"]:
        raise ValueError("Review the schedule's inconsistent work order link.")
    return row[0] if row else None


@company_write
def update_schedule(conn, maintenance_id, user_id, fields, *, company_id):
    require_permissions(conn, user_id, "maintenance.view", "maintenance.edit", "machines.view",
                        company_id=company_id)
    row = get_maintenance_schedule_by_id(conn, maintenance_id, company_id=company_id)
    if not row or not row["enabled"]:
        raise LookupError
    if row["open_work_order_id"] or _outstanding(conn, row):
        raise ValueError("Complete the outstanding maintenance work order first.")
    key = (maintenance_id, row["machine_id"])
    if fields.get("action") == "deactivate":
        conn.execute("UPDATE MaintenanceSchedule SET enabled=0 WHERE maintenance_id=? AND machine_id=?", key)
        return
    name = fields.get("name", "").strip()
    kind = row["interval_type"]
    if not name or fields.get("interval_type", kind) != kind:
        raise ValueError("Enter a name and retain the existing interval type.")
    start = (row["last_completed_date"] or row["created_at"])[:10]
    interval, _, _, meter, due = _service_values(
        row, kind, fields.get("interval_value"), row["last_completed_meter"] if kind != "days" else None, start
    )
    conn.execute("""
        UPDATE MaintenanceSchedule SET name=?, description=?, interval_value=?,
            next_due_meter=?, next_due_date=?
        WHERE maintenance_id=? AND machine_id=?
    """, (name, fields.get("description", "").strip(), interval, meter, due, *key))
