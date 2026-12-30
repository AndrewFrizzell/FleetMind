from decimal import Decimal, InvalidOperation

from logic_mods.company import company_write, require_permissions
from logic_mods.parts import add_part_machine_compatibilities


def _details(part_number, name, description, manufacturer, unit_of_measure, default_cost):
    if not (name or "").strip():
        raise ValueError("Part name is required.")
    cost = None
    if default_cost not in (None, ""):
        try:
            value = Decimal(str(default_cost))
            if not value.is_finite() or value < 0 or value.quantize(Decimal("0.01")) != value:
                raise ValueError
            cost = float(value)
            if Decimal(str(cost)) != value:
                raise ValueError
        except (InvalidOperation, ValueError, OverflowError):
            raise ValueError("Enter a nonnegative cost with at most two decimal places.")
    return ((part_number or "").strip().upper(), name.strip(), (description or "").strip(),
            (manufacturer or "").strip().upper(), (unit_of_measure or "").strip().lower() or "each", cost)


@company_write
def create_part(conn, part_number, name, description=None, manufacturer=None, unit_of_measure="each",
                default_cost=None, *, company_id, user_id, machine_ids=()):
    require_permissions(conn, user_id, "parts.view", "parts.add", "parts.catalog_create", "machines.view",
                        company_id=company_id)
    cur = conn.cursor()
    values = _details(part_number, name, description, manufacturer, unit_of_measure, default_cost)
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
    """, (company_id, *values))
    add_part_machine_compatibilities(conn, cur.lastrowid, machine_ids, company_id=company_id)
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

def get_all_parts(conn, *, company_id, term=""):
    cur = conn.cursor()

    cur.execute("""
        SELECT 
            p.*,
            GROUP_CONCAT(
                DISTINCT m.unit_number || COALESCE(' - ' || m.serial_number, '')
            ) AS compatible_serials
        FROM Part p
        
        LEFT JOIN PartMachineCompatibility pmc
            ON p.part_id = pmc.part_id AND pmc.enabled=1
                
        LEFT JOIN Machine m
            ON pmc.machine_id = m.machine_id AND m.company_id = p.company_id
                
        WHERE p.company_id = ?
            AND p.active = 1
                
            AND (p.name LIKE ?2 OR p.description LIKE ?2 OR p.part_number LIKE ?2 OR p.manufacturer LIKE ?2)
        GROUP BY p.part_id
                
        ORDER BY 
            part_number,
            p.name
    """, (company_id, f"%{term.strip()}%"))

    return cur.fetchall()


def search_parts(conn, search_term, *, company_id):
    return get_all_parts(conn, company_id=company_id, term=search_term)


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
            AND pmc.machine_id = ? AND pmc.enabled=1
            AND p.active = 1
                
        ORDER BY 
            p.part_number,
            p.name
    """, (company_id, machine_id))

    return cur.fetchall()


@company_write
def edit_part(conn, part_id, user_id, fields, machine_ids, *, company_id):
    require_permissions(conn, user_id, "parts.view", "parts.edit", "machines.view", company_id=company_id)
    part = get_part_by_id(conn, part_id, company_id=company_id)
    if not part or not part["active"]:
        raise LookupError
    if fields.get("action") == "deactivate":
        conn.execute("UPDATE Part SET active=0 WHERE company_id=? AND part_id=?", (company_id, part_id))
        return
    values = _details(*(fields.get(key) for key in (
        "part_number", "name", "description", "manufacturer", "unit_of_measure", "default_cost"
    )))
    conn.execute("""
        UPDATE Part SET part_number=?, name=?, description=?, manufacturer=?, unit_of_measure=?, default_cost=?
        WHERE company_id=? AND part_id=?
    """, (*values, company_id, part_id))
    conn.execute("""
        UPDATE PartMachineCompatibility SET enabled=0
        WHERE part_id=? AND machine_id IN (SELECT machine_id FROM Machine WHERE company_id=?)
    """, (part_id, company_id))
    add_part_machine_compatibilities(conn, part_id, machine_ids, company_id=company_id)
