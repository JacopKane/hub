"""The step's `pr-check` verb: check a PR body before the user sees it.

    pr-check <file> [--json]    a body file, or - to read it from stdin
    pr-check --readme <file>    a README file, or - to read it from stdin

It names each finding by its kind and line, never by the text it found, and
never changes the body. The kinds:

- missing_heading: a heading of the body shape is not there. The shape comes
  from the repo's PR template when it has one, else from text/body.md without
  the headings in ONLY_WHEN_NEEDED. While pr.instructions.test_gate runs,
  tested_part() looks for the testing part instead. It takes the "How it was
  tested" heading of text/body.md, a near miss of it (see NEAR_MISSES) or the
  template's own testing heading (see TESTING_NAMES). When the body has none, the missing heading is the
  template's testing heading, else hub's.
- missing_not_tested: the testing part has no line on what was not tested.
  Its line is the heading's.
- missing_story: no line "As a ..., when ..., I expect ..." outside code,
  comments and <details> blocks. Only for hub's own shape.
- empty_part: a heading with nothing under it, or only words such as "None".
  It is named by its heading too. Only for hub's own shape.
- mention: an @ before a name, outside code and links.
- bare_reference: a PR, issue or ticket without a link, or a path that
  starts with ~/ or ./, outside code, links and URLs. A colour such as
  "colour: #123456" is not a PR, and a prefix in TICKET_SKIP, such as UTF in
  UTF-8, is not a ticket.
- em_dash: an em dash on any line, code too.
- private_word: a word from core.private_words or a file in
  core.private_words_files, as a whole word in any case, code and comments too.

A body with more than 240 words outside code blocks, details blocks and
HTML comments, which is more than a minute's read, gets a notice. So does a
body in hub's own shape with no image and no mermaid chart, and a list of
private words that can not be read. A notice is not a finding. The exit code
is 0 without findings, 1 with one and 2 on wrong words.

With --readme, only one check runs. A README with more than 600 words gets
one notice. The words are counted as for a body, without images and their alt
text and without the marks of tables, which a reader sees but does not read.
Under the limit it prints nothing. The README's content never makes it fail,
so the exit code is 0. Only an unreadable file or wrong words give 2.
"""
import json
import os
import re
import sys
import unicodedata

PART_DIR = os.path.dirname(os.path.abspath(__file__))
PARTS_DIR = os.path.dirname(PART_DIR)
LIB = os.path.join(os.path.dirname(PARTS_DIR), "lib")
for folder in (LIB, PART_DIR):
    if folder not in sys.path:
        sys.path.insert(0, folder)

from hub import resolve  # noqa: E402
from hub.settings import find_repo  # noqa: E402
from texts import text  # noqa: E402

USAGE = "usage: pr-check <file> [--json] or pr-check --readme <file>, where - reads the file from stdin"
WORDS_A_MINUTE = 240
README_LIMIT = 600
DASH = chr(0x2014)
HEADING = re.compile(r"^[ \t]{0,3}#{1,6}[ \t]+(.+?)[ \t#]*$")
# A template heading is its testing part when, without case and punctuation, it is one of these.
# A heading that only mentions tests, such as "Notes on the test data", is not.
TESTING_NAMES = {"testing", "tests", "test plan", "how to test", "how it was tested", "how has this been tested",
                 "qa", "verification", "how to verify", "how was this tested", "how was it tested", "tested",
                 "testing done", "testing performed", "testing instructions", "testing steps", "testing notes",
                 "test steps", "test instructions", "steps to test", "manual testing", "qa steps", "qa notes",
                 "qa instructions", "verification steps"}
# Body headings that pass as hub's "How it was tested", with a reminder to use hub's wording.
NEAR_MISSES = {"how it s tested", "how its tested", "how this was tested", "how was it tested", "how we tested",
               "tested", "testing", "tests", "test plan"}
# The headings of hub's shape that a body has only when they hold something.
ONLY_WHEN_NEEDED = {"env changes", "open questions"}
# What a part with nothing in it says, without case and punctuation.
NOTHING = {"", "none", "nothing", "n a", "no env changes", "no open questions"}
# A story starts its line or list item. It may run over more lines, up to an empty line or the next list item.
# Each gap holds 400 characters at most, so a huge body without a story is still read fast.
STORY_WORDS = r"(?:.|\n(?![ \t]*(?:\n|[-*+#]|\d+[.)]))){1,400}?"
STORY = re.compile(r"(?im)^[ \t>]*(?:[-*+]|\d+[.)])?[ \t]*as an?\s(?!\{)" + STORY_WORDS + r"\bwhen\b" + STORY_WORDS
                   + r"\bI\s+expect\b")
