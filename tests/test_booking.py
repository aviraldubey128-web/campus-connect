"""Appointment slots, booking and cancelling."""
import unittest
from datetime import datetime

from helpers import CampusTest

import booking


class Slots(unittest.TestCase):
    def test_next_three_working_days_without_sunday(self):
        friday = datetime(2026, 1, 2, 9, 0)
        slots = booking.open_slots(friday)
        self.assertEqual(sorted({slot[:10] for slot in slots}),
                         ["2026-01-03", "2026-01-05", "2026-01-06"])
        self.assertEqual([slot[11:] for slot in slots[:4]], ["10:00", "11:00", "14:00", "15:00"])
        self.assertEqual(len(slots), 12)


class Booking(CampusTest):
    def setUp(self):
        super().setUp()
        self.student = self.signed_in("student")
        self.staff_id = self.user_id("it1")
        self.slot = booking.open_slots()[-1]

    def book(self, client, **changes):
        details = {"staff": self.staff_id, "slot": self.slot, "purpose": "Laptop help"} | changes
        return client.post("/api/appointments", json=details).status_code

    def free_slots(self, client):
        staff = {s["id"]: s for s in client.get("/api/staff").get_json()}
        return [slot["value"] for slot in staff[self.staff_id]["slots"]]

    def test_booking_shows_for_both_people_and_takes_the_slot(self):
        self.assertIn(self.slot, self.free_slots(self.student))
        self.assertEqual(self.book(self.student), 201)
        self.assertNotIn(self.slot, self.free_slots(self.student))
        for client in (self.student, self.signed_in("it1")):
            self.assertEqual([a["slot"] for a in client.get("/api/appointments").get_json()],
                             [self.slot])

    def test_no_double_booking(self):
        self.assertEqual(self.book(self.student), 201)
        # Another student, same staff member and time.
        self.assertEqual(self.book(self.sign_up("other")), 409)
        # Same student, another staff member at that time.
        self.assertEqual(self.book(self.student, staff=self.user_id("maint1")), 409)

    def test_bad_details_are_refused(self):
        for changes in ({"slot": "2020-01-01T10:00"}, {"purpose": "x"},
                        {"staff": self.user_id("admin")}):
            with self.subTest(changes=changes):
                self.assertEqual(self.book(self.student, **changes), 400)

    def test_staff_who_are_away_cannot_be_booked(self):
        self.signed_in("it1").post("/api/availability", json={"available": False})
        self.assertEqual(self.free_slots(self.student), [])
        self.assertEqual(self.book(self.student), 409)

    def test_cancelling_frees_the_slot(self):
        self.book(self.student)
        path = f"/api/appointments/{self.student.get('/api/appointments').get_json()[0]['id']}/cancel"
        # A stranger cannot cancel it.
        self.assertEqual(self.signed_in("maint1").post(path, json={}).status_code, 404)
        self.assertEqual(self.student.post(path, json={}).status_code, 200)
        self.assertEqual(self.student.get("/api/appointments").get_json(), [])
        self.assertIn(self.slot, self.free_slots(self.student))
        self.assertEqual(self.book(self.sign_up("other")), 201)


if __name__ == "__main__":
    unittest.main()
