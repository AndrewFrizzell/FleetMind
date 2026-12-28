from flask import (
    Blueprint,
    flash,
    redirect,
    render_template,
    session,
    url_for
)

from fleetmind_db import get_connection

from logic_mods.company import(
    get_company_admin_dashboard,
    get_company_users
)

company_admin_bp = Blueprint(
    "company_admin",
    __name__,
    url_prefix="/company-admin"
)

@company_admin_bp.route("/")
def dashboard():
    if "user_id" not in session:
        return redirect(url_for("auth.login"))

    conn = get_connection()

    company_user = get_company_admin_dashboard(
        conn,
        session["user_id"]
    )

    conn.close()

    if company_user is None:
        flash("You are not connected to a company.")
        return redirect(url_for("dashboard.dashboard"))

    return render_template(
        "company_admin/dashboard.html",
        company_user=company_user
    )

@company_admin_bp.route("/users")
def users():
    if "user_id" not in session:
        return redirect(url_for("auth.login"))

    conn = get_connection()

    company_user = get_company_admin_dashboard(
        conn,
        session["user_id"]
    )

    if company_user is None:
        conn.close()

        flash("You are not connected to a company.")

        return redirect(
            url_for("dashboard.dashboard")
        )

    users = get_company_users(
        conn,
        company_user["company_id"]
    )

    conn.close()

    return render_template(
        "company_admin/users.html",
        company_user=company_user,
        users=users
    )