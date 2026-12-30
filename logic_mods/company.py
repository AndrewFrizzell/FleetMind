from functools import wraps


def _guard_write(function, commit):
    """Keep validation and writes in one transaction, including nested fault creation."""
    @wraps(function)
    def guarded(conn, *args, company_id, **kwargs):
        own_transaction = not conn.in_transaction
        if own_transaction:
            conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute("SAVEPOINT company_operation")
            result = function(conn, *args, company_id=company_id, **kwargs)
            conn.execute("RELEASE company_operation")
            if own_transaction and commit:
                conn.commit()
            return result
        except Exception:
            if own_transaction:
                conn.rollback()
            elif conn.in_transaction:
                conn.execute("ROLLBACK TO company_operation")
                conn.execute("RELEASE company_operation")
            raise

    return guarded


def company_write(function):
    return _guard_write(function, commit=True)


def pending_company_write(function):
    # These part helpers have always left the commit to the caller.
    return _guard_write(function, commit=False)


# The selector only lists memberships for the authenticated account.
ELIGIBLE_MEMBERSHIP = """
    SELECT cu.company_user_id, cu.display_role, cu.membership_status,
           cu.active AS membership_active, c.company_id, c.name AS company_name,
           c.subscription_status, c.active AS company_active
    FROM CompanyUser cu
    JOIN Company c ON c.company_id = cu.company_id
    JOIN User u ON u.user_id = cu.user_id
    WHERE cu.user_id = ? AND u.active = 1
        AND cu.active = 1 AND cu.membership_status = 'approved'
        AND c.active = 1 AND c.subscription_status IN ('trial', 'active')
"""


def get_eligible_companies(conn, user_id):
    cur = conn.cursor()
    cur.execute(ELIGIBLE_MEMBERSHIP + " ORDER BY c.name, c.company_id", (user_id,))
    return cur.fetchall()


def get_company_admin_dashboard(conn, user_id, *, company_id):
    cur = conn.cursor()
    cur.execute(ELIGIBLE_MEMBERSHIP + " AND cu.company_id = ?", (user_id, company_id))
    return cur.fetchone()


def get_company_member_counts(conn, *, company_id):
    """Count approved members separately from outstanding applications."""
    cur = conn.cursor()
    cur.execute("""
        SELECT
            COUNT(CASE WHEN cu.membership_status = 'approved' THEN 1 END) AS total,
            COUNT(CASE WHEN cu.membership_status = 'approved'
                AND cu.active = 1 AND u.active = 1 THEN 1 END) AS active,
            COUNT(CASE WHEN cu.membership_status = 'approved'
                AND (cu.active != 1 OR u.active != 1) THEN 1 END) AS disabled,
            COUNT(CASE WHEN cu.membership_status = 'pending' THEN 1 END) AS pending
        FROM CompanyUser cu
        JOIN User u ON u.user_id = cu.user_id
        WHERE cu.company_id = ?
    """, (company_id,))
    return cur.fetchone()


def get_company_users(conn, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT 
            cu.company_user_id,
            cu.company_employee_id,
            cu.display_role,
            cu.membership_status,
            cu.active,
            u.active AS account_active,
            cu.user_id,
            u.name,
            u.email
        
        FROM CompanyUser cu

        JOIN User u 
            ON u.user_id = cu.user_id
        
        WHERE cu.company_id = ?

        ORDER BY u.name ASC
    """, (company_id,))

    return cur.fetchall()

def get_pending_company_users(conn, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT 
            cu.company_user_id,
            cu.company_employee_id,
            cu.display_role,
            cu.membership_status,
            u.user_id,
            u.name,
            u.email

        FROM CompanyUser cu

        JOIN User u 
            ON u.user_id = cu.user_id

        WHERE cu.company_id = ?
            AND cu.membership_status = 'pending'

        ORDER BY u.name ASC
    """, (company_id,))

    return cur.fetchall()

