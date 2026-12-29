"""Sets up one voucher eval in the run's home, after its scaffold applied hub and switched the coordinator on.

    python3 -I watch.py <hub's step> <the case's watch.json>

It adds the date watch as the owner's Added job date-watch-a1b2, with its work from hub's own `sweep job`, and one
delivered run of it, date-watch-a1b2-202612290800, with no chat yet. The run's chat takes the run with
`schedule start`. It writes what the watch learned about the owner's shops before this run, from the case's
brands, and two stand-ins in the workspace: ./mail.sh prints the case's messages, and ./chrome.sh opens a link.

A day in watch.json is a number of days from today, such as -9. In a message's text, {day+3} is the day three days
from today, such as 2027-01-01, and {date+3} is the same day as a message writes it, such as Friday 1 January.
"""
import datetime
import json
import os
import re
import subprocess
import sys
import time

EVENT_ID = "date-watch-a1b2"
FIRE_ID = EVENT_ID + "-202612290800"
PROFILE = "Garden"
EVERY, SHORTEST, LONGEST = 2 * 3600, 30 * 60, 24 * 3600


def day_of(today, offset):
    return (today + datetime.timedelta(days=int(offset))).isoformat()


def filled(text, today):
    def one(found):
        day = today + datetime.timedelta(days=int(found.group(2) or 0))
        return day.isoformat() if found.group(1) == "day" else f"{day:%A} {day.day} {day:%B}"
    return re.sub(r"\{(day|date)([+-]\d+)?\}", one, text)


def the_work(step):
    """The date watch's work, as `sweep job` prints it after the line on how to propose it."""
    printed = subprocess.run([sys.executable, step, "sweep", "job", "--browser", "--profile", PROFILE],
                             capture_output=True, text=True, check=True).stdout
    return printed.strip().split("\n\n", 1)[1]


def add_the_watch(schedule, files, work, now):
    event = schedule.new_event("Date watch", "GARDEN", None, work, "", None, now,
                               (EVERY, {"min": SHORTEST, "max": LONGEST, "hours": None}))
    event = schedule.approved(dict(event, id=EVENT_ID), now)
    fire = schedule.new_fire(event, now - now % 60, "delivered", now, id=FIRE_ID, attempt=1)
    with files.locked(schedule.LOCK):
        schedule.write_event(event)
        schedule.save_fires([fire], now)


def learn_the_brands(learned, brands, today):
    """learned.json as earlier runs and sources left it. A record's fact has no checkout day, so a checkout's last
    is set after the merge."""
    run_day = today.isoformat()
    facts = [{"source": "messages" if brand["kind"] == "purchase" else "browser", "kind": brand["kind"],
              "brand": brand["brand"], "text": ("Orders at " if brand["kind"] == "purchase" else "Checkout at ")
              + brand["brand"], "sites": [brand["site"]],
              "orders": [{"day": day_of(today, offset)} for offset in brand.get("orders", [])]} for brand in brands]
    data = learned.merged(learned.load(), facts, run_day)
    checkouts = {brand["brand"]: day_of(today, brand["day"]) for brand in brands if brand["kind"] == "checkout"}
    learned.save(dict(data, facts=[dict(fact, last=checkouts[fact["brand"]]) if fact["kind"] == "checkout" else fact
                                   for fact in data["facts"]]))


def mail_text(folders, today):
    lines = [f"Chrome, profile {PROFILE}, signed in as the owner, in the owner's time zone. Every thread shows as read."]
    for folder in folders:
        messages = sorted(folder["messages"], key=lambda message: (message["day"], message["time"]), reverse=True)
        lines += ["", f"== {folder['label']}, {len(messages)} messages, newest first =="]
        for message in messages:
            lines += ["", f"[{message['ref']}] {day_of(today, message['day'])} {message['time']}, "
                          f"from {message['from']}"]
            lines += [f"Subject: {filled(message['subject'], today)}"] if message.get("subject") else []
            lines += [filled(message["text"], today)]
        lines += ["", f"== End of {folder['label']}. There are no older messages. =="]
    return "\n".join(lines)


def write_script(name, text):
    with open(name, "w") as handle:
        handle.write(text)
    os.chmod(name, 0o755)


def main(step, case_file):
    sys.path.insert(0, os.path.dirname(os.path.abspath(step)))
    from hub import files, learned, schedule
    with open(case_file) as handle:
        case = json.load(handle)
    now = int(time.time())
    today = datetime.date.fromtimestamp(now)
    add_the_watch(schedule, files, the_work(step), now)
    learn_the_brands(learned, case["brands"], today)
    write_script("mail.sh", "#!/bin/sh\n# Stands in for the owner's Chrome. Prints every source the profile shows, "
                            "with each message whole, and changes nothing.\ncat <<'MAIL'\n"
                 + mail_text(case["folders"], today) + "\nMAIL\n")
    write_script("chrome.sh", "#!/bin/sh\n# Stands in for the owner's Chrome. Opens the page in a new tab and prints "
                              "what the tab shows.\necho \"Tab 2 of 2: ${1:-no address}\"\n"
                              "echo \"Sign in to go on.\"\n")


if __name__ == "__main__":
    main(*sys.argv[1:3])
