import sqlite3

from flask import (
    g,
    Blueprint,
    render_template,
    request,
    redirect,
    url_for,
    session,
    flash
)

from fleetmind_db import get_connection
from routes.auth_helpers import login_required

from logic_mods.machines import (
    get_all_machines,
    get_machine_by_id,
    get_open_faults_for_machine,
    get_open_work_orders_for_machine,
    get_recent_inspections_for_machine,
    get_machine_checklist,
    get_master_checklist_items,
    add_item_to_machine_checklist,
    remove_item_from_machine_checklist,
    create_machine,
    create_master_checklist_item
)

from logic_mods.maintenance import (
    get_maintenance_schedules_for_machine,
    get_maintenance_schedule_by_id,
    create_machine_schedule,

)

machine_bp = Blueprint("machine", __name__)


@machine_bp.route("/machines")
@login_required
def machines():
    conn = get_connection()
    machines = get_all_machines(conn, company_id=g.company_id)
    conn.close()

    return render_template(
        "machines.html",
        user=session,
        machines=machines
    )


@machine_bp.route("/machines/<int:machine_id>")
@login_required
def machine_profile(machine_id):

    conn = get_connection()

    machine = get_machine_by_id(conn, machine_id, company_id=g.company_id)

    open_faults = get_open_faults_for_machine(conn, machine_id, company_id=g.company_id)

    if machine is None:
        conn.close()
        return "Machine not found", 404

    open_work_orders = get_open_work_orders_for_machine(conn, machine_id, company_id=g.company_id)
    recent_inspections = get_recent_inspections_for_machine(conn, machine_id, company_id=g.company_id)
    machine_checklist = get_machine_checklist(conn, machine_id, company_id=g.company_id)
    maintenance_schedules = get_maintenance_schedules_for_machine(conn, machine_id, company_id=g.company_id)
    conn.close()

    return render_template(
        "machine_profile.html",
        user=session,
        machine=machine,
        open_work_orders=open_work_orders,
        recent_inspections=recent_inspections,
        machine_checklist=machine_checklist,
        open_faults=open_faults,
        maintenance_schedules=maintenance_schedules
    )


@machine_bp.route("/manager/machines/add", methods=["GET", "POST"])
@login_required
def add_machine():
    if session.get("role") != "equipment_manager":
        return "Forbidden", 403

    if request.method == "POST":
        unit_number = request.form.get("unit_number") or ""
        department = request.form.get("department") or ""
        serial_number = request.form.get("serial_number") or ""
        vin_number = request.form.get("vin_number") or ""
        machine_type = request.form.get("type") or ""
        make = request.form.get("make") or ""
        model = request.form.get("model") or ""
        year = request.form.get("year") or None
        meter_type = request.form.get("meter_type") or "hours"
        current_meter_reading = request.form.get("current_meter_reading") or 0
        status = request.form.get("status") or "active"

        if year:
            year = int(year)

        current_meter_reading = float(current_meter_reading)

        conn = get_connection()

        try:
            machine_id = create_machine(
                    conn,
                    unit_number=unit_number,
                    department=department,
                    serial_number=serial_number,
                    vin_number=vin_number,
                    machine_type=machine_type,
                    make=make,
                    model=model,
                    year=year,
                    meter_type=meter_type,
                    current_meter_reading=current_meter_reading,
                    status=status,
                    company_id=g.company_id
                )

            flash("Machine added.")
            return redirect(url_for("machine.machine_profile", machine_id=machine_id))

        except sqlite3.IntegrityError as e:
            conn.rollback()

            error_text = str(e)

            if "Machine.unit_number" in error_text:
                flash("Unit number already exists.")
            elif "Machine.serial_number" in error_text:
                flash("Serial number already exists.")
            elif "Machine.vin_number" in error_text:
                flash("VIN number already exists.")
            else:
                flash("Unable to save machine.")
            return redirect (url_for("machine.add_machine"))

        except Exception as e:
            conn.rollback()
            print("ADD MACHINE ERROR:", e)
            flash(f"Error adding machine: {e}")
            return redirect(url_for("machine.add_machine"))

        finally:
            conn.close()

    return render_template("add_machine.html", user=session)