IMAGE = re.compile(r"!\[[^\]]*\][(\[]|<img\b", re.I)
CHART = re.compile(r"(?m)^[ \t]*(?:`{3,}|~{3,})[ \t]*mermaid\b")
# A line on what was not tested, searched in the testing part up to the next heading of its level or higher.
NOT_TESTED = re.compile(r"(?i)\b(not|un)[ -]?tested\b|\bleft out\b|\bnot (covered|run|checked)\b"
                        r"|\bno (smoke run|bdd|scenarios?)\b|\bdid(?: not|n['\u2019]?t) test\b")
# This one keeps the link text, so a mention in it still counts.
LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
# The second form is a name behind marks such as _ or ..., with no letter or digit before them. It leaves out
# a name that a slash or a domain follows, since that is a package or a mail address.
MENTION = re.compile(r"(?<![\w@.+/-])@[A-Za-z0-9][\w-]*"
                     r"|(?<![\w@.+/-])[_.+-]+@(?![\w-]*(?:/|\.\w))[A-Za-z0-9][\w-]*")
WORD = re.compile(r"\S+")
# A README's count leaves out an image with its alt text, and a table's | marks and rule rows such as |---|---|.
PICTURE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
TABLE_MARK = re.compile(r"^\|[-|: ]+\|$|(?<!\S)\|(?!\S)")
TEMPLATE_NAME = "pull_request_template.md"
TEMPLATE_FOLDER = "pull_request_template"
TEMPLATE_PLACES = ("", ".github", "docs")


# A line with a backtick after the opening ones is inline code, not the start of a block.
FENCE = re.compile(r"^[ \t]*(`{3,}(?!.*`)|~{3,})")
FENCE_END = re.compile(r"^[ \t]*(`{3,}|~{3,})[ \t\r]*$")
# Inline code is a run of backticks up to the next run of the same length, which is group 1. The other two
# are text, a backslash with the mark it escapes and a run that nothing closes.
CODE_MARKS = r"\\[\\`]|(`+)(?!`)[^\n]*?(?<!`)\1(?!`)|`+"
INLINE_CODE = re.compile(CODE_MARKS)
CODE_OR_COMMENT = re.compile(CODE_MARKS + r"|<!--")
URL = re.compile(r"<?https?://[^\s>)\]]+>?")
# A link with its text, which bare_references leaves out whole.
WHOLE_LINK = re.compile(r"\[[^\]]*\]\([^)]*\)")
PR = re.compile(r"(?<![\w/&#])#(\d{1,6})(?![\w-])")
PR_WORD = re.compile(r"\bPR\s+(\d+)\b")
ISSUE_REPO = re.compile(r"(?<![\w/])[\w.-]+/[\w.-]+#\d+\b")
ISSUE_WORD = re.compile(r"\b[Ii]ssue\s+#?(\d+)\b")
TICKET = re.compile(r"(?<![\w/-])([A-Z][A-Z0-9]{1,9})-(\d+)(?![\w-])")
TICKET_SKIP = {"UTF", "SHA", "ISO", "AES", "RSA", "TLS", "SSL", "HTTP", "IPV", "MP", "ES",
               "RFC", "PEP", "IEEE", "ECMA", "WCAG", "CRC", "GPL", "LGPL", "AGPL", "GPT", "GLM", "COVID"}
COLOUR_BEFORE = re.compile(r"(colou?r|fill|stroke|background|border|bg|hex)\s*:?\s*$", re.I)
# A path that starts with ~/ or ./ runs to the first space, quote, bracket, comma or semicolon,
# and never ends on a full stop or colon.
HOME_PATH = re.compile(r"(?<![\w/.~-])(?:~/|\./)[^\s`'\"()\[\]<>,;]+(?<![.:])")


def without_code(line):
    """The line with each piece of inline code replaced by a space."""
    return INLINE_CODE.sub(lambda match: " " if match.group(1) else match.group(0), line)


