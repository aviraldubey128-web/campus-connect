"""CampusConnect local prototype. Run: python backend/app.py"""
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import threading
import time
import uuid
from functools import wraps

from flask import Flask, g, jsonify, request, send_from_directory, session
from werkzeug.security import check_password_hash, generate_password_hash

import booking
import chat
import db
import workflow
from faq import FAQ

UPLOADS = db.ROOT / "uploads"
FRONTEND = db.ROOT / "frontend"
IMAGE_TYPES = {"png", "jpg", "jpeg", "gif", "webp"}

app = Flask(__name__, static_folder=str(FRONTEND), static_url_path="/static")
app.config.update(
    # A new key each start signs everyone out on restart, which is fine locally.
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_SAMESITE="Strict",
    # Render serves HTTPS; the local site is plain HTTP.
    SESSION_COOKIE_SECURE=db.HOSTED,
    MAX_CONTENT_LENGTH=5 * 1024 * 1024,
)
db.init()

# Recent wrong passwords per account: user id -> times. Cleared on restart.
failed_logins = {}
login_lock = threading.Lock()
MAX_FAILURES, WINDOW_SECONDS = 10, 300


def conn():
    if "conn" not in g:
        g.conn = db.connect()
    return g.conn


@app.teardown_appcontext
def close(_):
    if "conn" in g:
        g.conn.close()


@app.before_request
def check_deadlines():
    # Open pages poll every few seconds, which drives the timer locally.
    if request.path.startswith("/api/"):
        with conn():
            workflow.escalate_overdue(conn())


def error(message, code=400):
    return jsonify(error=message), code


def fingerprint(user):
    """Ties a sign-in to one account. Ids are reused if the database is erased; this is not."""
    key = app.config["SECRET_KEY"].encode()
    return hmac.new(key, user["password_hash"].encode(), hashlib.sha256).hexdigest()


def sign_in(user):
    session.clear()
    session["user_id"] = user["id"]
    session["account"] = fingerprint(user)


def login_required(role=None):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = conn().execute(
                "SELECT * FROM users WHERE id = ?", (session.get("user_id"),)
            ).fetchone()
            if user is None or not hmac.compare_digest(
                    str(session.get("account", "")), fingerprint(user)):
                return error("Please sign in", 401)
            # Tabs share one sign-in. Refuse a page still showing the previous user.
            if request.headers.get("X-Campus-User", str(user["id"])) != str(user["id"]):
                return jsonify(error="Another account is signed in", switched=True), 409
            if role and user["role"] != role:
                return error("Not allowed", 403)
            g.user = user
            return view(*args, **kwargs)
        return wrapped
    return decorator


def public_user(user):
    return {k: user[k] for k in ("id", "name", "role", "department")} | {
        "available": bool(user["available"])
    }


@app.get("/")
def index():
    return send_from_directory(FRONTEND, "index.html")


@app.post("/api/login")
def login():
    data = request.get_json(silent=True) or {}
    user = conn().execute(
        "SELECT * FROM users WHERE username = ?", (str(data.get("username", "")).strip().lower(),)
    ).fetchone()
    if not user:
        return error("Wrong username or password", 401)
    now = time.monotonic()
    # Count the attempt before the slow password check, so guesses sent together all count.
    with login_lock:
        recent = [t for t in failed_logins.get(user["id"], []) if now - t < WINDOW_SECONDS]
        if len(recent) >= MAX_FAILURES:
            return error("Too many wrong attempts. Try again in a few minutes.", 429)
        failed_logins[user["id"]] = recent + [now]
    if not check_password_hash(user["password_hash"], str(data.get("password", ""))):
        return error("Wrong username or password", 401)
    with login_lock:
        failed_logins.pop(user["id"], None)
    sign_in(user)
    return jsonify(public_user(user))


@app.post("/api/signup")
def signup():
    """Students only. Staff and admin accounts are never self-service."""
    data = request.get_json(silent=True) or {}
    name = str(data.get("name", "")).strip()
    username = str(data.get("username", "")).strip().lower()
    password = str(data.get("password", ""))
    if not 2 <= len(name) <= 60:
        return error("Name must be 2 to 60 characters")
    if not re.fullmatch(r"[a-z0-9._-]{3,30}", username):
        return error("Username must be 3 to 30 letters, numbers, dots, dashes or underscores")
    if not 8 <= len(password) <= 128:
        return error("Password must be 8 to 128 characters")
    try:
        with conn():
            user_id = conn().execute(
                "INSERT INTO users (username, name, role, password_hash)"
                " VALUES (?, ?, 'student', ?)",
                (username, name, generate_password_hash(password, method="pbkdf2:sha256")),
            ).lastrowid
    except sqlite3.IntegrityError:
        return error("That username is taken", 409)
    user = conn().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    sign_in(user)
    return jsonify(public_user(user)), 201


