"""The start text, packed into SessionStart slots per tool.

Claude Code takes one string of at most 10,000 characters from each
SessionStart hook, and every string arrives. So hub ships eight slot hooks,
and apply writes what each one prints. A size is counted in UTF-16 code
units, the way the limit is counted, so a character outside the basic plane
counts two.

    ~/.local/state/claude-hub/slots/<tool>/1.md ... 8.md
    ~/.local/state/claude-hub/slots/<tool>/left_out.json   ids that did not fit

The start text is every node with a text file and the cost "start text" that
runs, in tree order. A start-text node whose children are start text too is
one unit: its own text, then the text of each child that runs, one per line.
Such a unit is dropped when no child runs, as the tier table is when no agent
runs. {{flag.id}} in a text takes that flag's value in the tool. {{needs}}
takes the agents the node needs that run, joined with commas, and
{{needs.model}} or {{needs.effort}} their values: one value when all agree,
else one per agent in the same order, and "not set" for an agent without one.
{{user_background}} takes the part's text/user_background.md line with the
profile's background in it, or nothing while the profile has none.

A node with text_from_option instead of a text file reads a file of the
user's own, at the path its text option holds. Such a file is split at each
"## " line outside a code fence, and each piece is one unit, named
"<node id> (<heading>)", or "<node id> (start)" for the lines before the first
heading. These pieces come after all of hub's own start text, so a long file
never pushes hub's text out. When a piece does not fit, the start text ends
with the part's text/left_out.md line, which names the first pieces left out, counts the rest and
points to the file. A file that is missing, not a regular file or unreadable
gives no units.

Units fill the slots in order, whole, each slot under 10,000 characters. Once
the eight slots are full, every later unit stays out, so what is left out is
always the end of the tree order. A unit too long for any slot stays out on
its own.

The agent text is what every agent gets when it starts, through the
SubagentStart hook (agent_hook.py). It is the agent_rules part's intro, then
each start-text node marked "to_agents": true that runs, in tree order, from
the same text files, so one switch takes a rule out of both texts. Each rule
is one bullet. It fills one slot the same way, and names a rule that does not
fit in agent_left_out.json. An agent gets nothing when agent_rules is off, its
intro file is missing or no marked rule is placed.

    ~/.local/state/claude-hub/slots/<tool>/agent.md
    ~/.local/state/claude-hub/slots/<tool>/agent_left_out.json
"""
import json
import os
import re
import shutil
import stat

from . import files, profile

COUNT = 8  # Claude Code's slots
LIMIT = 10_000  # UTF-16 code units per slot, from Claude Code's hooks docs
START_TEXT = "start text"
JOIN = "\n\n"
PLACEHOLDER = re.compile(r"\{\{([a-z0-9_.]+)\}\}")
NEEDS = "needs"  # {{needs}}, {{needs.model}}, {{needs.effort}}: see _needs_value
NOT_SET = "not set"
FILE_OPTION = "text_from_option"  # a node field: the id of the text option that holds a user file's path
LEFT_OUT_TEXT = os.path.join("text", "left_out.md")  # in the part folder of a node with FILE_OPTION
BACKGROUND_TEXT = os.path.join("text", "user_background.md")  # in the part folder of a text with {{user_background}}
NAMED_LEFT_OUT = 20  # more names could make the line itself too long for a slot
HEADING = "## "
FENCES = ("```", "~~~")
HEAD = "start"  # the name of the lines before a user file's first heading
AGENT_PART = "agent_rules"
TO_AGENTS = "to_agents"  # a node field: true sends the node's text to every agent too
INTRO_TEXT = os.path.join("text", "intro.md")  # in the agent_rules folder
AGENT_FILE, AGENT_LEFT_OUT = "agent.md", "agent_left_out.json"
BULLET = "- "  # each rule is one bullet in the agent text, even when its file already starts with one


def size(text):
    """Length in UTF-16 code units."""
    return len(text.encode("utf-16-le")) // 2


def folder(tool):
    return files.state_path(os.path.join("slots", tool))


def slot_path(tool, number):
    return os.path.join(folder(tool), f"{number}.md")


def is_start_text(node):
    return bool(node.text or node.data.get(FILE_OPTION)) and node.data.get("cost") == START_TEXT


def reads_user_file(node):
    return is_start_text(node) and bool(node.data.get(FILE_OPTION))


def user_file_path(node, flags):
    """The full path of the user file a node reads, or None when the node does not run or has no path."""
    record = flags.get(node.data[FILE_OPTION], {})
    value = record.get("value")
    if not flags[node.id]["runs"] or not isinstance(value, str) or not value.strip():
        return None
    return os.path.expanduser(value.strip())


def watched(tree, flags):
    """The user files the start text reads, so a change to one makes the next start apply again."""
    paths = (user_file_path(node, flags) for node in tree.nodes.values() if reads_user_file(node))
    return sorted({path for path in paths if path})


