def create_part(
        conn,
        part_number,
        name,
        description=None,
        manufacturer=None,
        unit_of_measure="each",
        default_cost=None,
        *, company_id
):
    cur = conn.cursor()

    part_number = (part_number or "").strip().upper()
    name = (name or "").strip()
    description = (description or "").strip()
    manufacturer = (manufacturer or "").strip().upper()
    unit_of_measure = (unit_of_measure or "each").strip().lower()

    cur.execute("""
        INSERT INTO Part(
            company_id,
            part_number,
            name,
            description,
            manufacturer,
            unit_of_measure,
            default_cost       
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (
        company_id,
        part_number,
        name,
        description,
        manufacturer,
        unit_of_measure,
        default_cost
    ))

    conn.commit()
    return cur.lastrowid

def get_part_by_id(conn, part_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT *
        FROM Part
        WHERE company_id = ?
            AND part_id = ?
    """, (company_id, part_id))

    return cur.fetchone()

def get_all_parts(conn, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT 
            p.*,
            GROUP_CONCAT(
                DISTINCT m.unit_number || ' - ' || m.serial_number    
            ) AS compatible_serials
        FROM Part p
        
        LEFT JOIN PartMachineCompatibility pmc
            ON p.part_id =pmc.part_id
                
        LEFT JOIN Machine m
            ON pmc.machine_id = m.machine_id AND m.company_id = p.company_id
                
        WHERE p.company_id = ?
            AND p.active = 1
                
        GROUP BY p.part_id
                
        ORDER BY 
            part_number,
            p.name
    """, (company_id,))

    return cur.fetchall()

def search_parts(conn, search_term, *, company_id):
    cur = conn.cursor()

    term = f"%{search_term.strip()}%"

    cur.execute("""
        SELECT *
        FROM Part
        WHERE company_id = ?
            AND active = 1
            AND (
                part_number LIKE ?
                OR name LIKE ?
                OR description LIKE ?
                OR manufacturer LIKE ?    
            )
        ORDER BY name ASC, part_number ASC
    """, (
        company_id,
        term,
        term,
        term,
        term
    ))

    return cur.fetchall()
    
def find_existing_part(conn, part_number, name, *, company_id):
    cur = conn.cursor()

    part_number = (part_number or "").strip().upper()
    name = (name or "").strip()

    if part_number:
        cur.execute("""
            SELECT *
            FROM Part
            WHERE company_id = ?
                AND active = 1
                AND part_number = ?
            LIMIT 1
        """, (company_id, part_number))

        part = cur.fetchone()
    
        if part:
            return part

    cur.execute("""
        SELECT *
        FROM Part
        WHERE company_id = ?
            AND active = 1
            AND lower(name) = lower(?)
        LIMIT 1
    """, (company_id, name))

    return cur.fetchone()

def get_parts_for_machine(conn, machine_id, *, company_id):
    cur = conn.cursor()

    cur.execute("""
        SELECT DISTINCT
            p.*
        FROM Part p
                
        JOIN PartMachineCompatibility pmc
            ON p.part_id = pmc.part_id
        JOIN Machine m ON m.machine_id = pmc.machine_id AND m.company_id = p.company_id

        WHERE p.company_id = ?
            AND pmc.machine_id = ?
            AND p.active = 1
                
        ORDER BY 
            p.part_number,
            p.name
    """, (company_id, machine_id))

    return cur.fetchall()
