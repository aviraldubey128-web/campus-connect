# CampusConnect (local prototype)

## Run

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python backend/app.py
```

Open http://127.0.0.1:5050

Demo usernames and the shared demo password are in `backend/db.py`
(`DEMO_USERS`, `DEMO_PASSWORD`). To start over, stop the app and delete
`database/campus.db` and the files in `uploads/`.

## Works now

Student sign-up, sign-in by role, complaint with optional photo, ticket ID, department routing,
backup assignment, status timeline, in-app notifications, overdue escalation,
admin dashboard (sign in as `admin`), appointment booking with live staff
availability (four slots a day for the next three working days).

## Show escalation in a demo

```bash
CAMPUS_DEADLINE_MINUTES=2 .venv/bin/python backend/app.py
```

New tickets are then due in 2 minutes. Deadlines are checked whenever a signed-in
page asks for data.

## Not built yet

AWS deployment.