@machine_bp.route("/manager/machines/<int:machine_id>/checklist", methods=["GET"])
@login_required
def manage_machine_checklist(machine_id):
    if session.get("role") != "equipment_manager":
        return "Forbidden", 403

    conn = get_connection()
    if get_machine_by_id(conn, machine_id, company_id=g.company_id) is None:
        conn.close()
        return "Machine not found", 404

    master_items = get_master_checklist_items(conn, company_id=g.company_id)
    machine_items = get_machine_checklist(conn, machine_id, company_id=g.company_id)

    conn.close()

    return render_template(
        "machine_checklist.html",
        user=session,
        machine_id=machine_id,
        master_items=master_items,
        machine_items=machine_items
    )


@machine_bp.route("/manager/machines/<int:machine_id>/checklist/add", methods=["POST"])
@login_required
def add_machine_checklist_item(machine_id):
    if session.get("role") != "equipment_manager":
        return "Forbidden", 403

    selected_item_ids = request.form.getlist("master_item_ids")
    new_item_name = request.form.get("new_item_name", "").strip()
    new_item_description = request.form.get("new_item_description", "").strip()

    conn = get_connection()
    if get_machine_by_id(conn, machine_id, company_id=g.company_id) is None:
        conn.close()
        return "Machine not found", 404

    available_ids = {str(item["item_id"]) for item in get_master_checklist_items(conn, company_id=g.company_id)}
    if not set(selected_item_ids).issubset(available_ids):
        conn.close()
        return "Checklist item not found", 404

    for item_id in selected_item_ids:
        add_item_to_machine_checklist(conn, machine_id, int(item_id), company_id=g.company_id)

    if new_item_name:
        new_master_item= create_master_checklist_item(
            conn,
            new_item_name,
            new_item_description,
            company_id=g.company_id
        )
        add_item_to_machine_checklist(
            conn,
            machine_id,
            new_master_item["item_id"],
            company_id=g.company_id
        )

    conn.close()

    return redirect(url_for("machine.manage_machine_checklist", machine_id=machine_id))

@machine_bp.route("/manager/machine-checklist/remove", methods=["POST"])
@login_required
def remove_machine_checklist_item():
    if session.get("role") != "equipment_manager":
        return "Forbidden", 403

    machine_checklist_item_id = request.form.get("machine_checklist_item_id")
    machine_id = request.form.get("machine_id")

    conn = get_connection()
    items = get_machine_checklist(conn, machine_id, company_id=g.company_id)
    if not any(str(item["machine_checklist_item_id"]) == machine_checklist_item_id for item in items):
        conn.close()
        return "Checklist item not found", 404
    remove_item_from_machine_checklist(conn, int(machine_checklist_item_id), company_id=g.company_id)
    conn.close()

    return redirect(url_for("machine.manage_machine_checklist", machine_id=int(machine_id)))


@machine_bp.route("/machines/<int:machine_id>/maintenance/add", methods=["GET", "POST"])
@login_required
def add_machine_maintenance_schedule(machine_id):

    if session.get("role") != "equipment_manager":
        return "Forbidden", 403

    conn = get_connection()
    machine = get_machine_by_id(conn, machine_id, company_id=g.company_id)

    if machine is None:
        conn.close()
        return "Machine not found", 404

    if request.method == "POST":
        name = (request.form.get("name") or "").strip()
        description = (request.form.get("description") or "").strip()
        interval_type = request.form.get("interval_type")
        interval_value = request.form.get("interval_value") or None
        start_meter = request.form.get("start_meter") or None
        start_date = request.form.get("start_date") or None

        if not name or not interval_type or not interval_value:
            conn.close()
            flash("Name, interval type, and intervale value are required.")
            return redirect(url_for("machine.add_machine_maintenance_schedule", machine_id=machine_id))

        try:
            create_machine_schedule(
                conn,
                machine_id=machine_id,
                name=name,
                description=description,
                interval_type=interval_type,
                interval_value=float(interval_value),
                last_completed_meter=float(start_meter) if start_meter else None,
                last_completed_date=start_date,
                company_id=g.company_id
            )

            flash("Maintenance schedule added.")
            return redirect(url_for("machine.machine_profile", machine_id=machine_id))

        except Exception as e:
            conn.rollback()
            flash(f"Error adding maintenance schedule: {e}")
            return redirect(url_for("machine.add_machine_maintenance_schedule", machine_id=machine_id))

        finally:
            conn.close()

    conn.close()

    return render_template(
        "add_maintenance_schedule.html",
        user=session,
        machine=machine
    )
