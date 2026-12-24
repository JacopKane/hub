"""The roadmap: which board rows wait for others, when they get free, and the view of it.

A row's `after` names the rows it waits for and at most one wait outside the board. Nothing here is stored. Each
read works out a mark, `waits`, for every row that has one (marked):

    state  free, waits, or look when a person has to look at it
    since  when the last of its waits ended
    held   the row waits for its turn, so a question stays off the band. One that needs a look never does
    lost   its waits are unknown, because an older hub dropped them or they can not be read
    early  its yes came before its turn, so it does not count and the question still waits
    other  the chat that recorded an early yes, "" when hub can not tell, left out when it was the user
    why    the reasons to look, as [word, value]
    left   the rows it still waits for

A running row keeps its waits, but they do not count while it runs. drawing() turns marked ledgers into the plain
lines that the coordinator shows when the user asks for the map. free_steps() lists the steps whose turn it is.
Both start no process but `ps`, and read no chat listing.

The view has no signs. "Needs you" lists each question that counts now, in its own text. Then come the other open
rows of live chats, one sentence each. A row with a `due` day stands under that day, earliest first, with a day
that has passed first of all, and "No date yet" holds the rest. Each sentence opens with what the step waits for
and ends with what the user sees, the row's `sees`, or says that the chat goes on with a step it has not described
yet. A step whose whole wait is a question shows only with that question.

Under one day, the same line of rows with no `sees` shows once, with the number of steps it stands for. A running
row, a row that needs a look and a held question never fold. "No date yet" also leaves out the rows put aside and
counts them in one line, unless every asks for each of them in full. A row put aside that needs a look is never
counted there, so its line always shows.
"""
import datetime
import functools
import os
import time

from . import board, closed_chats, files, mail, needs_you

WORDS = os.path.join(files.PARTS_DIR, "chat_board", "text", "roadmap_words.md")
NAME_CELLS = 12  # a chat's name is cut to this many cells, unless two would then look the same
SAID_CHARS = 60  # of the user's words in a reason
VIEW_REASONS = {"step_dropped": "view_dropped", "step_gone": "view_gone", "links_lost": "view_links_lost",
                "yes_missing": "view_yes_missing", "answered": "view_own_answer", "unsure_who": "view_own_answer",
                "recorded_yes": "view_own_yes"}  # each reason to look, in the view's words. "said" has two
DAY = 86400


# the marks

def newest(tasks, text):
    """The chat's row of that name: the open one, else the one that ended last."""
    named = [task for task in tasks if task["text"] == text]
    return next((task for task in named if board.is_open(task)), None) or \
        max(reversed(named), key=lambda task: task["time"], default=None)


def marked(ledgers, noted, from_user):
    """The ledgers with a `waits` mark on each row that has waits, and an early yes shown as a question that is
    still open. noted holds the rows that had waits before (board.noted_waits), and from_user says whether a chat's
    name speaks for the user."""
    marks = {}
    rows = {session: tasks for session, (_, tasks) in ledgers.items()}
    needed = needed_rows(rows)
    lost_rows = {found for session, tasks in rows.items() for found in board.lost_waits(tasks, noted.get(session, []))}

    def mark_of(session, task, above):
        if id(task) not in marks:
            marks[id(task)] = new_mark(session, task, (*above, id(task)))
        return marks[id(task)]

    def new_mark(session, task, above):
        answered_yes = task["state"] == "answered" and needs_you.reads_as_approval(task)
        after = task.get("after")
        was_noted = id(task) in lost_rows
        if not (board.is_open(task) or answered_yes) or (after is None and not was_noted):
            return None
        after = after or {"steps": [], "broken": True}
        in_turn = answered_yes and after.get("in_turn") is True
        if in_turn and (session, task["text"]) not in needed:
            return None  # a yes given in its turn stays, also when a later row reuses a name it waited for
        found = [(link, link_problem(link, above, (session, task["text"]))) for link in after["steps"]]
        left = [link for link, problem in found if not isinstance(problem, float) and problem != "loop"]
        lost = after.get("broken") is True or any(problem == "loop" for _, problem in found)
        why = [["links_lost", ""]] * lost + [list(problem) for _, problem in found if isinstance(problem, tuple)]
        ends = [problem for _, problem in found if isinstance(problem, float)] + list(after.get("cleared", {}).values())
        since = max(ends, default=after.get("set", 0))
        runs = task["state"] == "working"
        state = "free" if runs else "look" if why else "waits" if left or "outside" in after else "free"
        early = answered_yes and (state != "free" or task["time"] < since or (task["time"] == since and not in_turn))
        if answered_yes and not early:
            return None
        facts = {"since": since, "held": state == "waits", "lost": lost, "early": early, "why": why, "left": left}
        other = needs_you.other_speaker(task, from_user) if early else None
        return {"state": state, **{key: value for key, value in facts.items() if value},
                **({"other": other} if other is not None else {})}

    def link_problem(link, above, goal):
        """When the row of the link ended, as a float, else "open", "loop", or why the next step needs a look."""
        task = newest(ledgers.get(link["session"], (None, []))[1], link["text"])
        if task is None:
            return ("step_gone", "")
        if id(task) in above or reaches(rows, link, goal):  # a reopened row can close a loop
            return "loop"
        if board.is_open(task) or (mark_of(link["session"], task, above) or {}).get("early"):
            return "open"
        if task["state"] == "dropped" or task.get("closed"):
            return ("step_dropped", "")
        if task["state"] == "done":
            return ("yes_missing", "") if needs_you.reads_as_approval(task) else float(task["time"])
        return needs_you.answer_problem(task, from_user) or float(task["time"])

    def shown(session, task):
        mark = mark_of(session, task, ())
        state = {"state": "needs_you"} if mark and mark.get("early") else {}
        return {**task, **state, "waits": mark} if mark else task

    return {session: (moment, [shown(session, task) for task in tasks])
            for session, (moment, tasks) in ledgers.items()}


