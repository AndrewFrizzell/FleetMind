import sqlite3
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "fleetmind.db")

def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn

def create_tables(conn):
    cursor = conn.cursor()

    # User table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS User (
        user_id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        role TEXT NOT NULL CHECK (role IN ('operator', 'foreman', 'equipment_manager', 'mechanic')),
        email TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        active INTEGER NOT NULL DEFAULT 1
    );
    """)

    # Job table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS Job (
        job_id INTEGER PRIMARY KEY AUTOINCREMENT,
        company_id INTEGER NOT NULL REFERENCES Company(company_id),
        name TEXT NOT NULL,
        location TEXT,
        foreman_id INTEGER NOT NULL,
        active INTEGER NOT NULL DEFAULT 1,
        FOREIGN KEY (foreman_id) REFERENCES User(user_id)
    );
    """)

    #job events 
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS JobEvent (
        event_id INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id INTEGER NOT NULL,
        user_id INTEGER,
        event_type TEXT NOT NULL,
        description TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT (datetime('now')),

        FOREIGN KEY (job_id) REFERENCES Job(job_id),
        FOREIGN KEY (user_id) REFERENCES User(user_id)             
    );
    """)

    # Machine table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS Machine (
        machine_id INTEGER PRIMARY KEY AUTOINCREMENT,
        company_id INTEGER NOT NULL REFERENCES Company(company_id),
        unit_number TEXT NOT NULL,
        department TEXT NOT NULL,
        serial_number TEXT,
        vin_number TEXT,
        type TEXT NOT NULL,
        make TEXT,
        model TEXT,
        year INTEGER,
        meter_type TEXT NOT NULL
            CHECK (meter_type IN ('miles', 'hours')),
        current_meter_reading REAL NOT NULL DEFAULT 0,
        status TEXT NOT NULL CHECK (status IN ('active', 'inactive', 'out_of_service')),
        operational_state TEXT NOT NULL DEFAULT 'running'
            CHECK (operational_state IN ('running',
                                        'running_with_faults',
                                        'down')),
        photo_url TEXT,
        current_job_id INTEGER,
        active INTEGER NOT NULL DEFAULT 1,
        UNIQUE(company_id, unit_number),
        UNIQUE(company_id, serial_number),
        UNIQUE(company_id, vin_number),
        FOREIGN KEY (current_job_id) REFERENCES Job(job_id)
    );
    """)

    # Master checklist items
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS MasterChecklistItem (
        item_id INTEGER PRIMARY KEY AUTOINCREMENT,
        company_id INTEGER NOT NULL REFERENCES Company(company_id),
        name TEXT NOT NULL,
        description TEXT,
        active INTEGER NOT NULL DEFAULT 1,
        UNIQUE(company_id, name)
    );
    """)

    #machine-specific checklist items
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS MachineChecklistItem (
        machine_checklist_item_id INTEGER PRIMARY KEY AUTOINCREMENT,
        machine_id INTEGER NOT NULL,
        master_item_id INTEGER NOT NULL,
        required INTEGER NOT NULL DEFAULT 1,
        active INTEGER NOT NULL DEFAULT 1,
        FOREIGN KEY (machine_id) REFERENCES Machine(machine_id),
        FOREIGN KEY (master_item_id) REFERENCES MasterChecklistItem(item_id),
        UNIQUE(machine_id, master_item_id)
    );
    """)

    # Checklist template
 #   cursor.execute("""
  #  CREATE TABLE IF NOT EXISTS ChecklistTemplate (
  #      template_id INTEGER PRIMARY KEY AUTOINCREMENT,
  #      name TEXT NOT NULL,
  #      created_by INTEGER NOT NULL,
  #      FOREIGN KEY (created_by) REFERENCES User(user_id)
  #  );
  #  """)

    # Template items
