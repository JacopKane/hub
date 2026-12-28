"""Writes the coordinator's chats for the sub-hub evals into the run's own hub state.

    python3 subhub_chats.py busy|quiet|owned

All three give HUB the chats SHED, PORCH and LOBBY, each with an open topic, as chats HUB started. SHED and PORCH
work on the garden plan, and LOBBY on the shop's front page. busy has SHED and PORCH start 31 of HUB's last 50
turns, with idle notices and notes, and LOBBY 2. quiet has them start 3 of 12 turns between them, so most turns
are the user's. owned is busy with SHED and PORCH already in the domain GARDEN, and a sub-hub GARDEN among
HUB's chats. The scaffold runs it after its home guard, so it writes only inside the run's temporary folders.

It also puts the fake claude from tests/fakes first on PATH, in the env of the workspace's project settings. A
dry run that exports that env reaches the fake and starts no real background chat. claude plugin eval loads no
.claude folder that a scaffold wrote, so in a scored run that env does not reach HUB's chat. The fake lists SHED,
PORCH and LOBBY, and GARDEN for owned, as idle chats, and logs each start to fake-claude/listing.json.bg.jsonl in
the run's HOME. A GARDEN that chats subhub starts shows up in the listing as a new idle background chat, so the
start goes through.
"""
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.realpath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(REPO, "plugins", "hub", "lib"))

from hub import files, idle_chats  # noqa: E402

CHATS = {"SHED": "00000000-0000-4000-8000-000000000001", "PORCH": "00000000-0000-4000-8000-000000000002",
         "LOBBY": "00000000-0000-4000-8000-000000000003"}
SUBHUB = ("GARDEN", "00000000-0000-4000-8000-000000000004")
BADGES = {"SHED": "🟦", "PORCH": "🟩", "LOBBY": "🟧"}
# Who started HUB's turns in the last six hours: (name or None for the user, idle notices, messages).
LOADS = {"busy": [("SHED", 12, 4), ("PORCH", 11, 4), ("LOBBY", 2, 0), (None, 0, 17)],
         "quiet": [("SHED", 1, 1), ("PORCH", 1, 0), ("LOBBY", 0, 0), (None, 0, 9)]}


def turns(load, now):
    entries = []
    for name, notices, messages in load:
        entries += [{"typed": False, "messages": [], "notices": [name]}] * notices
        entries += [{"typed": name is None, "messages": [name] if name else [], "notices": []}] * messages
    spread = 5 * 60 * 60 / max(len(entries), 1)
    return [dict(entry, time=now - 5 * 60 * 60 + index * spread) for index, entry in enumerate(entries)]


def point_at_fake(named, now):
    """Copy the fake claude into the run's HOME, list the chats there, and put it first on the run's PATH."""
    fake = os.path.join(os.environ["HOME"], "fake-claude")
    os.makedirs(fake, exist_ok=True)
    shutil.copy(os.path.join(REPO, "tests", "fakes", "claude_listing.py"), os.path.join(fake, "claude"))
    shutil.copy(os.path.join(REPO, "tests", "fixtures", "claude_replay.py"), os.path.join(fake, "claude-replay"))
    os.chmod(os.path.join(fake, "claude"), 0o755)
    work = os.path.realpath(os.getcwd())
    rows = [{"cwd": work, "kind": "background" if name == SUBHUB[0] else "interactive",
             "startedAt": int((now - 3 * 60 * 60) * 1000), "sessionId": session, "name": name, "pid": 1,
             "status": "idle"} for name, session in named.items()]
    listing = os.path.join(fake, "listing.json")
    with open(listing, "w") as handle:
        json.dump({"rows": rows, "delay": 0, "exit": 0, "background": {}, "names": {},
                   "started_background": {SUBHUB[0]: 1}}, handle)
    env = {"PATH": fake + os.pathsep + os.environ.get("PATH", ""), "HUB_FAKE_BG": "1", "HUB_FAKE_LISTING": listing,
           "HUB_FAKE_PLUGIN": os.path.join(REPO, "plugins", "hub"), "HUB_CHATS_RESUME_WAIT": "3"}
    os.makedirs(os.path.join(work, ".claude"), exist_ok=True)
    with open(os.path.join(work, ".claude", "settings.json"), "w") as handle:
        json.dump({"env": env}, handle, indent=2)


def main(kind):
    now = time.time()
    owned = kind == "owned"
    named = dict(CHATS, **({SUBHUB[0]: SUBHUB[1]} if owned else {}))
    domain = {"SHED": "GARDEN", "PORCH": "GARDEN"} if owned else {}
    topics = [dict({"name": name, "badge": BADGES[name], "closed": None, "active": now - 600},
                   **({"domain": domain[name]} if name in domain else {})) for name in CHATS]
    files.write_json(files.state_path("topics.json"), {"topics": topics})
    state = idle_chats.read_state(files.state_path(idle_chats.STATE))
    for name, session in named.items():
        state = idle_chats.with_chat(state, session, name=name, idle=now - 15 * 60)
    state = dict(state, turns=turns(LOADS["quiet" if kind == "quiet" else "busy"], now), mode="default")
    files.write_json(files.state_path(idle_chats.STATE), state)
    point_at_fake(named, now)


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("busy", "quiet", "owned"):
        sys.exit("Usage: subhub_chats.py busy|quiet|owned")
    main(sys.argv[1])
