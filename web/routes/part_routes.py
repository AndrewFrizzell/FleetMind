from contextlib import closing
import sqlite3
from flask import (
    g,
    Blueprint,
    render_template,
    redirect,
    request,
    url_for,
    session,
    flash
)

from fleetmind_db import get_connection
from routes.auth_helpers import has_permission, permission_required, management_form

from logic_mods.parts import (
    NEXT_PART_STATUS,
    get_work_order_part_by_id,
    get_open_part_requests,
    get_catalog_part_by_id,
    get_compatible_machines_for_part,
    get_part_request_history
)

from logic_mods.work_orders import (
    get_work_order_by_id,
    record_part_change,
    record_catalog_link,
    request_work_order_part
)

from logic_mods.part_catalog import (
    edit_part,
    search_parts,
    get_part_by_id,
    create_part,
    get_parts_for_machine
)

from logic_mods.machines import (
    get_machine_by_id,
    get_all_machines
)

part_bp = Blueprint("part", __name__)


@part_bp.route("/work-orders/<int:work_order_id>/parts/add", methods=["POST"])
@permission_required("work_orders.view", "work_orders.change_status", "parts.view", "parts.add")
@management_form
def add_work_order_part_route(work_order_id):

    part_number = request.form.get("part_number", "").strip()
    description = request.form.get("description", "").strip()
    quantity = request.form.get("quantity", "1")
    status = request.form.get("status") or "needed"
    note = request.form.get("note", "").strip()

    if status != "needed" and not has_permission("parts.change_status"):
        return "Forbidden", 403
    if not description:
        flash("Description is required.")
        return redirect(
            url_for(
                "work_order.work_order_detail",
                work_order_id=work_order_id
            )
        )

    conn = get_connection()

    if get_work_order_by_id(conn, work_order_id, company_id=g.company_id) is None:
        conn.close()
        return "Work order not found", 404

    try:
        request_work_order_part(conn, work_order_id, session["user_id"], part_number, description,
                                float(quantity), status, note, company_id=g.company_id)
        flash("Part request added. Work order is waiting on parts.")
    except PermissionError:
        return "Forbidden", 403
    except ValueError as error:
        flash(str(error))
    except sqlite3.Error:
        flash("Part request could not be saved.")

    finally:
        conn.close()

    return redirect(
        url_for(
            "work_order.work_order_detail",
            work_order_id=work_order_id
        )
    )


@part_bp.route("/work-orders/<int:work_order_id>/parts/<int:part_id>/status", methods=["POST"])
@permission_required("work_orders.view", "parts.view", "parts.change_status")
@management_form
def update_work_order_part_status_route(work_order_id, part_id):

    status = request.form.get("status")

    if status not in ["needed", "ordered", "received", "installed"]:
        flash("Invalid part status.")
        return redirect(url_for("work_order.work_order_detail", work_order_id=work_order_id))

    conn = get_connection()

    part = get_work_order_part_by_id(conn, part_id, company_id=g.company_id)
    if part is None or part["work_order_id"] != work_order_id:
        conn.close()
        return "Part request not found", 404

    try:
        record_part_change(conn, work_order_id, part_id, session["user_id"], status, company_id=g.company_id)
        flash("Part status updated.")
    except PermissionError:
        return "Forbidden", 403
    except ValueError as error:
        flash(str(error))
    except sqlite3.Error:
        flash("Part status could not be saved.")
    finally:
        conn.close()
    return redirect(url_for("work_order.work_order_detail", work_order_id=work_order_id))


@part_bp.route("/manager/parts")
@permission_required("parts.view")
def manager_parts():

    conn = get_connection()

    parts = search_parts(conn, request.args.get("q", ""), company_id=g.company_id)

    conn.close()

    return render_template(
        "manager_parts.html",
        user=session,
        parts=parts
    )

@part_bp.route("/manager/part-requests")
@permission_required("parts.view", "work_orders.view", "machines.view")
def manager_part_request():

    conn = get_connection()
    part_request = get_open_part_requests(conn, company_id=g.company_id)
    conn.close()

    return render_template(
        "manager_part_requests.html",
        user=session,
        part_request=part_request
    )

