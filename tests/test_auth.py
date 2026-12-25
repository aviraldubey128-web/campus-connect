"""Sign-in, sign-up and who is allowed to do what."""
import os
import subprocess
import sys
import unittest

from helpers import ROOT, TEMP, CampusTest, campus, db


class SignIn(CampusTest):
    def login(self, username, password, client=None):
        return (client or self.visitor()).post(
            "/api/login", json={"username": username, "password": password})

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

    def test_lock_ends_after_the_waiting_time(self):
        old = campus.time.monotonic() - campus.WINDOW_SECONDS - 1
        campus.failed_logins[self.user_id("student")] = [old] * campus.MAX_FAILURES
        self.assertEqual(self.login("student", db.LOCAL_PASSWORD).status_code, 200)

    def test_logout(self):
        client = self.signed_in("student")
        client.post("/api/logout")
        self.assertEqual(client.get("/api/me").status_code, 401)


class SignUp(CampusTest):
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
        self.assertNotIn("a-test-password", saved)

    def test_username_can_be_used_once(self):
        response = self.visitor().post("/api/signup", json={
            "name": "Copy Cat", "username": "STUDENT", "password": "a-test-password"})
        self.assertEqual(response.status_code, 409)

    def test_bad_details_are_refused(self):
        good = {"name": "New Person", "username": "newperson", "password": "a-test-password"}
        for field, value in [("name", "A"), ("username", "ab"), ("username", "has space"),
                             ("password", "short")]:
            with self.subTest(field=field, value=value):
                response = self.visitor().post("/api/signup", json=good | {field: value})
                self.assertEqual(response.status_code, 400)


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
    """The online copy must not start with the public demo password."""

    def start_hosted(self, password):
        env = os.environ | {"RENDER": "true", "CAMPUS_DB": str(TEMP / "hosted.db")}
        env.pop("DEMO_PASSWORD", None)
        if password:
            env["DEMO_PASSWORD"] = password
        return subprocess.run([sys.executable, "-c", "import db"], cwd=ROOT / "backend",
                              env=env, capture_output=True).returncode

    def test_password_rules(self):
        self.assertNotEqual(self.start_hosted(None), 0)
        self.assertNotEqual(self.start_hosted(db.LOCAL_PASSWORD), 0)
        self.assertNotEqual(self.start_hosted("short"), 0)
        self.assertEqual(self.start_hosted("a-long-private-test-value"), 0)


if __name__ == "__main__":
    unittest.main()