def rows_of(ledgers):
    return [(session, task) for session, (_, tasks) in sorted(ledgers.items()) for task in tasks]


def free_steps(ledgers):
    """Each step that had waits, is free now and has not started, as {"key", "session", "text", "asks"}. key is
    plain JSON and changes when the step waited again, so a caller that keeps the keys it told tells each once.
    asks is true for a question, which the user's lines about waiting rows name too. ledgers come from
    board.task_ledgers()."""
    return [{"key": [session, task["text"], task["waits"].get("since", 0)], "session": session, "text": task["text"],
             "asks": task["state"] == "needs_you"} for session, task in rows_of(ledgers)
            if task.get("waits", {}).get("state") == "free" and board.is_open(task) and task["state"] != "working"]


def held_steps(ledgers):
    """The (session, name) of every open step that is not free."""
    return {(session, task["text"]) for session, task in rows_of(ledgers)
            if task.get("waits", {}).get("state") in ("waits", "look")}


# setting the waits

def rows_behind(ledgers, links, goes_on):
    """The (session, name) of every row the links lead to, directly or through rows that goes_on accepts."""
    found, left = set(), list(links)
    while left:
        link = left.pop()
        if (link["session"], link["text"]) not in found:
            found.add((link["session"], link["text"]))
            task = newest(ledgers.get(link["session"], []), link["text"])
            left += task.get("after", {}).get("steps", []) if task and goes_on(task) else []
    return found


def reaches(ledgers, link, goal):
    """Whether the row of the link is the goal or waits for it, itself or through other rows. An answered approval
    counts also when its yes came in its turn, because an opened row before it makes that yes early again."""
    return goal in rows_behind(ledgers, [link], lambda task: board.is_open(task) or
                               (task["state"] == "answered" and needs_you.reads_as_approval(task)))


def needed_rows(ledgers):
    """The (session, name) of every row that an unsettled row waits for, directly or through answered rows."""
    links = [link for tasks in ledgers.values() for task in tasks if board.waits_unsettled(task)
             for link in task.get("after", {}).get("steps", [])]
    return rows_behind(ledgers, links, lambda task: task["state"] == "answered")


def linkable(task, at):
    return board.is_open(task) or at - task["time"] <= DAY


def link_for(value, ledgers, names, ended, goal, at):
    """The link for one --after value such as "SHOP: cart", or None when it names no row or more than one, or would
    make a loop. YOU names a question, as the drawing does. A running chat wins over an ended one of its name."""
    value = board.clean(value, None)
    cuts = [(value[:index], board.clean(value[index + 1:])) for index, character in enumerate(value) if character == ":"]

    def rows_named(sessions_named, text, keep):
        for same in (lambda task: task["text"] == text, lambda task: needs_you.same_name(task["text"], text)):
            found = {(session, task["text"]) for session in sessions_named for task in ledgers.get(session, [])
                     if same(task) and linkable(task, at) and keep(task)}
            if found:
                return found
        return set()

    found = set()
    for chat, text in cuts:
        named = [session for session, name in names.items() if board.sessions.same_name(name, chat)]
        running = [session for session in named if session not in ended]
        if len(running) > 1:
            return None
        found |= rows_named(running, text, lambda task: True) or rows_named(
            [session for session in named if session in ended], text, lambda task: True)
        if not named and board.sessions.same_name(chat, words()["you"]):
            found |= rows_named(ledgers, text, lambda task: task["state"] == "needs_you")
    if len(found) != 1:
        return None
    session, text = next(iter(found))
    link = {"session": session, "text": text}
    return None if reaches(ledgers, link, goal) else link


