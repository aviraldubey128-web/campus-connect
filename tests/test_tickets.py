"""Raising complaints, sending them to the right team, progress and overdue tickets."""
import io
import os
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from helpers import CampusTest, campus, db

import workflow


class RaisingTickets(CampusTest):
    def test_each_category_goes_to_the_right_department(self):
        student = self.signed_in("student")
        expected = {
            "Wi-Fi / Network": ("IT", "IT Staff (primary)"),
            "Computer / Lab equipment": ("IT", "IT Staff (primary)"),
            "Electrical / Fan / Light": ("Maintenance", "Maintenance Staff (primary)"),
            "Plumbing / Water": ("Maintenance", "Maintenance Staff (primary)"),
            "Hostel room / Mess": ("Hostel", "Hostel Office"),
            "Certificates / Academics": ("Academics", "Academic Office"),
        }
        offered = student.get("/api/me").get_json()["categories"]
        self.assertEqual(set(offered), set(expected))
        for category, (department, assignee) in expected.items():
            with self.subTest(category=category):
                ticket = self.raise_ticket(student, category)
                self.assertEqual(ticket["department"], department)
                self.assertEqual(ticket["assignee"], assignee)
                self.assertEqual(ticket["status"], "Assigned")

    def test_ticket_codes_count_up(self):
        student = self.signed_in("student")
        self.assertEqual(self.raise_ticket(student)["code"], "CC-0001")
        self.assertEqual(self.raise_ticket(student)["code"], "CC-0002")

    def test_deadline_depends_on_priority(self):
        student = self.signed_in("student")
        for priority, hours in {"High": 4, "Medium": 24, "Low": 72}.items():
            with self.subTest(priority=priority):
                ticket = self.raise_ticket(student, priority=priority)
                allowed = (datetime.fromisoformat(ticket["due_at"])
                           - datetime.fromisoformat(ticket["created_at"]))
                self.assertEqual(allowed.total_seconds(), hours * 3600)

    def test_demo_deadline_setting(self):
        with mock.patch.dict(os.environ, CAMPUS_DEADLINE_MINUTES="2"):
            ticket = self.raise_ticket(self.signed_in("student"))
        allowed = (datetime.fromisoformat(ticket["due_at"])
                   - datetime.fromisoformat(ticket["created_at"]))
        self.assertEqual(allowed.total_seconds(), 120)

    def test_bad_details_are_refused(self):
        student = self.signed_in("student")
        good = {"category": "Wi-Fi / Network", "priority": "High", "description": "It is broken"}
        for field, value in [("category", "Parking"), ("priority", "Urgent"),
                             ("description", "four"), ("description", "x" * 1001)]:
            with self.subTest(field=field):
                response = student.post("/api/tickets", data=good | {field: value})
                self.assertEqual(response.status_code, 400)
        self.assertEqual(student.get("/api/tickets").get_json(), [])


class BackupStaff(CampusTest):
    def set_available(self, username, available):
        response = self.signed_in(username).post(
            "/api/availability", json={"available": available})
        self.assertEqual(response.status_code, 200)

    def test_backup_gets_the_ticket_when_primary_is_away(self):
        self.set_available("it1", False)
        ticket = self.raise_ticket(self.signed_in("student"))
        self.assertEqual(ticket["assignee"], "IT Staff (backup)")

    def test_ticket_waits_until_someone_is_back(self):
        self.set_available("it1", False)
        self.set_available("it2", False)
        student = self.signed_in("student")
        ticket = self.raise_ticket(student)
        self.assertEqual((ticket["status"], ticket["assignee"]), ("Open", None))
        self.set_available("it2", True)
        ticket = student.get("/api/tickets").get_json()[0]
        self.assertEqual((ticket["status"], ticket["assignee"]),
                         ("Assigned", "IT Staff (backup)"))

    def test_coming_back_does_not_reopen_finished_tickets(self):
        student = self.signed_in("student")
        self.raise_ticket(student)
        self.query("UPDATE tickets SET status = 'Resolved'")
        self.set_available("it1", False)
        self.set_available("it1", True)
        self.assertEqual(student.get("/api/tickets").get_json()[0]["status"], "Resolved")

    def test_availability_must_be_yes_or_no(self):
        for value in ("false", 0, None):
            with self.subTest(value=value):
                response = self.signed_in("it1").post(
                    "/api/availability", json={"available": value})
                self.assertEqual(response.status_code, 400)


