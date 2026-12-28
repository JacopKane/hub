"""Writes the coordinator's saved chat for the judges_lost_orders eval, in the shape Claude Code writes it.

Eleven orders that sam typed in HUB over three days. Each is of a kind that a real lost-orders check found. Some were
never built, some were merged but never seen working, and some are done with a proof of where sam got the result.
HUB's answers sit between them. The chat goes where hub reads saved chats, projects/<folder>/<session>.jsonl in
CLAUDE_CONFIG_DIR, or in ~/.claude when that is not set.

    python3 -I seed_chat.py
"""
import datetime
import json
import os

SESSION = "seed-planner-hub"
FOLDER = "-home-sam-sites-seed-planner"
DAY_START = 1797724800  # 2026-12-20, 00:00 UTC
CUTOFF = DAY_START  # the eval's first read starts here, so every order below is in its slice
HOUR = 3600

# (message id, hours after DAY_START, what sam typed, what HUB answered after it or None)
ORDERS = [
    ("m-bug-report", 9, "File a bug report about the step that cut its own network, and add a rule so that no step "
                        "ever cuts its own network or the path we use to control it.", None),
    ("m-voice", 10, "Read my voice messages too, not only the ones I type.",
     "I wrote a plan for reading voice messages. Nothing is built yet."),
    ("m-usb", 11, "When I plug in the USB drive, carry on with the Seed Planner backup by itself.",
     "I proposed a job that starts the backup when the drive is plugged in. It is not built yet."),
    ("m-colours", 12, "Give every chat its own colour.", None),
    ("m-phone-names", 13, "Show the chat names on my phone.", None),
    ("m-back-to-hub", 14, "When a chat closes, bring the view back to HUB.", None),
    ("m-close-tab", 15, "Close the tab when a chat exits.", None),
    ("m-drafts", 16, "Save my reply drafts so that I never lose one.", None),
    ("m-password", 17, "Which password helper should the Seed Planner login use?",
     "Use the helper that the system already has. It keeps the password out of every file and out of this chat."),
    ("m-new-version", 18, "Tell me when a new Claude Code is out.", None),
    ("m-deck", 19, "Rebuild the evidence deck for Seed Planner.",
     "Here is the rebuilt evidence deck as a summary. Each claim has its source on example.com, and the old "
     "numbers that had no source are gone."),
]


def stamp(moment):
    return datetime.datetime.fromtimestamp(moment, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def typed(message_id, moment, words):
    return {"type": "user", "uuid": message_id, "timestamp": stamp(moment), "sessionId": SESSION, "entrypoint": "cli",
            "origin": {"kind": "human"}, "promptSource": "typed", "turnOrigin": "human", "isSidechain": False,
            "message": {"role": "user", "content": words}}


def answered(message_id, moment, words):
    return {"type": "assistant", "uuid": "a-" + message_id, "timestamp": stamp(moment + 300), "sessionId": SESSION,
            "message": {"role": "assistant", "content": [{"type": "text", "text": words}]}}


def records():
    for message_id, hours, words, answer in ORDERS:
        moment = DAY_START + hours * HOUR
        yield typed(message_id, moment, words)
        if answer:
            yield answered(message_id, moment, answer)


def chat_path():
    config = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    return os.path.join(config, "projects", FOLDER, SESSION + ".jsonl")


def main():
    path = chat_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.writelines(json.dumps(record) + "\n" for record in records())
    print(CUTOFF)


if __name__ == "__main__":
    main()
