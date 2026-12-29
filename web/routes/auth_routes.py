from contextlib import closing

from flask import Blueprint, render_template, request, redirect, url_for, session, flash
from werkzeug.security import check_password_hash

from fleetmind_db import get_connection
from logic_mods.company import get_eligible_companies
from logic_mods.users import get_user_by_email
from routes.auth_helpers import account_required

auth_bp = Blueprint("auth", __name__)


@auth_bp.route("/", methods=["GET"])
def home():
    if "user_id" not in session:
        return redirect(url_for("auth.login"))
    if "company_id" not in session:
        return redirect(url_for("auth.select_company"))
    return redirect(url_for("dashboard.dashboard"))


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        session.clear()
        with closing(get_connection()) as conn:
            user = get_user_by_email(conn, email)
            if not user or not user["active"] or not check_password_hash(user["password_hash"], password):
                flash("Invalid email or password.")
                return render_template("login.html")
            companies = get_eligible_companies(conn, user["user_id"])

        for key in ("user_id", "name", "role", "email"):
            session[key] = user[key]
        if len(companies) == 1:
            session["company_id"] = companies[0]["company_id"]
            return redirect(url_for("dashboard.dashboard"))
        return redirect(url_for("auth.select_company"))

    return render_template("login.html")


@auth_bp.route("/select-company", methods=["GET", "POST"])
@account_required
def select_company():
    with closing(get_connection()) as conn:
        companies = get_eligible_companies(conn, session["user_id"])

    eligible_ids = {company["company_id"] for company in companies}
    if session.get("company_id") not in eligible_ids:
        session.pop("company_id", None)
    if request.method == "POST":
        selected = request.form.get("company_id", type=int)
        if selected not in eligible_ids:
            return render_template("access_status.html"), 403
        session["company_id"] = selected
        return redirect(url_for("dashboard.dashboard"))

    if not companies:
        return render_template("access_status.html")
    if len(companies) == 1:
        session["company_id"] = companies[0]["company_id"]
        return redirect(url_for("dashboard.dashboard"))
    return render_template("select_company.html", companies=companies)


@auth_bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("auth.login"))
