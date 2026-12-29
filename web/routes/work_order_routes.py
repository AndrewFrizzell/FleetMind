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
from routes.auth_helpers import has_permission, permission_required

from logic_mods.work_orders import (
    get_all_work_orders,
    get_work_order_by_id,
    add_work_order_comment,
    add_work_order_event,
    get_work_order_timeline,
    update_work_order_status,
    close_machine_fault_for_work_order,
    assign_work_order_mechanic,

)

from logic_mods.machines import (
    refresh_machine_operational_state
)

from logic_mods.parts import (
    get_work_order_parts,
)

from logic_mods.users import (
    get_mechanics
)

from logic_mods.maintenance import (
    complete_maintenance_schedule
)

work_order_bp = Blueprint("work_order", __name__)

@work_order_bp.route("/work-orders/<int:work_order_id>")
@permission_required("work_orders.view")
def work_order_detail(work_order_id):
    conn = get_connection()

    work_order = get_work_order_by_id(conn, work_order_id, company_id=g.company_id)
    timeline = get_work_order_timeline(conn, work_order_id, company_id=g.company_id)
    parts = []
    if has_permission("parts.view"):
        parts = get_work_order_parts(conn, work_order_id, company_id=g.company_id)
    mechanics = []
    if has_permission("work_orders.assign"):
        mechanics = get_mechanics(conn, company_id=g.company_id)

    conn.close()

    if work_order is None:
        return "Work order not found", 404

    return render_template(
        "work_order_detail.html",
        user=session,
        work_order=work_order,
        timeline=timeline,
        parts=parts,
        mechanics=mechanics
    )


@work_order_bp.route("/work-orders/<int:work_order_id>/assign-mechanic", methods=["POST"])
@permission_required("work_orders.view", "work_orders.assign")
def assign_work_order_mechanic_route(work_order_id):

    mechanic_id = request.form.get("mechanic_id")

    if not mechanic_id:
        flash("Please select a mechanic.")
        return redirect(
            url_for("work_order.work_order_detail", work_order_id=work_order_id)
        )

    conn = get_connection()
    row = get_work_order_by_id(conn, work_order_id, company_id=g.company_id)
    if row is None:
        conn.close()
        return "Work order not found", 404

    eligible = get_mechanics(conn, company_id=g.company_id)
    mechanic = next((row for row in eligible if str(row["user_id"]) == mechanic_id), None)
    if mechanic is None:
        conn.close()
        return "Mechanic not found", 404

    try:
        assign_work_order_mechanic(
            conn,
            work_order_id,
            int(mechanic_id),
            company_id=g.company_id
        )

        add_work_order_event(
            conn,
            work_order_id,
            "mechanic_assigned",
            f"Assigned to mechanic: {mechanic['name']}",
            session["user_id"],
            company_id=g.company_id
        )

        flash("Mechanic assigned.")

    except Exception as e:
        conn.rollback()
        flash(f"Error assigning mechanic: {e}")

    finally:
        conn.close()

    return redirect(
        url_for(
            "work_order.work_order_detail",
            work_order_id=work_order_id
        )
    )


@work_order_bp.route("/work-orders/<int:work_order_id>/comments/add", methods=["POST"])
@permission_required("work_orders.view", "work_orders.comment")
def add_work_order_comment_route(work_order_id):
    comment = request.form.get("comment", "").strip()

    if not comment:
        flash("Comment cannot be empty.")
        return redirect(url_for("work_order.work_order_detail", work_order_id=work_order_id))

    conn = get_connection()
    row = get_work_order_by_id(conn, work_order_id, company_id=g.company_id)
    if row is None:
        conn.close()
        return "Work order not found", 404

    add_work_order_comment(
        conn,
        work_order_id,
        session["user_id"],
        comment,
        company_id=g.company_id
    )

    conn.close()
    flash("Comment added.")
    return redirect(url_for("work_order.work_order_detail", work_order_id=work_order_id))


@work_order_bp.route("/manager/work-orders")
@permission_required("work_orders.view")
def manager_work_orders():

    conn= get_connection()

    try:
        work_orders = get_all_work_orders(conn, company_id=g.company_id)

        status_order = [
            "repair_complete",
            "waiting_on_parts",
            "in_progress",
            "assigned",
            "open",
            "closed"
        ]

        status_labels = {
            "repair_complete": "Repair Complete",
            "waiting_on_parts": "Waiting On Parts",
            "in_progress": "In Progress",
            "assigned": "Assigned",
            "open": "Open",
            "closed": "Closed"
        }

        grouped_work_orders = {
            status: [] for status in status_order
        }

        for wo in work_orders:
            grouped_work_orders[wo["status"]].append(wo)

        return render_template(
            "work_orders.html",
            work_orders=work_orders,
            grouped_work_orders=grouped_work_orders,
            status_order=status_order,
            status_labels=status_labels
        )

    finally:
        conn.close()


@work_order_bp.route("/work-orders/<int:work_order_id>/status", methods=["POST"])
@permission_required("work_orders.view", any_of=("work_orders.change_status", "work_orders.close"))
def update_work_order_status_route(work_order_id):

    new_status = request.form.get("status")
    required = "work_orders.close" if new_status == "closed" else "work_orders.change_status"
    if not has_permission(required):
        return "Forbidden", 403

    conn = get_connection()
    row = get_work_order_by_id(conn, work_order_id, company_id=g.company_id)
    if row is None:
        conn.close()
        return "Work order not found", 404

    try:
        update_work_order_status(
            conn,
            work_order_id,
            new_status,
            company_id=g.company_id
        )

        add_work_order_event(
            conn,
            work_order_id,
            "status_updated",
            f"Work order status changed to {new_status}.",
            session["user_id"],
            company_id=g.company_id
        )

        if new_status == "repair_complete":
            machine_id = row["machine_id"]
            if row["work_order_type"] == "repair":

                close_machine_fault_for_work_order(
                    conn,
                    work_order_id,
                    company_id=g.company_id
                )
                refresh_machine_operational_state(
                    conn,
                    machine_id,
                    company_id=g.company_id
                )
                add_work_order_event(
                    conn,
                    work_order_id,
                    "repair_complete",
                    "Repair marked complete. Linked fault closed and machine status refreshed.",
                    session["user_id"],
                    company_id=g.company_id
                )

            elif row["work_order_type"] == "maintenance" and row["maintenance_id"]:
                complete_maintenance_schedule(
                    conn,
                    row["maintenance_id"],
                    company_id=g.company_id
                )
                add_work_order_event(
                    conn,
                    work_order_id,
                    "maintenance_complete",
                    "maintenance marked complete. Maintenance schedule was reset.",
                    session["user_id"],
                    company_id=g.company_id
                )
        flash("Work order status updated.")

    except Exception as e:
        conn.rollback()
        flash(f"Error updating work order status: {e}")

    finally:
        conn.close()

    return redirect(
        url_for(
            "work_order.work_order_detail",
            work_order_id=work_order_id
        )
    )
