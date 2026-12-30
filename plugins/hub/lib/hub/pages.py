"""The user's four private pages, rendered from hub's own stores.

    questions  "Questions and answers", from the results in the orders store that carry asks
    feedback   "Feedback", from the results that carry feedback, with each lesson's fix state
    orders     "Where things stand", from every chat's open rows, each shown by the line the orders agent gave it
    features   "hub features inventory", from each part's "does" text and the user's own skills, hooks and plugins

Each reader turns a store into plain items, one dict each with the section it goes under, a time, a title, lines and
links. render(kind, items, word, left_out) turns them into one HTML page, and digest(html) gives its hash. Everything
here is pure. The step that renders reads the stores and passes them in. A page holds no render time and no age, only
each item's own day, so the same data always gives the same file and the same hash. Every text is escaped.
"""
import datetime
import hashlib
import html
import os

from . import lessons

KINDS = ("questions", "feedback", "orders", "features")
FEEDBACK_KINDS = ("struggle", "wish", "goal", "leaning", "praise")
SECTIONS = {"questions": ("answered", "waiting", "closed"), "feedback": FEEDBACK_KINDS,
            "orders": ("needs_you", "working", "next", "parked"),
            "features": ("hub_parts", "own_skills", "own_hooks", "own_plugins")}
ENDS_WITH_LEFT_OUT = ("questions", "feedback")
ROW_SECTION = {"needs_you": "needs_you", "working": "working", "queued": "next", "later": "parked"}
FIX_WORDS = {None: "fix_holds", "no effect": "fix_came_back", "hurt": "fix_hurt", "gone": "fix_gone",
             "unclear": "fix_quiet"}
REFRESH_SECONDS = 60  # how often an open local copy loads itself again
STYLE = ("body{font:16px/1.5 system-ui,sans-serif;margin:0;padding:1rem;color:#222;background:#fafafa}"
         "main{max-width:40rem;margin:0 auto}h1{font-size:1.4rem}h2{font-size:1.1rem;margin-top:1.5rem}"
         "ul{list-style:none;padding:0}li{background:#fff;border:1px solid #ddd;border-radius:6px;"
         "padding:.6rem .8rem;margin:.5rem 0;overflow-wrap:anywhere}li span{display:block;color:#555}"
         "@media(prefers-color-scheme:dark){body{background:#181818;color:#eee}li{background:#222;"
         "border-color:#444}li span{color:#bbb}}")


def item(part, title, lines=(), links=(), time=0):
    return {"part": part, "time": time or 0, "title": title, "lines": [line for line in lines if line],
            "links": list(links)}


def day_of(moment):
    return datetime.date.fromtimestamp(moment).isoformat() if moment else ""


# questions

def question_state(result):
    if result.get("result") == "cancelled":
        return "closed"
    return "answered" if result["asks"].get("answer") else "waiting"


def link_parts(link):
    """(label, url) of a stored "<label> <url>" link."""
    label, _, url = link.rpartition(" ")
    return (label or url), url


def question_items(results, word):
    asked = sorted(((message_id, result) for message_id, result in results.items()
                    if (result.get("asks") or {}).get("title")),
                   key=lambda pair: (pair[1].get("time") or 0, pair[0]))
    return [item(question_state(result), asks["title"], [
        asks.get("answer"),
        word("waits_on", chat=asks["waits_on"]) if asks.get("waits_on") and not asks.get("answer") else None,
        " ".join(filter(None, [word("due", day=asks["due"]) if asks.get("due") else None, asks.get("due_text")])),
        day_of(result.get("time"))], [link_parts(link) for link in asks.get("links") or []], result.get("time"))
        for result, asks in ((result, result["asks"]) for _, result in asked)]


# feedback

def lesson_states(ledger_texts, rule_found, today):
    """{lesson name: verdict} over every section of every ledger, as lessons.verdict gives it."""
    states = {}
    for text in ledger_texts:
        for _, lines in lessons.sections(text):
            found, corrections, _ = lessons.entries(lines)
            states.update({name: lessons.verdict(lesson, corrections, rule_found(lesson.group(3), lesson.group(4)),
                                                 today)[0] for name, lesson in found.items()})
    return states


def count_of(feedback):
    count = feedback.get("count")
    return count if isinstance(count, int) and count > 0 else 1


def feedback_groups(results):
    """{(kind, group): [result, ...]} oldest first."""
    groups = {}
    for message_id, result in sorted(results.items(), key=lambda pair: (pair[1].get("time") or 0, pair[0])):
        feedback = result.get("feedback") or {}
        if feedback.get("kind") in FEEDBACK_KINDS and feedback.get("group"):
            groups.setdefault((feedback["kind"], feedback["group"]), []).append(result)
    return groups


def fix_line(lesson, states, word):
    if not lesson or lesson not in states:
        return word("fix_none")
    return word(FIX_WORDS[states[lesson]], days=lessons.LESSON_DAYS)


