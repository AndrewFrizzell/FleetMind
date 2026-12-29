from contextlib import closing
from functools import wraps

from flask import g, redirect, render_template, session, url_for

from fleetmind_db import get_connection
from logic_mods.company import require_member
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
        g.membership = membership
        g.company_id = membership["company_id"]
        return view_func(*args, **kwargs)

    return wrapper
