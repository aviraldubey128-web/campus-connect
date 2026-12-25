"""Sign-in, sign-up and who is allowed to do what."""
import os
import subprocess
import sys
import unittest
from unittest import mock

from helpers import CLEAN_DATABASE, ROOT, TEMP, CampusTest, campus, db


class AuthTest(CampusTest):
    def login(self, username, password, client=None):
        return (client or self.visitor()).post(
            "/api/login", json={"username": username, "password": password})


class SignIn(AuthTest):
    def test_correct_password_signs_in(self):
        client = self.visitor()
        response = self.login("student", db.LOCAL_PASSWORD, client)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["role"], "student")
        self.assertEqual(client.get("/api/me").status_code, 200)

    def test_wrong_password_and_unknown_user_look_the_same(self):
        wrong = self.login("student", "not-the-password")
        unknown = self.login("nobody", "not-the-password")
        self.assertEqual((wrong.status_code, unknown.status_code), (401, 401))
        self.assertEqual(wrong.get_json(), unknown.get_json())

    def test_too_many_wrong_passwords_lock_only_that_account(self):
        now = campus.time.monotonic()
        campus.failed_logins[self.user_id("student")] = [now] * (campus.MAX_FAILURES - 1)
        self.assertEqual(self.login("student", "wrong").status_code, 401)
        # Now locked, so even the correct password is refused.
        self.assertEqual(self.login("student", db.LOCAL_PASSWORD).status_code, 429)
        self.assertEqual(self.login("admin", db.LOCAL_PASSWORD).status_code, 200)

    def test_guesses_sent_together_all_count(self):
        clients = [self.visitor() for _ in range(30)]
        codes = self.at_once([
            lambda c=c: self.login("student", "wrong", c).status_code for c in clients])
        self.assertEqual((codes.count(401), codes.count(429)), (10, 20))

    def test_correct_password_clears_earlier_mistakes(self):
        now = campus.time.monotonic()
        campus.failed_logins[self.user_id("student")] = [now] * (campus.MAX_FAILURES - 1)
        self.assertEqual(self.login("student", db.LOCAL_PASSWORD).status_code, 200)
        self.assertEqual(self.login("student", "wrong").status_code, 401)
        self.assertEqual(self.login("student", db.LOCAL_PASSWORD).status_code, 200)

    def test_username_capitals_and_spaces_do_not_matter(self):
        self.assertEqual(self.login(" Student ", db.LOCAL_PASSWORD).status_code, 200)

    def test_lock_ends_after_five_minutes(self):
        self.assertEqual((campus.MAX_FAILURES, campus.WINDOW_SECONDS), (10, 300))
        recent = campus.time.monotonic() - 290
        campus.failed_logins[self.user_id("student")] = [recent] * campus.MAX_FAILURES
        self.assertEqual(self.login("student", db.LOCAL_PASSWORD).status_code, 429)
        old = campus.time.monotonic() - 301
        campus.failed_logins[self.user_id("student")] = [old] * campus.MAX_FAILURES
        self.assertEqual(self.login("student", db.LOCAL_PASSWORD).status_code, 200)

    def test_logout(self):
        client = self.signed_in("student")
        client.post("/api/logout")
        self.assertEqual(client.get("/api/me").status_code, 401)


class OldSignIns(AuthTest):
    def test_old_sign_in_cannot_open_a_new_account_after_the_data_is_erased(self):
        # Render's free plan erases the database, so user ids start again.
        first = self.sign_up("asha")
        first_id = self.user_id("asha")
        self.assertEqual(first.get("/api/me").status_code, 200)
        db.DB_PATH.write_bytes(CLEAN_DATABASE)
        second = self.sign_up("bilal")
        self.assertEqual(self.user_id("bilal"), first_id)
        self.raise_ticket(second)
        self.assertEqual(first.get("/api/me").status_code, 401)
        self.assertEqual(first.get("/api/tickets").status_code, 401)
        self.assertEqual(second.get("/api/me").status_code, 200)

    def test_page_left_open_for_another_user_is_refused(self):
        client = self.signed_in("student")
        details = {"category": "Wi-Fi / Network", "priority": "Low", "description": "It is broken"}
        old_page = {"X-Campus-User": str(self.user_id("it1"))}
        response = client.post("/api/tickets", data=details, headers=old_page)
        self.assertEqual(response.status_code, 409)
        self.assertTrue(response.get_json()["switched"])
        self.assertEqual(client.get("/api/tickets").get_json(), [])
        same_user = {"X-Campus-User": str(client.get("/api/me").get_json()["user"]["id"])}
        response = client.post("/api/tickets", data=details, headers=same_user)
        self.assertEqual(response.status_code, 201)


class Cookies(AuthTest):
    def cookie(self):
        return self.login("student", db.LOCAL_PASSWORD).headers["Set-Cookie"]

    def test_other_websites_and_scripts_cannot_use_the_sign_in(self):
        self.assertIn("SameSite=Strict", self.cookie())
        self.assertIn("HttpOnly", self.cookie())
        self.assertNotIn("Secure", self.cookie())  # the local site is plain HTTP


