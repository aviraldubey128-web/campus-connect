"""SQLite storage and demo data. Stands in for DynamoDB and Cognito."""
import os
import sqlite3
from pathlib import Path

from werkzeug.security import generate_password_hash

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.environ.get("CAMPUS_DB", ROOT / "database" / "campus.db"))

# Render sets RENDER on everything it hosts.
HOSTED = bool(os.environ.get("RENDER"))

# The default is public, so it is for local use only.
LOCAL_PASSWORD = "campus-demo"
DEMO_PASSWORD = os.environ.get("DEMO_PASSWORD") or LOCAL_PASSWORD
if HOSTED and (DEMO_PASSWORD == LOCAL_PASSWORD or len(DEMO_PASSWORD) < 12):
    raise SystemExit("Set DEMO_PASSWORD to a private password of at least 12 characters")

# (username, name, role, department, backup username)
DEMO_USERS = [
    ("student", "Demo Student", "student", None, None),
    ("admin", "Campus Admin", "admin", None, None),
    ("it1", "IT Staff (primary)", "staff", "IT", "it2"),
    ("it2", "IT Staff (backup)", "staff", "IT", None),
    ("maint1", "Maintenance Staff (primary)", "staff", "Maintenance", "maint2"),
    ("maint2", "Maintenance Staff (backup)", "staff", "Maintenance", None),
    ("hostel1", "Hostel Office", "staff", "Hostel", None),
    ("acad1", "Academic Office", "staff", "Academics", None),
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    role TEXT NOT NULL,
    department TEXT,
    password_hash TEXT NOT NULL,
    available INTEGER NOT NULL DEFAULT 1,
    backup_id INTEGER REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES users(id),
    category TEXT NOT NULL,
    description TEXT NOT NULL,
    image TEXT,
    priority TEXT NOT NULL,
    department TEXT NOT NULL,
    assignee_id INTEGER REFERENCES users(id),
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    due_at TEXT NOT NULL,
    escalated_at TEXT
);
CREATE TABLE IF NOT EXISTS ticket_history (
    id INTEGER PRIMARY KEY,
    ticket_id INTEGER NOT NULL REFERENCES tickets(id),
    status TEXT NOT NULL,
    at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS appointments (
    id INTEGER PRIMARY KEY,
    student_id INTEGER NOT NULL REFERENCES users(id),
    staff_id INTEGER NOT NULL REFERENCES users(id),
    slot TEXT NOT NULL,
    purpose TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Booked'
);
-- The database itself refuses double booking, even for simultaneous requests.
CREATE UNIQUE INDEX IF NOT EXISTS staff_slot ON appointments (staff_id, slot)
    WHERE status = 'Booked';
CREATE UNIQUE INDEX IF NOT EXISTS student_slot ON appointments (student_id, slot)
    WHERE status = 'Booked';
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    message TEXT NOT NULL,
    at TEXT NOT NULL
);
"""


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = connect()
    with conn:
        conn.executescript(SCHEMA)
        # Databases made by an earlier version lack this column.
        columns = [row["name"] for row in conn.execute("PRAGMA table_info(tickets)")]
        if "escalated_at" not in columns:
            conn.execute("ALTER TABLE tickets ADD COLUMN escalated_at TEXT")
        # Add any demo account that is missing, leaving existing ones alone.
        existing = {row["username"] for row in conn.execute("SELECT username FROM users")}
        added = [user for user in DEMO_USERS if user[0] not in existing]
        for username, name, role, dept, _ in added:
            conn.execute(
                "INSERT INTO users (username, name, role, department, password_hash)"
                " VALUES (?, ?, ?, ?, ?)",
                (username, name, role, dept,
                 generate_password_hash(DEMO_PASSWORD, method="pbkdf2:sha256")),
            )
        for username, *_, backup in added:
            if backup:
                conn.execute(
                    "UPDATE users SET backup_id ="
                    " (SELECT id FROM users WHERE username = ?) WHERE username = ?",
                    (backup, username),
                )
    conn.close()
