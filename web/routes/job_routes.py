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

from logic_mods.jobs import (
    get_job_by_id,
    get_machines_for_job,
    move_machines,
    edit_job,
    set_job_active,
    get_company_jobs,
    get_job_leads,
    create_job,
    get_machines_available_for_job,
    get_open_work_orders_for_job,
    get_recent_inspections_for_job,
    get_job_events,
    add_job_event
)

job_bp = Blueprint("job", __name__)

@job_bp.route("/jobs/<int:job_id>")
@permission_required("jobs.view")
@management_form
def job_detail(job_id):

    conn = get_connection()

    job = get_job_by_id(conn, job_id, company_id=g.company_id)

    if job is None:
        conn.close()
        return "Job not found", 404

    leads = get_job_leads(conn, company_id=g.company_id) if has_permission("jobs.edit") else []
    open_work_orders = []
    if has_permission("work_orders.view"):
        open_work_orders = get_open_work_orders_for_job(conn, job_id, company_id=g.company_id)
    recent_inspections = []
    if has_permission("inspections.view_all"):
        recent_inspections = get_recent_inspections_for_job(conn, job_id, company_id=g.company_id)
    job_events = get_job_events(conn, job_id, company_id=g.company_id)
    machines = []
    if has_permission("machines.view"):
        machines = get_machines_for_job(conn, job_id, company_id=g.company_id)
    unassigned_machines = []
    if has_permission("jobs.assign_machines") and has_permission("machines.view"):
        unassigned_machines = get_machines_available_for_job(conn, job_id, company_id=g.company_id)

    conn.close()

    return render_template (
        "job_detail.html",
        user=session,
        job=job,
        leads=leads,
        machines=machines,
        unassigned_machines=unassigned_machines,
        open_work_orders=open_work_orders,
        recent_inspections=recent_inspections,
        job_events=job_events
    )


@job_bp.route("/foreman/jobs/add", methods=["GET", "POST"])
@permission_required("jobs.view", "jobs.create", "jobs.assign_machines")
@management_form
def foreman_add_job():

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        location = request.form.get("location", "").strip()

        if not name:
            flash("Job name is required.")
            return redirect(url_for("job.foreman_add_job"))

        with closing(get_connection()) as conn:
            try:
                job_id = create_job(conn, name, location, session["user_id"], company_id=g.company_id)
            except (ValueError, PermissionError):
                return "Forbidden", 403

        flash("Job created.")
        return redirect(url_for("job.job_detail", job_id=job_id))

    return render_template(
        "add_job.html",
        user=session
    )


@job_bp.route("/jobs")
@permission_required("jobs.view", "jobs.edit")
def jobs():
    with closing(get_connection()) as conn:
        return render_template("jobs.html", jobs=get_company_jobs(conn, company_id=g.company_id))


@job_bp.route("/jobs/<int:job_id>/edit", methods=["POST"])
@permission_required("jobs.view", "jobs.edit")
@management_form
def edit_job_route(job_id):
    return _update_job(job_id, "edit")


@job_bp.route("/jobs/<int:job_id>/active", methods=["POST"])
@permission_required("jobs.view", "jobs.edit")
@management_form
def job_active(job_id):
    if request.form.get("active") not in ("0", "1"):
        return "Invalid activation request", 400
    return _update_job(job_id, "active")


@job_bp.route("/jobs/<int:job_id>/assign-machine", methods=["POST"])
@permission_required("jobs.view", "machines.view", "jobs.assign_machines")
@management_form
def assign_machine_to_job_route(job_id):
    return _update_job(job_id, "assign")


@job_bp.route("/jobs/<int:job_id>/remove-machine", methods=["POST"])
@permission_required("jobs.view", "machines.view", "jobs.assign_machines")
@management_form
def remove_machine_from_job_route(job_id):
    return _update_job(job_id, "remove")


def _update_job(job_id, action):
    user_id = session["user_id"]
    with closing(get_connection()) as conn:
        try:
            if action == "edit":
                edit_job(conn, job_id, user_id, request.form.get("name", ""), request.form.get("location", ""),
                         request.form.get("foreman_id"), company_id=g.company_id)
            elif action == "active":
                set_job_active(conn, job_id, user_id, request.form["active"] == "1", company_id=g.company_id)
            else:
                remove = action == "remove"
                ids = [request.form.get("machine_id")] if remove else request.form.getlist("machine_ids")
                move_machines(conn, ids, job_id, user_id, remove=remove, company_id=g.company_id)
        except LookupError:
            return "Job or machine not found", 404
        except PermissionError:
            return "Forbidden", 403
        except ValueError as error:
            flash(str(error))
        except sqlite3.Error:
            flash("Job update could not be saved.")
        else:
            flash("Job updated.")
    return redirect(url_for("job.job_detail", job_id=job_id))


@job_bp.route("/jobs/<int:job_id>/comments/add", methods=["POST"])
@permission_required("jobs.view", "jobs.comment")
@management_form
def add_job_comment_route(job_id):

    comment = request.form.get("comment", "").strip()

    if not comment:
        flash("Comment cannot be empty.")
        return redirect(url_for("job.job_detail", job_id=job_id))

    with closing(get_connection()) as conn:
        if get_job_by_id(conn, job_id, company_id=g.company_id) is None:
            return "Job not found", 404
        try:
            add_job_event(conn, job_id, "foreman_comment", comment, session["user_id"], company_id=g.company_id)
        except (ValueError, PermissionError):
            return "Forbidden", 403
        except sqlite3.Error:
            flash("Comment could not be saved.")
        else:
            flash("Comment added.")
    return redirect(url_for("job.job_detail", job_id=job_id))
