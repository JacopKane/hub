"""The coordinator's list of open topics, each with its own badge.

    topics
    topics open <topic> [--badge <emoji>] [--domain <name> | --domain none]
    topics close <topic>

A topic stays on the list until `topics close`, so no status, restart or
compaction loses it. No two open topics share a badge. A new topic takes the
first free colored square, and after the nine squares a square with a small
emoji. A closed topic keeps its badge for a day and gets it back when it opens
again in that time.

`topics open` also notes news of a topic that is already open. While
keep_topics runs, `topics` shows a topic with no news for three days as quiet,
so the coordinator can ask whether it is finished. The step never closes one.

A topic can also have a domain, the name of the sub-hub that looks after its
chat. Any topic can get one, whatever its folder. Opening a topic again without
`--domain` keeps its domain, and `--domain none` clears it. `chats dispose` of a
sub-hub clears its domain from every topic (without_domain).

The list holds names, badges, domains and times only. What a topic is doing
comes from its chat and the chat board.
"""
import argparse
import os
import sys
import unicodedata

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import board, files, resolve, sessions  # noqa: E402

TOPICS = "topics.json"
BADGES_FLAG = "coordinator.instructions.topic_badges"
KEEP_FLAG = "coordinator.instructions.keep_topics"
SQUARES = ["🟦", "🟩", "🟧", "🟪", "🟨", "🟫", "🟥", "⬜", "⬛"]
MARKS = ["⭐", "🔔", "🔑", "🌙", "🍀", "🎈", "⚓", "🧩", "🌊"]
BADGES = SQUARES + [square + mark for mark in MARKS for square in SQUARES]
BADGE_CELLS = 6  # at most three emoji
JOINERS = "\u200d\ufe0f"  # invisible characters inside some emoji
HOLD_HOURS = 24  # hours a closed topic keeps its badge
QUIET_DAYS = 3  # days without news before a topic shows as quiet, which is longer than a weekend


class TopicError(ValueError):
    pass


def is_topic(item):
    return isinstance(item, dict) and isinstance(item.get("name"), str) and isinstance(item.get("badge"), str) and \
        (item.get("closed") is None or board.is_number(item["closed"])) and board.is_number(item.get("active", 0)) \
        and (item.get("domain") is None or isinstance(item["domain"], str))


def read_topics(at):
    """The open topics, and the closed ones that still hold their badge.

    An entry with no last active time counts as active now, and the next change to the list saves that time.
    """
    path = files.state_path(TOPICS)
    try:
        data = files.read_json(path, {"topics": []})
        if not all(is_topic(item) for item in data["topics"]):
            raise ValueError("an entry is not a topic")
        topics = [{"closed": None, "active": at, **item} for item in data["topics"]]
    except (ValueError, KeyError, TypeError) as error:
        raise TopicError(f"{path} could not be read, so hub left it as it is ({error}). "
                         "Repair it, or move it away to start a new list.") from None
    return [item for item in topics if item["closed"] is None or at - item["closed"] < HOLD_HOURS * 3600]


def is_badge(text):
    """True for one to three emoji, with their skin tones and the invisible characters that join them."""
    kinds = [unicodedata.category(char) for char in text if char not in JOINERS]
    return "So" in kinds and set(kinds) <= {"So", "Sk"} and board.cells(text) <= BADGE_CELLS


def same_badge(first, second):
    """⬛ with and without its invisible last character look the same."""
    return first.replace("\ufe0f", "") == second.replace("\ufe0f", "")


def named(topics, name):
    return next((item for item in topics if sessions.same_name(item["name"], name)), None)


def badge_for(topics, found, wanted):
    """The badge an opened topic gets: the wanted one, else the one it had, else the first free one."""
    others = [item for item in topics if item is not found]

    def open_with(badge):
        return next((item for item in others if item["closed"] is None and same_badge(item["badge"], badge)), None)

    if wanted:
        if open_with(wanted):
            raise TopicError(f"{wanted} is the badge of {open_with(wanted)['name']}, which is open. Pick another one.")
        return wanted
    if found and not open_with(found["badge"]):
        return found["badge"]
    free = next((badge for badge in BADGES if not any(same_badge(item["badge"], badge) for item in others)), None)
    if free is None:
        raise TopicError("Every badge is in use. Pick one for this topic with --badge <emoji>.")
    return free