class SignUp(AuthTest):
    def test_new_account_can_sign_in_with_its_password_only(self):
        self.sign_up("newperson", "a-test-password")
        self.assertEqual(self.login("newperson", "a-test-password").status_code, 200)
        self.assertEqual(self.login("newperson", "newperson").status_code, 401)

    def test_new_account_is_always_a_student(self):
        client = self.visitor()
        response = client.post("/api/signup", json={
            "name": "New Person", "username": "New.Person", "password": "a-test-password",
            "role": "admin"})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(client.get("/api/me").get_json()["user"]["role"], "student")

    def test_password_is_not_stored_as_plain_text(self):
        self.sign_up("newperson", "a-test-password")
        saved = self.query("SELECT password_hash FROM users WHERE username = 'newperson'")[0][0]
        self.assertTrue(saved.startswith("pbkdf2:sha256:"))
        self.assertNotIn("a-test-password", saved)

    def test_username_can_be_used_once(self):
        response = self.visitor().post("/api/signup", json={
            "name": "Copy Cat", "username": "STUDENT", "password": "a-test-password"})
        self.assertEqual(response.status_code, 409)

    def test_bad_details_are_refused(self):
        good = {"name": "New Person", "username": "newperson", "password": "a-test-password"}
        for field, value in [("name", "A"), ("username", "ab"), ("username", "has space"),
                             ("password", "x" * 7), ("password", "x" * 129),
                             ("name", "x" * 61), ("username", "x" * 31)]:
            with self.subTest(field=field, length=len(value)):
                response = self.visitor().post("/api/signup", json=good | {field: value})
                self.assertEqual(response.status_code, 400)

    def test_longest_and_shortest_details_are_accepted(self):
        for name, username, password in [("Al", "abc", "x" * 8), ("x" * 60, "y" * 30, "x" * 128)]:
            with self.subTest(username=username):
                response = self.visitor().post("/api/signup", json={
                    "name": name, "username": username, "password": password})
                self.assertEqual(response.status_code, 201)


class Permissions(CampusTest):
    def test_visitors_must_sign_in(self):
        for path in ("me", "tickets", "staff", "appointments", "notifications", "faq",
                     "chat/status", "admin/summary"):
            with self.subTest(path=path):
                self.assertEqual(self.visitor().get(f"/api/{path}").status_code, 401)

    def test_each_role_is_kept_to_its_own_pages(self):
        for username, method, path in [
            ("student", "get", "/api/admin/summary"),
            ("it1", "get", "/api/admin/summary"),
            ("student", "post", "/api/tickets/1/advance"),
            ("student", "post", "/api/availability"),
            ("it1", "post", "/api/tickets"),
            ("admin", "post", "/api/appointments"),
            ("it1", "post", "/api/chat"),
        ]:
            with self.subTest(username=username, path=path):
                response = getattr(self.signed_in(username), method)(path)
                self.assertEqual(response.status_code, 403)


class HostedSettings(unittest.TestCase):
    """The online copy must be stricter than the local one."""

    def start_hosted(self, password, code="import db"):
        env = os.environ | {"RENDER": "true", "CAMPUS_DB": str(TEMP / "hosted.db")}
        env.pop("DEMO_PASSWORD", None)
        if password:
            env["DEMO_PASSWORD"] = password
        return subprocess.run([sys.executable, "-c", code], cwd=ROOT / "backend",
                              env=env, capture_output=True).returncode

    def test_password_rules(self):
        self.assertNotEqual(self.start_hosted(None), 0)
        self.assertNotEqual(self.start_hosted(db.LOCAL_PASSWORD), 0)
        self.assertNotEqual(self.start_hosted("x" * 11), 0)
        self.assertEqual(self.start_hosted("a-long-private-test-value"), 0)

    def test_sign_in_cookie_needs_https(self):
        check = "import app; assert app.app.config['SESSION_COOKIE_SECURE'] is True"
        self.assertEqual(self.start_hosted("a-long-private-test-value", check), 0)


class StartingAgain(unittest.TestCase):
    """The server must start on a database it made before."""

    def setUp(self):
        self.path = TEMP / "again.db"
        self.path.unlink(missing_ok=True)
        patcher = mock.patch.object(db, "DB_PATH", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def rows(self, sql):
        conn = db.connect()
        try:
            return [tuple(row) for row in conn.execute(sql)]
        finally:
            conn.close()

    def test_restart_keeps_the_accounts(self):
        db.init()
        before = self.rows("SELECT * FROM users")
        db.init()
        self.assertEqual(self.rows("SELECT * FROM users"), before)
        self.assertEqual(len(before), len(db.DEMO_USERS))

    def test_database_from_an_older_version_is_updated(self):
        older = db.SCHEMA.replace("due_at TEXT NOT NULL,\n    escalated_at TEXT",
                                  "due_at TEXT NOT NULL")
        self.assertNotIn("escalated_at", older)
        conn = db.connect()
        conn.executescript(older)
        conn.close()
        db.init()
        self.assertIn("escalated_at", [row[1] for row in self.rows("PRAGMA table_info(tickets)")])


if __name__ == "__main__":
    unittest.main()
