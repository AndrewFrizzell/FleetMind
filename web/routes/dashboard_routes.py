from contextlib import closing

from flask import Blueprint, g, render_template, session

from fleetmind_db import get_connection
from logic_mods.inspections import get_inspections_for_operator, get_operator_machine_list
from logic_mods.jobs import get_jobs_for_foreman
from logic_mods.users import get_mechanics
from logic_mods.work_orders import get_work_order_status_counts, get_work_orders_for_mechanic
from routes.auth_helpers import has_permission, login_required

dashboard_bp = Blueprint("dashboard", __name__)

# Legacy account roles select a layout only. Each panel checks its own grants.
LAYOUTS = {
    "operator": "dashboard_operator.html",
    "foreman": "dashboard_foreman.html",
    "equipment_manager": "dashboard_manager.html",
    "mechanic": "dashboard_mechanic.html"
}


@dashboard_bp.route("/dashboard", methods=["GET"])
@login_required
def dashboard():
    layout = LAYOUTS.get(session.get("role"), "dashboard_operator.html")
    data = {}
    with closing(get_connection()) as conn:
        if layout == "dashboard_operator.html":
            if has_permission("inspections.view_own") or has_permission("inspections.view_all"):
                inspections = get_inspections_for_operator(conn, session["user_id"], company_id=g.company_id)
                data["open_inspections"] = [row for row in inspections if row["status"] == "open"]
                data["recent_inspections"] = inspections[:10]
            if has_permission("machines.view") and (
                has_permission("inspections.create") or has_permission("inspections.edit_open")
            ):
                data["machines"] = get_operator_machine_list(conn, company_id=g.company_id)
        elif layout == "dashboard_foreman.html" and has_permission("jobs.view"):
            data["jobs"] = get_jobs_for_foreman(conn, session["user_id"], company_id=g.company_id)
        elif layout == "dashboard_manager.html" and has_permission("work_orders.view"):
            data["work_order_counts"] = get_work_order_status_counts(conn, company_id=g.company_id)
            if has_permission("work_orders.assign"):
                data["mechanics"] = get_mechanics(conn, company_id=g.company_id)
        elif layout == "dashboard_mechanic.html" and has_permission("work_orders.view"):
            data["work_orders"] = get_work_orders_for_mechanic(conn, session["user_id"], company_id=g.company_id)

    return render_template(layout, user=session, **data)