def opened(topics, name, at, wanted=None, domain=None):
    """(topics with name open and active now, the opened topic). domain None keeps the topic's domain, and "none"
    clears it."""
    found = named(topics, name)
    kept = (found or {}).get("domain") if domain is None else None if domain.lower() == "none" else domain
    topic = {"name": found["name"] if found else name, "badge": badge_for(topics, found, wanted), "closed": None,
             "active": at, **({"domain": kept} if kept else {})}
    return [topic if item is found else item for item in topics] + ([] if found else [topic]), topic


def closed(topics, name, at):
    """(topics with name closed, the closed topic)"""
    found = named(topics, name)
    if found is None or found["closed"] is not None:
        raise TopicError(f"No open topic is named {name}. Run topics to see the list.")
    topic = dict(found, closed=at)
    return [topic if item is found else item for item in topics], topic


def without_domain(topics, domain):
    """(topics with no entry in this domain, the names of the open topics that were in it)"""
    def in_domain(item):
        return isinstance(item.get("domain"), str) and sessions.same_name(item["domain"], domain)

    names = [item["name"] for item in topics if in_domain(item) and item["closed"] is None]
    return [{key: value for key, value in item.items() if key != "domain"} if in_domain(item) else item
            for item in topics], names


def flags_run(*flag_ids):
    flags = resolve.current(os.getcwd())["tools"]["claude_code"]["flags"]
    return [bool(flags.get(flag_id, {}).get("runs")) for flag_id in flag_ids]


def label(topic, with_badge):
    name = f"{topic['badge']} {topic['name']}" if with_badge else topic["name"]
    return name + (f", in {topic['domain']}" if topic.get("domain") else "")


def quiet_mark(topic, at):
    days = int((at - topic["active"]) // 86400)
    return f" (quiet for {days} days)" if days >= QUIET_DAYS else ""


def main(argv):
    parser = argparse.ArgumentParser(prog="topics")
    verbs = parser.add_subparsers(dest="verb")
    for verb in ("open", "close"):
        command = verbs.add_parser(verb)
        command.add_argument("name", nargs="+")
        if verb == "open":
            command.add_argument("--badge")
            command.add_argument("--domain")
    args = parser.parse_args(argv)
    at = board.now()
    with_badge, with_quiet = flags_run(BADGES_FLAG, KEEP_FLAG)
    try:
        if args.verb is None:
            shown = [label(item, with_badge) + (quiet_mark(item, at) if with_quiet else "")
                     for item in read_topics(at) if item["closed"] is None]
            print("\n".join(shown) or "No open topics.")
            return 0
        name = board.clean(" ".join(args.name), cell_limit=board.NAME_CELLS)
        if not name:
            print(f"topics {args.verb} needs the topic's name.", file=sys.stderr)
            return 2
        wanted = getattr(args, "badge", None)
        if wanted is not None and not is_badge(wanted):
            print("A badge is one to three emoji, with no letters or spaces.", file=sys.stderr)
            return 2
        domain = getattr(args, "domain", None)
        if domain is not None:
            domain = board.clean(domain, cell_limit=board.NAME_CELLS)
            if not domain:
                print("A domain is the name of a sub-hub, or none to clear it.", file=sys.stderr)
                return 2
        with files.locked("topics.lock"):
            topics = read_topics(at)
            changed, topic = closed(topics, name, at) if args.verb == "close" else \
                opened(topics, name, at, wanted, domain)
            if changed != topics:
                files.write_json(files.state_path(TOPICS), {"topics": changed})
    except TopicError as error:
        print(error, file=sys.stderr)
        return 1
    print(("Closed " if args.verb == "close" else "") + label(topic, with_badge))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
