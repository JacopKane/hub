"""A three-way merge by lines: two edits of the same base text, joined so neither loses a line.

Each side's changes are the runs of base lines it replaced, found with difflib. Runs of the two sides that touch the
same base lines form one group. A group only one side changed takes that side's lines. A group both sides changed in
the same way takes those lines once. A group both sides changed in different ways is a conflict: it keeps our lines,
and the caller saves the other side's whole text somewhere else.
"""
import difflib


def changes(base, other):
    """(start, end, new lines) for each run of base lines that other replaced. An insertion has start == end."""
    matcher = difflib.SequenceMatcher(None, base, other, autojunk=False)
    return [(start, end, other[new_start:new_end])
            for tag, start, end, new_start, new_end in matcher.get_opcodes() if tag != "equal"]


def touches(group_start, group_end, start):
    """Whether a run that starts at start meets the group: it starts inside it, or both start at the same line."""
    return start < group_end or start == group_start


def groups(ours, theirs):
    """The runs of both sides in order of their start, joined where they touch, each tagged with its side."""
    runs = sorted([(start, end, lines, "ours") for start, end, lines in ours]
                  + [(start, end, lines, "theirs") for start, end, lines in theirs],
                  key=lambda run: (run[0], run[1]))
    joined = []
    for run in runs:
        if joined and touches(joined[-1]["start"], joined[-1]["end"], run[0]):
            last = joined[-1]
            joined[-1] = dict(last, end=max(last["end"], run[1]), runs=last["runs"] + [run])
        else:
            joined.append({"start": run[0], "end": run[1], "runs": [run]})
    return joined


def side_text(base, group, side):
    """The group's base lines as one side changed them."""
    kept, at = [], group["start"]
    for start, end, lines, run_side in group["runs"]:
        if run_side != side:
            continue
        kept += base[at:start] + lines
        at = end
    return kept + base[at:group["end"]]


def merge3(base, ours, theirs):
    """(merged lines, the number of conflicts). A conflict keeps our lines."""
    merged, conflicts, at = [], 0, 0
    for group in groups(changes(base, ours), changes(base, theirs)):
        sides = {run[3] for run in group["runs"]}
        mine, other = side_text(base, group, "ours"), side_text(base, group, "theirs")
        if sides == {"ours"} or mine == other:
            chosen = mine
        elif sides == {"theirs"}:
            chosen = other
        else:
            chosen, conflicts = mine, conflicts + 1
        merged += base[at:group["start"]] + chosen
        at = group["end"]
    return merged + base[at:], conflicts