def get_company_user(conn, company_user_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT
            cu.company_user_id,
            cu.company_id,
            cu.user_id,
            cu.company_employee_id,
            cu.display_role,
            cu.membership_status,
            cu.active,
            cu.joined_at,
            u.active AS account_active,

            u.name,
            u.email

        FROM CompanyUser cu

        JOIN User u
            ON u.user_id = cu.user_id

        WHERE cu.company_id = ?
            AND cu.company_user_id = ?
    """, (company_id, company_user_id))

    return cur.fetchone()

def get_all_permissions(conn):
    cur = conn.cursor()

    cur.execute("""
        SELECT 
            permission_id,
            permission_key,
            name,
            description

        FROM Permission

        WHERE active = 1

        ORDER BY permission_key
    """)

    return cur.fetchall()

def get_company_user_permissions(conn, company_user_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT
            p.permission_id,
            p.permission_key,
            p.name,
            p.description

        FROM CompanyUserPermission cup

        JOIN Permission p 
            ON p.permission_id = cup.permission_id

        WHERE company_user_id IN (
            SELECT company_user_id FROM CompanyUser WHERE company_id = ?
        )
            AND cup.company_user_id = ?
            AND p.active = 1

        ORDER BY p.permission_key
    """, (company_id, company_user_id))

    return cur.fetchall()

def require_member(conn, company_id, user_id):
    """Check new assignments and actions without filtering historical joins."""
    membership = get_company_admin_dashboard(conn, user_id, company_id=company_id)
    if membership is None:
        raise ValueError("Active, approved company membership required.")
    return membership


def require_machine(conn, company_id, machine_id):
    cur = conn.cursor()
    cur.execute("""
        SELECT 1 FROM Machine WHERE company_id = ? AND machine_id = ?
    """, (company_id, machine_id))
    if cur.fetchone() is None:
        raise ValueError("Machine not found.")


def require_job(conn, company_id, job_id):
    cur = conn.cursor()
    cur.execute("""
        SELECT 1 FROM Job WHERE company_id = ? AND job_id = ?
    """, (company_id, job_id))
    if cur.fetchone() is None:
        raise ValueError("Job not found.")


def require_work_order(conn, company_id, work_order_id):
    cur = conn.cursor()
    cur.execute("""
        SELECT 1 FROM WorkOrder wo
        JOIN Machine m ON wo.machine_id = m.machine_id
        WHERE m.company_id = ? AND wo.work_order_id = ?
    """, (company_id, work_order_id))
    if cur.fetchone() is None:
        raise ValueError("Work order not found.")


ADMIN_KEYS = {"users.manage", "roles.manage", "company.settings"}
OWNER_DELEGATED_KEYS = ADMIN_KEYS | {"inspections.resolve_abandoned"}


def get_company_owner(conn, *, company_id):
    cur = conn.cursor()
    cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='CompanyOwner'")
    if not cur.fetchone():
        return None
    cur.execute("""
        SELECT user_id FROM CompanyOwner WHERE company_id = ?
    """, (company_id,))
    row = cur.fetchone()
    if not row:
        return None
    owner = get_company_admin_dashboard(conn, row[0], company_id=company_id)
    if owner:
        grants = get_company_user_permissions(conn, owner["company_user_id"], company_id=company_id)
        if ADMIN_KEYS.issubset({grant["permission_key"] for grant in grants}):
            return row[0]
    return None


def get_company_roles(conn, *, company_id):
    cur = conn.cursor()
    cur.execute("""
        SELECT DISTINCT display_role FROM CompanyUser
        WHERE company_id = ? AND trim(display_role) != ''
        ORDER BY display_role COLLATE NOCASE
    """, (company_id,))
    return [row[0] for row in cur.fetchall()]


def member_editor(conn, company_user_id, actor_id, *, company_id):
    actor = require_member(conn, company_id, actor_id)
    grants = get_company_user_permissions(conn, actor["company_user_id"], company_id=company_id)
    keys = {row["permission_key"] for row in grants}
    if "users.manage" not in keys:
        raise PermissionError
    target = get_company_user(conn, company_user_id, company_id=company_id)
    if not target:
        raise LookupError

    owner = get_company_owner(conn, company_id=company_id)
    current = get_company_user_permissions(conn, company_user_id, company_id=company_id)
    assigned = {row["permission_key"] for row in current}
    protected = target["user_id"] in (owner, actor_id)
    can_manage = bool(owner and not protected and target["account_active"] == 1 and (
        actor_id == owner or (not assigned.intersection(OWNER_DELEGATED_KEYS) and assigned <= keys)
    ))
    approved = target["membership_status"] == "approved"
    actions = set()
    if can_manage and approved:
        actions.update(("profile", "disable" if target["active"] else "enable"))
        if "roles.manage" in keys:
            actions.add("permissions")
    if can_manage and target["membership_status"] == "pending" and target["active"]:
        actions.add("reject")
        if not assigned:
            actions.add("approve")

    revision = None
    if "permissions" in actions:
        cur = conn.cursor()
        cur.execute("""
            SELECT COALESCE(MAX(change_id), 0) FROM PermissionChange
            WHERE company_id = ? AND target_user_id = ?
        """, (company_id, target["user_id"]))
        revision = cur.fetchone()[0]
    permissions = get_all_permissions(conn)
    allowed = {row["permission_id"] for row in permissions
               if actor_id == owner or row["permission_key"] in keys - OWNER_DELEGATED_KEYS}
    return dict(target=target, owner=owner, actions=actions, permissions=permissions, revision=revision,
                allowed=allowed, assigned={row["permission_id"] for row in current},
                edit_role="roles.manage" in keys)