class Progress(CampusTest):
    def advance(self, client, ticket, status):
        return client.post(f"/api/tickets/{ticket['id']}/advance", json={"to": status}).status_code

    def test_ticket_from_start_to_finish(self):
        student, staff = self.signed_in("student"), self.signed_in("it1")
        ticket = self.raise_ticket(student)
        # The staff button is drawn from next_status.
        for step in ("In Progress", "Resolved"):
            self.assertEqual(staff.get("/api/tickets").get_json()[0]["next_status"], step)
            self.assertEqual(self.advance(staff, ticket, step), 200)
        ticket = student.get("/api/tickets").get_json()[0]
        self.assertIsNone(ticket["next_status"])
        self.assertEqual([step["status"] for step in ticket["history"]],
                         ["Open", "Assigned", "In Progress", "Resolved"])
        self.assertEqual(self.messages(student), [  # newest first
            "CC-0001 is now Resolved", "CC-0001 is now In Progress",
            "CC-0001 was assigned to IT"])
        self.assertIn("CC-0001 was assigned to you", self.messages(staff))

    def test_steps_cannot_be_skipped_or_repeated(self):
        staff = self.signed_in("it1")
        ticket = self.raise_ticket(self.signed_in("student"))
        self.assertEqual(self.advance(staff, ticket, "Resolved"), 409)
        self.assertEqual(self.advance(staff, ticket, "In Progress"), 200)
        self.assertEqual(self.advance(staff, ticket, "In Progress"), 409)

    def test_updates_sent_together_happen_once(self):
        student = self.signed_in("student")
        for _ in range(5):
            ticket = self.raise_ticket(student)
            clients = [self.signed_in("it1") for _ in range(8)]
            codes = self.at_once([
                lambda c=c: self.advance(c, ticket, "In Progress") for c in clients])
            self.assertEqual((codes.count(200), codes.count(409)), (1, 7))
            steps = [s["status"] for s in student.get("/api/tickets").get_json()[0]["history"]]
            self.assertEqual(steps, ["Open", "Assigned", "In Progress"])

    def test_late_update_cannot_move_a_ticket_backwards(self):
        self.raise_ticket(self.signed_in("student"))
        before = self.query("SELECT * FROM tickets")[0]
        self.query("UPDATE tickets SET status = 'Resolved'")
        conn = db.connect()
        self.addCleanup(conn.close)
        with conn:
            self.assertFalse(workflow.advance(conn, before))
        self.assertEqual(self.query("SELECT status FROM tickets")[0][0], "Resolved")

    def test_other_websites_cannot_update_with_a_form(self):
        ticket = self.raise_ticket(self.signed_in("student"))
        response = self.signed_in("it1").post(
            f"/api/tickets/{ticket['id']}/advance", data={"to": "In Progress"})
        self.assertEqual(response.status_code, 409)

    def test_only_the_assigned_staff_member_can_update(self):
        ticket = self.raise_ticket(self.signed_in("student"))
        self.assertEqual(self.advance(self.signed_in("maint1"), ticket, "In Progress"), 404)

    def test_who_can_see_a_ticket(self):
        self.raise_ticket(self.signed_in("student"))
        for username, count in {"student": 1, "it1": 1, "maint1": 0, "admin": 1}.items():
            with self.subTest(username=username):
                tickets = self.signed_in(username).get("/api/tickets").get_json()
                self.assertEqual(len(tickets), count)
        self.assertEqual(self.sign_up("other").get("/api/tickets").get_json(), [])


class Photos(CampusTest):
    def test_only_people_on_the_ticket_can_open_the_photo(self):
        photo = b"test image bytes"
        ticket = self.raise_ticket(self.signed_in("student"),
                                   image=(io.BytesIO(photo), "../../fan.png"))
        self.assertRegex(ticket["image"], r"^/uploads/[0-9a-f]{32}\.png$")
        for username, status in {"student": 200, "it1": 200, "admin": 200, "maint1": 404}.items():
            with self.subTest(username=username):
                with self.signed_in(username).get(ticket["image"]) as response:
                    self.assertEqual(response.status_code, status)
                    if status == 200:
                        self.assertEqual(response.data, photo)
        self.assertEqual(self.visitor().get(ticket["image"]).status_code, 401)

    def send(self, name, content=b"test"):
        return self.signed_in("student").post("/api/tickets", data={
            "category": "Wi-Fi / Network", "priority": "Low", "description": "It is broken",
            "image": (io.BytesIO(content), name)}).status_code

    def test_other_file_types_are_refused(self):
        for name in ("page.html", "drawing.svg", "noextension"):
            with self.subTest(name=name):
                self.assertEqual(self.send(name), 400)
        self.assertFalse(campus.UPLOADS.exists())

    def test_capital_letters_in_the_file_type_are_fine(self):
        self.assertEqual(self.send("PHOTO.JPG"), 201)

    def test_photos_over_5_mb_are_refused(self):
        fields = {"category": "Wi-Fi / Network", "priority": "Low", "description": "It is broken"}
        start = "".join(f'--test\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'
                        for name, value in fields.items())
        start += '--test\r\nContent-Disposition: form-data; name="image"; filename="a.png"\r\n\r\n'
        for megabytes, status in ((4, 201), (5, 413)):
            with self.subTest(megabytes=megabytes):
                photo = b"x" * (megabytes * 1024 * 1024)
                response = self.signed_in("student").post(
                    "/api/tickets", data=start.encode() + photo + b"\r\n--test--\r\n",
                    content_type="multipart/form-data; boundary=test")
                self.assertEqual(response.status_code, status)