def bare_references(line):
    """The bare PR, issue and ticket references and the ~/ or ./ paths in one line, in that order.

    Text in backticks is left out, since a path or a name there is meant as code.
    """
    body = URL.sub(" ", WHOLE_LINK.sub(" ", without_code(line)))
    found = ISSUE_REPO.findall(body) + [match.group(0) for match in ISSUE_WORD.finditer(body)]
    for match in PR.finditer(body):
        before = body[max(0, match.start() - 20):match.start()]
        if not COLOUR_BEFORE.search(before) and not ISSUE_WORD.search(before + match.group(0)):
            found.append(match.group(0))
    found += [match.group(0) for match in PR_WORD.finditer(body)]
    found += [match.group(0) for match in TICKET.finditer(body) if match.group(1) not in TICKET_SKIP]
    found += HOME_PATH.findall(body)
    return found


def plain_lines(body):
    """The body's lines with fenced code and HTML comments blanked, so line numbers stay."""
    lines, fenced, in_comment = [], None, False
    for line in body.split("\n"):
        match = FENCE_END.match(line) if fenced else FENCE.match(line)
        if fenced:
            if match and match.group(1)[0] == fenced[0] and len(match.group(1)) >= len(fenced):
                fenced = None
            lines.append("")
            continue
        if not in_comment and match:
            fenced = match.group(1)
            lines.append("")
            continue
        kept = ""
        rest = line
        while rest:
            if in_comment:
                end = rest.find("-->")
                if end < 0:
                    rest = ""
                else:
                    in_comment, rest = False, rest[end + 3:]
            else:
                # A comment mark inside inline code is text, so the marks are read from left to right.
                found = next((mark for mark in CODE_OR_COMMENT.finditer(rest) if mark.group(0) == "<!--"), None)
                if found is None:
                    kept, rest = kept + rest, ""
                else:
                    kept, rest, in_comment = kept + rest[:found.start()], rest[found.end():], True
        lines.append(kept)
    return lines


def readable_lines(lines):
    """plain_lines without the lines inside <details> blocks, for the word count."""
    kept, depth = [], 0
    for line in lines:
        opened, closed = len(re.findall(r"<details\b", line, re.I)), len(re.findall(r"</details\s*>", line, re.I))
        if depth == 0 and not opened:
            kept.append(line)
        depth = max(0, depth + opened - closed)
    return kept


def word_count(lines, count_alt_text_and_table_marks=True):
    """The words of plain_lines outside <details> blocks. Without count_alt_text_and_table_marks, images with
    their alt text and the marks of tables are left out too."""
    readable = readable_lines(lines)
    if not count_alt_text_and_table_marks:
        readable = [TABLE_MARK.sub(" ", PICTURE.sub(" ", line)) for line in readable]
    return sum(len(WORD.findall(line)) for line in readable)


def headings_of(body):
    return [match.group(1).strip() for match in map(HEADING.match, plain_lines(body)) if match]


def headings_with_lines(body):
    """[(line number, level, heading)] of the body, outside code and comments."""
    found = []
    for number, line in enumerate(plain_lines(body), 1):
        match = HEADING.match(line)
        if match:
            found.append((number, len(line.strip()) - len(line.strip().lstrip("#")), match.group(1).strip()))
    return found


def same(heading):
    return " ".join(heading.lower().rstrip(":").split())


def words_of(heading):
    return " ".join(re.findall(r"[a-z0-9]+", heading.lower()))


def about_testing(heading):
    return words_of(heading) in TESTING_NAMES


def hub_shape():
    """The headings every body in hub's own shape has."""
    with open(os.path.join(PART_DIR, "text", "body.md"), encoding="utf-8") as handle:
        return [heading for heading in headings_of(handle.read()) if same(heading) not in ONLY_WHEN_NEEDED]


def templates(root):
    """[(path from the repo root, text)] of the repo's PR templates, in GitHub's places."""
    found = []
    for place in TEMPLATE_PLACES:
        folder = os.path.join(root, place)
        if not os.path.isdir(folder):
            continue
        for name in sorted(os.listdir(folder)):
            path = os.path.join(folder, name)
            if name.lower() == TEMPLATE_NAME and os.path.isfile(path):
                found.append(path)
            elif name.lower() == TEMPLATE_FOLDER and os.path.isdir(path):
                found += [os.path.join(path, inner) for inner in sorted(os.listdir(path))
                          if inner.lower().endswith(".md") and os.path.isfile(os.path.join(path, inner))]
    shapes = []
    for path in found:
        with open(path, encoding="utf-8", errors="replace") as handle:
            shapes.append((os.path.relpath(path, root), handle.read()))
    return shapes


