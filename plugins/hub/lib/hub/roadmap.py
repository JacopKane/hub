"""The roadmap: which board rows wait for others, when they get free, and the drawing of it.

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

A running row keeps its waits, but they do not count while it runs. drawing() turns marked ledgers into the text
that the coordinator copies, at most 40 cells wide. free_steps() lists the steps whose turn it is. Both start no
process but `ps`, and read no chat listing.

In the drawing an arrow means one thing: the step below it waits for the step right above it. A step with more waits
names each one, and a step that does not wait for the line above it stands apart from it. A mark stands only on a step
that can move now or needs a person or a check.
"""
import functools
import os

from . import board, files, needs_you

WORDS = os.path.join(files.PARTS_DIR, "chat_board", "text", "roadmap_words.md")
COLUMNS = 39  # of a step's text, which stands one cell in, so a line is at most 40 cells wide
ARROW_LINE = " " * 5 + "↓"  # two cells into a step's name, which starts after a space, the mark and a space
LEGEND_LINES = (("your_turn", "running", "can_start"), ("then", "check"))
NAME_CELLS = 12  # a chat's name is cut to this many cells, unless two would then look the same
STEP_LINES = 30  # the steps take at most this many lines
SAID_CHARS = 60  # of the user's words under a step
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
    outside wait takes the place of the old one. A running row goes back to the queue when it gets a wait."""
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
    return {**task, **queued, "after": after}


# the drawing

@functools.lru_cache(maxsize=1)
def words():
    with open(WORDS, encoding="utf-8") as handle:
        return dict(line.split("=", 1) for line in handle.read().splitlines() if "=" in line)


def safe_text(text, chars=board.TEXT_CHARS):
    """Text from a chat as one line that can not close the code block it stands in."""
    return board.clean(text, chars).replace("`", "'")


def wrapped(text, indent):
    """The text as lines of at most COLUMNS cells. Every line after the first starts with four spaces."""
    lines, line = [], indent
    for word in text.split():
        joined = line + word if not line.strip() else f"{line} {word}"
        if board.cells(joined) > COLUMNS and line.strip():
            lines, joined = [*lines, line], "    " + word
        while board.cells(joined) > COLUMNS:
            size = next(size for size in range(len(joined), 0, -1) if board.cells(joined[:size]) <= COLUMNS)
            lines, joined = [*lines, joined[:size]], "    " + joined[size:]
        line = joined
    return [*lines, line]


def steps_to_draw(ledgers, ended=frozenset()):
    """{(session, name): (row, the open rows it waits for)} for each row that waits or needs a look, each yes that
    came back, and the rows they wait for. The steps of the chats in ended are left out, so a step that waits on one
    of them names it in its own lines instead."""
    rows = {}
    for session, task in rows_of(ledgers):
        if board.is_open(task) and session not in ended:
            rows.setdefault((session, task["text"]), task)

    def waits_on(task):
        mark = task.get("waits", {})
        keys = [(link["session"], link["text"]) for link in mark.get("left", [])] if mark.get("state") != "free" else []
        return [key for key in keys if key in rows]

    waiting = [key for key, task in rows.items() if task.get("waits") and
               (task["waits"]["state"] != "free" or task["waits"].get("early"))]
    drawn = dict.fromkeys(waiting + [key for waiter in waiting for key in waits_on(rows[waiter])])
    return {key: (rows[key], waits_on(rows[key])) for key in drawn}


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
    """The legend's word for a step's mark, or None for a step that has no mark because it waits."""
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


def after_lines(nears, steps, labels):
    """One line for each step the row waits for, with its chat only where the name alone would fit two steps."""
    def short(text):
        return board.cut_cells("  " + words()["after"].format(step=safe_text(text)), COLUMNS)

    def line(key):
        alike = sum(1 for _, text in steps if short(text) == short(key[1]))
        return [short(key[1])] if alike == 1 else wrapped(words()["after"].format(step=labels[key]), "  ")
    return [text for near in nears for text in line(near)]


def ended_lines(task, ended):
    """One line for each open row of an ended chat that the step still waits for, since that row is not drawn.
    ended is {session: the chat's short name}."""
    mark = task.get("waits", {})
    links = mark.get("left", []) if mark.get("state") != "free" else []
    said = words()
    return [line for link in links if link["session"] in ended
            for line in wrapped(said["after"].format(step=ended[link["session"]] + ": " + safe_text(link["text"]))
                                + ", " + said["chat_ended"], "  ")]


def detail_lines(key, steps, labels, ended, at, named, also):
    """The lines under a step's name: why it needs a look, the steps in named that it waits for, the rows of ended
    chats it waits for, and its other waits. also says that the drawing already shows a wait for it. ended is
    {session: the chat's short name} of the chats that ended."""
    task = steps[key][0]
    mark = task.get("waits", {})
    outside = task.get("after", {}).get("outside") if mark.get("state") in ("waits", "look") else None
    early = [early_line(task)] if mark.get("early") and mark["state"] == "free" else []
    reasons = [reason_line(reason, value) for reason, value in mark.get("why", []) if mark["state"] == "look"]
    age = at - outside["since"] if outside else 0
    wait = [words()["also_waits_for" if also else "waits_for"].format(
        wait=safe_text(outside["text"]) + (f", {board.since(age)}" if age >= DAY else ""))] if outside else []
    put_off = [words()["waits_for"].format(wait=board.time.strftime("%Y-%m-%d %H:%M", board.time.localtime(task["until"])))] \
        if needs_you.is_time(task.get("until")) and task["until"] > at else []
    return [*[line for text in dict.fromkeys(reasons + early) for line in wrapped(text, "  ")],
            *after_lines(named, steps, labels),
            *ended_lines(task, ended),
            *[line for text in wait + put_off for line in wrapped(text, "  ")]]


def linked_groups(groups, steps):
    """The groups as runs of steps, where each step after the first waits for the one right above it."""
    runs = []
    for group in groups:
        for place, key in enumerate(group):
            if place and group[place - 1] in steps[key][1]:
                runs[-1].append(key)
            else:
                runs.append([key])
    return runs


def within(groups, limit):
    """The groups' lines up to the limit, and how many steps did not fit. The cut can fall inside a group."""
    kept, room, left = [], limit, sum(len(group) for group in groups)
    for group in groups:
        lines = []
        for step in group:
            if limit is not None and len(step) > room:
                return kept + [lines + [words()["more_steps"].format(count=left)]], left
            lines, room, left = lines + step, (room or 0) - len(step), left - 1
        kept.append(lines)
    return kept, 0


def ended_chats(ledgers):
    """The sessions with open rows whose chats ended."""
    return board.chats_ended({session for session, task in rows_of(ledgers) if board.is_open(task)})


def drawing(ledgers, at, every=False):
    """The roadmap as text, or "" when no step waits. ledgers come from board.task_ledgers(). every shows all steps,
    else at most STEP_LINES lines of them."""
    ended = ended_chats(ledgers)
    steps = steps_to_draw(ledgers, ended)
    if not steps:
        return ""
    sessions = {session for session, _ in steps}
    names = chat_labels({session: safe_text(board.chat_name(session)) for session in sessions | ended})
    labels = {key: f"{words()['you'] if task['state'] == 'needs_you' else names[key[0]]}: {safe_text(key[1])}"
              for key, (task, _) in steps.items()}
    ended = {session: names[session] for session in ended}
    marks = {key: mark_word(task, at) for key, (task, _) in steps.items()}
    alerts = {key for key, mark in marks.items() if mark in ("your_turn", "check")}
    runs = linked_groups(groups_of(steps, all_before(steps), alerts), steps)

    def lines_of(key, above):
        nears, sign = steps[key][1], words()[marks[key]][0] if marks[key] else " "
        name = wrapped(labels[key], "  ")
        body = [sign + name[0][1:], *name[1:],
                *detail_lines(key, steps, labels, ended, at, [] if nears == [above] else nears, above is not None)]
        return [ARROW_LINE] * (above is not None) + [" " + line for line in body]

    blocks, left = within([[lines_of(key, above) for above, key in zip([None, *run], run)] for run in runs],
                          None if every else STEP_LINES)
    drawn = [(place, key) for run in runs for place, key in enumerate(run)]
    drawn = drawn[:len(drawn) - left]
    shown = {marks[key] for _, key in drawn} | ({"then"} if any(place for place, _ in drawn) else set())
    legend = ["  ".join(words()[name] for name in names if name in shown) for names in LEGEND_LINES]
    return "\n\n".join("\n".join(lines) for lines in [*blocks, [line for line in legend if line]] if lines)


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


# the checks: the steps marked ? and what to check about each

def check_steps(ledgers, ended, at):
    """[[session, name, reasons], ...] of each drawn step marked ?, with its reasons in words about the user."""
    return [[key[0], key[1], reasons_text(task, False)]
            for key, (task, _) in sorted(steps_to_draw(ledgers, ended).items()) if mark_word(task, at) == "check"]


def check_line(ledgers, found):
    """The steps of check_steps as "CHAT: name (reasons)", one after the other."""
    names = chat_labels({session: safe_text(board.chat_name(session)) for session, _, _ in found})
    return "; ".join(f"{step_label(ledgers, (session, text), names)} ({reasons})" for session, text, reasons in found)


# the cleanup: an ended chat's steps on the roadmap

def chat_steps(ledgers):
    """{session: [name, ...]} of each chat's roadmap steps, the open rows the drawing shows, with later rows left out,
    since they wait for a time and not for the chat."""
    found = {}
    for (session, text), (task, _) in sorted(steps_to_draw(ledgers).items()):
        if task["state"] != "later":
            found.setdefault(session, []).append(text)
    return found


def waiting_on(ledgers, session):
    """The labels of the steps of other chats that wait on one of the chat's rows."""
    steps = steps_to_draw(ledgers)
    keys = [key for key, (_, nears) in sorted(steps.items())
            if key[0] != session and any(near[0] == session for near in nears)]
    names = chat_labels({other: safe_text(board.chat_name(other)) for other, _ in keys})
    return [step_label(ledgers, key, names) for key in keys]
