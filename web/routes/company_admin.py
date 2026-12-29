from contextlib import closing

from flask import Blueprint, g, render_template

from fleetmind_db import get_connection
from logic_mods.company import get_company_user_permissions, get_company_users
from routes.auth_helpers import login_required

company_admin_bp = Blueprint("company_admin", __name__, url_prefix="/company-admin")


def has_permission(conn, key):
    permissions = get_company_user_permissions(
        conn, g.membership["company_user_id"], company_id=g.company_id
    )
    return any(permission["permission_key"] == key for permission in permissions)


@company_admin_bp.route("/")
@login_required
def dashboard():
    with closing(get_connection()) as conn:
        if not has_permission(conn, "company.settings"):
            return "Forbidden", 403
    return render_template("company_admin/dashboard.html", company_user=g.membership)


@company_admin_bp.route("/users")
@login_required
def users():
    with closing(get_connection()) as conn:
        if not has_permission(conn, "users.manage"):
            return "Forbidden", 403
        users = get_company_users(conn, company_id=g.company_id)
    return render_template("company_admin/users.html", company_user=g.membership, users=users)