@app.post("/api/logout")
def logout():
    session.clear()
    return jsonify(ok=True)


@app.get("/api/me")
@login_required()
def me():
    return jsonify(
        user=public_user(g.user),
        categories=list(workflow.CATEGORIES),
        priorities=list(workflow.PRIORITY_HOURS),
    )


def serialize(ticket):
    history = conn().execute(
        "SELECT status, at FROM ticket_history WHERE ticket_id = ? ORDER BY id", (ticket["id"],)
    ).fetchall()
    keys = ("category", "description", "priority", "department", "status",
            "created_at", "due_at", "student", "assignee")
    return {k: ticket[k] for k in keys} | {
        "id": ticket["id"],
        "code": workflow.ticket_code(ticket["id"]),
        "image": f"/uploads/{ticket['image']}" if ticket["image"] else None,
        "next_status": workflow.NEXT_STATUS.get(ticket["status"]),
        "overdue": bool(ticket["escalated_at"]) and ticket["status"] != "Resolved",
        "history": [dict(row) for row in history],
    }


@app.get("/api/tickets")
@login_required()
def list_tickets():
    where, params = {
        "student": ("WHERE t.student_id = ?", (g.user["id"],)),
        "staff": ("WHERE t.assignee_id = ?", (g.user["id"],)),
        "admin": ("", ()),
    }[g.user["role"]]
    rows = conn().execute(
        "SELECT t.*, s.name AS student, a.name AS assignee FROM tickets t"
        " JOIN users s ON s.id = t.student_id"
        " LEFT JOIN users a ON a.id = t.assignee_id"
        f" {where} ORDER BY t.id DESC",
        params,
    ).fetchall()
    return jsonify([serialize(row) for row in rows])


@app.post("/api/tickets")
@login_required("student")
def create_ticket():
    category = request.form.get("category", "")
    priority = request.form.get("priority", "")
    description = request.form.get("description", "").strip()
    if category not in workflow.CATEGORIES:
        return error("Choose a category")
    if priority not in workflow.PRIORITY_HOURS:
        return error("Choose a priority")
    if not 5 <= len(description) <= 1000:
        return error("Description must be 5 to 1000 characters")

    image = None
    upload = request.files.get("image")
    if upload and upload.filename:
        ext = upload.filename.rsplit(".", 1)[-1].lower()
        if ext not in IMAGE_TYPES:
            return error("Image must be PNG, JPG, GIF or WebP")
        image = f"{uuid.uuid4().hex}.{ext}"
        UPLOADS.mkdir(exist_ok=True)
        upload.save(UPLOADS / image)

    with conn():
        ticket_id = workflow.create_ticket(
            conn(), g.user["id"], category, description, priority, image
        )
    return jsonify(code=workflow.ticket_code(ticket_id)), 201


@app.post("/api/tickets/<int:ticket_id>/advance")
@login_required("staff")
def advance_ticket(ticket_id):
    # JSON only, so another website cannot submit this with a plain form.
    data = request.get_json(silent=True) or {}
    with conn():
        ticket = conn().execute(
            "SELECT * FROM tickets WHERE id = ? AND assignee_id = ?", (ticket_id, g.user["id"])
        ).fetchone()
        if ticket is None:
            return error("Ticket not found", 404)
        next_status = workflow.NEXT_STATUS.get(ticket["status"])
        if next_status is None or data.get("to") != next_status or \
                not workflow.advance(conn(), ticket):
            return error("That status change is not allowed", 409)
    return jsonify(ok=True)


@app.post("/api/availability")
@login_required("staff")
def availability():
    data = request.get_json(silent=True) or {}
    if not isinstance(data.get("available"), bool):
        return error("available must be true or false")
    with conn():
        workflow.set_availability(conn(), g.user, data["available"])
    return jsonify(ok=True)


@app.get("/api/admin/summary")
@login_required("admin")
def summary():
    departments = {
        name: {"department": name, "open": 0, "resolved": 0, "overdue": 0}
        for name in sorted(set(workflow.CATEGORIES.values()))
    }
    totals = {"Open": 0, "Assigned": 0, "In Progress": 0, "Resolved": 0, "Overdue": 0}
    for t in conn().execute("SELECT department, status, escalated_at FROM tickets"):
        row = departments[t["department"]]
        totals[t["status"]] += 1
        row["resolved" if t["status"] == "Resolved" else "open"] += 1
        if t["escalated_at"] and t["status"] != "Resolved":
            totals["Overdue"] += 1
            row["overdue"] += 1
    return jsonify(totals=totals, departments=list(departments.values()))


