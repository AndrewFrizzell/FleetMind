def get_company_admin_dashboard(conn, user_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT
            cu.company_user_id,
            cu.display_role,
            cu.membership_status,
            cu.active AS membership_active,

            c.company_id,
            c.name AS company_name,
            c.subscription_status,
            c.active AS company_active

        FROM CompanyUser cu

        JOIN Company c 
            ON c.company_id = cu.company_id

        WHERE cu.user_id = ?
    """, (user_id,))

    return cur.fetchall()

def get_company_users(conn, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT 
            cu.company_user_id,
            cu.company_employee_id,
            cu.display_role,
            cu.memebership_status,
            cu.active,
            cu.user_id,
            cu.name,
            cu.email
        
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
            cu.memebership_status,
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

def get_company_user(conn, company_user_id):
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

        WHERE cu.company_user_id = ?
    """, (company_user_id,))

    return cur.fetchone()

def approve_company_user(conn, company_user_id):
    cur = conn.cursor()

    cur.execute("""
        UPDATE CompanyUser

        SET membership_status = 'approved',
            active = 1

        WHERE company_user_id = ?
    """, (company_user_id,))

    conn.commit()

    return cur.rowcount > 0

def reject_company_user(conn, company_user_id):
    cur = conn.cursor()

    cur.execute("""
        UPDATE CompanyUser

        SET membership_status = 'rejected',
            acive = 0

        WHERE company_user_id = ?
    """, (company_user_id,))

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

def get_company_user_permissions(conn, company_user_id):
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

        WHERE cup.company_user_id = ?
            AND p.active = 1

        ORDER BY p.permission_key
    """, (company_user_id,))

    return cur.fetchall()

def save_company_user_permissions(conn, company_user_id, permission_ids):
    cur = conn.cursor()

    cur.execute("""
        DELETE FROM CompanyUserPermission
        WHERE company_user_id = ?
    """, (company_user_id,))

    for permission_id in permission_ids:
        cur.execute("""
            INSERT INTO CompanyUserPermission(
                company_user_id,
                permission_id
            )

            VALUES (?, ?)
        """, (company_user_id, permission_id))

    conn.commit()

    return True