#    cursor.execute("""
 #   CREATE TABLE IF NOT EXISTS TemplateItems (
 #      item_id INTEGER PRIMARY KEY AUTOINCREMENT,
 #       template_id INTEGER NOT NULL,
 #       description TEXT NOT NULL,
 #       required INTEGER NOT NULL DEFAULT 1,
 #       FOREIGN KEY (template_id) REFERENCES ChecklistTemplate(template_id)
 #   );
 #   """)

    # Inspections
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS Inspections (
        inspection_id INTEGER PRIMARY KEY AUTOINCREMENT,
        machine_id INTEGER NOT NULL,
        operator_id INTEGER NOT NULL,
        job_id INTEGER,
        inspection_date TEXT NOT NULL DEFAULT (datetime('now')),
        
        status TEXT NOT NULL DEFAULT 'open',
        opening_meter REAL,
        closing_meter REAL,
        closed_at TEXT,
                   
        notes TEXT,
        passed INTEGER NOT NULL DEFAULT 1,
        FOREIGN KEY (machine_id) REFERENCES Machine(machine_id),
        FOREIGN KEY (operator_id) REFERENCES User(user_id),
        FOREIGN KEY (job_id) REFERENCES Job(job_id)
    );
    """)

    # Inspection items
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS InspectionItems (
        inspection_item_id INTEGER PRIMARY KEY AUTOINCREMENT,
        inspection_id INTEGER NOT NULL,
        item_name TEXT NOT NULL,
        passed INTEGER NOT NULL DEFAULT 1,
        operator_decision TEXT,
        inspection_phase TEXT NOT NULL DEFAULT 'opening',
        created_work_order INTEGER NOT NULL DEFAULT 0,
        note TEXT,
        FOREIGN KEY (inspection_id) REFERENCES Inspections(inspection_id)
    );
    """)


    # Work orders
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS WorkOrder (
        work_order_id INTEGER PRIMARY KEY AUTOINCREMENT,
        machine_id INTEGER NOT NULL,
        created_by INTEGER NOT NULL,
        assigned_to INTEGER,
        status TEXT NOT NULL DEFAULT 'open'
            CHECK (status IN ('open',
                'assigned',
                'in_progress',
                'waiting_on_parts',
                'repair_complete',
                'closed'
            )),
        priority INTEGER NOT NULL DEFAULT 1
            CHECK (priority IN (1, 2, 3)),
        created_at TEXT NOT NULL DEFAULT (datetime('now')),
        completed_at TEXT,
        work_order_type TEXT NOT NULL DEFAULT 'repair',
        maintenance_id INTEGER REFERENCES MaintenanceSchedule(maintenance_id),
        notes TEXT,
                   

        FOREIGN KEY (machine_id) REFERENCES Machine(machine_id),
        FOREIGN KEY (created_by) REFERENCES User(user_id),
        FOREIGN KEY (assigned_to) REFERENCES User(user_id)
    );
    """)

    #work order comments 
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS WorkOrderComment(
        comment_id INTEGER PRIMARY KEY AUTOINCREMENT,
        work_order_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        comment TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT (datetime('now')),
        
        FOREIGN KEY (work_order_id) REFERENCES WorkOrder(work_order_id),
        FOREIGN KEY (user_id) REFERENCES User(user_id)
    );
    """)

    #work order events 
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS WorkOrderEvents(
        event_id INTEGER PRIMARY KEY AUTOINCREMENT,
        work_order_id INTEGER NOT NULL,
        user_id INTEGER,
        event_type TEXT NOT NULL,
        description TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT (datetime('now')),
        
        FOREIGN KEY (work_order_id) REFERENCES WorkOrder(work_order_id),
        FOREIGN KEY (user_id) REFERENCES User(user_id)
    );    
    """)

    # User shifts
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS UserShift (
        shift_id INTEGER PRIMARY KEY AUTOINCREMENT,
        company_id INTEGER NOT NULL REFERENCES Company(company_id),
        user_id INTEGER NOT NULL,
        check_in_at TEXT NOT NULL DEFAULT (datetime('now')),
        check_out_at TEXT,
        note TEXT,
        FOREIGN KEY (user_id) REFERENCES User(user_id)
    );
    """)


    #machine faults 
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS MachineFault (
        fault_id INTEGER PRIMARY KEY AUTOINCREMENT,
        machine_id INTEGER NOT NULL,
        item_name TEXT NOT NULL,
        operator_decision TEXT,
        status TEXT NOT NULL DEFAULT 'open',
        first_reported_at TEXT NOT NULL DEFAULT (datetime('now')),
        last_reported_at TEXT,
        work_order_id INTEGER,
        closed_at TEXT,
                   
        FOREIGN KEY (machine_id) REFERENCES Machine(machine_id),
        FOREIGN KEY (work_order_id) REFERENCES WorkOrder(work_order_id)
    );
    """)

    #work order parts table 
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS WorkOrderPart (
        work_order_part_id INTEGER PRIMARY KEY AUTOINCREMENT,
                   
        work_order_id INTEGER NOT NULL,
        part_id INTEGER,
        
        part_number TEXT,
        description TEXT NOT NULL,
        quantity REAL NOT NULL DEFAULT 1,
        status TEXT NOT NULL DEFAULT 'needed',
        note TEXT,
        created_at TEXT NOT NULL DEFAULT (datetime('now')),
        
        FOREIGN KEY (work_order_id) REFERENCES WorkOrder(work_order_id),
        FOREIGN KEY (part_id) REFERENCES Part(part_id)
    );
    """)

    #machine maintence items 
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS MaintenanceSchedule (
            maintenance_id INTEGER PRIMARY KEY AUTOINCREMENT,
            machine_id INTEGER NOT NULL,

            name TEXT NOT NULL,
            description TEXT,

            interval_type TEXT NOT NULL
                CHECK (interval_type IN ('hours', 'miles', 'days')),

            interval_value REAL NOT NULL,

            last_completed_meter REAL,
            last_completed_date TEXT,

            next_due_meter REAL,
            next_due_date TEXT,
                   
            open_work_order_id INTEGER,

            enabled INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),

            FOREIGN KEY (machine_id) REFERENCES Machine(machine_id),
            FOREIGN KEY (open_work_order_id) REFERENCES Workorder(work_order_id),

            UNIQUE(machine_id, name)    
            );
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS Part (
        part_id INTEGER PRIMARY KEY AUTOINCREMENT,
        company_id INTEGER NOT NULL REFERENCES Company(company_id),
        part_number TEXT,
        name TEXT NOT NULL,
        description TEXT,
        manufacturer TEXT,
        unit_of_measure TEXT DEFAULT 'each',
        default_cost REAL,
        active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS PartMachineCompatibility (
        part_machine_compatibility_id INTEGER PRIMARY KEY AUTOINCREMENT,
        part_id INTERGER NOT NULL,
        machine_id INTEGER NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),

        FOREIGN KEY (part_id) REFERENCES Part(part_id),
        FOREIGN KEY (machine_id) REFERENCES Machine(machine_id),

        UNIQUE(part_id, machine_id)          
    );
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS Company (
        company_id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        access_code TEXT NOT NULL UNIQUE,
        active INTEGER NOT NULL DEFAULT 1,
        subscription_status TEXT NOT NULL DEFAULT 'trial'
            CHECK(
                subscription_status IN (
                    'trial',
                    'active',
                    'past_due',
                    'suspended',
                    'cancelled'
                )
            ),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS CompanyUser (
        company_user_id INTEGER PRIMARY KEY AUTOINCREMENT,
        company_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        company_employee_id TEXT,
        display_role TEXT,
        membership_status TEXT NOT NULL DEFAULT 'pending'
            CHECK (
                membership_status IN (
                    'pending',
                    'approved',
                    'rejected'
                )
            ),
        active INTEGER NOT NULL DEFAULT 1,
        joined_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

        FOREIGN KEY (company_id)
            REFERENCES Company(company_id),

        FOREIGN KEY (user_id)
            REFERENCES User(user_id),

        UNIQUE(company_id, user_id),
        UNIQUE(company_id, company_employee_id)
    );
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS Permission (
        permission_id INTEGER PRIMARY KEY AUTOINCREMENT,
        permission_key TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL,
        description TEXT,
        active INTEGER NOT NULL DEFAULT 1
    );
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS CompanyUserPermission (
        company_user_permission_id INTEGER PRIMARY KEY AUTOINCREMENT,
        
        company_user_id INTEGER NOT NULL,
        permission_id INTEGER NOT NULL,

        FOREIGN KEY (company_user_id)
            REFERENCES CompanyUser(company_user_id)
            ON DELETE CASCADE,

        FOREIGN KEY (permission_id)
            REFERENCES Permission(permission_id)
            ON DELETE CASCADE,

        UNIQUE(company_user_id, permission_id)
    );
    """)

    # Existing databases must be upgraded by the explicit migration.
    if any(row[1] == "company_id" and row[3] for row in conn.execute("PRAGMA table_info(Machine)")):
        create_company_constraints(conn)
    conn.commit()


OWNED_TABLES = ("Job", "Machine", "MasterChecklistItem", "Part", "UserShift")

# Each expression evaluates the company of a row named NEW (or OLD).
MACHINE_OWNER = "(SELECT company_id FROM Machine WHERE machine_id = NEW.machine_id)"
ORDER_OWNER = """(SELECT m.company_id FROM WorkOrder w
                  JOIN Machine m ON m.machine_id = w.machine_id
                  WHERE w.work_order_id = NEW.work_order_id)"""
OWNER_PATHS = {
    **{table: "NEW.company_id" for table in OWNED_TABLES},
    "JobEvent": "(SELECT company_id FROM Job WHERE job_id = NEW.job_id)",
    "MachineChecklistItem": MACHINE_OWNER,
    "Inspections": MACHINE_OWNER,
    "InspectionItems": """(SELECT m.company_id FROM Inspections i
                           JOIN Machine m ON m.machine_id = i.machine_id
                           WHERE i.inspection_id = NEW.inspection_id)""",
    "MachineFault": MACHINE_OWNER,
    "MaintenanceSchedule": MACHINE_OWNER,
    "WorkOrder": MACHINE_OWNER,
    "WorkOrderComment": ORDER_OWNER,
    "WorkOrderEvents": ORDER_OWNER,
    "WorkOrderPart": ORDER_OWNER,
    "PartMachineCompatibility": MACHINE_OWNER,
    "CompanyUser": "NEW.company_id",
    "CompanyUserPermission": """(SELECT company_id FROM CompanyUser
                                WHERE company_user_id = NEW.company_user_id)"""
}

# Validate both ends of links that have two possible ownership paths.
PART_OWNER = "(SELECT company_id FROM Part WHERE part_id = NEW.part_id)"
INVALID_LINKS = {
    "Machine": """NEW.current_job_id IS NOT NULL AND NEW.company_id IS NOT
                  (SELECT company_id FROM Job WHERE job_id = NEW.current_job_id)""",
    "Inspections": f"""NEW.job_id IS NOT NULL AND {MACHINE_OWNER} IS NOT
                       (SELECT company_id FROM Job WHERE job_id = NEW.job_id)""",
    "MachineChecklistItem": f"""{MACHINE_OWNER} IS NOT
        (SELECT company_id FROM MasterChecklistItem WHERE item_id = NEW.master_item_id)""",
    "PartMachineCompatibility": f"{MACHINE_OWNER} IS NOT {PART_OWNER}",
    "WorkOrderPart": f"NEW.part_id IS NOT NULL AND {ORDER_OWNER} IS NOT {PART_OWNER}",
    "MachineFault": """NEW.work_order_id IS NOT NULL AND NEW.machine_id IS NOT
        (SELECT machine_id FROM WorkOrder WHERE work_order_id = NEW.work_order_id)""",
    "MaintenanceSchedule": """NEW.open_work_order_id IS NOT NULL AND NEW.machine_id IS NOT
        (SELECT machine_id FROM WorkOrder WHERE work_order_id = NEW.open_work_order_id)""",
    "WorkOrder": """NEW.maintenance_id IS NOT NULL AND NEW.machine_id IS NOT
        (SELECT machine_id FROM MaintenanceSchedule WHERE maintenance_id = NEW.maintenance_id)"""
}


def normalized_identifier(column):
    return f"""CASE WHEN trim({column}, char(9,10,11,12,13,32)) = ''
                    THEN NULL ELSE {column} END"""


def create_management_tables(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS CompanyOwner (
            company_id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL,
            FOREIGN KEY (company_id, user_id) REFERENCES CompanyUser(company_id, user_id)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS PermissionChange (
            change_id INTEGER PRIMARY KEY AUTOINCREMENT,
            company_id INTEGER NOT NULL,
            actor_user_id INTEGER,
            target_user_id INTEGER NOT NULL,
            permission_key TEXT NOT NULL,
            action TEXT NOT NULL CHECK (action IN ('grant', 'revoke')),
            changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            migration_source TEXT,
            FOREIGN KEY (company_id, actor_user_id) REFERENCES CompanyUser(company_id, user_id),
            FOREIGN KEY (company_id, target_user_id) REFERENCES CompanyUser(company_id, user_id),
            CHECK (
                (actor_user_id IS NOT NULL AND actor_user_id != target_user_id AND migration_source IS NULL)
                OR (actor_user_id IS NULL AND migration_source IS 'migrate_abandoned_inspections.py'
                    AND company_id = 1 AND target_user_id = 6
                    AND permission_key = 'inspections.resolve_abandoned' AND action = 'grant')
                OR (actor_user_id IS NULL AND migration_source IS 'migrate_jobs_edit.py'
                    AND company_id = 1 AND target_user_id = 6
                    AND permission_key = 'jobs.edit' AND action = 'grant')
                OR (actor_user_id IS NULL AND migration_source IS 'migrate_maintenance.py'
                    AND company_id = 1 AND target_user_id = 6
                    AND permission_key = 'maintenance.edit' AND action = 'grant')
            )
        )
    """)