def feedback_items(results, states, word):
    def group_item(kind, group, members):
        quotes = [member["feedback"]["quote"] for member in members if member["feedback"].get("quote")]
        lesson = next((member["feedback"]["lesson"] for member in reversed(members)
                       if member["feedback"].get("lesson")), None)
        newest = max(member.get("time") or 0 for member in members)
        count = sum(count_of(member["feedback"]) for member in members)
        return dict(item(kind, group, [quotes[0] if quotes else None, word("said", count=count),
                                       word("last_day", day=day_of(newest)), fix_line(lesson, states, word)],
                         time=newest), count=count)

    made = [group_item(kind, group, members) for (kind, group), members in feedback_groups(results).items()]
    return sorted(made, key=lambda found: (-found["count"], -found["time"], found["title"]))


# where things stand

def order_items(ledgers, row_lines, line_key, chat_name, unsorted, word):
    """One card per open row, shown by its line and its owner chat, and the count of messages with no result."""
    rows = [item(ROW_SECTION[task["state"]], row_lines.get(line_key(session, task["text"])) or word("row_not_read"),
                 [chat_name(session)], time=task.get("time"))
            for session, (_, tasks) in sorted(ledgers.items()) for task in tasks
            if task.get("state") in ROW_SECTION and task.get("text")]
    counted = [] if not unsorted else [item("summary", word("not_sorted_one") if unsorted == 1
                                            else word("not_sorted", count=unsorted))]
    return counted + rows


# hub features inventory

def front_matter(text):
    """The key: value lines of a SKILL.md's front matter."""
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return {}
    head = next((lines[1:index] for index, line in enumerate(lines[1:], 1) if line.strip() == "---"), [])
    return {key.strip(): value.strip().strip("\"'") for key, _, value in (line.partition(":") for line in head)
            if value.strip()}


def script_name(command):
    """The base name of the script a hook command runs, else its first word."""
    words = (command or "").split()
    paths = [word for word in words if "/" in word]
    return os.path.basename(paths[-1]) if paths else (words[0] if words else "")


def hook_pairs(hooks):
    """Sorted (event, script) pairs of a settings file's hooks."""
    return sorted({(event, script_name(hook.get("command"))) for event, groups in (hooks or {}).items()
                   if isinstance(groups, list) for group in groups if isinstance(group, dict)
                   for hook in group.get("hooks") or [] if isinstance(hook, dict) and hook.get("command")})


def feature_items(parts, skills, hooks, plugins, word):
    """parts [(id, runs, does)], skills [(name, description)], hooks {event: [...]}, plugins [(name, description)]."""
    return ([item("hub_parts", part_id, [word("on" if runs else "off"), does]) for part_id, runs, does in parts]
            + [item("own_skills", name, [description]) for name, description in skills]
            + [item("own_hooks", event, [script]) for event, script in hook_pairs(hooks)]
            + [item("own_plugins", name, [description]) for name, description in plugins])


# the page

def escaped(text):
    return html.escape(str(text), quote=True)


def link_markup(label, url):
    if url.startswith(("https://", "http://")):
        return f'<a href="{escaped(url)}">{escaped(label)}</a>'
    return f"<span>{escaped(label)} {escaped(url)}</span>" if label != url else f"<span>{escaped(url)}</span>"


def card_markup(found):
    lines = "".join(f"<span>{escaped(line)}</span>" for line in found["lines"])
    links = "".join(f"<span>{link_markup(label, url)}</span>" for label, url in found["links"])
    return f"<li><strong>{escaped(found['title'])}</strong> {lines}{links}</li>"


def section_markup(part, heading, cards):
    return f'<section id="{part}"><h2>{escaped(heading)}</h2><ul>{"".join(cards)}</ul></section>'


def left_out_markup(left_out):
    heading, _, body = left_out.strip().partition("\n")
    paragraphs = "".join(f"<p>{escaped(paragraph.strip())}</p>" for paragraph in body.split("\n\n") if paragraph.strip())
    return f'<section id="left_out"><h2>{escaped(heading.strip())}</h2>{paragraphs}</section>'


def render(kind, items, word, left_out, refresh=False):
    """The page's HTML. word(key, **values) gives a label, left_out is the leave-out text, and refresh adds the
    meta tag that makes an open local copy load itself again."""
    title = word(kind + "_title")
    summary = "".join(f"<p>{escaped(found['title'])}</p>" for found in items if found["part"] == "summary")
    sections = [section_markup(part, word(part), [card_markup(found) for found in items if found["part"] == part])
                for part in SECTIONS[kind] if any(found["part"] == part for found in items)]
    body = "".join(sections) or f"<p>{escaped(word('empty'))}</p>"
    tail = left_out_markup(left_out) if kind in ENDS_WITH_LEFT_OUT else ""
    meta = f'<meta http-equiv="refresh" content="{REFRESH_SECONDS}">' if refresh else ""
    return ('<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"{meta}<title>{escaped(title)}</title><style>{STYLE}</style></head>"
            f"<body><main><h1>{escaped(title)}</h1>{summary}{body}{tail}</main></body></html>\n")


def digest(markup):
    return hashlib.sha256(markup.encode("utf-8")).hexdigest()
