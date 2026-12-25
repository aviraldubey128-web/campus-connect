"""Appointment slots and booking."""
from datetime import datetime, timedelta

import workflow

SLOT_HOURS = (10, 11, 14, 15)
DAYS_AHEAD = 3


def open_slots(start=None):
    """Slots on the next working days (Sundays off), in the server's local time."""
    day = (start or datetime.now()).date()
    slots, days = [], 0
    while days < DAYS_AHEAD:
        day += timedelta(days=1)
        if day.weekday() == 6:
            continue
        days += 1
        slots += [f"{day.isoformat()}T{hour:02d}:00" for hour in SLOT_HOURS]
    return slots


def readable(slot):
    return datetime.fromisoformat(slot).strftime("%a %d %b, %H:%M")


def book(conn, student, staff, slot, purpose):
    """Raises sqlite3.IntegrityError if either person already has that slot."""
    conn.execute(
        "INSERT INTO appointments (student_id, staff_id, slot, purpose) VALUES (?, ?, ?, ?)",
        (student["id"], staff["id"], slot, purpose),
    )
    workflow.notify(conn, staff["id"], f"{student['name']} booked {readable(slot)}")
    workflow.notify(conn, student["id"], f"Booked {staff['name']} on {readable(slot)}")


def cancel(conn, appointment, by):
    """False if another request cancelled it first."""
    if not conn.execute(
        "UPDATE appointments SET status = 'Cancelled' WHERE id = ? AND status = 'Booked'",
        (appointment["id"],),
    ).rowcount:
        return False
    message = f"Appointment on {readable(appointment['slot'])} was cancelled by {by['name']}"
    for user_id in (appointment["student_id"], appointment["staff_id"]):
        workflow.notify(conn, user_id, message)
    return True