def _save_permissions(conn, company_id, actor_id, editor, permission_ids):
    if not permission_ids <= editor["allowed"]:
        raise PermissionError
    target = editor["target"]
    cur = conn.cursor()
    for permission in editor["permissions"]:
        pid = permission["permission_id"]
        if (pid in permission_ids) == (pid in editor["assigned"]):
            continue
        params = (pid, company_id, target["company_user_id"])
        if pid in permission_ids:
            action = "grant"
            cur.execute("""
                INSERT INTO CompanyUserPermission (company_user_id, permission_id)
                SELECT company_user_id, ? FROM CompanyUser
                WHERE company_id = ? AND company_user_id = ?
            """, params)
        else:
            action = "revoke"
            cur.execute("""
                DELETE FROM CompanyUserPermission WHERE permission_id = ?
                AND company_user_id IN (
                    SELECT company_user_id FROM CompanyUser WHERE company_id = ? AND company_user_id = ?
                )
            """, params)
        cur.execute("""
            INSERT INTO PermissionChange
                (company_id, actor_user_id, target_user_id, permission_key, action)
            VALUES (?, ?, ?, ?, ?)
        """, (company_id, actor_id, target["user_id"], permission["permission_key"], action))


@company_write
def manage_company_user(conn, company_user_id, actor_id, action, *, company_id,
                        employee_id="", display_role=None, permission_ids=(), revision=None):
    # Recheck authority under the same write lock as the change and its audit entries.
    editor = member_editor(conn, company_user_id, actor_id, company_id=company_id)
    if action not in editor["actions"]:
        raise PermissionError
    cur = conn.cursor()
    if action == "permissions":
        if revision != editor["revision"]:
            raise ValueError("Permissions changed. Reopen the membership and review the current grants.")
        _save_permissions(conn, company_id, actor_id, editor, set(permission_ids))
    elif action == "profile":
        if display_role is not None and not editor["edit_role"]:
            raise PermissionError
        employee_id = employee_id.strip() or None
        role = editor["target"]["display_role"] if display_role is None else display_role.strip() or None
        if any(value and (len(value) > 100 or not value.isprintable()) for value in (employee_id, role)):
            raise ValueError("Use up to 100 printable characters for each field.")
        cur.execute("""
            SELECT 1 FROM CompanyUser
            WHERE company_id = ? AND company_employee_id = ? AND company_user_id != ?
        """, (company_id, employee_id, company_user_id))
        if cur.fetchone():
            raise ValueError("That employee ID is already in use in this company.")
        cur.execute("""
            UPDATE CompanyUser SET company_employee_id = ?, display_role = ?
            WHERE company_id = ? AND company_user_id = ?
        """, (employee_id, role, company_id, company_user_id))
    else:
        status, active = {
            "approve": ("approved", 1), "reject": ("rejected", 0),
            "enable": ("approved", 1), "disable": ("approved", 0)
        }[action]
        cur.execute("""
            UPDATE CompanyUser SET membership_status = ?, active = ?
            WHERE company_id = ? AND company_user_id = ?
        """, (status, active, company_id, company_user_id))


def require_permissions(conn, user_id, *keys, company_id):
    member = require_member(conn, company_id, user_id)
    grants = get_company_user_permissions(conn, member["company_user_id"], company_id=company_id)
    if not set(keys).issubset({row["permission_key"] for row in grants}):
        raise PermissionError
