import sqlite3

from werkzeug.security import generate_password_hash

from fleetmind_db import create_tables, get_connection


PERMISSIONS = [
    (
        "machines.view",
        "View machines",
        "View machines and machine profiles"
    ),
    (
        "machines.create",
        "Create machines",
        "Add new machines"
    ),
    (
        "machines.edit",
        "Edit machines",
        "Edit existing machine information"
    ),

    (
        "inspections.create",
        "Create inspections",
        "Start and complete inspections"
    ),
    (
        "inspections.view_all",
        "View all inspections",
        "View inspections completed by all users"
    ),
    (
        "inspections.edit_open",
        "Edit open inspections",
        "Update an inspection while it is still open"
    ),

    (
        "work_orders.view",
        "View work orders",
        "View work-order information"
    ),
    (
        "work_orders.comment",
        "Comment on work orders",
        "Add comments to work orders"
    ),
    (
        "work_orders.create",
        "Create work orders",
        "Create work orders manually"
    ),
    (
        "work_orders.assign",
        "Assign work orders",
        "Assign work orders to mechanics"
    ),
    (
        "work_orders.change_status",
        "Change work-order status",
        "Move work orders through the repair workflow"
    ),
    (
        "work_orders.close",
        "Close work orders",
        "Approve and close completed work orders"
    ),

    (
        "parts.view",
        "View parts",
        "View parts and inventory"
    ),
    (
        "parts.add",
        "Add parts",
        "Add parts to inventory or work orders"
    ),
    (
        "parts.edit",
        "Edit parts",
        "Edit part and inventory information"
    ),

    (
        "users.manage",
        "Manage users",
        "Approve, disable, and edit company users"
    ),
    (
        "roles.manage",
        "Manage roles",
        "Manage company role labels and presets"
    ),
    (
        "company.settings",
        "Manage company settings",
        "Edit company-level settings"
    ),
]


USERS = [
    {
        "name": "Company Admin",
        "email": "admin@fleetmind.test",
        "password": "password",
        "role": "equipment_manager",
        "employee_id": "ADMIN-001",
        "display_role": "Administrator",
        "all_permissions": True,
    },
    {
        "name": "Test Operator",
        "email": "operator@fleetmind.test",
        "password": "password",
        "role": "operator",
        "employee_id": "OP-001",
        "display_role": "Operator",
        "permissions": [
            "machines.view",
            "inspections.create",
            "inspections.edit_open",
            "work_orders.view",
        ],
    },
    {
        "name": "Test Mechanic",
        "email": "mechanic@fleetmind.test",
        "password": "password",
        "role": "mechanic",
        "employee_id": "MECH-001",
        "display_role": "Mechanic",
        "permissions": [
            "machines.view",
            "inspections.view_all",
            "work_orders.view",
            "work_orders.comment",
            "work_orders.change_status",
            "parts.view",
            "parts.add",
        ],
    },
    {
        "name": "Test Foreman",
        "email": "foreman@fleetmind.test",
        "password": "password",
        "role": "foreman",
        "employee_id": "FORE-001",
        "display_role": "Foreman",
        "permissions": [
            "machines.view",
            "inspections.view_all",
            "work_orders.view",
            "work_orders.comment",
            "work_orders.create",
        ],
    },
]


def seed_permissions(cursor):
    for permission_key, name, description in PERMISSIONS:
        cursor.execute(
            """
            INSERT OR IGNORE INTO Permission (
                permission_key,
                name,
                description,
                active
            )
            VALUES (?, ?, ?, 1)
            """,
            (
                permission_key,
                name,
                description,
            ),
        )


def seed_company(cursor):
    cursor.execute(
        """
        INSERT OR IGNORE INTO Company (
            name,
            access_code,
            active,
            subscription_status
        )
        VALUES (?, ?, 1, 'active')
        """,
        (
            "FleetMind Demo Company",
            "FLEETMIND-DEMO",
        ),
    )

    cursor.execute(
        """
        SELECT company_id
        FROM Company
        WHERE access_code = ? AND name = 'FleetMind Demo Company' AND active = 1
        """,
        ("FLEETMIND-DEMO",),
    )

    company = cursor.fetchone()

    if company is None:
        raise RuntimeError("Demo company could not be created.")

    return company["company_id"]