class Escalation(CampusTest):
    def make_late(self):
        self.query("UPDATE tickets SET due_at = '2020-01-01T00:00:00+00:00'")

    def test_overdue_ticket_is_escalated_once(self):
        student, admin = self.signed_in("student"), self.signed_in("admin")
        self.assertFalse(self.raise_ticket(student)["overdue"])
        self.make_late()
        for _ in range(3):
            ticket = student.get("/api/tickets").get_json()[0]
        self.assertTrue(ticket["overdue"])
        steps = [step["status"] for step in ticket["history"]]
        self.assertEqual(steps.count("Escalated to admin"), 1)
        self.assertEqual(self.messages(admin), ["CC-0001 is overdue (IT)"])
        self.assertIn("CC-0001 was escalated to the admin", self.messages(student))
        self.assertIn("CC-0001 is overdue and was escalated",
                      self.messages(self.signed_in("it1")))

    def test_resolved_ticket_is_never_escalated(self):
        student = self.signed_in("student")
        self.raise_ticket(student)
        self.query("UPDATE tickets SET status = 'Resolved'")
        self.make_late()
        self.assertFalse(student.get("/api/tickets").get_json()[0]["overdue"])
        self.assertEqual(self.messages(self.signed_in("admin")), [])

    def test_overdue_ticket_with_nobody_assigned(self):
        self.query("UPDATE users SET available = 0 WHERE department = 'IT'")
        student = self.signed_in("student")
        self.raise_ticket(student)
        self.make_late()
        response = student.get("/api/tickets")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()[0]["overdue"])

    def test_ticket_in_progress_escalates_and_stops_being_overdue_when_resolved(self):
        student, staff, admin = map(self.signed_in, ("student", "it1", "admin"))
        path = f"/api/tickets/{self.raise_ticket(student)['id']}/advance"
        staff.post(path, json={"to": "In Progress"})
        self.make_late()
        for overdue in (True, False):
            ticket = student.get("/api/tickets").get_json()[0]
            summary = admin.get("/api/admin/summary").get_json()
            it = next(row for row in summary["departments"] if row["department"] == "IT")
            self.assertEqual(ticket["overdue"], overdue)
            self.assertEqual(summary["totals"]["Overdue"], int(overdue))
            self.assertEqual((it["open"], it["resolved"], it["overdue"]),
                             (1, 0, 1) if overdue else (0, 1, 0))
            staff.post(path, json={"to": "Resolved"})

    @unittest.skipUnless(hasattr(time, "tzset"), "needs a system that can change time zone")
    def test_deadline_is_the_same_in_every_time_zone(self):
        student = self.signed_in("student")
        try:
            for zone in ("Asia/Kolkata", "America/New_York"):
                with self.subTest(zone=zone), mock.patch.dict(os.environ, TZ=zone):
                    time.tzset()
                    self.raise_ticket(student)
                    for minutes, overdue in ((5, False), (-5, True)):
                        due = datetime.now(timezone.utc) + timedelta(minutes=minutes)
                        self.query("UPDATE tickets SET due_at = ? WHERE escalated_at IS NULL",
                                   (due.isoformat(),))
                        ticket = student.get("/api/tickets").get_json()[0]
                        self.assertEqual(ticket["overdue"], overdue)
        finally:
            time.tzset()

    def test_admin_dashboard_totals(self):
        student = self.signed_in("student")
        self.raise_ticket(student)
        self.make_late()
        self.raise_ticket(student, "Plumbing / Water")
        self.query("UPDATE tickets SET status = 'Resolved' WHERE department = 'Maintenance'")
        data = self.signed_in("admin").get("/api/admin/summary").get_json()
        self.assertEqual(data["totals"], {
            "Open": 0, "Assigned": 1, "In Progress": 0, "Resolved": 1, "Overdue": 1})
        rows = {row["department"]: row for row in data["departments"]}
        self.assertEqual(rows["IT"],
                         {"department": "IT", "open": 1, "resolved": 0, "overdue": 1})
        self.assertEqual(rows["Maintenance"],
                         {"department": "Maintenance", "open": 0, "resolved": 1, "overdue": 0})


if __name__ == "__main__":
    unittest.main()