def with_after(task, links, clear_links, outside, clear_outside, at):
    """The row with waits set or cleared, and the time of each clear. New links join the ones it has, and a new
    outside wait takes the place of the old one. A running row goes back to the queue when it gets a wait, and that
    move ends its last check."""
    task = board.without_marks(task)
    before = task.get("after") or {"steps": []}
    links_set = bool(links) or clear_links
    kept = [] if clear_links or before.get("broken") and links_set else before["steps"]
    cleared = {**before.get("cleared", {}), **({"steps": at} if clear_links or before.get("broken") and links_set else {}),
               **({"outside": at} if clear_outside else {})}
    old_outside = None if clear_outside else before.get("outside")
    same = old_outside is not None and old_outside["text"] == outside
    new_outside = old_outside if same or not outside else {"text": outside, "since": at}
    after = {"steps": kept + [link for link in links if link not in kept], "cleared": cleared,
             "set": before.get("set", at), **({"outside": new_outside} if new_outside else {}),
             **({"broken": True} if before.get("broken") and not links_set else {})}
    queued = {"state": "queued", "time": at} if task["state"] == "working" and (links or outside) else {}
    kept_fields = {key: value for key, value in task.items() if not (queued and key == "checked")}
    return {**kept_fields, **queued, "after": after}


# the view: every open step as a plain sentence

@functools.lru_cache(maxsize=1)
def words():
    with open(WORDS, encoding="utf-8") as handle:
        return dict(line.split("=", 1) for line in handle.read().splitlines() if "=" in line)


def safe_text(text, chars=board.TEXT_CHARS):
    """Text from a chat as one line that can not close the code block it stands in."""
    return board.clean(text, chars).replace("`", "'")


def links_left(task):
    """The (session, name) of each row the step still waits for, none for a step that is free."""
    mark = task.get("waits", {})
    return [(link["session"], link["text"]) for link in mark.get("left", [])] if mark.get("state") != "free" else []


def linked_steps(ledgers, ended=frozenset()):
    """{(session, name): (row, the open rows it waits for)} for each row that waits or needs a look, each yes that
    came back, and the rows they wait for. The steps of the chats in ended are left out. The news, the checks and
    the cleanup follow these steps; the view shows every open row (view_steps)."""
    rows = {}
    for session, task in rows_of(ledgers):
        if board.is_open(task) and session not in ended:
            rows.setdefault((session, task["text"]), task)

    def waits_on(task):
        return [key for key in links_left(task) if key in rows]

    waiting = [key for key, task in rows.items() if task.get("waits") and
               (task["waits"]["state"] != "free" or task["waits"].get("early"))]
    linked = dict.fromkeys(waiting + [key for waiter in waiting for key in waits_on(rows[waiter])])
    return {key: (rows[key], waits_on(rows[key])) for key in linked}


def view_steps(ledgers, ended):
    """{(session, name): (row, the open rows it waits for)} of every open row of a chat that did not end."""
    rows = {}
    for session, task in rows_of(ledgers):
        if board.is_open(task) and session not in ended:
            rows.setdefault((session, task["text"]), task)
    return {key: (task, [near for near in links_left(task) if near in rows]) for key, task in rows.items()}


def asked_questions(ledgers, at):
    """{(session, name): row} of every question that counts now, from every ledger, ended chats' included, as the
    band counts them."""
    every = view_steps(ledgers, frozenset())
    return dict(needs_you.counted([(key, task) for key, (task, _) in every.items() if task["state"] == "needs_you"],
                                  at))


def all_before(steps):
    """{step: every step it waits for, directly or through another}. A walk, so that a ring could never hang it."""
    def before(key):
        found, left = set(), list(steps[key][1])
        while left:
            near = left.pop()
            if near not in found:
                found.add(near)
                left += steps[near][1]
        return found
    return {key: before(key) for key in steps}


def groups_of(steps, before, alerts):
    """The steps in groups. A step nothing waits for ends a group, below the steps it waits for. A group that needs
    the user or a look comes first, and a step two groups need shows once, in the first."""
    waited = {near for _, nears in steps.values() for near in nears}
    has_alert = {key: bool(({key} | before[key]) & alerts) for key in steps}
    ends = sorted((key for key in steps if key not in waited),
                  key=lambda key: (not has_alert[key], steps[key][0].get("after", {}).get("set", 0), key))
    shown = set()

    def lines_up(key):
        if key in shown:
            return []
        shown.add(key)
        nears = sorted(steps[key][1], key=lambda near: not has_alert[near])
        return [step for near in nears for step in lines_up(near)] + [key]
    return [group for group in (lines_up(end) for end in ends) if group]


def chat_labels(names):
    """{session: the chat's short name}, whole where two short ones would look the same."""
    short = {session: board.cut_cells(name, NAME_CELLS) for session, name in names.items()}
    return {session: names[session] if any(short[other] == short[session] and names[other] != names[session]
                                           for other in names) else short[session] for session in names}


