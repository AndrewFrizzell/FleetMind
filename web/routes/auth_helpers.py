import hmac
import secrets
from contextlib import closing
from functools import wraps

from flask import request, g, redirect, render_template, session, url_for

from fleetmind_db import get_connection
from logic_mods.company import get_company_user_permissions, require_member
from logic_mods.users import get_active_account


def account_required(view_func):
    @wraps(view_func)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("auth.login"))
        with closing(get_connection()) as conn:
            account = get_active_account(conn, session["user_id"])
        if account is None:
            session.clear()
            return redirect(url_for("auth.login"))
        # Refresh the legacy role as well as the account's active status.
        session.update(dict(account))
        return view_func(*args, **kwargs)

    return wrapper


def login_required(view_func):
    @wraps(view_func)
    @account_required
    def wrapper(*args, **kwargs):
        with closing(get_connection()) as conn:
            try:
                membership = require_member(conn, session.get("company_id"), session["user_id"])
            except ValueError:
                session.pop("company_id", None)
                return render_template("access_status.html"), 403
            permissions = get_company_user_permissions(
                conn, membership["company_user_id"], company_id=membership["company_id"]
            )
        g.permissions = frozenset(row["permission_key"] for row in permissions)
        g.membership = membership
        g.company_id = membership["company_id"]
        return view_func(*args, **kwargs)

    return wrapper


def has_permission(key):
    """Only the current request's validated membership can supply a grant."""
    return key in g.get("permissions", ())


def can_inspect(open_operator_id):
    if not has_permission("machines.view"):
        return False
    if open_operator_id is None:
        return has_permission("inspections.create")
    return open_operator_id == session["user_id"] and has_permission("inspections.edit_open")


def permission_required(*keys, any_of=()):
    """Require every named key plus at least one key from any_of, if supplied."""
    def decorate(view_func):
        @wraps(view_func)
        @login_required
        def wrapper(*args, **kwargs):
            if not keys and not any_of:
                return "Forbidden", 403
            if not all(has_permission(key) for key in keys):
                return "Forbidden", 403
            if any_of and not any(has_permission(key) for key in any_of):
                return "Forbidden", 403
            return view_func(*args, **kwargs)

        return wrapper

    return decorate


def management_form(view_func):
    """Protect management forms after the selected membership has been validated."""
    @wraps(view_func)
    def wrapper(*args, **kwargs):
        if "management_nonce" not in session:
            session["management_nonce"] = secrets.token_hex(32)
        context = f"{session['user_id']}:{g.company_id}"
        g.management_token = hmac.new(session["management_nonce"].encode(), context.encode(), "sha256").hexdigest()
        if request.method == "POST":
            token = request.form.get("csrf_token", "")
            if not token.isascii() or not secrets.compare_digest(token, g.management_token):
                return "Invalid form token. Reload the page and try again.", 400
        return view_func(*args, **kwargs)

    return wrapper
