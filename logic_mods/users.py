from logic_mods.company import (
    company_write,
    require_member
)

#user checks in
@company_write
def check_in(conn, user_id, note="", *, company_id):
    require_member(conn, company_id, user_id)
    cur = conn.cursor()

    # Prevent double check-in (already checked in with no checkout)
    cur.execute("""
        SELECT shift_id FROM UserShift
        WHERE company_id = ?
            AND user_id = ? AND check_out_at IS NULL
        LIMIT 1
    """, (company_id, user_id))
    if cur.fetchone():
        return False  # already checked in

    cur.execute("""
        INSERT INTO UserShift (company_id, user_id, note)
        VALUES (?, ?, ?)
    """, (company_id, user_id, note))

    return True

#user checks out
@company_write
def check_out(conn, user_id, note="", *, company_id):
    require_member(conn, company_id, user_id)
    cur = conn.cursor()

    # Find the open shift
    cur.execute("""
        SELECT shift_id FROM UserShift
        WHERE company_id = ?
            AND user_id = ? AND check_out_at IS NULL
        ORDER BY check_in_at DESC
        LIMIT 1
    """, (company_id, user_id))
    row = cur.fetchone()
    if not row:
        return False  # not checked in

    shift_id = row[0]

    cur.execute("""
        UPDATE UserShift
        SET check_out_at = datetime('now'),
            note = CASE
                WHEN ? != '' THEN COALESCE(note || ' | ', '') || ?
                ELSE note
            END
        WHERE company_id = ?
            AND shift_id = ?
    """, (note, note, company_id, shift_id))

    return True

#is user available 
def get_checked_in_users(conn, *, company_id):
    cur = conn.cursor()
    cur.execute("""
        SELECT u.user_id, u.name, u.role, s.check_in_at
        FROM UserShift s
        JOIN User u ON u.user_id = s.user_id
        WHERE s.company_id = ? AND u.user_id IN (
            SELECT cu.user_id FROM CompanyUser cu
            JOIN Company c ON c.company_id = cu.company_id
            WHERE cu.company_id = ? AND c.active = 1
                AND cu.active = 1 AND cu.membership_status = 'approved'
        )
            AND s.check_out_at IS NULL
            AND u.active = 1
        ORDER BY u.role, u.name
    """, (company_id, company_id))
    return cur.fetchall()

def get_eligible_employees(conn, permission_keys, *, company_id):
    """An employee must have all requested grants in this membership."""
    keys = tuple(set(permission_keys))
    if not keys:
        return []
    placeholders = ", ".join("?" for key in keys)
    cur = conn.cursor()
    cur.execute(f"""
        SELECT u.user_id, u.name, u.email, u.active
        FROM CompanyUser cu
        JOIN Company c ON c.company_id = cu.company_id
        JOIN User u ON u.user_id = cu.user_id
        JOIN CompanyUserPermission cup ON cup.company_user_id = cu.company_user_id
        JOIN Permission p ON p.permission_id = cup.permission_id
        WHERE cu.company_id = ? AND cu.active = 1 AND cu.membership_status = 'approved'
            AND c.active = 1 AND c.subscription_status IN ('trial', 'active')
            AND u.active = 1 AND p.active = 1 AND p.permission_key IN ({placeholders})
        GROUP BY u.user_id
        HAVING COUNT(DISTINCT p.permission_key) = ?
        ORDER BY u.name
    """, (company_id, *keys, len(keys)))
    return cur.fetchall()


def get_mechanics(conn, *, company_id):
    return get_eligible_employees(
        conn, ("work_orders.view", "work_orders.receive"), company_id=company_id
    )


def get_user_by_id(conn, user_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT
            user_id,
            name,
            role,
            email,
            active
        FROM User
        WHERE active = 1 AND user_id IN (
            SELECT cu.user_id FROM CompanyUser cu
            JOIN Company c ON c.company_id = cu.company_id
            WHERE cu.company_id = ? AND c.active = 1
                AND cu.active = 1 AND cu.membership_status = 'approved'
        )
            AND user_id = ?
    """, (company_id, user_id))

    return cur.fetchone()


# Account authentication is independent of any company membership.
def get_user_by_email(conn, email):
    cur = conn.cursor()
    cur.execute("""
        SELECT user_id, name, role, email, password_hash, active
        FROM User
        WHERE email = ?
    """, (email,))
    return cur.fetchone()


def get_active_account(conn, user_id):
    cur = conn.cursor()
    cur.execute("""
        SELECT user_id, name, role, email
        FROM User
        WHERE user_id = ? AND active = 1
    """, (user_id,))
    return cur.fetchone()