def mark_word(task, at):
    """The word for a step's state in the news and the checks, or None for a step that waits."""
    mark = task.get("waits", {})
    if mark.get("why") and mark["state"] != "free":
        return "check"
    if task["state"] == "needs_you":
        return None if needs_you.put_off(task, at) else "your_turn"
    return None if mark.get("state") == "waits" else "running" if task["state"] == "working" else "can_start"


def reason_line(reason, value):
    """One reason in words. value is the user's words, a chat's name, or both as [chat, words]. Each stands in double
    quotes and holds none, so it can not read as more of the sentence."""
    chat, said = value if isinstance(value, list) else (value, value)
    return words()[reason].format(chat=board.cut_cells(board.in_quotes(safe_text(chat)), NAME_CELLS),
                                  words=board.in_quotes(safe_text(said, SAID_CHARS)))


def reasons_text(task, words_for_user):
    """Every reason why a row needs a look, as one phrase for the band or for a chat."""
    spoken = {} if words_for_user else {"said": "said_by_user"}
    return " and ".join(dict.fromkeys(reason_line(spoken.get(reason, reason), value)
                                      for reason, value in task["waits"].get("why", [])))


def early_line(task):
    """Who gave a yes before its turn, and the words."""
    other, said = task["waits"].get("other"), task.get("answer") or ""
    return reason_line(*(("said_early", said) if other is None else ("answered_early", [other, said]) if other
                         else ("unsure_who", "")))


def ended_chats(ledgers):
    """The sessions with open rows whose chats ended."""
    return board.chats_ended({session for session, task in rows_of(ledgers) if board.is_open(task)})


def coordinator_name():
    """The coordinator's name, found the way board.speaks_for_user finds it, or the default name when the flags can
    not be resolved, so the view never fails just for a name in its text."""
    from . import resolve  # only the view and the yes check pay for resolving the flags
    try:
        flags = resolve.current(os.getcwd())["tools"]["claude_code"]["flags"]
    except Exception:  # noqa: BLE001  the name only fills the text, and the default is a safe stand-in
        return closed_chats.COORDINATOR_NAME
    return mail.coordinator_name(flags)


def day_text(moment):
    clock = time.localtime(moment)
    return f"{clock.tm_mday} {time.strftime('%b', clock)}"


def same_day(one, other):
    return time.localtime(one)[:3] == time.localtime(other)[:3]


def due_of(task):
    """The row's due day as a datetime.date, or None when it has none."""
    day = board.day_of(task.get("due"))
    return datetime.date.fromisoformat(day) if day else None


def date_head(due, at):
    """The head of the steps due on that day: "Today, Wed 23 Dec", "Tomorrow, Thu 24 Dec", "Tue 22 Dec, which has
    passed" or "Mon 28 Dec", with the year only when it is not this year. Today is the local day of at."""
    today = datetime.date.fromtimestamp(at)
    year = f" {due.year}" if due.year != today.year else ""
    date = f"{time.strftime('%a', due.timetuple())} {due.day} {time.strftime('%b', due.timetuple())}{year}"
    head = "today_head" if due == today else "tomorrow_head" if due == today + datetime.timedelta(days=1) \
        else "passed_head" if due < today else ""
    return words()[head].format(date=date) if head else date


def counted(word, count):
    """The words' key for one step, or its _many key for more."""
    return f"{word}_many" if count > 1 else word


def joined(parts, word):
    """The parts as "a", "a word b", or "a, b word c"."""
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} {words()[word]} {parts[-1]}"


def sentence(*parts):
    return " ".join(part for part in parts if part)


def sees_of(task):
    return safe_text(task.get("sees") or "")


def outside_of(task):
    """The text of the step's wait outside the board while it waits, else ""."""
    outside = (task.get("after") or {}).get("outside")
    held = task.get("waits", {}).get("state") == "waits"
    return safe_text(outside["text"]) if held and isinstance(outside, dict) else ""


def also_waits(waits, task):
    """ "Also waits for: <wait>." for each wait, and that no date is known unless the step has a due day, or "" with
    no wait."""
    return sentence(*[words()["also_waits_for"].format(wait=wait) for wait in waits],
                    words()["no_date_yet"] if waits and due_of(task) is None else "")


def ending(view, key, task, count=1):
    """How a step's sentence ends: what the user sees, or that its chat goes on with count steps it has not
    described."""
    sees = sees_of(task)
    return words()["you_see"].format(sees=sees) if sees \
        else words()[counted("not_described", count)].format(chat=view["names"][key[0]], count=count)


def then_sees(view, key, task, count=1):
    """The same as a sentence of its own."""
    sees = sees_of(task)
    return words()["then_you_see"].format(sees=sees) if sees \
        else words()[counted("then_not_described", count)].format(chat=view["names"][key[0]], count=count)


def is_asked_now(task, at):
    return task["state"] == "needs_you" and not needs_you.put_off(task, at)