@part_bp.route("/part-requests/<int:work_order_part_id>", methods=["GET", "POST"])
@permission_required("parts.view", "work_orders.view", "machines.view", "parts.edit")
@management_form
def manage_part_request(work_order_part_id):

    conn = get_connection()
    part = get_work_order_part_by_id(conn, work_order_part_id, company_id=g.company_id)

    if part is None:
        conn.close()
        return "Part request not found.", 404

    if part["work_order_status"] in ("repair_complete", "closed") or part["status"] == "installed":
        conn.close()
        return redirect(url_for("work_order.work_order_detail", work_order_id=part["work_order_id"]))

    catalog_parts = get_parts_for_machine(
        conn,
        part["machine_id"],
        company_id=g.company_id
    )

    linked_part = None

    if part["part_id"]:
        linked_part = get_part_by_id(
            conn,
            part["part_id"],
            company_id=g.company_id
        )

    if request.method == "POST":
        part_number = (request.form.get("part_number") or "").strip()
        description = (request.form.get("description") or "").strip()
        quantity = request.form.get("quantity", part["quantity"])
        status = request.form.get("status") or part["status"]
        if status != part["status"] and not has_permission("parts.change_status"):
            conn.close()
            return "Forbidden", 403
        note = (request.form.get("note") or "").strip()

        if not description:
            conn.close()
            flash("Description is required.")
            return redirect(url_for("part.manage_part_request", work_order_part_id=work_order_part_id))

        try:
            record_part_change(conn, part["work_order_id"], work_order_part_id, session["user_id"],
                               status, company_id=g.company_id,
                               details=(part_number, description, float(quantity), note))
            flash("Part request updated.")
        except PermissionError:
            return "Forbidden", 403
        except ValueError as error:
            flash(str(error))
        except sqlite3.Error:
            flash("Part request could not be saved.")
        finally:
            conn.close()

        return redirect(url_for("work_order.work_order_detail", work_order_id=part["work_order_id"]))

    conn.close()

    return render_template(
        "manage_part_request.html",
        user=session,
        part=part,
        catalog_parts=catalog_parts,
        next_status=NEXT_PART_STATUS.get(part["status"]),
        linked_part=linked_part
    )

@part_bp.route("/manager/parts/add", methods=["GET", "POST"])
@permission_required("parts.view", "parts.add", "parts.catalog_create", "machines.view")
@management_form
def add_catalog_part():

    conn = get_connection()

    try:
        work_order_part_id = request.values.get(
            "work_order_part_id",
            type=int
        )

        request_part = None
        originating_machine = None

        if work_order_part_id and not (has_permission("work_orders.view") and has_permission("parts.edit")):
            return "Forbidden", 403
        if work_order_part_id:
            request_part = get_work_order_part_by_id(
                conn,
                work_order_part_id,
                company_id=g.company_id
            )

            if request_part is None:
                return "Part request not found", 404
            originating_machine = get_machine_by_id(
                conn,
                request_part["machine_id"],
                company_id=g.company_id
            )

        machines = get_all_machines(conn, company_id=g.company_id)

        if request.method == "POST":
            part_number = (request.form.get("part_number") or "").strip()
            name = (request.form.get("name") or "").strip()
            description = (request.form.get("description") or "").strip()
            manufacturer = (request.form.get("manufacturer") or "").strip()
            unit_of_measure = (request.form.get("unit_of_measure") or "each").strip()
            default_cost = request.form.get("default_cost") or None
            machine_ids = [int(value) for value in request.form.getlist("machine_ids")]

            if not name:
                flash("Part name is required.")
                return redirect(url_for("part.add_catalog_part", work_order_part_id=work_order_part_id))

            if originating_machine:
                originating_machine_id = originating_machine["machine_id"]

                if originating_machine_id not in machine_ids:
                    machine_ids.append(originating_machine_id)

            available_ids = {machine["machine_id"] for machine in machines}
            if not set(machine_ids).issubset(available_ids):
                return "Machine not found", 404

            create_part(
                conn,
                part_number=part_number,
                name=name,
                description=description,
                manufacturer=manufacturer,
                unit_of_measure=unit_of_measure,
                default_cost=default_cost,
                machine_ids=machine_ids,
                user_id=session["user_id"],
                company_id=g.company_id
            )

            flash("Catalog part added.", "success")

            if work_order_part_id:
                return redirect(
                    url_for(
                        "part.manage_part_request",
                        work_order_part_id=work_order_part_id
                    )
                )

            return redirect(
                url_for("part.manager_parts")
            )

        return render_template(
            "add_catalog_part.html",
            user=session,
            work_order_part_id=work_order_part_id,
            request_part=request_part,
            originating_machine=originating_machine,
            machines=machines
        )

    except PermissionError:
        return "Forbidden", 403
    except ValueError as error:
        conn.rollback()
        flash(str(error), "error")

        return redirect(
            url_for(
                "part.add_catalog_part",
                work_order_part_id=work_order_part_id
            )
        )

    except sqlite3.Error:
        conn.rollback()
        flash("Could not add catalog part.", "error")

        return redirect(
            url_for(
                "part.add_catalog_part",
                work_order_part_id=work_order_part_id
            )
        )

    finally:
        conn.close()


