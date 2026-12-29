import hmac
import secrets
from contextlib import closing

from flask import Blueprint, abort, flash, g, redirect, render_template, request, session, url_for

from fleetmind_db import get_connection
from logic_mods.company import (
    get_company_member_counts, get_company_owner, get_company_roles, get_company_users,
    manage_company_user, member_editor
)
from routes.auth_helpers import has_permission, permission_required

company_admin_bp = Blueprint("company_admin", __name__, url_prefix="/company-admin")


@company_admin_bp.route("/")
@permission_required("company.settings")
def dashboard():
    counts = None
    if has_permission("users.manage"):
        with closing(get_connection()) as conn:
            counts = get_company_member_counts(conn, company_id=g.company_id)

    return render_template(
        "company_admin/dashboard.html",
        company_user=g.membership,
        member_counts=counts
    )


@company_admin_bp.route("/users")
@permission_required("users.manage")
def users():
    with closing(get_connection()) as conn:
        users = get_company_users(conn, company_id=g.company_id)
        owner = get_company_owner(conn, company_id=g.company_id)
    return render_template("company_admin/users.html", company_user=g.membership, users=users, owner=owner)


def _admin_token(company_user_id):
    if "admin_nonce" not in session:
        session["admin_nonce"] = secrets.token_hex(32)
    context = f"{session['user_id']}:{g.company_id}:{company_user_id}"
    return hmac.new(session["admin_nonce"].encode(), context.encode(), "sha256").hexdigest()


@company_admin_bp.route("/users/<int:company_user_id>", methods=["GET", "POST"])
@permission_required("users.manage")
def member(company_user_id):
    token = _admin_token(company_user_id)
    with closing(get_connection()) as conn:
        try:
            if request.method == "POST":
                submitted = request.form.get("csrf_token", "")
                if not submitted.isascii() or not secrets.compare_digest(token, submitted):
                    abort(400)
                action = request.form.get("action")
                ids = request.form.getlist("permission_ids")
                if any(not value.isascii() or not value.isdigit() or len(value) > 18 for value in ids):
                    abort(400)
                revision = request.form.get("revision", type=int)
                if action == "permissions" and revision is None:
                    abort(400)
                manage_company_user(
                    conn, company_user_id, session["user_id"], action, company_id=g.company_id,
                    employee_id=request.form.get("company_employee_id", ""),
                    display_role=request.form.get("display_role"),
                    permission_ids=[int(value) for value in ids], revision=revision
                )
                flash("Company membership updated.")
                return redirect(url_for("company_admin.member", company_user_id=company_user_id))
            editor = member_editor(conn, company_user_id, session["user_id"], company_id=g.company_id)
            roles = get_company_roles(conn, company_id=g.company_id)
        except LookupError:
            abort(404)
        except PermissionError:
            abort(403)
        except ValueError as error:
            flash(str(error))
            return redirect(url_for("company_admin.users"))

    groups = {}
    for permission in editor["permissions"]:
        feature = permission["permission_key"].split(".")[0]
        if feature in ("company", "users", "roles"):
            feature = "administration"
        groups.setdefault(feature.replace("_", " ").title(), []).append(permission)
    return render_template("company_admin/member.html", csrf_token=token, roles=roles,
                           groups=groups, **editor)
