"""What a file's page shows, and where each shown line sits in the file.

A page leaves out held lines and the sections on the leave-out list, and cuts every web address at its first ? or #.
The index of each shown line in the file lets a phone edit land at the right place, and restore puts a cut address
back in full when the phone changed other words of its line.
"""
import re

ADDRESS = re.compile(r"https?://[^\s<>\"'()\[\]]+")


def cut(address):
    return re.split(r"[?#]", address, maxsplit=1)[0]


def cut_addresses(line):
    return ADDRESS.sub(lambda found: cut(found.group()), line)


def restore(new_line, old_lines):
    """The new line with each cut address of the old lines in full again."""
    full = {cut(found.group()): found.group() for line in old_lines for found in ADDRESS.finditer(line)}
    return ADDRESS.sub(lambda found: full.get(found.group(), found.group()), new_line)


def headings(lines):
    """For each line, its heading level (0 for no heading), with lines inside a code fence never headings."""
    levels, in_fence = [], False
    for line in lines:
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            levels.append(0)
            continue
        marks = len(line) - len(line.lstrip("#"))
        levels.append(marks if not in_fence and marks and line[marks:marks + 1] == " " else 0)
    return levels


def places(lines):
    """For each line, (its "## " section, its "### " list) or None above the first section."""
    found, section, list_name = [], None, None
    for line, level in zip(lines, headings(lines)):
        if level == 2:
            section, list_name = line[3:].strip(), None
        elif level == 1:
            section, list_name = None, None
        elif level == 3 and section is not None:
            list_name = line[4:].strip()
        found.append((section, list_name) if section is not None else None)
    return found


def view(lines, left_out_sections, holds_back):
    """(the lines the page shows, the file index of each, the number of lines held back)."""
    where = places(lines)
    kept = [index for index, line in enumerate(lines)
            if not (where[index] and where[index][0] in left_out_sections)]
    held = [index for index in kept if holds_back(lines[index])]
    shown = [index for index in kept if index not in set(held)]
    return [cut_addresses(lines[index]) for index in shown], shown, len(held)


def split(text):
    return text[:-1].split("\n") if text.endswith("\n") else text.split("\n")


def joined(lines):
    return "\n".join(lines) + "\n"
