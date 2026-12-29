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


def get_company_users(conn, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT 
            cu.company_user_id,
            cu.company_employee_id,
            cu.display_role,
            cu.membership_status,
            cu.active,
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

            u.name,
            u.email

        FROM CompanyUser cu

        JOIN User u
            ON u.user_id = cu.user_id

        WHERE cu.company_id = ?
            AND cu.company_user_id = ?
    """, (company_id, company_user_id))

    return cur.fetchone()

def approve_company_user(conn, company_user_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        UPDATE CompanyUser

        SET membership_status = 'approved',
            active = 1

        WHERE company_id = ?
            AND company_user_id = ?
    """, (company_id, company_user_id))

    conn.commit()

    return cur.rowcount > 0

def reject_company_user(conn, company_user_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        UPDATE CompanyUser

        SET membership_status = 'rejected',
            active = 0

        WHERE company_id = ?
            AND company_user_id = ?
    """, (company_id, company_user_id))

    conn.commit()

    return cur.rowcount > 0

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

@company_write
def save_company_user_permissions(conn, company_user_id, permission_ids, *, company_id):
    if get_company_user(conn, company_user_id, company_id=company_id) is None:
        raise ValueError("Company user not found.")
    cur = conn.cursor()
    permission_ids = list(permission_ids)
    for permission_id in permission_ids:
        cur.execute("SELECT 1 FROM Permission WHERE active = 1 AND permission_id = ?", (permission_id,))
        if cur.fetchone() is None:
            raise ValueError("Permission not found.")

    cur.execute("""
        DELETE FROM CompanyUserPermission
        WHERE company_user_id IN (
            SELECT company_user_id FROM CompanyUser WHERE company_id = ?
        )
            AND company_user_id = ?
    """, (company_id, company_user_id))

    for permission_id in permission_ids:
        cur.execute("""
            INSERT INTO CompanyUserPermission(
                company_user_id,
                permission_id
            )

            SELECT company_user_id, ?
            FROM CompanyUser
            WHERE company_id = ? AND company_user_id = ?
        """, (permission_id, company_id, company_user_id))


    return True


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