def seed_user(cursor, user_data, *, company_id):
    cursor.execute(
        """
        INSERT OR IGNORE INTO User (
            name,
            role,
            email,
            password_hash,
            active
        )
        VALUES (?, ?, ?, ?, 1)
        """,
        (
            user_data["name"],
            user_data["role"],
            user_data["email"],
            generate_password_hash(user_data["password"]),
        ),
    )

    if cursor.rowcount:
        return cursor.lastrowid

    # Never enroll an unrelated existing account just because its email matches.
    cursor.execute(
        """
        SELECT u.user_id
        FROM User u
        JOIN CompanyUser cu ON cu.user_id = u.user_id
        WHERE u.email = ? AND cu.company_id = ? AND cu.company_employee_id = ?
          AND cu.active = 1 AND cu.membership_status = 'approved' AND u.active = 1
        """,
        (user_data["email"], company_id, user_data["employee_id"]),
    )

    user = cursor.fetchone()

    if user is None:
        raise RuntimeError(
            f"User could not be created: {user_data['email']}"
        )

    return user["user_id"]


def seed_company_user(cursor, company_id, user_id, user_data):
    cursor.execute(
        """
        INSERT OR IGNORE INTO CompanyUser (
            company_id,
            user_id,
            company_employee_id,
            display_role,
            membership_status,
            active
        )
        VALUES (?, ?, ?, ?, 'approved', 1)
        """,
        (
            company_id,
            user_id,
            user_data["employee_id"],
            user_data["display_role"],
        ),
    )

    cursor.execute(
        """
        SELECT company_user_id
        FROM CompanyUser
        WHERE company_id = ?
          AND user_id = ?
        """,
        (
            company_id,
            user_id,
        ),
    )

    company_user = cursor.fetchone()

    if company_user is None:
        raise RuntimeError(
            f"Company membership could not be created for user {user_id}."
        )

    return company_user["company_user_id"]


def assign_permission(cursor, company_user_id, permission_key, *, company_id):
    cursor.execute(
        """
        INSERT OR IGNORE INTO CompanyUserPermission (
            company_user_id,
            permission_id
        )
        SELECT cu.company_user_id, p.permission_id
        FROM CompanyUser cu
        JOIN Permission p ON p.permission_key = ?
        WHERE cu.company_id = ? AND cu.company_user_id = ?
          AND cu.membership_status = 'approved' AND cu.active = 1 AND p.active = 1
        """,
        (
            permission_key,
            company_id,
            company_user_id,
        ),
    )


def assign_user_permissions(cursor, company_user_id, user_data, *, company_id):
    if user_data.get("all_permissions"):
        permission_keys = [
            permission[0]
            for permission in PERMISSIONS
        ]
    else:
        permission_keys = user_data.get("permissions", [])

    for permission_key in permission_keys:
        assign_permission(
            cursor,
            company_user_id,
            permission_key,
            company_id=company_id,
        )


def seed_database():

    connection = get_connection()

    try:
        # Fail before touching an unmigrated installation.
        columns = connection.execute("PRAGMA table_info(Machine)").fetchall()
        if columns and not any(row[1] == "company_id" and row[3] for row in columns):
            raise RuntimeError("Apply the company ownership migration before seeding.")
        create_tables(connection)

        cursor = connection.cursor()

        seed_permissions(cursor)
        company_id = seed_company(cursor)

        for user_data in USERS:
            user_id = seed_user(cursor, user_data, company_id=company_id)

            company_user_id = seed_company_user(
                cursor,
                company_id,
                user_id,
                user_data,
            )

            assign_user_permissions(
                cursor,
                company_user_id,
                user_data,
                company_id=company_id,
            )

        connection.commit()

        print("Seed completed successfully.")
        print("Company access code: FLEETMIND-DEMO")
        print("Test password for all users: password")

    except (sqlite3.Error, RuntimeError) as error:
        connection.rollback()
        print(f"Database seed failed: {error}")
        raise

    finally:
        connection.close()


if __name__ == "__main__":
    seed_database()