def link_kind(view, near):
    """What the user waits for in a link: a question that needs the user now, one that is held or put off, a row
    with what the user sees, or a row the user knows nothing about, such as one of a chat that ended."""
    task = linked_row(view, near)
    if task is not None and task["state"] == "needs_you":
        return "asked_now" if is_asked_now(task, view["at"]) else "asked_later"
    return "described" if task is not None and near[0] not in view["ended"] and sees_of(task) else "undescribed"


def linked_row(view, near):
    return view["rows"].get(near) or newest(view["ledgers"].get(near[0], (None, []))[1], near[1])


def single_link(task):
    """The one row a waiting step waits for, else None."""
    links = links_left(task)
    return links[0] if task.get("waits", {}).get("state") == "waits" and len(links) == 1 else None


def clearing_labels(task):
    """The answers that let the steps after a question go on, each in double quotes: an approval's one yes option,
    else "yes", or every label of a decision."""
    options = task.get("options") or []
    yes_labels = needs_you.yes_options(options)
    labels = (yes_labels if len(yes_labels) == 1 else ["yes"]) if needs_you.reads_as_approval(task) \
        else [option["label"] for option in options] or ["yes"]
    return joined([f'"{board.in_quotes(safe_text(label))}"' for label in labels], "list_or")


def asks_opening(view, task):
    """When the coordinator asks a held or put-off question: from a time, or once the steps before it are done."""
    said, hub, at = words(), view["hub"], view["at"]
    until = task.get("until")
    if needs_you.is_time(until) and until > at:
        hour = time.strftime("%H:%M", time.localtime(until))
        return said["asks_from"].format(hub=hub, time=hour) if same_day(until, at) \
            else said["asks_from_on"].format(hub=hub, time=hour, date=day_text(until))
    links = links_left(task)
    if not links:
        return said["asks_once_done"].format(hub=hub, wait=outside_of(task))
    if len(links) > 1:
        return said["asks_after_steps"].format(hub=hub, count=len(links))
    if link_kind(view, links[0]) == "described":
        return said["asks_once"].format(hub=hub, first=sees_of(linked_row(view, links[0])))
    return said["asks_after_own_step"].format(hub=hub, chat=view["names"][links[0][0]])


def question_waits(view, task):
    """The outside wait a held question keeps after the opening, which names only its links."""
    outside = outside_of(task)
    return [outside] if outside and links_left(task) and not (needs_you.is_time(task.get("until"))
                                                              and task["until"] > view["at"]) else []


def view_reason(view, task, reason, value):
    """One reason why a step needs a look, in the view's words."""
    said = words()
    if reason != "said":
        return said[VIEW_REASONS[reason]]
    answered = [row for row in (linked_row(view, near) for near in
                                [(link["session"], link["text"]) for link in task["waits"].get("left", [])])
                if row is not None and row["state"] == "answered" and (row.get("answer") or "") == value]
    approval = any(needs_you.reads_as_approval(row) for row in answered)
    return said["view_said_approval" if approval else "view_said_decision"].format(
        words=board.in_quotes(safe_text(value, SAID_CHARS)))


def check_sentence(view, key, task, sees=None, count=1):
    """"<Reasons>, so you do not see <sees> yet." Two reasons join with "and", and the second starts lower case.
    sees is the step's own --sees unless given."""
    reasons = list(dict.fromkeys(view_reason(view, task, reason, value) for reason, value in task["waits"]["why"]))
    reason = sentence(reasons[0], *[f"{words()['list_and']} {text[:1].lower()}{text[1:]}" for text in reasons[1:]])
    sees = sees_of(task) if sees is None else sees
    return words()["not_seen_yet"].format(reason=reason, sees=sees) if sees \
        else words()[counted("cannot_go_on", count)].format(reason=reason, chat=view["names"][key[0]], count=count)


