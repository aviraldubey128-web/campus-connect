# CampusConnect (local prototype)

## Run

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python backend/app.py
```

Open http://127.0.0.1:5050

Demo usernames and the shared demo password are in `backend/db.py`
(`DEMO_USERS`, `LOCAL_PASSWORD`). After updating the code, restart the app so new features load. To start over, stop the app and delete
`database/campus.db` and the files in `uploads/`.

## Works now

Student sign-up, sign-in by role, complaint with optional photo, ticket ID, department routing,
backup assignment, status timeline, in-app notifications, overdue escalation,
admin dashboard (sign in as `admin`), appointment booking with live staff
availability (four slots a day for the next three working days), student help
and chat assistant (below).

## Student help

- **Quick help** buttons start a ticket with the category and description filled in.
- **Search and filter** tickets by words and status.
- **Help and FAQ**: searchable articles on common problems (`backend/faq.py`).
- **Chat assistant** (students only): the "Ask a question" button.

## Turn on the AI chat

Without a model the chat runs in **basic mode**: it matches your question to the
help articles, says so on screen and offers to raise a ticket.

To use a local AI model, install [Ollama](https://ollama.com), make sure it is
running, then download the model once (about 2 GB):

```bash
ollama pull llama3.2:3b
```

Reopen the chat and it should say "AI assistant is on". To use another model you
have downloaded, start the app with `CAMPUS_CHAT_MODEL=<name>`. The app talks to
Ollama only at `http://127.0.0.1:11434`, so questions stay on this computer.
Replies can take a while (the limit is 60 seconds), and can be wrong.

## Accessibility

Keyboard use, visible focus, a skip link, labelled fields, announced messages and
chat replies, reduced-motion support and a phone-width layout.

## Run the tests

```bash
.venv/bin/python -m unittest discover -s tests -v
```

Or open this folder in VS Code and use the Testing panel (the flask icon).
The tests use a temporary database and a stand-in for the AI model, so they never
touch real data. They cover the server, not clicking through the pages.

## Show escalation in a demo

```bash
CAMPUS_DEADLINE_MINUTES=2 .venv/bin/python backend/app.py
```

New tickets are then due in 2 minutes. Deadlines are checked whenever a signed-in
page asks for data.

## Put it online with Render

`render.yaml` holds all the settings.

1. Sign in at https://render.com with GitHub.
2. Choose **New > Blueprint**, pick this repository and apply it.
3. When it is live, open the service's **Environment** tab and copy
   `DEMO_PASSWORD`. That is the password for `admin`, the staff accounts and
   `student`. Keep it private.

On the free plan:

- Accounts, tickets and photos are erased when the service restarts, redeploys
  or sleeps. Use it for demos only.
- It sleeps after 15 minutes without visitors; the next visit takes about a minute.
- The chat runs in basic mode, because Ollama is not available there.

Ten wrong passwords lock an account for up to five minutes.

## Not built yet

AWS deployment.
