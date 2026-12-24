"""Study and helpdesk chat using a local Ollama model, with the FAQ as a fallback."""
import http.client
import json
import os
import threading
import urllib.request

from faq import FAQ, match

OLLAMA_URL = "http://127.0.0.1:11434"
MODEL = os.environ.get("CAMPUS_CHAT_MODEL") or "llama3.2:3b"
TIMEOUT_SECONDS = 60
MAX_MESSAGE = 500
MAX_HISTORY = 8
MAX_HISTORY_ITEM = 2000

SYSTEM_PROMPT = (
    "You are the CampusConnect assistant for university students. You do two jobs equally well.\n"
    "Job 1, tutor: answer any general question, such as physics, maths, programming, writing, "
    "careers or study tips. Always give a real answer with a short example when it helps. Never "
    "refuse because you are a helpdesk.\n"
    "Job 2, helpdesk: help with campus problems using the help articles below.\n"
    "Be brief and clear, and write plain text without Markdown.\n"
    "Never make up anything specific to this campus: no names, phone numbers, emails, places, "
    "websites, fees, dates, timings, rules or policies. If asked for one, say you do not know and "
    "suggest raising a ticket or booking an appointment in CampusConnect.\n"
    "You cannot create, change or look up tickets or appointments yourself. To raise a ticket, the "
    "student fills in the Raise a complaint form on this page: choose a Category, choose a "
    "Priority (Low, Medium or High), describe the problem and place, add a photo if useful, then "
    "press Submit complaint.\n"
    "If someone may be in danger, tell them to get help from a person nearby or emergency "
    "services straight away.\n"
    "Ticket categories: " + ", ".join(sorted({f["category"] for f in FAQ if f["category"]})) + ".\n"
    "Help articles:\n" + "\n".join(f"- {f['question']}: {f['answer']}" for f in FAQ)
)

# A local model is slow, so only a few replies are generated at once.
_slots = threading.BoundedSemaphore(2)
# Ignore any system proxy: Ollama is on this machine.
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _call(path, payload=None, timeout=TIMEOUT_SECONDS):
    request = urllib.request.Request(
        OLLAMA_URL + path,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Content-Type": "application/json"},
    )
    with _opener.open(request, timeout=timeout) as response:
        return json.load(response)


def available():
    """True if Ollama is running and has the model downloaded."""
    wanted = MODEL if ":" in MODEL else MODEL + ":latest"
    try:
        models = _call("/api/tags", timeout=2)["models"]
        return any(m["name"] == wanted for m in models)
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
        return False


def clean_history(history):
    """The last few well-formed turns; anything else is dropped."""
    if not isinstance(history, list):
        return []
    return [
        {"role": turn["role"], "content": turn["content"][:MAX_HISTORY_ITEM]}
        for turn in history[-MAX_HISTORY:]
        if isinstance(turn, dict) and turn.get("role") in ("user", "assistant")
        and isinstance(turn.get("content"), str)
    ]


def ask_model(message, history):
    """The model's reply, or None if it cannot answer right now."""
    if not _slots.acquire(blocking=False):
        return None
    try:
        data = _call("/api/chat", {
            "model": MODEL,
            "stream": False,
            # Low temperature: small models make fewer mistakes with it.
            "options": {"num_predict": 500, "temperature": 0.2},
            "messages": [{"role": "system", "content": SYSTEM_PROMPT}, *history,
                         {"role": "user", "content": message}],
        })
        return str(data["message"]["content"]).strip() or None
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
        return None
    finally:
        _slots.release()


def answer(message, history):
    article = match(message)
    reply = ask_model(message, clean_history(history))
    if reply:
        return {"mode": "ai", "reply": reply, "category": article and article["category"]}
    if article:
        reply = f"{article['question']}\n\n{article['answer']}"
    else:
        reply = ("I could not find a help article for that. In basic mode I can only answer from "
                 "the built-in help, so please raise a ticket or book an appointment.")
    return {"mode": "basic", "reply": reply, "category": article and article["category"]}
