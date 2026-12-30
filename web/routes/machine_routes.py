from contextlib import closing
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
from routes.auth_helpers import has_permission, permission_required, management_form

from logic_mods.machines import (
    get_all_machines,
    get_machine_by_id,
    get_open_faults_for_machine,
    get_open_work_orders_for_machine,
    get_recent_inspections_for_machine,
    get_machine_checklist,
    get_master_checklist_items,
    add_checklist_items,
    remove_item_from_machine_checklist,
    create_machine,
    edit_machine,
    set_machine_active
)

from logic_mods.maintenance import (
    get_maintenance_schedules_for_machine,
    get_maintenance_schedule_by_id,
    create_machine_schedule,

)

machine_bp = Blueprint("machine", __name__)


@machine_bp.route("/machines")
@permission_required("machines.view")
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
@permission_required("machines.view")
@management_form
def machine_profile(machine_id):

    conn = get_connection()

    machine = get_machine_by_id(conn, machine_id, company_id=g.company_id)

    open_faults = get_open_faults_for_machine(conn, machine_id, company_id=g.company_id)

    if machine is None:
        conn.close()
        return "Machine not found", 404

    open_work_orders = []
    if has_permission("work_orders.view"):
        open_work_orders = get_open_work_orders_for_machine(conn, machine_id, company_id=g.company_id)
    recent_inspections = []
    if has_permission("inspections.view_all"):
        recent_inspections = get_recent_inspections_for_machine(conn, machine_id, company_id=g.company_id)
    maintenance_schedules = []
    if has_permission("maintenance.view"):
        maintenance_schedules = get_maintenance_schedules_for_machine(conn, machine_id, company_id=g.company_id)
    conn.close()

    return render_template(
        "machine_profile.html",
        user=session,
        machine=machine,
        open_work_orders=open_work_orders,
        recent_inspections=recent_inspections,
        open_faults=open_faults,
        maintenance_schedules=maintenance_schedules
    )


@machine_bp.route("/manager/machines/add", methods=["GET", "POST"])
@permission_required("machines.view", "machines.create")
@management_form
def add_machine():
    if request.method == "POST":
        with closing(get_connection()) as conn:
            try:
                machine_id = create_machine(
                    conn, request.form.get("unit_number"), request.form.get("department"),
                    request.form.get("serial_number"), request.form.get("vin_number"),
                    request.form.get("type"), make=request.form.get("make"), model=request.form.get("model"),
                    year=request.form.get("year"), meter_type=request.form.get("meter_type", "hours"),
                    current_meter_reading=request.form.get("current_meter_reading", "0"),
                    status=request.form.get("status", "active"), company_id=g.company_id, user_id=session["user_id"]
                )
            except PermissionError:
                return "Forbidden", 403
            except ValueError as error:
                flash(str(error))
            except sqlite3.Error:
                flash("Unable to save machine.")
            else:
                flash("Machine added.")
                return redirect(url_for("machine.machine_profile", machine_id=machine_id))
    return render_template("add_machine.html", user=session, machine=None)


@machine_bp.route("/machines/<int:machine_id>/edit", methods=["GET", "POST"])
@permission_required("machines.view", "machines.edit")
@management_form
def edit_machine_route(machine_id):
    with closing(get_connection()) as conn:
        machine = get_machine_by_id(conn, machine_id, company_id=g.company_id)
        if not machine:
            return "Machine not found", 404
        if request.method == "POST":
            try:
                edit_machine(conn, machine_id, session["user_id"], request.form, company_id=g.company_id)
            except PermissionError:
                return "Forbidden", 403
            except ValueError as error:
                flash(str(error))
            except sqlite3.Error:
                flash("Unable to save machine.")
            else:
                flash("Machine updated.")
                return redirect(url_for("machine.machine_profile", machine_id=machine_id))
        return render_template("add_machine.html", user=session, machine=machine)


@machine_bp.route("/machines/<int:machine_id>/active", methods=["POST"])
@permission_required("machines.view", "machines.edit")
@management_form
def machine_active(machine_id):
    active = request.form.get("active")
    if active not in ("0", "1"):
        return "Invalid activation request", 400
    with closing(get_connection()) as conn:
        try:
            set_machine_active(conn, machine_id, session["user_id"], active == "1", company_id=g.company_id)
        except LookupError:
            return "Machine not found", 404
        except PermissionError:
            return "Forbidden", 403
        except ValueError as error:
            flash(str(error))
        except sqlite3.Error:
            flash("Machine status could not be saved.")
        else:
            flash("Machine status updated.")
    return redirect(url_for("machine.machine_profile", machine_id=machine_id))


@machine_bp.route("/manager/machines/<int:machine_id>/checklist", methods=["GET"])
@permission_required("machines.view", "checklists.manage")
@management_form
def manage_machine_checklist(machine_id):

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
@permission_required("machines.view", "checklists.manage")
@management_form
def add_machine_checklist_item(machine_id):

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

    try:
        add_checklist_items(conn, machine_id, selected_item_ids, new_item_name, new_item_description,
                            company_id=g.company_id)
    finally:
        conn.close()

    return redirect(url_for("machine.manage_machine_checklist", machine_id=machine_id))

@machine_bp.route("/manager/machine-checklist/remove", methods=["POST"])
@permission_required("machines.view", "checklists.manage")
@management_form
def remove_machine_checklist_item():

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
@permission_required("machines.view", "maintenance.view", "maintenance.create")
@management_form
def add_machine_maintenance_schedule(machine_id):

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
            flash("Name, interval type, and interval value are required.")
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
                user_id=session["user_id"],
                company_id=g.company_id
            )

            flash("Maintenance schedule added.")
            return redirect(url_for("machine.machine_profile", machine_id=machine_id))

        except PermissionError:
            return "Forbidden", 403
        except (ValueError, sqlite3.Error) as error:
            flash(str(error) if isinstance(error, ValueError) else "Check the schedule name and try again.")
            return redirect(url_for("machine.add_machine_maintenance_schedule", machine_id=machine_id))

        finally:
            conn.close()

    conn.close()

    return render_template(
        "add_maintenance_schedule.html",
        user=session,
        machine=machine
    )
