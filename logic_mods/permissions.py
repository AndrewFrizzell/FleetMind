RESOLVE_ABANDONED = (
    "inspections.resolve_abandoned",
    "Resolve abandoned inspections",
    "Mark an open inspection abandoned after its operator loses company access. Requires View all inspections."
)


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
    RESOLVE_ABANDONED,
    ("inspections.view_own", "View own inspections", "Read inspections you performed"),
    ("work_orders.receive", "Receive work orders", "Be eligible for work order assignment"),
    ("jobs.view", "View jobs", "View jobs and their timelines"),
    ("jobs.create", "Create jobs", "Create jobs under your own membership"),
    ("jobs.edit", "Edit jobs", "Edit, activate, deactivate and reassign company jobs"),
    ("jobs.assign_machines", "Assign machines", "Add or remove machines on jobs"),
    ("jobs.comment", "Comment on jobs", "Add comments to job timelines"),
    ("parts.change_status", "Change part status", "Update the status of requested parts"),
    ("parts.catalog_create", "Create catalog entries", "Create catalog parts and compatibility links"),
    ("maintenance.view", "View maintenance", "Read maintenance schedules"),
    ("maintenance.edit", "Edit maintenance", "Edit and deactivate machine maintenance schedules"),
    ("maintenance.create", "Schedule maintenance", "Create machine maintenance schedules"),
    ("checklists.manage", "Manage checklists", "Create, add and remove machine checklist items"),
]


# Assignment is a separate action. Only a completed repair can advance to closure.
WORK_ORDER_TRANSITIONS = {
    "open": ("in_progress", "waiting_on_parts", "repair_complete"),
    "assigned": ("in_progress", "waiting_on_parts", "repair_complete"),
    "in_progress": ("waiting_on_parts", "repair_complete"),
    "waiting_on_parts": ("in_progress", "repair_complete"),
    "repair_complete": ("closed",),
    "closed": (),
}


def can_change_work_order(order, user_id, grants):
    return {"work_orders.view", "work_orders.change_status"} <= grants and (
        "work_orders.assign" in grants
        or (order["assigned_to"] == user_id and "work_orders.receive" in grants)
    )


def work_order_status_options(order, user_id, grants):
    options = WORK_ORDER_TRANSITIONS.get(order["status"], ())
    if order["status"] == "repair_complete":
        if order["fault_status"] == "open":
            return ()
        return options if {"work_orders.view", "work_orders.close"} <= grants else ()
    return options if can_change_work_order(order, user_id, grants) else ()
