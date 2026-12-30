"""Install jobs.edit and record the approved initial demo owner grant."""

from migrate_abandoned_inspections import grant_verified_owner, rebuild_audit
from migrate_company_ownership import verify_database
from migrate_permissions import install_definitions


def install_owner_grant(conn):
    """Run inside the caller's verified deployment transaction."""
    if not conn.in_transaction or not conn.execute("PRAGMA foreign_keys").fetchone()[0]:
        raise ValueError("An explicit transaction with foreign keys enabled is required.")
    verify_database(conn)
    schema = conn.execute("SELECT sql FROM sqlite_master WHERE name='PermissionChange'").fetchone()[0]
    if "migrate_jobs_edit.py" not in schema:
        columns = [row[1] for row in conn.execute("PRAGMA table_info(PermissionChange)")]
        fields = "change_id, company_id, actor_user_id, target_user_id, permission_key, action, changed_at, migration_source"
        rebuild_audit(conn, columns, fields)
    # The general permission migration may already have installed the definition.
    # grant_verified_owner still rejects disabled definitions and existing grants.
    install_definitions(conn, only="jobs.edit")
    grant_verified_owner(conn, "jobs.edit", "migrate_jobs_edit.py")
    verify_database(conn)