def step_sentence(view, key, task, count=1):
    """The step's line, or None when the step shows only under Needs you. What it waits for opens the line. count is
    the number of steps a folded line stands for."""
    said, mark = words(), task.get("waits", {})
    state, chat = mark.get("state", "free"), view["names"][key[0]]
    end = ending(view, key, task, count)
    if state == "look":
        return check_sentence(view, key, task, count=count)
    if task["state"] == "needs_you":
        return sentence(asks_opening(view, task), then_sees(view, key, task, count),
                        also_waits(question_waits(view, task), task))
    if state == "free":
        word = "next_running" if task["state"] == "working" else "later_aside" if task["state"] == "later" \
            else "next_free"
        return said[counted(word, count)].format(ending=end, chat=chat)
    links, outside = links_left(task), outside_of(task)
    waits = [outside] if outside else []
    if not links and task["state"] == "later":
        return sentence(said[counted("later_aside", count)].format(ending=end, chat=chat), also_waits(waits, task))
    if not links:
        return sentence(said["waits_for"].format(wait=outside), then_sees(view, key, task, count),
                        said["no_date_yet"] if due_of(task) is None else "")
    kinds = [link_kind(view, near) for near in links]
    if kinds == ["asked_now"]:
        labels = clearing_labels(linked_row(view, links[0]))
        return sentence(said["after_you_say"].format(labels=labels, ending=end), also_waits(waits, task)) \
            if waits else None
    if kinds == ["asked_later"]:
        question = linked_row(view, links[0])
        return sentence(asks_opening(view, question), then_sees(view, key, task, count),
                        also_waits(question_waits(view, question) + waits, task))
    seen = [sees_of(linked_row(view, near)) for near in links] if set(kinds) == {"described"} else []
    opening = said["after_seen_one"].format(first=seen[0], ending=end) if kinds == ["described"] else \
        said["after_seen_two"].format(first=seen[0], second=seen[1], ending=end) \
        if kinds == ["described", "described"] else \
        said["after_own_step"].format(chat=view["names"][links[0][0]], ending=end) \
        if kinds == ["undescribed"] else said["after_steps"].format(count=len(links), ending=end)
    return sentence(opening, also_waits(waits, task))


def needs_you_sentence(view, key, task, waiting):
    """A question that counts now: its text, when it was asked, what the user sees once it is answered, and an early
    yes. waiting holds the steps whose whole wait is this question, which show only here. A question that needs a
    look says why in place of what the user sees once it is answered."""
    said = words()
    text = safe_text(task.get("question") or "", board.LONG_CHARS) or safe_text(key[1])
    text = text if text[-1:] in ".?!" else text + "."
    asked = next((task[name] for name in ("asked", "time") if needs_you.is_time(task.get(name))), view["at"])
    when = said["asked_today"] if same_day(asked, view["at"]) else said["asked_on"].format(date=day_text(asked))
    seen = list(dict.fromkeys(sees for sees in map(sees_of, waiting) if sees)) or [sees_of(task)] * bool(sees_of(task))
    mark = task.get("waits", {})
    early = (said["early_yes_own"] if mark.get("other") is None else said["early_yes_other"]) if mark.get("early") \
        else ""
    seen_text = joined(seen, "list_and") if seen else ""
    after = check_sentence(view, key, task, seen_text) if mark.get("state") == "look" \
        else said["when_answered"].format(sees=seen_text) if seen else ""
    return sentence(text, when, after, early)


def in_coordinator_chat(session, hub):
    """Whether the session is the coordinator's own chat, whose bookkeeping rows need no text for the user."""
    return board.sessions.same_name(board.chat_name(session), board.clean(hub, cell_limit=board.NAME_CELLS))


def describe_line(view, steps):
    """The coordinator's own line that names the open steps of other live chats with no text for the user."""
    hub = view["hub"]
    found = [f"{view['names'][session]}: {safe_text(text)}" for (session, text), (task, _) in steps.items()
             if task["state"] != "needs_you" and not sees_of(task) and not in_coordinator_chat(session, hub)]
    return words()["asked_to_describe"].format(hub=hub, steps=", ".join(found)) if found else ""


def folds(key, task, alerts):
    """Whether the step's line may fold with its copies: a row with no sees that is not running, does not need a
    look and is not a held question."""
    return not sees_of(task) and task["state"] not in ("working", "needs_you") and key not in alerts


def folded_lines(view, keys, steps, lines, alerts):
    """The lines of keys in their order. The same line of steps that fold shows once, where the first of them
    stood, drawn again with the number of steps it stands for."""
    folding = [key for key in keys if lines[key] and folds(key, steps[key][0], alerts)]
    copies = {lines[key]: [other for other in folding if lines[other] == lines[key]] for key in folding}

    def drawn_line(key):
        count = len(copies[lines[key]]) if key in folding else 1
        return step_sentence(view, key, steps[key][0], count) if count > 1 else lines[key]
    return [drawn_line(key) for key in keys if lines[key] and (key not in folding or copies[lines[key]][0] == key)]


def aside_line(count):
    """The line that counts the undated steps put aside, or "" with none."""
    if not count:
        return ""
    return words()["put_aside_one"] if count == 1 else words()["put_aside_many"].format(count=count)


