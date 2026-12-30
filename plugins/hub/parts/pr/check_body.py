"""The step's `pr-check` verb: check a PR body before the user sees it.

    pr-check <file> [--json]    a body file, or - to read it from stdin
    pr-check --readme <file>    a README file, or - to read it from stdin

It names each finding by its kind and line, never by the text it found, and
never changes the body. In a repo with a PR template the template sets the
shape, and the only shape finding is:

- missing_heading: a heading of the template is not there. With more than one
  template, the one the body misses the fewest headings of counts.

Without a template the body has hub's own shape: one to three stories, then
media with their captions, then folded <details> blocks, and nothing else.
The kinds for that shape:

- heading: a heading, anywhere outside code and comments.
- banned_part: a part on what was tested, how to check it, decisions or open
  questions. It counts as a heading, a line in bold alone, a <summary> or a
  short "Label:" at the start of a line, in a fold too. See BANNED_NAMES. A
  list item that starts with one plain word and a colon names an area of the
  repo, not a part, so "- Tests: old lab tests" passes. In bold, as in
  "- **Tests:**", it still names a part.
- extra_text: a paragraph outside the folds that is no story, no media and no
  caption, such as a summary above the stories. A caption is one paragraph in
  italics right after a media block.
- out_of_order: a story after media, or media after a fold.
- too_many_stories: a fourth story outside the folds. Its line is its
  paragraph's.
- missing_story: no paragraph outside the folds starts "As a ..., when ...,
  I expect ...".
- empty_part: a fold with no code and nothing in it, or only words such as "None".
- too_long: more than 240 words outside code, charts, images, comments and
  folds, which is more than a minute's read.

These hold in both shapes:

- mention: an @ before a name, outside code and links.
- bare_reference: a PR, issue or ticket without a link, or a path that
  starts with ~/ or ./, outside code, links and URLs. A colour such as
  "colour: #123456" is not a PR, and a prefix in TICKET_SKIP, such as UTF in
  UTF-8, is not a ticket.
- em_dash: an em dash on any line, code too.
- private_word: a word from core.private_words or a file in
  core.private_words_files, as a whole word in any case, code and comments too.

Under a template, a body over 240 words gets a notice. A body in hub's own
shape with no image and no chart gets a notice, a picture or chart with no
caption right below it gets one, and so does a list of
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
# A part named one of these, ignoring case and punctuation, or a part with the word tested, has no place in hub's
# shape, not even in a fold. A part that only mentions tests, such as "Notes on the test data", is fine.
BANNED_NAMES = {"testing", "tests", "test plan", "how to test", "how it was tested", "how has this been tested",
                "qa", "verification", "how to verify", "how was this tested", "how was it tested", "tested",
                "testing done", "testing performed", "testing instructions", "testing steps", "testing notes",
                "test steps", "test instructions", "steps to test", "manual testing", "qa steps", "qa notes",
                "qa instructions", "verification steps", "to check it", "how to check it", "how to check",
                "steps to check", "checks", "decision", "decisions", "what is decided", "decided", "open question",
                "open questions", "what is open", "questions", "not tested", "untested"}
# What a fold with nothing in it says, without case and punctuation.
NOTHING = {"", "none", "nothing", "n a"}
MOST_STORIES = 3
# A story starts its line or list item. It may run over more lines, up to an empty line or the next list item.
# Each gap holds 400 characters at most, so a huge body without a story is still read fast.
STORY_WORDS = r"(?:.|\n(?![ \t]*(?:\n|[-*+#]|\d+[.)]))){1,400}?"
STORY = re.compile(r"(?im)^[ \t>]*(?:[-*+]|\d+[.)])?[ \t]*as an?\s(?!\{)" + STORY_WORDS + r"\bwhen\b" + STORY_WORDS
                   + r"\bI\s+expect\b")
IMAGE = re.compile(r"!\[[^\]]*\][(\[]|<img\b", re.I)
CHART = re.compile(r"(?m)^[ \t]*(?:`{3,}|~{3,})[ \t]*mermaid\b")
# The ways a line names a part without a heading. A label has six words at most before its colon.
BOLD_LINE = re.compile(r"^(?:[-*+>][ \t]*)*(\*\*|__)(?P<label>[^*_]+?):?\1[ \t]*:?$")
SUMMARY = re.compile(r"^(?:<details\b[^>]*>\s*)?<summary\b[^>]*>(?P<label>.*?)</summary\s*>", re.I)
# A list item that starts with one plain word and a colon, such as "- Tests: old lab tests", which names an area.
AREA_ITEM = re.compile(r"^(?:>[ \t]*)*(?:[-*+]|\d+[.)])[ \t]+(?P<word>[A-Za-z]+):(?:\s|$)")
LABEL = re.compile(r"^(?:[-*+>][ \t]*)*(?:\*\*|__)?(?P<label>[^\s:*_][^:*_]{0,60}?)(?::(?:\*\*|__)|(?:\*\*|__)?:)(?:\s|$)")
# A line of a media block: an image, a video or a link to an upload, alone on its line.
MEDIA_LINE = re.compile(r"^(?:!\[[^\]]*\]\([^)]*\)|<(?:img|video|picture|source)\b.*|</(?:video|picture)>|"
                        r"https?://\S+\.(?:gif|png|jpe?g|webp|mp4|mov|webm)|https://github\.com/user-attachments/\S+)$",
                        re.I)
CAPTION = re.compile(r"^([*_])[^\n]+\1$")
# This one keeps the link text, so a mention in it still counts.
LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
# The second form is a name behind marks such as _ or ..., with no letter or digit before them. It leaves out
# a name that a slash or a domain follows, since that is a package or a mail address.
MENTION = re.compile(r"(?<![\w@.+/-])@[A-Za-z0-9][\w-]*"
                     r"|(?<![\w@.+/-])[_.+-]+@(?![\w-]*(?:/|\.\w))[A-Za-z0-9][\w-]*")
WORD = re.compile(r"\S+")
# The count leaves out an image with its alt text, and a table's | marks and rule rows such as |---|---|.
PICTURE = re.compile(r"!\[[^\]]*\]\([^)]*\)|<img\b[^>]*>", re.I)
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


def same(heading):
    return " ".join(heading.lower().rstrip(":").split())


def words_of(heading):
    return " ".join(re.findall(r"[a-z0-9]+", heading.lower()))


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


def closest_shape(body, cwd):
    """(the headings the body lacks, where the shape came from). Without a template the shape is hub's, which
    has no headings at all."""
    have = {same(heading) for heading in headings_of(body)}
    root = find_repo(cwd)
    shapes = [(where, headings_of(shape)) for where, shape in templates(root)] if root else []
    if not shapes:
        return [], "hub"
    ranked = [([heading for heading in headings if same(heading) not in have], where) for where, headings in shapes]
    # min keeps the first of two templates that miss as many headings.
    return min(ranked, key=lambda missing_and_where: len(missing_and_where[0]))


def label_of(line):
    """The words a line names a part by: a heading, a line in bold alone, a <summary>, or a short "Label:" at
    the start. None when the line names no part."""
    heading = HEADING.match(line)
    if heading:
        return heading.group(1)
    plain = without_code(line).strip()
    area = AREA_ITEM.match(plain)
    if area and area.group("word").lower() not in ("tested", "untested"):
        return None
    for pattern in (BOLD_LINE, SUMMARY, LABEL):
        found = pattern.match(plain)
        if found:
            return found.group("label")
    return None


def banned(label):
    words = words_of(label)
    return words in BANNED_NAMES or bool(set(words.split()) & {"tested", "untested"})


def part_findings(lines):
    """A heading anywhere is one finding, and a part on tests, checks, decisions or open questions is another,
    in a fold too."""
    findings = []
    for number, line in enumerate(lines, 1):
        label = label_of(line)
        if label is not None and banned(label):
            findings.append({"kind": "banned_part", "line": number})
        elif HEADING.match(line):
            findings.append({"kind": "heading", "line": number})
    return findings


def top_blocks(body, lines):
    """[(line, kind, text, raw text)] of the blocks outside folds, in order. kind is story, media, fold or text.

    A block is a paragraph, a fenced block or a whole <details> fold. Code and comments are blank in lines,
    so a fence is found in the body itself, and the raw text keeps the code of a fold."""
    raw, blocks, number, total = body.split("\n"), [], 0, len(lines)
    while number < total:
        line, plain = raw[number], lines[number]
        if re.search(r"<details\b", plain, re.I):
            start, depth = number, 0
            while number < total:
                depth += len(re.findall(r"<details\b", lines[number], re.I))
                depth -= len(re.findall(r"</details\s*>", lines[number], re.I))
                number += 1
                if depth <= 0:
                    break
            blocks.append((start + 1, "fold", "\n".join(lines[start:number]), "\n".join(raw[start:number])))
        elif FENCE.match(line) and not plain.strip():
            start = number
            number += 1
            while number < total and not FENCE_END.match(raw[number]):
                number += 1
            number += 1
            blocks.append((start + 1, "media", "", ""))
        elif HEADING.match(plain):
            number += 1  # a heading is a finding of its own, and it ends the paragraph above it
        elif plain.strip():
            start = number
            while number < total and lines[number].strip() and not HEADING.match(lines[number]) \
                    and not re.search(r"<details\b", lines[number], re.I):
                number += 1
            text_of = "\n".join(lines[start:number])
            kind = "story" if STORY.match(text_of.replace("**", "").lstrip()) else \
                "media" if all(MEDIA_LINE.match(part.strip()) for part in lines[start:number] if part.strip()) else "text"
            blocks.append((start + 1, kind, text_of, text_of))
        else:
            number += 1
    return blocks


def fold_is_empty(words, raw):
    """A fold is empty when, without its tags, it says nothing or only words such as "None", and holds no code."""
    inside = re.sub(r"</?details\b[^>]*>|<summary\b.*?</summary\s*>", " ", words, flags=re.I | re.S)
    return words_of(inside) in NOTHING and not any(FENCE.match(line) for line in raw.split("\n"))


def shape_findings(body, lines):
    """hub's own shape: one to three stories, then media with their captions, then folds, and nothing else."""
    rank = {"story": 0, "media": 1, "caption": 1, "fold": 2}
    findings, highest, stories, previous = [], 0, 0, None
    for line, kind, words, raw in top_blocks(body, lines):
        if kind == "text" and previous == "media" and CAPTION.match(words.strip()):
            kind = "caption"
        previous = kind
        if kind == "text":
            findings.append({"kind": "extra_text", "line": line})
            continue
        if rank[kind] < highest:
            findings.append({"kind": "out_of_order", "line": line})
        highest = max(highest, rank[kind])
        if kind == "story":
            before = stories
            stories += len(STORY.findall(words.replace("**", "")))
            if before <= MOST_STORIES < stories:
                findings.append({"kind": "too_many_stories", "line": line})
        if kind == "fold" and fold_is_empty(words, raw):
            findings.append({"kind": "empty_part", "line": line})
    if not stories:
        findings.append({"kind": "missing_story", "line": None})
    return findings