def read_user_file(path):
    """The text of the regular file at an absolute path, links followed, or None.

    A byte that is not UTF-8 becomes U+FFFD, so one bad byte never drops the whole file. A folder,
    a pipe or a device gives None, so the hook never blocks on it.
    """
    if not path or not os.path.isabs(path):
        return None
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):
            return None
        with open(path, encoding="utf-8", errors="replace", newline="") as handle:
            return handle.read()
    except OSError:
        return None


def _is_fence(line):
    return line.lstrip().startswith(FENCES)


def sections(text):
    """[(name, piece)] of a markdown text, split at each "## " line outside a code fence.

    Line ends become \n. The lines before the first heading are named HEAD, and a piece
    with nothing but blank lines is dropped. Each name is unique, since it becomes the
    piece's unit id: a repeated heading gets " (2)", " (3)" and so on.
    """
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    starts, fenced = [0], False
    for index, line in enumerate(lines):
        if _is_fence(line):
            fenced = not fenced
        elif not fenced and line.startswith(HEADING) and index:
            starts.append(index)
    bounds = zip(starts, starts[1:] + [len(lines)])
    chunks = [chunk for chunk in ("\n".join(lines[first:last]).strip() for first, last in bounds) if chunk]
    return list(zip(_unique_names([_section_name(chunk) for chunk in chunks]), chunks))


def _unique_names(names):
    """The names in order, each once: a repeat gets the first free " (2)", " (3)" and so on."""
    taken, unique = set(), []
    for name in names:
        candidate, number = name, 1
        while candidate in taken:
            number += 1
            candidate = f"{name} ({number})"
        taken.add(candidate)
        unique.append(candidate)
    return unique


def _section_name(chunk):
    first = chunk.split("\n", 1)[0]
    if not first.startswith(HEADING):
        return HEAD
    return first[len(HEADING):].strip() or HEADING.strip()


def _shown(value):
    if isinstance(value, list):
        return ", ".join(str(item) for item in value)
    return "" if value is None else str(value)


def _needs_value(node, flags, option):
    """{{needs}} or {{needs.<option>}}: the agents a row needs that run, or their option values."""
    running = [need for need in node.needs + node.needs_any if flags.get(need, {}).get("runs")]
    if option is None:
        return ", ".join(running)
    values = []
    for need in running:
        record = flags.get(f"{need}.{option}")
        value = record.get("value") if record else None
        values.append(NOT_SET if value in (None, "", "off") else str(value))
    if values and all(value == values[0] for value in values):
        return values[0]
    return ", ".join(values)


def background_line(node):
    background = profile.one_line_background(profile.read().get(profile.USER_BACKGROUND))
    if not background:
        return ""
    with open(os.path.join(files.PARTS_DIR, node.part.id, BACKGROUND_TEXT), encoding="utf-8") as handle:
        return handle.read().strip().replace("{background}", background)


def render(node, flags):
    path = os.path.join(files.PARTS_DIR, node.part.id, node.text)
    with open(path, encoding="utf-8") as handle:
        text = handle.read().strip()

    def value(match):
        name = match.group(1)
        if name == "step":
            return files.step_command()
        if name == NEEDS or name.startswith(NEEDS + "."):
            return _needs_value(node, flags, name.partition(".")[2] or None)
        if name == profile.USER_BACKGROUND:
            return background_line(node)
        return _shown(flags.get(name, {}).get("value"))

    return PLACEHOLDER.sub(value, text).strip()


def units(tree, flags):
    """[(node id, part id, text)] of hub's own start text that runs, in tree order."""
    found = []

    def visit(node):
        if reads_user_file(node):
            return
        if not is_start_text(node):
            for child in node.children:
                visit(child)
            return
        if not flags[node.id]["runs"]:
            return
        children = [child for child in node.children if is_start_text(child)]
        text = render(node, flags)
        if children:
            lines = [render(child, flags) for child in children if flags[child.id]["runs"]]
            if not lines:
                return
            text = "\n".join([text, *lines])
        found.append((node.id, node.part.id, text))

    for part in tree.parts:
        visit(part)
    return found


def agent_units(tree, flags):
    """[(node id, part id, text)] of the agent text: the intro, then each marked node that runs, in tree order."""
    if AGENT_PART not in tree.nodes or not flags.get(AGENT_PART, {}).get("runs"):
        return []

    def marked(node):
        own = [node] if node.data.get(TO_AGENTS) is True and is_start_text(node) and flags[node.id]["runs"] else []
        return own + [found for child in node.children for found in marked(child)]

    rules = [(node.id, node.part.id, BULLET + render(node, flags).removeprefix(BULLET))
             for part in tree.parts for node in marked(part)]
    intro = files.read_text(os.path.join(files.PARTS_DIR, AGENT_PART, INTRO_TEXT))
    if not rules or intro is None:  # a missing intro must not stop the apply, which also refreshes the start text
        return []
    return [(f"{AGENT_PART} (intro)", AGENT_PART, intro.strip()), *rules]