def drawing(ledgers, at, every=False):
    """The roadmap as plain lines, or "" when no question counts and no live chat has an open row. ledgers come
    from board.task_ledgers(). Needs you lists each question that counts now, ended chats' included. Every other
    open row of a live chat has a sentence under its due day, earliest first, or under No date yet, in the order of
    groups_of, with the same undescribed lines folded. No date yet counts the rows put aside in one line, unless
    every shows each of them. A row put aside that needs a look keeps its own line."""
    ended = ended_chats(ledgers)
    steps = view_steps(ledgers, ended)
    questions = asked_questions(ledgers, at)
    if not steps and not questions:
        return ""
    shown = [*(task for task, _ in steps.values()), *questions.values()]
    linked = [row for row in (newest(ledgers.get(session, (None, []))[1], text)
                              for task in shown for session, text in links_left(task)) if row is not None]
    sessions = {session for session, _ in [*steps, *questions]} | \
        {near[0] for task in [*shown, *linked] for near in links_left(task)}  # a linked question names its own links
    view = {"ledgers": ledgers, "at": at, "ended": ended, "hub": safe_text(coordinator_name()),
            "rows": {**questions, **{key: task for key, (task, _) in steps.items()}},
            "names": {session: safe_text(board.chat_name(session)) for session in sessions}}
    single = {key: single_link(task) for key, (task, _) in steps.items()}
    asked_now = sorted(questions, key=lambda key: (needs_you.waiting_since(questions[key], at), key))
    only_there = {key for key, near in single.items() if near in asked_now and not outside_of(steps[key][0])}
    taken_over = {near for key, near in single.items() if near in steps and steps[near][0]["state"] == "needs_you"
                  and near not in asked_now}
    alerts = {key for key, (task, _) in steps.items() if task.get("waits", {}).get("state") == "look"}
    order = [key for group in groups_of(steps, all_before(steps), alerts) for key in group]
    drawn = [key for key in order if key not in asked_now and key not in only_there and key not in taken_over]
    lines = {key: step_sentence(view, key, steps[key][0]) for key in drawn}
    dues = {key: due_of(steps[key][0]) for key in drawn}
    aside = [] if every else [key for key in drawn if dues[key] is None and steps[key][0]["state"] == "later"
                              and key not in alerts]
    undated = [*folded_lines(view, [key for key in drawn if dues[key] is None and key not in aside], steps, lines,
                             alerts), aside_line(sum(1 for key in aside if lines[key]))]
    dated = [(date_head(day, at), folded_lines(view, [key for key in drawn if dues[key] == day], steps, lines, alerts))
             for day in sorted({day for day in dues.values() if day is not None})]
    needs = [needs_you_sentence(view, key, questions[key], [steps[waiter][0] for waiter in sorted(only_there)
                                                            if single[waiter] == key]) for key in asked_now]
    blocks = [[words()["needs_you_head"], *[f"- {line}" for line in needs or [words()["nothing_needs_you"]]]],
              *([head, *[f"- {line}" for line in day_lines]] for head, day_lines in dated if day_lines),
              [words()["no_date"], *[f"- {line}" for line in undated if line]] if any(undated) else [],
              [describe_line(view, steps)]]
    return "\n\n".join("\n".join(block) for block in blocks if any(block))


# the news: what changed on the roadmap since the coordinator last showed it

NEWS_ORDER = ("your_turn", "can_start", "running", "done", "dropped", "waits")
NEWS_LINES = 4  # more changes than this show the first three and a count
NO_STATE = ["", [], ""]


def step_state(ledgers, key, at):
    """[mark, left, outside] of one step: its mark word, done, dropped, waits or gone, the [session, name] of each
    row it still waits for, and its wait outside the board, "" when it has none."""
    session, text = key
    task = newest(ledgers.get(session, (0, []))[1], text)
    if task is None:
        return ["gone", [], ""]
    if not board.is_open(task):
        return ["dropped" if task["state"] in ("dropped", "closed") else "done", [], ""]
    mark = task.get("waits", {})
    held = mark.get("state") != "free"
    left = sorted([link["session"], link["text"]] for link in mark.get("left", [])) if mark and held else []
    outside = (task.get("after", {}).get("outside") or {}).get("text", "") \
        if mark.get("state") in ("waits", "look") else ""
    return [mark_word(task, at) or "waits", left, outside]


def step_states(ledgers, keys, at):
    """{(session, name): step_state} for each key."""
    return {tuple(key): step_state(ledgers, tuple(key), at) for key in keys}


def as_rows(states):
    """The states as plain JSON rows [session, name, mark, left, outside], in a fixed order."""
    return sorted([session, text, *state] for (session, text), state in states.items())


def from_rows(value):
    """The states of as_rows, or None when the value is not a list. A row that can not be read is left out."""
    if not isinstance(value, list):
        return None

    def readable(row):
        return isinstance(row, list) and len(row) == 5 and all(isinstance(part, str) for part in row[:3]) and \
            isinstance(row[3], list) and isinstance(row[4], str) and \
            all(isinstance(link, list) and len(link) == 2 and all(isinstance(part, str) for part in link)
                for link in row[3])

    return {(row[0], row[1]): [row[2], row[3], row[4]] for row in value if readable(row)}


