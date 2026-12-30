import sqlite3
from contextlib import closing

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
from routes.auth_helpers import permission_required, management_form

from logic_mods.maintenance import (
    get_maintenance_schedule_by_id,
    get_all_maintenance_schedules,
    update_schedule,
    create_maintenance_work_order
)

maintenance_bp = Blueprint("maintenance", __name__)

@maintenance_bp.route("/manager/maintenance")
@permission_required("maintenance.view")
@management_form
def manager_maintenance():

    conn = get_connection()
    schedules = get_all_maintenance_schedules(conn, company_id=g.company_id)
    conn.close()

    return render_template(
        "manager_maintenance.html",
        user=session,
        schedules=schedules
    )

@maintenance_bp.route("/maintenance/<int:maintenance_id>/create-work-order", methods=["POST"])
@permission_required("maintenance.view", "work_orders.view", "work_orders.create")
@management_form
def create_maintenance_work_order_route(maintenance_id):

    conn = get_connection()

    try:
        if get_maintenance_schedule_by_id(conn, maintenance_id, company_id=g.company_id) is None:
            return "Maintenance schedule not found", 404
        work_order_id = create_maintenance_work_order(
            conn,
            maintenance_id,
            session["user_id"],
            company_id=g.company_id
        )

    except PermissionError:
        return "Forbidden", 403
    except ValueError as error:
        flash(str(error))
    except sqlite3.Error:
        flash("Could not create maintenance work order.")

    finally:
        conn.close()

    return redirect(url_for("maintenance.manager_maintenance"))


@maintenance_bp.route("/maintenance/<int:maintenance_id>/edit", methods=["POST"])
@permission_required("maintenance.view", "maintenance.edit", "machines.view")
@management_form
def edit_schedule(maintenance_id):
    with closing(get_connection()) as conn:
        try:
            update_schedule(conn, maintenance_id, session["user_id"], request.form, company_id=g.company_id)
        except PermissionError:
            return "Forbidden", 403
        except LookupError:
            return "Schedule not found", 404
        except ValueError as error:
            flash(str(error))
        except sqlite3.Error:
            flash("Could not save the schedule. Check for duplicate names.")
    return redirect(url_for("maintenance.manager_maintenance"))