def closest_shape(body, cwd, testing_needed):
    """(the headings the body lacks, where the shape came from, that shape's testing headings).

    While testing_needed, testing headings are left to tested_part(). Otherwise a template
    keeps its own, and hub's shape drops its "How it was tested".
    """
    have = {same(heading) for heading in headings_of(body)}
    root = find_repo(cwd)
    shapes = [(where, headings_of(shape)) for where, shape in templates(root)] if root else []
    if not shapes:
        shapes = [("hub", hub_shape())]
    best, best_rank = None, None
    for where, headings in shapes:
        testing = [heading for heading in headings if about_testing(heading)]
        left_out = testing if testing_needed or where == "hub" else []
        absent = [heading for heading in headings if same(heading) not in have]
        missing = [heading for heading in absent if heading not in left_out]
        # Count the testing headings too, so templates that differ only there do not tie.
        rank = (len(missing), len(absent))
        if best is None or rank < best_rank:
            best, best_rank = (missing, where, [] if where == "hub" else testing), rank
    return best


def missing_headings(body, cwd, testing_needed):
    """(the headings the body lacks, where the shape came from), without the testing part while testing_needed."""
    missing, where, _testing = closest_shape(body, cwd, testing_needed)
    return missing, where


def tested_part(body, cwd, expected):
    """{"findings": [...], "heading": the testing heading found or None, "near_miss": bool}.

    expected says whether the body needs a testing part at all. The part counts under hub's
    "How it was tested", a near miss of it, or the repo template's own testing heading, and
    runs to the next heading of its level or higher. It needs a line on what was not tested.
    """
    if not expected:
        return {"findings": [], "heading": None, "near_miss": False}
    hub_tested = next(heading for heading in hub_shape() if about_testing(heading))
    template_testing = closest_shape(body, cwd, True)[2]
    exact = {words_of(heading) for heading in [hub_tested] + template_testing}
    found = headings_with_lines(body)
    match = next(((index, False) for index, (_, _, heading) in enumerate(found) if words_of(heading) in exact),
                 None) or next(((index, True) for index, (_, _, heading) in enumerate(found)
                                if words_of(heading) in NEAR_MISSES), None)
    if match is None:
        missing = template_testing[0] if template_testing else hub_tested
        return {"findings": [{"kind": "missing_heading", "line": None, "heading": missing}],
                "heading": None, "near_miss": False}
    index, near_miss = match
    line, level, heading = found[index]
    end = next((number for number, next_level, _ in found[index + 1:] if next_level <= level), None)
    part = plain_lines(body)[line:None if end is None else end - 1]
    says_what_was_left = any(NOT_TESTED.search(part_line) for part_line in part)
    findings = [] if says_what_was_left else [{"kind": "missing_not_tested", "line": line}]
    return {"findings": findings, "heading": heading, "near_miss": near_miss}


def empty_parts(body):
    """A finding for each heading with nothing, or only a word such as None, up to the next one of its level or higher."""
    lines, found, findings = plain_lines(body), headings_with_lines(body), []
    for index, (line, level, heading) in enumerate(found):
        end = next((number - 1 for number, next_level, _ in found[index + 1:] if next_level <= level), len(lines))
        words = " ".join(re.findall(r"[^\W_]+", " ".join(lines[line:end]).lower()))
        if words in NOTHING and not any(FENCE.match(part_line) for part_line in body.split("\n")[line:end]):
            findings.append({"kind": "empty_part", "line": line, "heading": heading})
    return findings


def has_story(lines):
    return bool(STORY.search("\n".join(readable_lines(lines)).replace("**", "")))


def has_picture(body, lines):
    return bool(CHART.search(body)) or any(IMAGE.search(without_code(line)) for line in lines)


def private_words(flags):
    """(the user's private words, whether every list could be read). A file that is not on this machine is skipped."""
    if "core.private_words" not in flags:
        return [], False
    words, all_read = list(flags["core.private_words"]["value"] or []), True
    for path in flags["core.private_words_files"]["value"] or []:
        if not os.path.exists(path):
            continue
        try:
            if not os.path.isfile(path):  # a folder or a pipe holds no list, and a pipe would never end
                raise OSError
            with open(path, encoding="utf-8-sig") as handle:
                words += handle.read().splitlines()
        except (OSError, UnicodeDecodeError):
            all_read = False
    return words, all_read