def create_inspection_indexes(conn):
    conn.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS one_open_inspection
        ON Inspections(machine_id) WHERE status = 'open'
    """)
    conn.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS one_open_fault
        ON MachineFault(machine_id, item_name) WHERE status = 'open'
    """)
    conn.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS one_fault_per_repair
        ON MachineFault(work_order_id) WHERE work_order_id IS NOT NULL
    """)


def create_inspection_resolution(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS InspectionResolution (
            inspection_id INTEGER PRIMARY KEY REFERENCES Inspections(inspection_id),
            company_id INTEGER NOT NULL,
            resolved_by INTEGER NOT NULL,
            resolved_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            reason TEXT NOT NULL CHECK(length(trim(reason)) BETWEEN 1 AND 1000),
            FOREIGN KEY (company_id, resolved_by) REFERENCES CompanyUser(company_id, user_id)
        )
    """)
    conn.execute("""
        CREATE TRIGGER IF NOT EXISTS validate_inspection_resolution
        BEFORE INSERT ON InspectionResolution
        WHEN NOT EXISTS (
            SELECT 1 FROM Inspections i JOIN Machine m ON m.machine_id = i.machine_id
            WHERE i.inspection_id = NEW.inspection_id AND i.status = 'open'
              AND m.company_id = NEW.company_id AND i.operator_id != NEW.resolved_by
        )
        BEGIN
            SELECT RAISE(ABORT, 'Invalid inspection resolution');
        END
    """)