def changes(old, new):
    """[(kind, key, wait)] for each step whose mark moved to one the user cares about, each new wait for a row,
    and each new wait outside the board. wait is a (session, name) link, the outside text, or None."""
    def of(key, state):
        mark, left, outside = state
        before = old.get(key, NO_STATE)
        moved = [(mark, key, None)] if mark in NEWS_ORDER[:-1] and mark != before[0] else []
        links = [("waits", key, tuple(link)) for link in left if link not in before[1]]
        return moved + links + ([("waits", key, outside)] if outside and outside != before[2] else [])

    return [change for key, state in sorted(new.items()) for change in of(key, state)]


def step_label(ledgers, key, names):
    """"YOU: name" for a step that waits on the user, else the chat's short name and the step's name."""
    task = newest(ledgers.get(key[0], (0, []))[1], key[1]) or {}
    yours = "question" in task or task.get("state") == "needs_you"
    return f"{words()['you'] if yours else names.get(key[0], key[0])}: {safe_text(key[1])}"


def news_lines(ledgers, found):
    """The lines that tell the changes, the user's turn first. Past NEWS_LINES, the first three and a count."""
    sessions = {key[0] for _, key, wait in found} | {wait[0] for _, _, wait in found if isinstance(wait, tuple)}
    names = chat_labels({session: safe_text(board.chat_name(session)) for session in sessions})

    def label_of(wait):
        return step_label(ledgers, wait, names) if isinstance(wait, tuple) else safe_text(wait or "")

    lines = [(NEWS_ORDER.index(kind), step_label(ledgers, key, names), label_of(wait), kind)
             for kind, key, wait in found]
    shown = [words()["news_" + kind].format(step=label, wait=wait) for _, label, wait, kind in sorted(lines)]
    if len(shown) <= NEWS_LINES:
        return shown
    return shown[:NEWS_LINES - 1] + [words()["more_changes"].format(count=len(shown) - NEWS_LINES + 1),
                                     words()["see_map"]]


def applied(shown, before, after):
    """shown with the steps a call changed set to their state after it, so the coordinator never hears of its own
    change. A step that is gone after the call leaves shown."""
    moved = {key for key in set(before) | set(after) if before.get(key) != after.get(key)}
    kept = {key: state for key, state in shown.items() if key not in moved}
    return {**kept, **{key: after[key] for key in moved if key in after}}


def counts(found):
    """{"ended", "started", "got_free", "got_waits"}: how many steps ended, started, got free and got a new wait."""
    kinds = [kind for kind, _, _ in found]
    return {"ended": kinds.count("done") + kinds.count("dropped"), "started": kinds.count("running"),
            "got_free": kinds.count("can_start") + kinds.count("your_turn"),
            "got_waits": len({key for kind, key, _ in found if kind == "waits"})}


def count_line(found):
    """One line that counts the changes while the user was away, "" when none counts. A part with no step is left
    out, and only the first part names the steps, in the singular for one."""
    numbers = [(kind, number) for kind, number in counts(found).items() if number]
    if not numbers:
        return ""
    said = words()

    def part(place, kind, number):
        form = "count_more" if place else "count_one" if number == 1 else "count_many"
        return said[form].format(count=number, did=said[kind])

    parts = [part(place, kind, number) for place, (kind, number) in enumerate(numbers)]
    listed = ", ".join(parts[:-1]) + f" {said['list_and']} {parts[-1]}" if len(parts) > 1 else parts[0]
    return f"{said['away_count'].format(parts=listed)} {said['see_map']}"


# the checks: the steps that need a look and what to check about each

def check_steps(ledgers, ended, at):
    """[[session, name, reasons], ...] of each linked step that needs a check, with its reasons in words about the
    user."""
    return [[key[0], key[1], reasons_text(task, False)]
            for key, (task, _) in sorted(linked_steps(ledgers, ended).items()) if mark_word(task, at) == "check"]


def check_line(ledgers, found):
    """The steps of check_steps as "CHAT: name (reasons)", one after the other."""
    names = chat_labels({session: safe_text(board.chat_name(session)) for session, _, _ in found})
    return "; ".join(f"{step_label(ledgers, (session, text), names)} ({reasons})" for session, text, reasons in found)


# the cleanup: an ended chat's steps on the roadmap

def chat_steps(ledgers):
    """{session: [name, ...]} of each chat's roadmap steps, the open rows linked_steps holds, with later rows left out,
    since they wait for a time and not for the chat."""
    found = {}
    for (session, text), (task, _) in sorted(linked_steps(ledgers).items()):
        if task["state"] != "later":
            found.setdefault(session, []).append(text)
    return found


def waiting_on(ledgers, session):
    """The labels of the steps of other chats that wait on one of the chat's rows."""
    steps = linked_steps(ledgers)
    keys = [key for key, (_, nears) in sorted(steps.items())
            if key[0] != session and any(near[0] == session for near in nears)]
    names = chat_labels({other: safe_text(board.chat_name(other)) for other, _ in keys})
    return [step_label(ledgers, key, names) for key in keys]