def uncaptioned_media(body, lines):
    """The lines of the pictures and charts outside folds that no caption follows. Other code blocks need none."""
    blocks, raw_lines = top_blocks(body, lines), body.split("\n")
    found = []
    for index, (line, kind, words, raw) in enumerate(blocks):
        after = blocks[index + 1] if index + 1 < len(blocks) else None
        picture = words.strip() or CHART.match(raw_lines[line - 1])
        if kind == "media" and picture and not (after and after[1] == "text" and CAPTION.match(after[2].strip())):
            found.append(line)
    return found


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
    """{"findings": [{"kind", "line"}], "notice": a line for each notice or None, "headings_from": "hub" or a path}."""
    try:
        flags = resolve.in_memory(cwd)["claude_code"]["flags"]
    except Exception:  # the check still runs with the shipped lists and every method on
        flags = {}
    missing, headings_from = closest_shape(body, cwd)
    findings = [{"kind": "missing_heading", "line": None, "heading": heading} for heading in missing]
    lines, notices = plain_lines(body), []
    count = word_count(lines, count_alt_text_and_table_marks=False)
    if headings_from == "hub":
        findings += part_findings(lines) + shape_findings(body, lines)
        if count > WORDS_A_MINUTE:
            findings.append({"kind": "too_long", "line": None, "words": count})
        if not has_picture(body, lines):
            notices.append(text("check_no_picture.md"))
        notices += [text("check_no_caption.md", line=line) for line in uncaptioned_media(body, lines)]
    elif count > WORDS_A_MINUTE:
        notices.append(text("check_length.md", words=count))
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
    return {"findings": findings, "notice": "\n".join(notices) or None, "headings_from": headings_from}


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
