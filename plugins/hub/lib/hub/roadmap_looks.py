"""The second look of the roadmap, and both looks next to each other.

coordinator.roadmap.look picks the drawing: a is roadmap.drawing() as it is, b is the look in this file, and both
shows the two. Any other value draws a. Both looks come from the same plan (roadmap.planned), so they show the same
steps in the same groups with the same reasons.

In look b an arrow means one thing: the step below it waits for the step right above it. A step with more waits names
each one, and a step that does not wait for the line above it stands apart from it. A mark stands only on a step that
can move now or needs a person or a check.

The width comes from the chat's own terminal, which the chat's record names, because a hook has none. Nothing tells
hub that a prompt came from a phone. It starts no process.
"""
import functools
import os

from . import board, files, roadmap, sessions

WORDS = os.path.join(files.PARTS_DIR, "chat_board", "text", "roadmap_look_words.md")
NAME_COLUMN = 3  # the cells before a step's name: a space, the mark and a space
ARROW_LINE = " " * (NAME_COLUMN + 2) + "↓"
GAP = " " * 3  # between the two looks
MARGIN = 4  # cells that Claude Code keeps for itself beside a reply
LEGEND_LINES = (("your_turn", "running", "can_start"), ("then", "check"))
FIRST_PTY_MAJOR = 136  # Linux numbers its /dev/pts terminals from here, 256 to each major number


@functools.lru_cache(maxsize=1)
def words():
    with open(WORDS, encoding="utf-8") as handle:
        return dict(line.split("=", 1) for line in handle.read().splitlines() if "=" in line)


def drawing(ledgers, at, look, session, every=False):
    """The roadmap in the look that is set, or "" when no step waits. session is the chat whose terminal shows it."""
    if look not in ("b", "both"):
        return roadmap.drawing(ledgers, at, every)
    plan = roadmap.planned(ledgers, at)  # worked out once for both looks, because it runs ps
    if plan is None:
        return ""
    second = look_b(plan, at, every)
    return second if look == "b" else side_by_side(roadmap.drawn(plan, at, every), second, terminal_width(session))


# look b

def word_of(task, mark):
    """The legend's word for a step's mark, or None for a step that has no mark because it waits."""
    if mark == roadmap.FREE:
        return "running" if task["state"] == "working" else "can_start"
    return {roadmap.YOURS: "your_turn", roadmap.LOOK: "check"}.get(mark)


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


def look_b(plan, at, every):
    steps, _before, groups, labels, marks, ended = plan
    runs = linked_groups(groups, steps)
    used = {key: word_of(steps[key][0], marks[key]) for key in marks}

    def lines_of(key, above):
        nears, sign = steps[key][1], words()[used[key]][0] if used[key] else " "
        named = [] if nears == [above] else nears
        name = roadmap.wrapped(labels[key], "  ", roadmap.COLUMNS - 1)
        body = [sign + name[0][1:], *name[1:],
                *roadmap.detail_lines(key, steps, labels, ended, at, named, above is not None, roadmap.COLUMNS - 1)]
        return [ARROW_LINE] * (above is not None) + [" " + line for line in body]

    blocks, left = roadmap.within([[lines_of(key, above) for above, key in zip([None, *run], run)] for run in runs],
                                  None if every else roadmap.STEP_LINES)
    drawn = [(place, key) for run in runs for place, key in enumerate(run)]
    drawn = drawn[:len(drawn) - left]
    shown = {used[key] for _, key in drawn} | ({"then"} if any(place for place, _ in drawn) else set())
    legend = ["  ".join(words()[name] for name in names if name in shown) for names in LEGEND_LINES]
    return "\n\n".join("\n".join(lines) for lines in [*blocks, [line for line in legend if line]] if lines)


# both looks

def terminal_path(tty):
    """The device of the tty in a chat's record: a name such as ttys003 on macOS, or major:minor on Linux."""
    major, colon, minor = (tty or "").partition(":")
    if not colon:
        return "/dev/" + major if major else None
    number = (int(major) - FIRST_PTY_MAJOR) * 256 + int(minor)
    return f"/dev/pts/{number}" if number >= 0 else None


def terminal_width(session):
    """How many cells wide the chat's terminal is, or 0 when hub can not tell."""
    try:
        path = terminal_path((sessions.record(session) or {}).get("tty"))
        if path is None:
            return 0
        device = os.open(path, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            return os.get_terminal_size(device).columns
        finally:
            os.close(device)
    except (OSError, ValueError):
        return 0


def side_by_side(first, second, width):
    """Both looks under their headings: next to each other when they fit the width, else the second below the first."""
    left, right = ([words()[heading], "", *text.split("\n")] for heading, text in
                   (("heading_a", first), ("heading_b", second)))
    left_cells = max(map(board.cells, left))
    if left_cells + len(GAP) + max(map(board.cells, right)) + MARGIN > width:
        return "\n".join([*left, "", *right])
    rows = max(len(left), len(right))
    left, right = (lines + [""] * (rows - len(lines)) for lines in (left, right))
    return "\n".join((board.pad(one, left_cells) + GAP + other).rstrip() for one, other in zip(left, right))