def create_maintenance_index(conn):
    conn.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS one_active_maintenance_order
        ON WorkOrder(maintenance_id)
        WHERE maintenance_id IS NOT NULL AND status NOT IN ('repair_complete', 'closed')
    """)


def create_company_constraints(conn):
    create_maintenance_index(conn)
    create_management_tables(conn)
    create_inspection_resolution(conn)
    # Existing fault tables with the original UNIQUE constraint need the explicit migration.
    if not any(row[3] == "u" for row in conn.execute("PRAGMA index_list(MachineFault)")):
        create_inspection_indexes(conn)
    for table in OWNED_TABLES:
        conn.execute(f"""
            CREATE INDEX IF NOT EXISTS idx_{table}_company_id ON {table}(company_id)
        """)

    for table, owner in OWNER_PATHS.items():
        # Prevent moving a parent and implicitly moving its historical children.
        old_owner = owner.replace("NEW.", "OLD.")
        conn.execute(f"""
            CREATE TRIGGER IF NOT EXISTS preserve_{table}_company
            BEFORE UPDATE ON {table}
            WHEN NEW.rowid IS NOT OLD.rowid OR {owner} IS NOT {old_owner}
            BEGIN
                SELECT RAISE(ABORT, 'Cannot change record identity or company ownership');
            END
        """)

        # INSERT OR REPLACE bypasses UPDATE triggers. Check explicit IDs too.
        existing_owner = owner.replace("NEW.", "existing.")
        conflict = f"{existing_owner} IS NOT {owner}"
        if table in ("WorkOrder", "MaintenanceSchedule"):
            conflict = "existing.machine_id IS NOT NEW.machine_id"
        conn.execute(f"""
            CREATE TRIGGER IF NOT EXISTS protect_{table}_replacement
            BEFORE INSERT ON {table}
            WHEN EXISTS (
                SELECT 1 FROM {table} AS existing WHERE existing.rowid = NEW.rowid
                  AND ({conflict})
            )
            BEGIN
                SELECT RAISE(ABORT, 'Cannot replace another company record');
            END
        """)

    for table, invalid in INVALID_LINKS.items():
        for event in ("INSERT", "UPDATE"):
            conn.execute(f"""
                CREATE TRIGGER IF NOT EXISTS validate_{table}_{event}
                BEFORE {event} ON {table}
                WHEN {invalid}
                BEGIN
                    SELECT RAISE(ABORT, 'Incompatible {table} relationship');
                END
            """)

    for table in ("WorkOrder", "MaintenanceSchedule"):
        conn.execute(f"""
            CREATE TRIGGER IF NOT EXISTS preserve_{table}_machine
            BEFORE UPDATE OF machine_id ON {table}
            WHEN NEW.machine_id IS NOT OLD.machine_id
            BEGIN
                SELECT RAISE(ABORT, 'Cannot move historical machine records');
            END
        """)

    for event in ("INSERT", "UPDATE"):
        conn.execute(f"""
            CREATE TRIGGER IF NOT EXISTS normalize_machine_{event}
            AFTER {event} ON Machine
            WHEN NEW.serial_number IS NOT {normalized_identifier("NEW.serial_number")}
              OR NEW.vin_number IS NOT {normalized_identifier("NEW.vin_number")}
            BEGIN
                UPDATE Machine
                SET serial_number = {normalized_identifier("NEW.serial_number")},
                    vin_number = {normalized_identifier("NEW.vin_number")}
                WHERE machine_id = NEW.machine_id;
            END
        """)


if __name__ == "__main__":
    conn = get_connection()   
    create_tables(conn)
    conn.close()
    print("Database updated successfully")