@part_bp.route(
    "/part-request/<int:work_order_part_id>/link-catalog", methods=["POST"]
)
@permission_required("parts.view", "work_orders.view", "machines.view", "parts.edit")
@management_form
def link_catalog_part_route(work_order_part_id):

    catalog_part_id = request.form.get("catalog_part_id")

    if not catalog_part_id:
        flash("Select a catalog part.")
        return redirect(
            url_for(
                "part.manage_part_request",
                work_order_part_id=work_order_part_id
            )
        )

    conn = get_connection()

    try:
        record_catalog_link(conn, work_order_part_id, int(catalog_part_id), session["user_id"],
                            company_id=g.company_id)
        flash("Catalog part linked.")
    except PermissionError:
        return "Forbidden", 403
    except (LookupError, ValueError):
        return "Part not found", 404
    except sqlite3.Error:
        flash("Catalog part could not be linked.")

    finally:
        conn.close()

    return redirect(
        url_for(
            "part.manage_part_request",
            work_order_part_id=work_order_part_id
        )
    )

@part_bp.route("/manager/parts/<int:part_id>")
@permission_required("parts.view")
@management_form
def catalog_part_detail(part_id):

    conn = get_connection()

    try:
        catalog_part = get_catalog_part_by_id(conn, part_id, company_id=g.company_id)

        if catalog_part is None:
            return "Part not found.", 404

        compatible_machines = []
        if has_permission("machines.view"):
            compatible_machines = get_compatible_machines_for_part(conn, part_id, company_id=g.company_id)

        request_history = []
        if has_permission("machines.view") and has_permission("work_orders.view"):
            request_history = get_part_request_history(conn, part_id, company_id=g.company_id)

        return render_template(
            "catalog_part_detail.html",
            catalog_part=catalog_part,
            compatible_machines=compatible_machines,
            request_history=request_history
        )

    finally:
        conn.close()


@part_bp.route("/manager/parts/<int:part_id>/edit", methods=["GET", "POST"])
@permission_required("parts.view", "parts.edit", "machines.view")
@management_form
def edit_catalog_part(part_id):
    with closing(get_connection()) as conn:
        part = get_part_by_id(conn, part_id, company_id=g.company_id)
        if not part or not part["active"]:
            return "Part not found", 404
        machines = get_all_machines(conn, company_id=g.company_id)
        if request.method == "POST":
            try:
                ids = {int(value) for value in request.form.getlist("machine_ids")}
                if not ids.issubset({machine["machine_id"] for machine in machines}):
                    return "Machine not found", 404
                edit_part(conn, part_id, session["user_id"], request.form, ids, company_id=g.company_id)
                return redirect(url_for("part.catalog_part_detail", part_id=part_id))
            except LookupError:
                return "Part not found", 404
            except PermissionError:
                return "Forbidden", 403
            except ValueError as error:
                flash(str(error))
            except sqlite3.Error:
                flash("Could not update the catalog part.")
        links = get_compatible_machines_for_part(conn, part_id, company_id=g.company_id)
        return render_template("add_catalog_part.html", part=part, machines=machines,
                               selected=[row["machine_id"] for row in links], user=session)
