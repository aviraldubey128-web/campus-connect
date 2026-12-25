"""Shared setup. Every test gets a fresh temporary database, never the real one."""
import atexit
import os
import shutil
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
TEMP = Path(tempfile.mkdtemp(prefix="campus-tests-"))
atexit.register(shutil.rmtree, TEMP, ignore_errors=True)

# These must be set before the app is imported, because it reads them on import.
for name in ("RENDER", "DEMO_PASSWORD", "CAMPUS_DEADLINE_MINUTES", "CAMPUS_CHAT_MODEL"):
    os.environ.pop(name, None)
os.environ["CAMPUS_DB"] = str(TEMP / "test.db")
sys.path.insert(0, str(ROOT / "backend"))

import app as campus  # noqa: E402
import chat  # noqa: E402
import db  # noqa: E402

campus.app.testing = True
campus.UPLOADS = TEMP / "uploads"
CLEAN_DATABASE = db.DB_PATH.read_bytes()


class CampusTest(unittest.TestCase):
    def setUp(self):
        db.DB_PATH.write_bytes(CLEAN_DATABASE)
        shutil.rmtree(campus.UPLOADS, ignore_errors=True)
        campus.failed_logins.clear()
        # The tests never contact a real AI model. By default it is switched off.
        patcher = mock.patch.object(chat, "_call", side_effect=OSError("AI is off"))
        self.model = patcher.start()
        self.addCleanup(patcher.stop)

    def visitor(self):
        """A browser that is not signed in."""
        return campus.app.test_client()

    def signed_in(self, username):
        """A browser signed in as this user. Skips the password, which test_auth covers."""
        client = self.visitor()
        user = self.query("SELECT * FROM users WHERE username = ?", (username,))[0]
        with client.session_transaction() as session:
            session["user_id"] = user["id"]
            session["account"] = campus.fingerprint(user)
        return client

    def sign_up(self, username, password="a-test-password"):
        client = self.visitor()
        response = client.post("/api/signup", json={
            "name": "Second Student", "username": username, "password": password})
        self.assertEqual(response.status_code, 201)
        return client

    def at_once(self, calls):
        """Run these functions at the same time and return their results."""
        with ThreadPoolExecutor(len(calls)) as pool:
            return [job.result() for job in [pool.submit(call) for call in calls]]

    def query(self, sql, params=()):
        """Run SQL on the test database and return the rows."""
        conn = db.connect()
        try:
            with conn:
                return conn.execute(sql, params).fetchall()
        finally:
            conn.close()

    def user_id(self, username):
        return self.query("SELECT id FROM users WHERE username = ?", (username,))[0]["id"]

    def raise_ticket(self, client, category="Wi-Fi / Network", priority="High", **extra):
        response = client.post("/api/tickets", data={
            "category": category, "priority": priority,
            "description": "Not working in room 101", **extra})
        self.assertEqual(response.status_code, 201, response.get_json())
        return client.get("/api/tickets").get_json()[0]

    def messages(self, client):
        return [n["message"] for n in client.get("/api/notifications").get_json()]