def user_files(tree, flags):
    """[(node, path as the user set it, [(unit id, part id, text, section name)])] of each user file that runs."""
    found = []
    for node in tree.nodes.values():
        path = user_file_path(node, flags) if reads_user_file(node) else None
        text = read_user_file(path) if path else None
        if text is None:
            continue
        pieces = [(f"{node.id} ({name})", node.part.id, piece, name) for name, piece in sections(text)]
        found.append((node, flags[node.data[FILE_OPTION]]["value"].strip(), pieces))
    return found


def left_out_line(node, shown_path, names):
    """The unit that names a user file's first pieces left out, counts the rest and points to the file."""
    if len(names) > NAMED_LEFT_OUT:
        names = [*names[:NAMED_LEFT_OUT], f"and {len(names) - NAMED_LEFT_OUT} more"]
    path = os.path.join(files.PARTS_DIR, node.part.id, LEFT_OUT_TEXT)
    with open(path, encoding="utf-8") as handle:
        line = handle.read().strip()
    return (f"{node.id} (left out line)", node.part.id, line.format(path=shown_path, sections=", ".join(names)))


def fit(own, user_found, number=COUNT):
    """pack() of hub's own units, then the user files' pieces, then one left out line per file that lost a piece.

    hub's own units come first, and pack places each unit without looking at later ones, so the
    user files never move them. A piece that does not fit is dropped and named in its file's line.
    When that line itself does not fit, the last piece placed makes room for it.
    """
    dropped = set()
    while True:
        kept = [piece[:3] for _node, _shown, pieces in user_found for piece in pieces if piece[0] not in dropped]
        lines = [left_out_line(node, shown, [piece[3] for piece in pieces if piece[0] in dropped])
                 for node, shown, pieces in user_found if any(piece[0] in dropped for piece in pieces)]
        texts, placed, left_out = pack(own + kept + lines, number)
        kept_ids, line_ids = {unit[0] for unit in kept}, {unit[0] for unit in lines}
        newly = {unit_id for unit_id in left_out if unit_id in kept_ids}
        if newly:
            dropped |= newly
            continue
        if any(unit_id in line_ids for unit_id in left_out) and kept:
            dropped.add(kept[-1][0])
            continue
        named = [piece[0] for _node, _shown, pieces in user_found for piece in pieces if piece[0] in dropped]
        own_ids = {unit[0] for unit in own}
        return (texts, placed, [unit_id for unit_id in left_out if unit_id in own_ids] + named
                + [unit_id for unit_id in left_out if unit_id in line_ids])


def pack(found, number=COUNT):
    """([slot texts], [placed units], [left out ids]) for a list of units."""
    slots, placed, left_out = [[] for _ in range(number)], [], []
    current, full = 0, False
    for unit in found:
        text = unit[2]
        if full or size(text) >= LIMIT:
            left_out.append(unit[0])
            continue
        while current < number and size(JOIN.join(slots[current] + [text])) >= LIMIT:
            current += 1
        if current == number:
            full = True
            left_out.append(unit[0])
            continue
        slots[current].append(text)
        placed.append(unit)
    return [JOIN.join(slot) for slot in slots], placed, left_out


def write(tool, tree, flags):
    """Write one tool's slot files. Returns (slot texts, placed units, left out ids)."""
    texts, placed, left_out = fit(units(tree, flags), user_files(tree, flags))
    for number, text in enumerate(texts, start=1):
        path = slot_path(tool, number)
        if files.read_text(path) != text:
            files.write_text(path, text)
    files.write_json(os.path.join(folder(tool), "left_out.json"), {"left_out": left_out})
    return texts, placed, left_out


def agent_path(tool):
    return os.path.join(folder(tool), AGENT_FILE)


def write_agent_text(tool, tree, flags):
    """Write one tool's agent text. Returns (text, left out ids). A text with no rule placed is empty."""
    texts, placed, left_out = pack(agent_units(tree, flags), number=1)
    text = texts[0] if any(unit[1] != AGENT_PART for unit in placed) else ""
    if files.read_text(agent_path(tool)) != text:
        files.write_text(agent_path(tool), text)
    files.write_json(os.path.join(folder(tool), AGENT_LEFT_OUT), {"left_out": left_out})
    return text, left_out


def clear(tool):
    """Remove one tool's slot files, such as the Cursor slots an earlier hub wrote."""
    path = folder(tool)
    if os.path.islink(path) or os.path.isfile(path):
        os.unlink(path)
    elif os.path.isdir(path):
        shutil.rmtree(path)


def start_text(texts):
    """The text a session gets, as the slot hooks' strings arrive joined."""
    return JOIN.join(text for text in texts if text)


def read(tool):
    return [files.read_text(slot_path(tool, number)) or "" for number in range(1, COUNT + 1)]


def left_out(tool):
    return files.read_json(os.path.join(folder(tool), "left_out.json"), {"left_out": []})["left_out"]


def as_json(text, event="SessionStart"):
    return json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}},
                      ensure_ascii=False)
