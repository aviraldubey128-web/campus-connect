"""Built-in help articles. Shown on the Help list and used by the chat when the AI is off.

General troubleshooting only: no phone numbers, fees or policies. Anything
specific to this campus points to a ticket or an appointment.
"""
import re

# "category" must be one of workflow.CATEGORIES; it prefills a ticket.
FAQ = [
    {
        "id": "wifi",
        "topic": "Wi-Fi",
        "question": "Wi-Fi will not connect or keeps dropping",
        "answer": "Turn Wi-Fi off and on, then restart your device. Forget the network and join it again. "
                  "Move closer to an access point and check whether people nearby have the same problem. "
                  "If it is still broken, raise a ticket with the building, room and time it happens.",
        "category": "Wi-Fi / Network",
        "keywords": ["wifi", "wi-fi", "internet", "network", "connect", "connection", "lan"],
    },
    {
        "id": "computer",
        "topic": "Lab computers",
        "question": "A lab computer or other equipment is not working",
        "answer": "Check that the power and cables are connected, then restart it once. Note any error message "
                  "word for word. Do not open the equipment. Raise a ticket with the lab name and machine number.",
        "category": "Computer / Lab equipment",
        "keywords": ["computer", "lab", "pc", "monitor", "keyboard", "mouse", "printer", "projector", "software"],
    },
    {
        "id": "electrical",
        "topic": "Maintenance",
        "question": "A fan, light or socket is broken",
        "answer": "Do not touch damaged wires or sockets, and keep water away from them. If you see sparks or "
                  "smoke, move away and tell someone nearby at once. Then raise a High priority ticket with the "
                  "building and room.",
        "category": "Electrical / Fan / Light",
        "keywords": ["fan", "light", "bulb", "switch", "socket", "electric", "electrical", "electricity",
                     "power", "spark"],
    },
    {
        "id": "water",
        "topic": "Maintenance",
        "question": "There is a water leak, blocked drain or no water",
        "answer": "Close the tap if you can do so safely and keep electrical items away from the water. "
                  "Raise a ticket with the exact place. Use High priority for a large leak or no water at all, "
                  "and add a photo if it helps.",
        "category": "Plumbing / Water",
        "keywords": ["water", "leak", "leaking", "tap", "drain", "toilet", "plumbing", "pipe", "bathroom",
                     "washroom"],
    },
    {
        "id": "hostel",
        "topic": "Hostel",
        "question": "A problem with my hostel room or the mess",
        "answer": "Raise a ticket describing the problem, with your block and room number. For food concerns, "
                  "add the date and meal. To talk it through, book an appointment with the Hostel Office.",
        "category": "Hostel room / Mess",
        "keywords": ["hostel", "room", "mess", "food", "meal", "roommate", "warden", "bed", "furniture"],
    },
    {
        "id": "idcard",
        "topic": "ID card",
        "question": "I lost or damaged my ID card",
        "answer": "Look through recent places and ask at the desk where you last used it. If it is still missing, "
                  "raise a ticket under Certificates / Academics saying when and where you lost it. Staff will "
                  "tell you the next step.",
        "category": "Certificates / Academics",
        "keywords": ["id", "identity", "card", "lost", "damaged"],
    },
    {
        "id": "certificate",
        "topic": "Academics",
        "question": "I need a certificate, transcript or letter",
        "answer": "Raise a ticket under Certificates / Academics. Say which document you need, what it is for "
                  "and when you need it. You can also book an appointment with the Academic Office.",
        "category": "Certificates / Academics",
        "keywords": ["certificate", "transcript", "bonafide", "letter", "marksheet", "document"],
    },
    {
        "id": "academics",
        "topic": "Academics",
        "question": "A question about marks, courses, attendance or exams",
        "answer": "Check the notices from your course first. For anything about your own record, raise a ticket "
                  "under Certificates / Academics or book an appointment with the Academic Office.",
        "category": "Certificates / Academics",
        "keywords": ["marks", "grade", "result", "course", "attendance", "exam", "exams", "timetable",
                     "syllabus", "registration"],
    },
    {
        "id": "tracking",
        "topic": "Using CampusConnect",
        "question": "How do I follow my complaint?",
        "answer": "Open My complaints. Each ticket shows its ID, status, due time and assigned staff, and "
                  "Notifications tells you when it changes. Overdue tickets are escalated to the admin.",
        "category": None,
        "keywords": ["status", "track", "ticket", "complaint", "overdue", "escalate", "escalated"],
    },
    {
        "id": "appointment",
        "topic": "Using CampusConnect",
        "question": "How do I book or cancel an appointment?",
        "answer": "Use Book an appointment: choose a staff member, a free time and say what you need. To cancel, "
                  "use the button under Upcoming appointments.",
        "category": None,
        "keywords": ["appointment", "book", "booking", "slot", "meet", "cancel"],
    },
]


def match(text):
    """The article sharing the most keywords with the text, or None."""
    words = set(re.findall(r"[a-z0-9]+", text.lower().replace("wi-fi", "wifi")))
    scored = [(len(words & set(item["keywords"])), item) for item in FAQ]
    score, best = max(scored, key=lambda pair: pair[0])
    return best if score else None
