import hmac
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
from routes.auth_helpers import can_inspect, has_permission, permission_required

from logic_mods.inspections import (
    can_resolve_inspection,
    get_inspection_resolution,
    resolve_abandoned_inspection,
    get_all_inspections,
    get_inspections_by_user,
    get_open_inspection_for_machine,
    latest_inspection_id,
    submit_inspection,
    get_inspection_by_id,
    get_inspection_items
)

from logic_mods.machines import (
    get_machine_by_id,
    get_machine_checklist
)

from logic_mods.jobs import (
    get_active_jobs
)

inspection_bp = Blueprint("inspection", __name__)


@inspection_bp.route("/machines/<int:machine_id>/inspect", methods=["GET", "POST"])
@permission_required("machines.view", any_of=("inspections.create", "inspections.edit_open"))
def new_inspection(machine_id):
    with closing(get_connection()) as conn:
        machine = get_machine_by_id(conn, machine_id, company_id=g.company_id)
        if machine is None:
            return "Machine not found", 404
        if machine["open_operator_id"] is None and (not machine["active"] or machine["status"] != "active"):
            return "Machine is not active", 409
        if not can_inspect(machine["open_operator_id"]):
            return "Forbidden", 403

        if request.method == "POST":
            try:
                submit_inspection(conn, machine_id, session["user_id"], request.form, company_id=g.company_id)
            except PermissionError:
                return "Forbidden", 403
            except LookupError:
                return "Job not found", 404
            except ValueError as error:
                flash(str(error))
            except sqlite3.Error:
                flash("Inspection could not be saved. No changes were made. Reload and try again.")
            else:
                flash("Inspection saved.")
                return redirect(url_for("machine.machine_profile", machine_id=machine_id))
            return redirect(url_for("inspection.new_inspection", machine_id=machine_id))

        existing = get_open_inspection_for_machine(conn, machine_id, company_id=g.company_id)
        if existing and not can_inspect(existing["operator_id"]):
            return "Forbidden", 403
        saved = {}
        if existing:
            rows = get_inspection_items(conn, existing["inspection_id"], company_id=g.company_id)
            saved = {row["item_name"]: row for row in rows}
        return render_template(
            "inspection_form.html",
            user=session,
            machine=machine,
            checklist_items=get_machine_checklist(conn, machine_id, company_id=g.company_id),
            existing_inspection=existing,
            saved=saved,
            last_inspection_id=latest_inspection_id(conn, machine_id, company_id=g.company_id),
            jobs=get_active_jobs(conn, company_id=g.company_id) if has_permission("jobs.view") else []
        )


@inspection_bp.route("/inspections")
@permission_required(any_of=("inspections.view_own", "inspections.view_all"))
def inspections():
    conn = get_connection()

    if not has_permission("inspections.view_all"):
        inspections = get_inspections_by_user(conn, session["user_id"], company_id=g.company_id)
    else:
        inspections = get_all_inspections(conn, company_id=g.company_id)

    conn.close()

    return render_template(
        "inspections.html",
        user=session,
        inspections=inspections
    )

@inspection_bp.route("/inspections/<int:inspection_id>")
@permission_required(any_of=("inspections.view_own", "inspections.view_all"))
def inspection_detail(inspection_id):

    conn = get_connection()

    inspection = get_inspection_by_id(
        conn,
        inspection_id,
        company_id=g.company_id
    )

    if inspection is None:
        conn.close()
        return "Inspection not found", 404

    if not has_permission("inspections.view_all") and inspection["operator_id"] != session["user_id"]:
        conn.close()
        return "Forbidden", 403

    inspection_items = get_inspection_items(
        conn,
        inspection_id,
        company_id=g.company_id
    )

    resolution = None
    token = None
    if has_permission("inspections.view_all"):
        if inspection["status"] == "abandoned":
            resolution = get_inspection_resolution(conn, inspection_id, company_id=g.company_id)
        elif has_permission("inspections.resolve_abandoned") and can_resolve_inspection(
            conn, inspection, company_id=g.company_id
        ):
            token = _resolution_token(inspection_id)
    conn.close()

    return render_template(
        "inspection_detail.html",
        user=session,
        inspection=inspection,
        inspection_items=inspection_items,
        resolution=resolution,
        csrf_token=token
    )


def _resolution_token(inspection_id):
    if "resolution_nonce" not in session:
        session["resolution_nonce"] = secrets.token_hex(32)
    context = f"{session['user_id']}:{g.company_id}:{inspection_id}"
    return hmac.new(session["resolution_nonce"].encode(), context.encode(), "sha256").hexdigest()


@inspection_bp.route("/inspections/<int:inspection_id>/resolve-abandoned", methods=["POST"])
@permission_required("inspections.view_all", "inspections.resolve_abandoned")
def resolve_abandoned(inspection_id):
    token = request.form.get("csrf_token", "")
    if not token.isascii() or not secrets.compare_digest(token, _resolution_token(inspection_id)):
        return "Invalid form token. Reload the inspection.", 400
    with closing(get_connection()) as conn:
        try:
            resolve_abandoned_inspection(
                conn, inspection_id, session["user_id"], request.form.get("reason"), company_id=g.company_id
            )
        except LookupError:
            return "Inspection not found", 404
        except PermissionError:
            return "Forbidden", 403
        except ValueError as error:
            flash(str(error))
        else:
            flash("Inspection marked abandoned. A new inspection is required.")
    return redirect(url_for("inspection.inspection_detail", inspection_id=inspection_id))
