import secrets
from contextlib import closing

from flask import abort, Blueprint, render_template, request, redirect, url_for, session, flash
from werkzeug.exceptions import TooManyRequests
from werkzeug.security import check_password_hash

from fleetmind_db import get_connection
from logic_mods.company import get_eligible_companies
from logic_mods.onboarding import pending_requests, register_account, request_membership, retry_after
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


def onboarding_form(purpose, user_id=None):
    key = purpose + "_csrf"
    if request.method == "GET":
        if key not in session:
            session[key] = secrets.token_urlsafe(32)
        return session[key]

    token = request.form.get("csrf_token", "")
    if not token or not token.isascii() or not secrets.compare_digest(token, session.get(key, "")):
        abort(400, description="Invalid form token. Reload the form and try again.")
    wait = retry_after(request.remote_addr or "unknown", user_id)
    if wait:
        raise TooManyRequests(retry_after=wait)
    return token


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    token = onboarding_form("register")
    if request.method == "POST":
        try:
            with closing(get_connection()) as conn:
                register_account(
                    conn, request.form.get("name", ""), request.form.get("email", ""),
                    request.form.get("password", ""), request.form.get("confirm_password", "")
                )
        except ValueError as error:
            flash(str(error))
        else:
            session.pop("register_csrf")
            flash("If the email was available, your account is ready. Sign in to continue.")
            return redirect(url_for("auth.login"))
    return render_template("register.html", csrf_token=token)


@auth_bp.route("/join-company", methods=["GET", "POST"])
@account_required
def join_company():
    user_id = session["user_id"]
    token = onboarding_form("join", user_id)
    with closing(get_connection()) as conn:
        if request.method == "POST":
            if request_membership(conn, user_id, request.form.get("access_code", "")):
                session.pop("join_csrf")
                return redirect(url_for("auth.join_company"))
            flash("Unable to submit a new request. Check the code or contact your administrator.")
        pending = pending_requests(conn, user_id)
    return render_template("join_company.html", csrf_token=token, pending=pending)


@auth_bp.route("/select-company", methods=["GET", "POST"])
@account_required
def select_company():
    with closing(get_connection()) as conn:
        companies = get_eligible_companies(conn, session["user_id"])
        pending = pending_requests(conn, session["user_id"]) if not companies else 0

    eligible_ids = {company["company_id"] for company in companies}
    if session.get("company_id") not in eligible_ids:
        session.pop("company_id", None)
    if request.method == "POST":
        selected = request.form.get("company_id", type=int)
        if selected not in eligible_ids:
            return render_template("access_status.html", pending=pending), 403
        session["company_id"] = selected
        return redirect(url_for("dashboard.dashboard"))

    if not companies:
        return render_template("access_status.html", pending=pending)
    if len(companies) == 1:
        session["company_id"] = companies[0]["company_id"]
        return redirect(url_for("dashboard.dashboard"))
    return render_template("select_company.html", companies=companies)


@auth_bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("auth.login"))