def private_word_lines(body, words):
    """The numbers of the lines that hold a private word, also one that runs on to the next line."""
    def one_form(value):  # an accented letter can be stored in two ways that look the same
        return unicodedata.normalize("NFC", value)

    shapes = [r"\s+".join(map(re.escape, one_form(word).split())) for word in words if word.strip()]
    if not shapes:
        return set()
    # An underscore is no part of a word here, so a name inside a file name such as notes_acme.txt counts.
    found = re.compile(r"(?<![^\W_])(?:" + "|".join(shapes) + r")(?![^\W_])", re.I)
    body = one_form(body)
    return {body.count("\n", 0, match.start()) + 1 for match in found.finditer(body)}


def check(body, cwd):
    """{"findings": [{"kind", "line"}], "notice": a line for each notice or None, "headings_from": "hub" or a path,
    "tested": {"heading": the testing heading found or None, "near_miss": bool}}."""
    try:
        flags = resolve.in_memory(cwd)["claude_code"]["flags"]
    except Exception:  # the check still runs with the shipped lists and every method on
        flags = {}
    testing_needed = (flags.get("pr.instructions.test_gate") or {"runs": True}).get("runs")
    findings = []
    missing, headings_from = missing_headings(body, cwd, testing_needed)
    findings += [{"kind": "missing_heading", "line": None, "heading": heading} for heading in missing]
    tested = tested_part(body, cwd, testing_needed)
    findings += tested["findings"]
    lines, notices = plain_lines(body), []
    if headings_from == "hub":
        if not has_story(lines):
            findings.append({"kind": "missing_story", "line": None})
        findings += empty_parts(body)
        if not has_picture(body, lines):
            notices.append(text("check_no_picture.md"))
    words_to_find, all_read = private_words(flags)
    if not all_read:
        notices.append(text("check_words_not_read.md"))
    private_lines = private_word_lines(body, words_to_find)
    for number, line in enumerate(body.split("\n"), 1):
        plain = lines[number - 1]
        words = URL.sub(" ", LINK.sub(lambda match: " " + match.group(1) + " ", without_code(plain)))
        if MENTION.search(words):
            findings.append({"kind": "mention", "line": number})
        if bare_references(plain):
            findings.append({"kind": "bare_reference", "line": number})
        if DASH in line:
            findings.append({"kind": "em_dash", "line": number})
        if number in private_lines:
            findings.append({"kind": "private_word", "line": number})
    count = word_count(lines)
    if count > WORDS_A_MINUTE:
        notices.append(text("check_length.md", words=count))
    return {"findings": findings, "notice": "\n".join(notices) or None, "headings_from": headings_from,
            "tested": {"heading": tested["heading"], "near_miss": tested["near_miss"]}}


def readme_notice(readme):
    """The notice for a README over README_LIMIT words, or None."""
    count = word_count(plain_lines(readme), count_alt_text_and_table_marks=False)
    if count <= README_LIMIT:
        return None
    return text("check_readme_length.md", words=count, minutes=round(count / WORDS_A_MINUTE))


def sentences(result):
    found = [text(f"check_{finding['kind']}.md", **finding) for finding in result["findings"]]
    if not found:
        found.append(text("check_clean.md"))
    if result["notice"]:
        found.append(result["notice"])
    return found


def read_file(name):
    """The text of the file, or of stdin for -. None, with a line on stderr, when it can not be read."""
    try:
        if name == "-":
            return sys.stdin.read()
        with open(name, encoding="utf-8") as handle:
            return handle.read()
    except (OSError, UnicodeDecodeError) as error:
        print(f"pr-check: {name} can not be read ({error.__class__.__name__})", file=sys.stderr)
        return None


def main(words):
    as_readme = words[:1] == ["--readme"]
    as_json = words[1:] == ["--json"]
    if len(words) != (2 if as_json or as_readme else 1):
        print(USAGE, file=sys.stderr)
        return 2
    body = read_file(words[-1] if as_readme else words[0])
    if body is None:
        return 2
    if as_readme:
        notice = readme_notice(body)
        if notice:
            print(notice)
        return 0
    result = check(body, os.getcwd())
    if as_json:
        print(json.dumps(result, indent=2))
    else:
        print("\n".join(sentences(result)))
    return 1 if result["findings"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
