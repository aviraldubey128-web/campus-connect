"""Routing, assignment, status changes and escalation. Stands in for Step Functions and SNS."""
import os
from datetime import datetime, timedelta, timezone

CATEGORIES = {
    "Wi-Fi / Network": "IT",
    "Computer / Lab equipment": "IT",
    "Electrical / Fan / Light": "Maintenance",
    "Plumbing / Water": "Maintenance",
    "Hostel room / Mess": "Hostel",
    "Certificates / Academics": "Academics",
}
# Hours allowed before a ticket is overdue.
PRIORITY_HOURS = {"High": 4, "Medium": 24, "Low": 72}
# The only status change staff may make from each state.
NEXT_STATUS = {"Assigned": "In Progress", "In Progress": "Resolved"}


def now():
    return datetime.now(timezone.utc)


def time_allowed(priority):
    # For demos: CAMPUS_DEADLINE_MINUTES=2 makes every new ticket due in 2 minutes.
    minutes = os.environ.get("CAMPUS_DEADLINE_MINUTES")
    if minutes:
        return timedelta(minutes=float(minutes))
    return timedelta(hours=PRIORITY_HOURS[priority])


def ticket_code(ticket_id):
    return f"CC-{ticket_id:04d}"


def notify(conn, user_id, message):
    conn.execute(
        "INSERT INTO notifications (user_id, message, at) VALUES (?, ?, ?)",
        (user_id, message, now().isoformat()),
    )


def record(conn, ticket_id, status):
    conn.execute(
        "INSERT INTO ticket_history (ticket_id, status, at) VALUES (?, ?, ?)",
        (ticket_id, status, now().isoformat()),
    )


def pick_assignee(conn, department):
    """Primary staff member first, then their backup. None if nobody is free."""
    primary = conn.execute(
        "SELECT * FROM users WHERE role = 'staff' AND department = ? ORDER BY id LIMIT 1",
        (department,),
    ).fetchone()
    if primary is None:
        return None
    if primary["available"]:
        return primary["id"]
    backup = conn.execute(
        "SELECT id FROM users WHERE id = ? AND available = 1", (primary["backup_id"],)
    ).fetchone()
    return backup["id"] if backup else None


def assign(conn, ticket_id):
    ticket = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
    assignee = pick_assignee(conn, ticket["department"])
    if assignee is None:
        return
    conn.execute(
        "UPDATE tickets SET assignee_id = ?, status = 'Assigned' WHERE id = ?",
        (assignee, ticket_id),
    )
    record(conn, ticket_id, "Assigned")
    code = ticket_code(ticket_id)
    notify(conn, assignee, f"{code} was assigned to you")
    notify(conn, ticket["student_id"], f"{code} was assigned to {ticket['department']}")


def create_ticket(conn, student_id, category, description, priority, image):
    created = now()
    ticket_id = conn.execute(
        "INSERT INTO tickets (student_id, category, description, image, priority,"
        " department, status, created_at, due_at) VALUES (?, ?, ?, ?, ?, ?, 'Open', ?, ?)",
        (student_id, category, description, image, priority, CATEGORIES[category],
         created.isoformat(),
         (created + time_allowed(priority)).isoformat()),
    ).lastrowid
    record(conn, ticket_id, "Open")
    assign(conn, ticket_id)
    return ticket_id


def advance(conn, ticket):
    """False if another request changed the ticket first."""
    status = NEXT_STATUS[ticket["status"]]
    if not conn.execute(
        "UPDATE tickets SET status = ? WHERE id = ? AND status = ?",
        (status, ticket["id"], ticket["status"]),
    ).rowcount:
        return False
    record(conn, ticket["id"], status)
    notify(conn, ticket["student_id"], f"{ticket_code(ticket['id'])} is now {status}")
    return True


def set_availability(conn, user, available):
    conn.execute("UPDATE users SET available = ? WHERE id = ?", (int(available), user["id"]))
    if available:
        # Tickets that found nobody free get another try.
        waiting = conn.execute(
            "SELECT id FROM tickets WHERE status = 'Open' AND department = ?",
            (user["department"],),
        ).fetchall()
        for row in waiting:
            assign(conn, row["id"])


def escalate_overdue(conn):
    """Flag each unresolved ticket past its deadline, once."""
    current = now().isoformat()
    overdue = conn.execute(
        "SELECT * FROM tickets WHERE status != 'Resolved' AND escalated_at IS NULL"
        " AND due_at < ?", (current,)
    ).fetchall()
    for ticket in overdue:
        claimed = conn.execute(
            "UPDATE tickets SET escalated_at = ? WHERE id = ? AND escalated_at IS NULL"
            " AND status != 'Resolved'",
            (current, ticket["id"]),
        ).rowcount
        if not claimed:  # another request got there first
            continue
        record(conn, ticket["id"], "Escalated to admin")
        code = ticket_code(ticket["id"])
        for admin in conn.execute("SELECT id FROM users WHERE role = 'admin'").fetchall():
            notify(conn, admin["id"], f"{code} is overdue ({ticket['department']})")
        if ticket["assignee_id"]:
            notify(conn, ticket["assignee_id"], f"{code} is overdue and was escalated")
        notify(conn, ticket["student_id"], f"{code} was escalated to the admin")
