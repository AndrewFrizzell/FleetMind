import secrets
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
from routes.auth_helpers import has_permission, permission_required, management_form

from logic_mods.machines import get_all_machines
from logic_mods.permissions import can_change_work_order, work_order_status_options
from logic_mods.work_orders import (
    create_repair_work_order,
    get_all_work_orders,
    get_work_order_by_id,
    add_work_order_comment,
    get_work_order_timeline,
    record_status_change,
    assign_work_order_mechanic,
)

from logic_mods.parts import (
    NEXT_PART_STATUS,
    get_work_order_parts,
)

from logic_mods.users import (
    get_mechanics
)

work_order_bp = Blueprint("work_order", __name__)

@work_order_bp.route("/work-orders/<int:work_order_id>")
@permission_required("work_orders.view")
@management_form
def work_order_detail(work_order_id):
    conn = get_connection()

    work_order = get_work_order_by_id(conn, work_order_id, company_id=g.company_id)
    timeline = get_work_order_timeline(conn, work_order_id, company_id=g.company_id)
    parts = []
    if has_permission("parts.view"):
        parts = get_work_order_parts(conn, work_order_id, company_id=g.company_id)
    mechanics = []
    active = work_order is not None and work_order["status"] not in ("repair_complete", "closed")
    if active and has_permission("work_orders.assign"):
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
        next_part_status=NEXT_PART_STATUS,
        active=active,
        status_options=work_order_status_options(work_order, session["user_id"], g.permissions),
        can_request_parts=active and can_change_work_order(work_order, session["user_id"], g.permissions),
        can_assign=active and has_permission("work_orders.assign"),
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
        changed = assign_work_order_mechanic(
            conn, work_order_id, int(mechanic_id), session["user_id"], company_id=g.company_id
        )
        flash("Mechanic assigned." if changed else "This employee is already assigned.")
    except PermissionError:
        return "Forbidden", 403
    except ValueError as error:
        flash(str(error))
    except sqlite3.Error:
        flash("Assignment could not be saved.")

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

    try:
        add_work_order_comment(conn, work_order_id, session["user_id"], comment, company_id=g.company_id)
    except PermissionError:
        return "Forbidden", 403
    finally:
        conn.close()
    flash("Comment added.")
    return redirect(url_for("work_order.work_order_detail", work_order_id=work_order_id))


@work_order_bp.route("/manager/work-orders")
@permission_required("work_orders.view")
def manager_work_orders():

    conn= get_connection()

    try:
        work_orders = get_all_work_orders(conn, company_id=g.company_id)

        machines = []
        if has_permission("work_orders.create") and has_permission("machines.view"):
            machines = get_all_machines(conn, company_id=g.company_id)
            if "repair_token" not in session:
                session["repair_token"] = secrets.token_urlsafe(32)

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
            machines=machines,
            work_orders=work_orders,
            grouped_work_orders=grouped_work_orders,
            status_order=status_order,
            status_labels=status_labels
        )

    finally:
        conn.close()


@work_order_bp.route("/work-orders/<int:work_order_id>/status", methods=["POST"])
@permission_required("work_orders.view", any_of=("work_orders.change_status", "work_orders.close"))
@management_form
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
        changed = record_status_change(conn, work_order_id, new_status, session["user_id"], company_id=g.company_id)
        flash("Work order status updated." if changed else "Status is already current.")

    except PermissionError:
        return "Forbidden", 403
    except ValueError as error:
        flash(str(error))
    except sqlite3.Error:
        flash("Work order status could not be saved.")

    finally:
        conn.close()

    return redirect(
        url_for(
            "work_order.work_order_detail",
            work_order_id=work_order_id
        )
    )


@work_order_bp.route("/work-orders/create", methods=["POST"])
@permission_required("work_orders.view", "work_orders.create", "machines.view")
def create_repair():
    token = request.form.get("csrf_token", "")
    if not token or not token.isascii() or not secrets.compare_digest(token, session.get("repair_token", "")):
        return "Reload the work order list before submitting.", 400
    with closing(get_connection()) as conn:
        try:
            order_id, created = create_repair_work_order(
                conn, request.form.get("machine_id", type=int), request.form.get("description"),
                request.form.get("priority"), session["user_id"], company_id=g.company_id
            )
        except PermissionError:
            return "Forbidden", 403
        except LookupError:
            return "Machine not found", 404
        except ValueError as error:
            flash(str(error))
        except sqlite3.Error:
            flash("Repair work order could not be saved.")
        else:
            flash("Repair work order created." if created else "Matching active repair already exists.")
            return redirect(url_for("work_order.work_order_detail", work_order_id=order_id))
    return redirect(url_for("work_order.manager_work_orders"))