@app.get("/api/staff")
@login_required("student")
def staff_list():
    """Live availability, plus the slots still free for each staff member."""
    taken = {
        (row["staff_id"], row["slot"])
        for row in conn().execute("SELECT staff_id, slot FROM appointments WHERE status = 'Booked'")
    }
    slots = booking.open_slots()
    rows = conn().execute("SELECT * FROM users WHERE role = 'staff' ORDER BY department, id")
    return jsonify([
        {
            "id": s["id"],
            "name": s["name"],
            "department": s["department"],
            "available": bool(s["available"]),
            "slots": [
                {"value": slot, "label": booking.readable(slot)}
                for slot in slots if (s["id"], slot) not in taken
            ] if s["available"] else [],
        }
        for s in rows
    ])


@app.get("/api/appointments")
@login_required()
def appointments():
    if g.user["role"] == "admin":
        return jsonify([])
    column = "p.student_id" if g.user["role"] == "student" else "p.staff_id"
    today = booking.datetime.now().date().isoformat()
    rows = conn().execute(
        "SELECT p.id, p.slot, p.purpose, s.name AS student, f.name AS staff"
        " FROM appointments p JOIN users s ON s.id = p.student_id"
        " JOIN users f ON f.id = p.staff_id"
        f" WHERE {column} = ? AND p.status = 'Booked' AND p.slot >= ? ORDER BY p.slot",
        (g.user["id"], today),
    )
    return jsonify([dict(row) | {"when": booking.readable(row["slot"])} for row in rows])


@app.post("/api/appointments")
@login_required("student")
def book_appointment():
    data = request.get_json(silent=True) or {}
    purpose = str(data.get("purpose", "")).strip()
    slot = data.get("slot")
    staff = conn().execute(
        "SELECT * FROM users WHERE id = ? AND role = 'staff'", (str(data.get("staff", "")),)
    ).fetchone()
    if staff is None:
        return error("Choose a staff member")
    if not staff["available"]:
        return error("That staff member is not available", 409)
    if slot not in booking.open_slots():
        return error("Choose a time slot")
    if not 3 <= len(purpose) <= 200:
        return error("Purpose must be 3 to 200 characters")
    try:
        with conn():
            booking.book(conn(), g.user, staff, slot, purpose)
    except sqlite3.IntegrityError:
        return error("That time is already booked, by you or someone else", 409)
    return jsonify(ok=True), 201


@app.post("/api/appointments/<int:appointment_id>/cancel")
@login_required()
def cancel_appointment(appointment_id):
    if not request.is_json:
        return error("Expected JSON")
    with conn():
        row = conn().execute(
            "SELECT * FROM appointments WHERE id = ? AND status = 'Booked'"
            " AND ? IN (student_id, staff_id)",
            (appointment_id, g.user["id"]),
        ).fetchone()
        if row is None or not booking.cancel(conn(), row, g.user):
            return error("Appointment not found", 404)
    return jsonify(ok=True)


@app.get("/api/notifications")
@login_required()
def notifications():
    rows = conn().execute(
        "SELECT message, at FROM notifications WHERE user_id = ? ORDER BY id DESC LIMIT 10",
        (g.user["id"],),
    ).fetchall()
    return jsonify([dict(row) for row in rows])


@app.get("/api/faq")
@login_required()
def faq():
    return jsonify([{k: v for k, v in item.items() if k != "keywords"} for item in FAQ])


@app.get("/api/chat/status")
@login_required("student")
def chat_status():
    return jsonify(mode="ai" if chat.available() else "basic")


@app.post("/api/chat")
@login_required("student")
def ask():
    # JSON only, so another website cannot submit this with a plain form.
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get("message"), str):
        return error("Type a question")
    message = data["message"].strip()
    if not 1 <= len(message) <= chat.MAX_MESSAGE:
        return error(f"Questions must be 1 to {chat.MAX_MESSAGE} characters")
    return jsonify(chat.answer(message, data.get("history")))


@app.get("/uploads/<name>")
@login_required()
def uploaded(name):
    ticket = conn().execute(
        "SELECT student_id, assignee_id FROM tickets WHERE image = ?", (name,)
    ).fetchone()
    allowed = ticket and (g.user["role"] == "admin" or
                          g.user["id"] in (ticket["student_id"], ticket["assignee_id"]))
    if not allowed:
        return error("Not found", 404)
    return send_from_directory(UPLOADS, name)


if __name__ == "__main__":
    # Threaded, so a slow chat reply does not hold up other requests.
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 5050)), threaded=True)
