"""The pr part: the hub-pr skill, its body check and its night hold.

Every scenario installs hub in a temporary HOME and runs the real step. A PR
body is a file the check reads, and the clock is fixed with HUB_TEST_NOW.
"""
import json
import os
import re
import shlex
import shutil
import sys
import time

from conftest import DASH, FIXTURES, FLAGS_PAGE, PLUGIN
from steps import and_, given, then, when
from test_pr_gif import out_of_order

SECTION = re.compile(r"^<!-- hub:section ([a-z0-9_.]+(?:=[a-z0-9_]+)?) -->$")
SAFETY_RULES = [
    "Steps other people can see, such as a push, a new PR, a body edit, a comment, a review or marking a PR ready, "
    "wait for the user's order.",
    "Nobody is @-mentioned unless the user asks for that person by name.",
    "Work and questions never go to a colleague. Bring them to the user instead.",
]
LIST_HEADER = "report_list_header.md"
KEPT_RULE = "report_kept_rule.md"


def part_path(home, *names):
    return os.path.join(home.plugin, "parts", "pr", *names)


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def shipped_skill(home):
    return read(part_path(home, "skill", "SKILL.md"))


def linked_skill(home):
    return read(os.path.join(home.root, ".claude", "skills", "hub-pr", "SKILL.md"))


def instruction_ids(home):
    manifest = json.loads(read(part_path(home, "part.json")))
    group = next(child for child in manifest["children"] if child["id"] == "instructions")
    return [f"pr.instructions.{child['id']}" for child in group["children"]]


def section_text(text, marker):
    return text.split(f"<!-- hub:section {marker} -->\n")[1].split("<!-- hub:end -->")[0].strip()


def outside_every_section(text):
    """The lines of a shipped skill that no section marker wraps."""
    kept, depth = [], 0
    for line in text.split("\n"):
        if SECTION.match(line.strip()):
            depth += 1
        elif line.strip() == "<!-- hub:end -->":
            depth -= 1
        elif depth == 0:
            kept.append(line)
    return "\n".join(kept)


def quoted(home, name):
    return read(part_path(home, "text", name)).strip()


def write(home, name, body):
    path = os.path.join(home.root, name)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(body)
    return path


def pr_check(home, body, *extra, cwd=None, name="body.md"):
    return home.step("pr-check", write(home, name, body), *extra, cwd=cwd, check=False)


def findings(home, body, cwd=None):
    done = pr_check(home, body, "--json", cwd=cwd)
    assert done.returncode in (0, 1), done.stderr
    return json.loads(done.stdout)


def kinds(result):
    return sorted((finding["kind"], finding["line"]) for finding in result["findings"])


STORY = ("- As a customer, when the network drops for two seconds during an upload, I expect the upload to go "
         "on, and then I expect to see the file in my list.\n\n")
CHART = "```mermaid\nflowchart LR\n  A[The network drops] --> B[The upload tries again]\n```\n\n"
CAPTION = "*The upload goes on after a short drop.*\n\n"
GIF = '<img width="800" alt="The upload goes on" src="https://github.com/user-attachments/assets/00000000" />\n\n'
LONG_WORDS = " ".join(["word"] * 300)
BODIES = os.path.join(FIXTURES, "pr_bodies")


def fold(summary, inside):
    return f"<details><summary>{summary}</summary>\n\n{inside}\n\n</details>\n\n"


def good_body(extra=""):
    """A body in hub's shape: a story, a chart with its caption, and the extra lines in a fold when there are any."""
    return STORY + CHART + CAPTION + (fold("More", extra) if extra else "")


def first_extra_line():
    """The line of good_body(extra) where extra starts, after the fold's opening line and an empty line."""
    return good_body().count("\n") + 3


def full_body():
    """A good body with every kind of support: three stories, a GIF and a chart with captions, and a long fold."""
    second = "- As an admin, when I open the upload log, I expect to see each retry with its time.\n"
    third = "- As a customer, when the upload gives up, I expect to see why, and then I expect a button to try again.\n\n"
    return (STORY.replace("\n\n", "\n") + second + third + GIF + "*The upload goes on.*\n\n" + CHART + CAPTION
            + fold("How the retry waits", LONG_WORDS))


def fixture_body(name):
    return read(os.path.join(BODIES, name + ".md"))


def night(home, at, env=None):
    previous = dict(home.env)
    home.env.update({"HUB_TEST_NOW": at, **(env or {})})
    try:
        done = home.step("pr-night")
    finally:
        home.env.clear()
        home.env.update(previous)
    return json.loads(done.stdout)


# The skill


def test_a_new_install_links_hub_pr_with_one_section_per_method_and_the_safety_rules_outside_them(home):
    with given("hub is installed in a fresh HOME"):
        home.install()
    with then("pr runs by default, and ~/.claude/skills/hub-pr links to a built copy of its skill"):
        assert home.show()["flags"]["pr"]["runs"]
        link = os.path.join(home.root, ".claude", "skills", "hub-pr")
        assert os.readlink(link) == os.path.join(home.state, "built", "skills", "hub-pr")
        text = shipped_skill(home)
        assert text.startswith("---\nname: hub-pr\n") and DASH not in text
    with and_("each method has exactly one section, and the open_as values one each"):
        found = [SECTION.match(line.strip()).group(1) for line in text.splitlines() if SECTION.match(line.strip())]
        assert sorted(found) == sorted(instruction_ids(home) + ["pr.open_as=draft", "pr.open_as=ready"])
    with and_("the three safety rules, the list header and the kept-rule line sit outside every section"):
        always = outside_every_section(text)
        for rule in SAFETY_RULES:
            assert rule in always, rule
        assert quoted(home, LIST_HEADER) in always and quoted(home, KEPT_RULE) in always
    with and_("the built copy fills in the step and keeps no marker"):
        copy = linked_skill(home)
        assert "{{step}}" not in copy and "<!-- hub:" not in copy
        assert "pr-check <file>" in copy and "pr-night" in copy


def test_each_method_drops_alone_when_switched_off_and_comes_back(home):
    with given("hub is installed, so the skill has every method"):
        home.install()
        text = shipped_skill(home)
        methods = instruction_ids(home)
    for method in methods:
        with when(f"the user turns off {method}"):
            home.step("off", method)
            copy = linked_skill(home)
        with then("only that method's section is gone, and the safety rules stay"):
            assert section_text(text, method) not in copy
            for other in methods:
                if other != method and other != "pr.instructions.drafts":
                    assert section_text(text, other).split("\n")[0] in copy, other
            for rule in SAFETY_RULES:
                assert rule in copy
        with and_("turning it on brings the section back"):
            home.step("on", method)
            assert section_text(text, method).split("\n")[0] in linked_skill(home)


def test_open_as_picks_the_draft_or_the_ready_line(home):
    with given("hub is installed with open_as at its default, draft"):
        home.install()
        draft = section_text(shipped_skill(home), "pr.open_as=draft")
        ready = section_text(shipped_skill(home), "pr.open_as=ready")
    with then("the skill tells Claude to open drafts"):
        assert draft in linked_skill(home) and ready not in linked_skill(home)
    with when("the user sets pr.open_as to ready"):
        home.step("set", "pr.open_as", "ready")
    with then("the skill tells Claude to open PRs ready for review"):
        assert ready in linked_skill(home) and draft not in linked_skill(home)


BUILD_FOR_FOLDER = """
import json, os, sys
sys.path.insert(0, sys.argv[1])
from hub import build, files, resolve
flags = resolve.current(sys.argv[2])["tools"]["claude_code"]["flags"]
class Part:
    id = "pr"
path = os.path.join(files.PARTS_DIR, "pr", "skill", "SKILL.md")
text, _changed = build.build(open(path).read(), Part, flags, path)
runs = {flag_id: record["runs"] for flag_id, record in flags.items() if flag_id.startswith("pr.instructions.")}
print(json.dumps({"text": text, "runs": runs}))
"""


def test_a_repo_settings_file_and_every_method_off_still_keep_the_safety_rules(home):
    with given("a repo commits a .hub/hub.json that turns every PR method off"):
        home.install()
        for method in instruction_ids(home):
            home.step("off", method, "--scope", "project")
        home.git("add", ".hub/hub.json")
        home.git("commit", "-q", "-m", "Turn the PR methods off")
    with and_("the user turns every method off too"):
        for method in instruction_ids(home):
            home.step("off", method)
    with when("the skill is built with the flags the repo's folder resolves to"):
        built = json.loads(home.run([sys.executable, "-I", "-c", BUILD_FOR_FOLDER,
                                     os.path.join(home.plugin, "lib"), home.work]).stdout)
    with then("no method runs there, and the three safety rules and the list header are still in the skill"):
        assert built["runs"] and not any(built["runs"].values())
        for rule in SAFETY_RULES:
            assert rule in built["text"], rule
        assert quoted(home, LIST_HEADER) in built["text"]
    with and_("the linked copy keeps them too"):
        copy = linked_skill(home)
        for rule in SAFETY_RULES:
            assert rule in copy, rule


def test_every_text_the_skill_or_its_scripts_use_is_a_pr_text_and_each_text_is_used(home):
    with given("hub is installed"):
        home.install()
        skill = shipped_skill(home)
        scripts = read(part_path(home, "check_body.py")) + read(part_path(home, "night.py"))
        folder = part_path(home, "text")
    with then("each text is quoted in the skill or read by a script"):
        check_kinds = {"check_mention.md", "check_bare_reference.md", "check_em_dash.md", "check_missing_heading.md",
                       "check_missing_story.md", "check_empty_part.md", "check_private_word.md", "check_heading.md",
                       "check_banned_part.md", "check_extra_text.md", "check_out_of_order.md",
                       "check_too_many_stories.md", "check_too_long.md"}
        for name in sorted(os.listdir(folder)):
            body = read(os.path.join(folder, name)).strip()
            used = body in skill or f'"{name}"' in scripts or name in check_kinds
            assert used, name
        assert "check_{finding['kind']}.md" in scripts
    with and_("the body shape in the skill is text/body.md word for word"):
        shape = read(os.path.join(folder, "body.md")).strip()
        assert "````markdown\n" + shape + "\n````" in skill
    with and_("the shape is a story, then media with its caption, then a fold, and has no heading"):
        assert out_of_order(shape, ["As a {user", "{A GIF, screenshot or video", "*{What it shows",
                                    "<details><summary>"]) == []
        assert not re.search(r"(?m)^#", shape)
        assert "How it was tested" not in shape and "To check it" not in shape
    with and_("the title rules and the body rules are one method, and the skill's description names the title"):
        method = section_text(skill, "pr.instructions.body")
        assert "Start with a verb" in method and "The body has three parts, in this order, and nothing else" in method
        assert "Everything outside the folds reads in under one minute" in method
        assert "a PR title or body" in skill.split("---\n")[1]


# The body check


def test_a_body_with_a_tested_part_or_a_tag_fails_by_kind_and_line_and_a_story_body_passes(home):
    with given("hub is installed and a body with a story, then a mention, a bare PR number, an em dash and a tested part"):
        home.install()
        body = (STORY +                                               # 1, 2
                "Thanks @sam for the idea in #12.\n"                  # 3: mention, bare reference, no story
                "It retries three times" + DASH + "then stops.\n"      # 4: em dash
                "Mail sam@example.com, see [#13](https://github.com/acme/app/pull/13) "
                "and `@types/node`.\n"                                # 5: none of these count
                "```\n@sam #14\n```\n\n"                              # 6-9: code is not prose
                "## How it was tested\n\n"                            # 10: a tested part
                "The retry scenario. Not tested on a phone.\n")       # 12: no story either
    with when("the check runs on it"):
        done = pr_check(home, body)
        result = findings(home, body)
    with then("it exits 1 and names each finding by kind and line"):
        assert done.returncode == 1
        assert kinds(result) == [("banned_part", 10), ("bare_reference", 3), ("em_dash", 4), ("extra_text", 3),
                                 ("extra_text", 12), ("mention", 3)]
    with and_("each finding gets its own sentence, which names the line and never the value it found"):
        assert "Line 3 tags a person" in done.stdout and "Line 4 has an em dash" in done.stdout
        sentences = done.stdout.strip().split("\n")
        assert len(sentences) == len(result["findings"]) + 1 and sentences[-1] == quoted(home, "check_no_picture.md")
        assert quoted(home, "check_banned_part.md").replace("{line}", "10") in sentences
        assert quoted(home, "check_extra_text.md").replace("{line}", "12") in sentences
        assert "@sam" not in done.stdout and "#12" not in done.stdout and DASH not in done.stdout
    with and_("short bodies with one to three stories, a GIF or a chart with captions, and a long fold pass cleanly"):
        for clean_body in (good_body(), full_body()):
            clean = pr_check(home, clean_body)
            assert clean.returncode == 0 and clean.stdout.strip() == quoted(home, "check_clean.md"), clean_body
    with and_("the JSON names the shape it used"):
        assert findings(home, full_body()) == {"findings": [], "notice": None, "headings_from": "hub"}


def test_the_two_example_bodies_of_the_pr_rules_pass_and_the_old_shaped_bodies_of_the_same_prs_fail(home):
    with given("hub is installed in a repo without a PR template"):
        home.install()
    for name in ("stories_a_visible_change", "stories_a_developer_change"):
        with when(f"the rules' example body {name} is checked: stories, media with a caption and a fold"):
            done = pr_check(home, fixture_body(name))
        with then("it passes with the clean line alone"):
            assert done.returncode == 0 and done.stdout.strip() == quoted(home, "check_clean.md"), name
    for name in ("old_shape_a_visible_change", "old_shape_a_developer_change"):
        with when(f"the body {name}, which hub 0.20.283 wrote for the same PR, is checked"):
            body = fixture_body(name)
            lines = body.split("\n")
            result = findings(home, body)
        with then("its tested part and its steps to check it fail at their headings"):
            parts = [lines.index("## To check it") + 1, lines.index("## How it was tested") + 1]
            assert [line for kind, line in kinds(result) if kind == "banned_part"] == parts, name
        with and_("the summary above the stories fails as text that is no story, media or caption"):
            assert ("extra_text", 1) in kinds(result)
            assert lines[0].startswith(("A restart now", "This removes")), name
        with and_("it reads in over a minute, and every other finding is more text outside a fold"):
            assert [finding for finding in result["findings"] if finding["kind"] == "too_long"][0]["words"] > 240
            assert {kind for kind, line in kinds(result)} == {"banned_part", "extra_text", "too_long"}, name


# Each body hides its last line from a check that misreads the marks before it. GitHub shows that line as text.
HIDES_THE_REST = [
    "The check skips `<!--` in a template.",
    "The check skips ``<!-- and ` `` in a template.",
    "```make test``` runs the scenarios.",
    "```\na block\n```js\nstill the block\n```",
    "It shows \\`<!-- a note -->\\` as text.",
]
TAGGED = ["_@alex_ asked for it.", "...@alex asked for it.", "-@alex asked for it.", "\\`@alex\\` asked for it.",
          "**_@alex_** asked for it."]
NOT_TAGGED = ["Mail sam@example.com, sam_@example.com or _@example.com.", "It needs node_modules/@types/node.",
              "It needs ...@types/node and _@types/node_.", "Use `_@alex_` and ``a ` and @alex``.",
              "The name snake_@alex is no tag."]


def test_a_mention_after_comment_marks_and_backticks_is_found_and_code_mail_and_packages_are_not(home):
    with given("hub is installed"):
        home.install()
        start = first_extra_line()
    for marks in HIDES_THE_REST:
        with when("a line with marks in inline code stands above a line that tags a person and names a bare issue"):
            result = findings(home, good_body(f"\n{marks}\n\nThanks @alex, this closes #12.\n"))
        with then("both are found at their own line, and nothing else"):
            line = start + marks.count("\n") + 3
            assert kinds(result) == [("bare_reference", line), ("mention", line)], marks
    with when("a name is tagged behind marks, one line each, above mail addresses, packages and code"):
        result = findings(home, good_body("\n".join(TAGGED + NOT_TAGGED) + "\n"))
    with then("each tag is found, and no address, package or code is"):
        assert kinds(result) == [("mention", start + number) for number in range(len(TAGGED))]
    with and_("a real comment and a real block still hide their lines"):
        for hidden in ("<!-- `\n@alex #12\n-->", "```js\n@alex #12\n```", "~~~\n```\n@alex #12\n~~~"):
            assert kinds(findings(home, good_body(f"\nThe retry waits.\n{hidden}\n"))) == [], hidden


def test_a_private_word_in_a_body_is_named_by_its_line_and_never_printed(home):
    with given("the user lists one private word in hub and two in a file, and names a second file that is not here"):
        home.install()
        listed = os.path.join(home.root, "private-words.txt")
        with open(listed, "w", encoding="utf-8") as handle:
            handle.write("Fern Hollow\n\nMu\u0308nzel\n")
        home.step("set", "core.private_words", "Quillbrook", "C++Bot")
        home.step("set", "core.private_words_files", listed, os.path.join(home.root, "not-here.txt"))
        start = first_extra_line()
    with when("a body holds them as text, in a link, in code, in a comment, over two lines and inside longer words"):
        body = good_body("Made for quillbrook.\n"                                    # 0
                         "[The notes](https://example.com/notes_Quillbrook.txt)\n"   # 1
                         "`c++bot` runs it.\n"                                      # 2
                         "<!-- M\u00fcnzel asked -->\n"                             # 3
                         "It opened in Fern\nHollow.\n"                            # 4, 5
                         "Quillbrooks and afern hollow are other words.\n")        # 6
        done = pr_check(home, body)
        result = findings(home, body)
    with then("it exits 1 and names each line, and no output holds a word"):
        assert done.returncode == 1
        assert kinds(result) == [("private_word", start + number) for number in range(5)]
        assert f"Line {start} holds a word from the user's private words list" in done.stdout
        output = (done.stdout + done.stderr + json.dumps(result)).lower()
        assert not [word for word in ("quillbrook", "c++bot", "hollow", "nzel") if word in output]
    with and_("a clean body passes with the clean line alone, also with one file missing"):
        assert pr_check(home, good_body()).stdout.strip() == quoted(home, "check_clean.md")
    with when("one of the files can not be read as a list"):
        home.step("set", "core.private_words_files", listed, home.work)
        done = pr_check(home, good_body())
    with then("the check still runs, and a notice says that it may have missed a word"):
        assert done.returncode == 0
        assert done.stdout.strip() == quoted(home, "check_clean.md") + "\n" + quoted(home, "check_words_not_read.md")
    with and_("the option's text and the feature flags page say what is checked and what is not"):
        core = json.loads(read(os.path.join(home.plugin, "parts", "core", "part.json")))
        row = next(line for line in read(FLAGS_PAGE).split("\n")
                   if line.startswith("| core |"))
        for words in (core["children"][0]["does"], row):
            assert "pr-check" in words and "Nothing checks commits, PR titles, comments or files" in words


def line_of(body, words):
    return body.split("\n").index(words) + 1


def test_hubs_shape_fails_a_heading_a_tested_part_a_fourth_story_an_empty_fold_and_the_wrong_order_by_line(home):
    with given("hub is installed in a repo without a PR template"):
        home.install()
    with when("a body has a heading above its story, or one inside a fold"):
        above = "## Why\n\n" + good_body()
        inside = good_body("### Notes on the test data\n\nA slow network waits.")
    with then("each heading fails at its own line, and a heading in code or a comment is none"):
        assert kinds(findings(home, above)) == [("heading", 1)]
        assert kinds(findings(home, inside)) == [("heading", line_of(inside, "### Notes on the test data"))]
        for hidden in ("```md\n## Why\n```", "<!--\n## Why\n-->"):
            assert kinds(findings(home, good_body("A slow network waits.\n" + hidden))) == [], hidden
    with when("a body names what was tested, how to check it, a decision or an open question"):
        parts = [good_body() + "## How it was tested\n",
                 good_body() + fold("How it was tested", "The upload scenario ran."),
                 good_body() + fold("To check it", "Upload a file with the network off."),
                 good_body("**Testing**\n\nThe upload scenario ran."),
                 good_body("Tested: the upload scenario, not on a phone."),
                 good_body("- __Open questions:__ whether the limit is a setting."),
                 good_body() + fold("Decisions", "Three tries, because the drops are short.")]
    with then("each one fails as a banned part at the line that names it, inside a fold too"):
        for body in parts:
            found = kinds(findings(home, body))
            assert [kind for kind, line in found] == ["banned_part"], body
            assert re.search(r"(?i)test|check|open questions|decisions", body.split("\n")[found[0][1] - 1]), body
    with and_("a fold on how it works or on known limits, and a line that only says a word like note, pass"):
        for body in (good_body() + fold("How it works", "It waits one second, then two."),
                     good_body() + fold("Known limits", "A drop longer than a minute still loses the file."),
                     good_body("Note: the scenario drops the network for two seconds.")):
            assert kinds(findings(home, body)) == [], body
    with and_("a fold that lists areas of the repo, one of them named Tests, passes, and a bold or tested item fails"):
        areas = "- Tests: old lab tests, helpers and fixtures.\n- Library: four unused functions."
        assert kinds(findings(home, good_body(areas))) == []
        for item in ("- **Tests:** the upload scenario ran.", "1. Tested: the upload scenario, not on a phone.",
                     "- Decisions: we keep the old move code.", "- Testing: the upload scenario ran."):
            assert kinds(findings(home, good_body(item))) == [("banned_part", first_extra_line())], item
    with when("a body has three stories, and then a fourth one outside a fold"):
        story = "- As a customer, when I upload file {}, I expect to see it in my list.\n"
        three = "".join(story.format(number) for number in range(3)) + "\n" + CHART + CAPTION
        four = "".join(story.format(number) for number in range(4)) + "\n" + CHART + CAPTION
        apart = STORY + STORY + STORY + STORY + CHART + CAPTION
    with then("three pass, and the fourth fails at the paragraph that holds it"):
        assert kinds(findings(home, three)) == []
        assert kinds(findings(home, four)) == [("too_many_stories", 1)]
        assert kinds(findings(home, apart)) == [("too_many_stories", 7)]
    with and_("a fourth story inside a fold passes"):
        assert kinds(findings(home, three + fold("More stories", story.format(3)))) == []
    with when("a fold is empty, or only says that there is nothing"):
        for nothing in ("", "None", "- None.", "**Nothing**", "N/A", "<!-- which keys? -->"):
            body = good_body() + fold("Known limits", nothing)
            with then(f"it fails as an empty part at the fold's line: {nothing!r}"):
                assert kinds(findings(home, body)) == [("empty_part", line_of(body, "<details><summary>Known limits"
                                                                                        "</summary>"))], nothing
    with and_("a fold that only starts with None, or holds only code, an image or a list, is not empty"):
        for something in ("None of the keys has a default.", "```sh\nmake test\n```",
                          "![The bar](https://example.com/bar.png)", "- `RETRY_LIMIT` needs a value."):
            assert kinds(findings(home, good_body() + fold("Known limits", something))) == [], something
    with when("the parts come in the wrong order: a story after media, or media after a fold"):
        story_late = CHART + CAPTION + STORY
        media_late = STORY + fold("How it works", "It waits.") + GIF
    with then("the part that comes too late fails at its line"):
        assert kinds(findings(home, story_late)) == [("out_of_order", line_of(story_late, STORY.strip()))]
        assert kinds(findings(home, media_late)) == [("out_of_order", line_of(media_late, GIF.strip()))]
    with and_("a summary above the stories, and a caption with no media before it, fail as extra text"):
        assert kinds(findings(home, "Adds a retry to the upload.\n\n" + good_body())) == [("extra_text", 1)]
        assert kinds(findings(home, STORY + CAPTION + CHART)) == [("extra_text", 3)]


def test_hubs_shape_needs_a_story_outside_the_folds_and_a_body_without_a_picture_gets_a_notice(home):
    def found(body):
        return [(finding["kind"], finding["line"]) for finding in findings(home, body)["findings"]]

    with given("hub is installed in a repo without a PR template"):
        home.install()
    with when("the body hides its story in a comment or code, or has no story at all"):
        for instead in ("", f"<!-- {STORY} -->\n\n", f"```\n{STORY}```\n\n"):
            with then("it fails on the story alone"):
                assert found(good_body().replace(STORY, instead)) == [("missing_story", None)], instead
        done = pr_check(home, good_body().replace(STORY, ""))
        assert done.returncode == 1 and done.stdout.strip() == quoted(home, "check_missing_story.md")
    with and_("a story only in a fold does not count either"):
        assert found(good_body().replace(STORY, "") + fold("Stories", STORY)) == [("missing_story", None)]
    with when("the story is the template's placeholder, has no when or no I expect, or is split over two items"):
        for instead in ("- As a {role}, when I {action}, I expect to see {result}.\n\n",
                        "- As a customer, I want uploads that work.\n\n",
                        "The list flickers as a user scrolls, when I expect it to stay.\n\n",
                        "- As a customer, I upload a file.\n- It waits when I expect it to go on.\n\n"):
            with then("it fails on the story, and the words are text that is no story"):
                assert found(good_body().replace(STORY, instead)) == [("extra_text", 1), ("missing_story", None)], instead
    with and_("a body of 60,000 characters that repeats as a and when, with no story, is read within seconds"):
        started = time.monotonic()
        assert ("missing_story", None) in found(good_body().replace(STORY, "as a user when\n" * 4000 + "\n"))
        assert time.monotonic() - started < 30
    with and_("a story passes in any case, in bold, without commas, over two lines and outside a list"):
        for story in ("As an admin, when I open the page, I expect a list of the uploads.\n\n",
                      "* **As a** customer, **when** the network drops, **I expect** the upload to finish.\n\n",
                      "1. as a user when I click this I expect to see the file\n\n",
                      "- As a customer, when the network drops\n  for two seconds, I expect to see\n  the file.\n\n"):
            assert found(good_body().replace(STORY, story)) == [], story
    with when("the body is a story with no image and no chart"):
        done = pr_check(home, STORY)
    with then("it passes with a notice, which asks for one or for the reason in the chat and not in the body"):
        assert done.returncode == 0
        assert done.stdout.strip() == quoted(home, "check_clean.md") + "\n" + quoted(home, "check_no_picture.md")
        assert "tell the user why" in done.stdout and "This is a notice, not a failure" in done.stdout
    with and_("an image alone is enough, and one in a code block, a comment or inline code is none"):
        tag = '<img width="800" alt="The bar" src="https://github.com/user-attachments/assets/00000000" />'
        for image in ("![The bar](https://example.com/bar.gif)", tag):
            assert findings(home, STORY + image + "\n\n" + CAPTION)["notice"] is None, image
            for hidden in (f"```\n{image}\n```", f"<!-- {image} -->", f"`{image}`"):
                assert findings(home, STORY + hidden + "\n")["notice"], hidden
    with when("the body is empty, or holds only spaces, tabs and empty lines"):
        for nothing in ("", "  \n\n\t\n   \n"):
            done = pr_check(home, nothing)
            with then(f"it fails on the missing story alone, without a crash: {nothing!r}"):
                assert done.returncode == 1 and "Traceback" not in done.stderr, done.stderr
                assert found(nothing) == [("missing_story", None)]
                assert done.stdout.strip().split("\n")[0] == quoted(home, "check_missing_story.md")
    with when("a chart or an image has no caption below it"):
        image = "![The bar](https://example.com/bar.gif)\n\n"
        for body in (STORY + CHART, STORY + image + fold("More", "It waits."), STORY + image + CHART + CAPTION):
            result = findings(home, body)
            with then("the body passes with a notice that names the line of the picture"):
                assert kinds(result) == [], body
                assert result["notice"] == quoted(home, "check_no_caption.md").replace("{line}", "3"), body
    with and_("a picture with its caption, or a code block that is no chart, gets no such notice"):
        assert findings(home, good_body())["notice"] is None and findings(home, full_body())["notice"] is None
        assert findings(home, good_body() + "```sh\nmake test\n```\n")["notice"] is None
    with and_("a long story without a picture fails on its length and still gets the picture notice"):
        both = findings(home, STORY.replace("my list.", "my list " + " ".join(["word"] * 380) + "."))
        assert kinds(both) == [("too_long", None)] and both["notice"] == quoted(home, "check_no_picture.md")


def word_total(markdown):
    """The scenario's own count of a body: its words outside fences, details blocks, comments and images."""
    markdown = re.sub(r"(?ms)^[ \t]*(`{3,}|~{3,}).*?^[ \t]*\1[ \t]*$", " ", markdown)
    markdown = re.sub(r"(?is)<details\b.*?</details\s*>", " ", markdown)
    markdown = re.sub(r"(?s)<!--.*?-->", " ", markdown)
    markdown = re.sub(r"!\[[^\]]*\]\([^)]*\)|<img\b[^>]*>", " ", markdown)
    return len(markdown.split())


def body_of_words(total):
    """good_body() with its story made longer, so the body has this many words to read."""
    body = good_body()
    return body.replace("my list.", "my list" + " word" * (total - word_total(body)) + ".")


def test_a_body_over_a_minute_of_reading_fails_in_hubs_shape_and_gets_a_notice_under_a_template(home):
    with given("hub is installed in a repo without a PR template, and a body whose story makes 241 words to read"):
        home.install()
        long, at_limit = body_of_words(241), body_of_words(240)
        assert word_total(long) == 241
    with when("the check runs on it"):
        done = pr_check(home, long)
        result = findings(home, long)
    with then("it exits 1 on the length alone, names the count, and the file is as it was"):
        assert done.returncode == 1
        assert kinds(result) == [("too_long", None)] and result["findings"][0]["words"] == 241
        assert done.stdout.strip().split("\n")[0] == quoted(home, "check_too_long.md").replace("{words}", "241")
        assert read(os.path.join(home.root, "body.md")) == long
    with and_("a body of 240 words, one minute of reading, passes"):
        assert findings(home, at_limit)["findings"] == []
    with and_("the same 300 words in a fold pass, because a fold is read only by who opens it"):
        assert findings(home, good_body(LONG_WORDS))["findings"] == []
    with when("the repo has its own PR template, so the repo's shape wins"):
        os.makedirs(os.path.join(home.work, ".github"))
        with open(os.path.join(home.work, ".github", "pull_request_template.md"), "w") as handle:
            handle.write("## Summary\n")
        own = "## Summary\n\nAdds a retry.\n\n" + " ".join(["word"] * 380) + "\n"
        result = findings(home, own)
    with then("the long body passes with a notice that names its count"):
        assert pr_check(home, own).returncode == 0
        assert result["findings"] == [] and str(word_total(own)) in result["notice"]


def test_code_charts_images_folds_and_comments_do_not_count_toward_the_length(home):
    with given("hub is installed and a body with a story, then long code, a long chart, two images with a long text, "
               "a caption under the chart and under each image, a long fold and a long comment"):
        home.install()
        many = LONG_WORDS
        body = (STORY + f"```sh\n{many}\n```\n\n```mermaid\nflowchart LR\n{many}\n```\n\n" + CAPTION
                + f"![{many}](https://example.com/upload.gif)\n\n" + CAPTION
                + f'<img alt="{many}" src="https://github.com/user-attachments/assets/00000000" />\n\n' + CAPTION
                + fold("Logs", many) + f"<!-- {many} -->\n")
    with when("the check runs on it"):
        result = findings(home, body)
    with then("it gives no notice and no finding"):
        assert result["notice"] is None and result["findings"] == []


def readme_words(markdown):
    """The scenario's own count: words outside fences, details blocks, comments, images and table marks."""
    markdown = re.sub(r"(?ms)^[ \t]*(`{3,}|~{3,}).*?^[ \t]*\1[ \t]*$", " ", markdown)
    markdown = re.sub(r"(?is)<details\b.*?</details\s*>", " ", markdown)
    markdown = re.sub(r"(?s)<!--.*?-->", " ", markdown)
    markdown = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", markdown)
    markdown = re.sub(r"(?m)^\|[-|: ]+\|$", " ", markdown)
    return len([word for word in markdown.split() if word != "|"])


def test_a_readme_gets_a_notice_over_600_words_without_alt_text_and_table_marks_and_never_fails(home):
    with given("hub is installed and a README of 590 words with a long image alt text and a table"):
        home.install()
        alt = " ".join(["Star Pilot lands on the moon"] * 10)
        short = ("# Star Pilot\n\n![" + alt + "](docs/media/tour.gif)\n\n"
                 "| Name | Role |\n|---|---|\n| sam | gardener |\n| alex | builder |\n\n"
                 + " ".join(["word"] * 581) + "\n")
        assert readme_words(short) == 590 and len(short.split()) > 600
    with when("pr-check --readme runs on it"):
        quiet = home.step("pr-check", "--readme", write(home, "README.md", short), check=False)
    with then("it exits 0 and prints nothing, because alt text and table marks do not count"):
        assert quiet.returncode == 0, quiet.stderr
        assert quiet.stdout.strip() == ""
    with when("a README of 610 words, with the same alt text, a table and no body shape at all, is checked"):
        long = ("# Moon Rover\n\n![" + alt + "](docs/media/rover.gif)\n\n"
                "| Name | Role |\n|---|---|\n| robin | driver |\n\n" + " ".join(["word"] * 603) + "\n")
        assert readme_words(long) == 610 and len(long.split()) > 670
        path = write(home, "README.md", long)
        loud = home.step("pr-check", "--readme", path, check=False)
    with then("it exits 0 with the one notice line, which names 610 words, and the file is as it was"):
        assert loud.returncode == 0, loud.stderr
        notice = quoted(home, "check_readme_length.md").replace("{words}", "610").replace("{minutes}", "3")
        assert loud.stdout.strip() == notice
        assert read(path) == long
    with and_("--readme without a file exits 2 with the usage"):
        refused = home.step("pr-check", "--readme", check=False)
        assert refused.returncode == 2 and "--readme" in refused.stderr


def test_a_repos_pr_template_wins_over_hubs_shape_with_its_headings_tested_part_and_long_text(home):
    with given("hub is installed and the repo has a PR template with its own headings, in upper case"):
        home.install()
        os.makedirs(os.path.join(home.work, ".github"))
        with open(os.path.join(home.work, ".github", "PULL_REQUEST_TEMPLATE.md"), "w") as handle:
            handle.write("## Summary\n\n<!-- what and why -->\n\n## Testing\n\n## Migrations\n")
        own = ("## Summary\n\nAdds a retry.\n\n## Testing\n\nThe upload scenario. Not tested on a phone.\n\n"
               "## Migrations\n\nNone\n")
    with when("a body with the template's headings, a tested part, None under one and no story is checked from a "
              "folder inside the repo"):
        inside = os.path.join(home.work, "src")
        os.makedirs(inside)
        result = findings(home, own, cwd=inside)
    with then("it passes with no notice, because the repo's shape wins over hub's stories, media and folds"):
        assert result == {"findings": [], "notice": None,
                          "headings_from": os.path.join(".github", "PULL_REQUEST_TEMPLATE.md")}
    with and_("a body that misses one of the template's headings fails on that heading alone"):
        assert [(finding["kind"], finding.get("heading")) for finding in findings(home, own.split("## Migrations")[0])
                ["findings"]] == [("missing_heading", "Migrations")]
    with when("a body in hub's own shape is checked in that repo"):
        result = findings(home, full_body())
    with then("it misses every heading of the template, and hub's shape asks for nothing more"):
        assert [finding.get("heading") for finding in result["findings"]] == ["Summary", "Testing", "Migrations"]
    with when("the repo has a folder of templates instead, and the body matches one of them"):
        os.remove(os.path.join(home.work, ".github", "PULL_REQUEST_TEMPLATE.md"))
        folder = os.path.join(home.work, ".github", "PULL_REQUEST_TEMPLATE")
        os.makedirs(folder)
        for name, heading in (("bug.md", "Steps to reproduce"), ("feature.md", "Motivation")):
            with open(os.path.join(folder, name), "w") as handle:
                handle.write(f"## {heading}\n")
        result = findings(home, "## Motivation\n\nUsers lose uploads.\n\n## How it was tested\n\nThe upload scenario.\n")
    with then("it passes and names the template it follows, even with a tested part hub's shape would refuse"):
        assert result["findings"] == []
        assert result["headings_from"] == os.path.join(".github", "PULL_REQUEST_TEMPLATE", "feature.md")
    with and_("of two templates that miss as many headings, the first by name counts"):
        result = findings(home, "## Notes\n\nUsers lose uploads.\n")
        assert result["headings_from"] == os.path.join(".github", "PULL_REQUEST_TEMPLATE", "bug.md")
        assert [finding.get("heading") for finding in result["findings"]] == ["Steps to reproduce"]


REFERENCE_LINES = [
    "Fixes #12.", "See PR 7 and issue 9.", "acme/app#3 is related.", "APP-42 asks for it.",
    "UTF-8 and SHA-256 are not tickets.", "colour: #123456 stays.", "[#5](https://github.com/acme/app/pull/5)",
    "https://github.com/acme/app/pull/6", "`#8` in code", "a&#9;b", "Plain words only.", "issue #10 and #11",
    "The fix is in #5395.", "The notes are in `~/notes/fix.md` and ./run.sh.", "See shot.png and Desktop/a.pdf.",
    "The choice is kept in `~/.config/app/profile.json`, under names that start with `hub-`.",
    "GPT-5 wrote the COVID-19 page, and the header follows RFC-7231.",
]
# The lines above that name a bare PR, issue or ticket, or a path outside backticks that starts with ~/ or ./.
FLAGGED_LINES = {0, 1, 2, 3, 11, 12, 13}


def test_the_check_finds_bare_references_with_its_own_patterns(home):
    with given("hub is installed, and the copy holds no part that reads replies for references"):
        home.install()
        assert not os.path.exists(os.path.join(home.plugin, "parts", "link_check"))
    with when("a body holds one sample per line and the check runs"):
        result = findings(home, good_body("\n".join(REFERENCE_LINES) + "\n"))
        first = first_extra_line()
    with then("it flags each bare PR, issue, ticket and home path, and passes colours, code, links and common words"):
        flagged = {finding["line"] - first for finding in result["findings"] if finding["kind"] == "bare_reference"}
        assert flagged == FLAGGED_LINES, sorted(flagged)
    with when("an older settings file still holds the link check's ticket prefixes and its own folders"):
        data = home.settings() if os.path.exists(home.user_file) else {"version": 1, "flags": {}}
        data.setdefault("flags", {}).update({
            "link_check.tickets.prefixes": {"by": "user", "value": ["OPS"]},
            "link_check.local_paths.folders": {"by": "user", "value": ["Desktop"]}})
        home.write_json(home.user_file, data)
        again = findings(home, good_body("\n".join(REFERENCE_LINES) + "\n"))
    with then("the check reads the same lines, because those flags went with the part"):
        assert {finding["line"] - first for finding in again["findings"]
                if finding["kind"] == "bare_reference"} == FLAGGED_LINES


def test_the_step_refuses_wrong_words_and_a_switched_off_part(home):
    with given("hub is installed"):
        home.install()
    with then("pr-check without a file and pr-night with words exit 2 with their usage"):
        assert home.step("pr-check", check=False).returncode == 2
        assert home.step("pr-check", "a.md", "--yaml", check=False).returncode == 2
        assert home.step("pr-night", "now", check=False).returncode == 2
    with when("the user turns pr off"):
        home.step("off", "pr")
    with then("its commands do not run"):
        refused = home.step("pr-night", check=False)
        assert refused.returncode != 0 and "pr is off" in refused.stderr


# The night hold


def test_night_hold_uses_away_guards_time_zone(home):
    with given("hub is installed, away_guard is on and its time zone is Asia/Tokyo, nine hours ahead of UTC"):
        home.install()
        home.step("on", "away_guard")
        home.step_from_mod("set", "away_guard.time_zone", "Asia/Tokyo")
    with when("the step asks at 22:30 in Tokyo"):
        state = night(home, "2026-03-02T13:30:00Z")
    with then("the steps wait until 07:00 Tokyo time, and the line says so"):
        assert state["held"] and state["until"] == "07:00" and state["time_zone"] == "Asia/Tokyo"
        assert "Asia/Tokyo" in state["line"] and "07:00" in state["line"] and "send it now" in state["line"]
    with when("the step asks at 08:30 in Tokyo"):
        state = night(home, "2026-03-02T23:30:00Z")
    with then("nothing waits, and the line says the waiting steps go now"):
        assert not state["held"] and state["line"] == quoted(home, "night_release.md").replace("{until}", "07:00")


def test_without_away_guard_the_night_hold_uses_the_system_time_zone(home):
    with given("hub is installed, away_guard is off and the system time zone is UTC"):
        home.install_without("away_guard")
        assert not home.show()["flags"]["away_guard"]["runs"]
        home.step_from_mod("set", "away_guard.time_zone", "Asia/Tokyo")
    with when("the step asks at 23:30 UTC, which is morning in Tokyo"):
        state = night(home, "2026-03-02T23:30:00Z", {"TZ": "UTC"})
    with then("the steps wait, because away_guard's zone counts only while it runs"):
        assert state["held"] and state["until"] == "07:00" and state["time_zone"] == "UTC"
    with when("the step asks at 12:00 UTC"):
        state = night(home, "2026-03-02T12:00:00Z", {"TZ": "UTC"})
    with then("nothing waits"):
        assert not state["held"]


def test_the_night_hold_never_holds_when_it_is_off_or_the_hours_are_empty(home):
    with given("hub is installed and the system time zone is UTC"):
        home.install()
    with when("the user turns off the night hold method and the step asks at 23:30 UTC"):
        home.step("off", "pr.instructions.night_hold")
        state = night(home, "2026-03-02T23:30:00Z", {"TZ": "UTC"})
    with then("nothing waits"):
        assert not state["held"]
    with when("the method is on again but the quiet hours are empty"):
        home.step("on", "pr.instructions.night_hold")
        home.step_from_mod("set", "pr.quiet_hours", "")
        state = night(home, "2026-03-02T23:30:00Z", {"TZ": "UTC"})
    with then("nothing waits, and there is no line"):
        assert not state["held"] and state["line"] == "" and state["until"] is None


def test_a_new_install_holds_steps_from_22_to_7(home):
    with given("hub is installed with the defaults and the system time zone is UTC"):
        home.install()
    with then("the night hold holds at 22:00 and 06:59, and not at 21:59 or 07:00"):
        held = {at: night(home, f"2026-03-02T{at}:00Z", {"TZ": "UTC"})["held"]
                for at in ("21:59", "22:00", "06:59", "07:00")}
        assert held == {"21:59": False, "22:00": True, "06:59": True, "07:00": False}


UNREADABLE_HOURS = ["22-7", "10pm-7am", "22:00\u201307:00", "22:00 to 07:00", "25:00-07:00", "07:00-07:00"]


def test_quiet_hours_hub_can_not_read_are_refused_and_a_stored_one_gets_a_message(home):
    with given("hub is installed with the defaults and the system time zone is UTC"):
        home.install()
    for flag in ("pr.quiet_hours", "away_guard.quiet_hours"):
        with when("the user sets hours in another spelling"):
            refused = [home.step("set", flag, hours, check=False) for hours in UNREADABLE_HOURS]
        with then("hub refuses each one, names the right shape and stores nothing"):
            for hours, done in zip(UNREADABLE_HOURS, refused, strict=True):
                assert done.returncode == 1 and f"{flag} takes hours" in done.stderr, hours
                assert "22:00-07:00" in done.stderr and "Traceback" not in done.stderr, hours
            stored = home.settings()["flags"] if os.path.exists(home.user_file) else {}
            assert flag not in stored
        with and_("hours in the right shape are stored, with or without spaces, and so is an empty text"):
            for hours in ("21:00 - 6:30", "", "22:00-07:00"):
                assert home.step("set", flag, hours, check=False).returncode == 0, hours
    with when("an earlier hub stored hours it can not read, and the steps run at 02:00"):
        data = home.settings()
        for flag in ("pr.quiet_hours", "away_guard.quiet_hours"):
            data["flags"][flag] = {"by": "user", "value": "10pm-7am"}
        home.write_json(home.user_file, data)
        state = night(home, "2026-03-02T02:00:00Z", {"TZ": "UTC"})
        away = home.step("away", "status")
    with then("nothing waits, and each says that it can not read the hours and names the right shape"):
        assert not state["held"] and state["until"] is None
        assert state["line"] == quoted(home, "night_unreadable.md") and "22:00-07:00" in state["line"]
        assert away.stdout.startswith("not away\n")
        assert "can not read the hours in away_guard.quiet_hours" in away.stdout and "23:30-06:30" in away.stdout
    with and_("the skill tells Claude to show that line"):
        assert "can not read the quiet hours, show it and ask before you run" in section_text(shipped_skill(home), "pr.instructions.night_hold")


def test_the_night_of_a_clock_change_ends_at_the_hour_the_user_set(home):
    with given("hub is installed, and clocks in Paris go forward on 29 March 2026 and back on 25 October 2026"):
        home.install()
        home.step_from_mod("set", "away_guard.time_zone", "Europe/Paris")
    with when("the step asks before and after each change, with away_guard's zone and with the system's"):
        times = ["2026-03-28T22:30:00Z", "2026-03-29T04:30:00Z", "2026-10-24T21:30:00Z", "2026-10-25T05:30:00Z"]
        with_zone = [night(home, at, {"TZ": "UTC"}) for at in times]
        home.step_from_mod("set", "away_guard.time_zone", "")
        with_system = [night(home, at, {"TZ": "Europe/Paris"}) for at in times]
    with then("every one waits until 07:00 and says so"):
        assert [(state["held"], state["until"]) for state in with_zone + with_system] == [(True, "07:00")] * 8
        assert all("07:00" in state["line"] for state in with_zone + with_system)
    with and_("it lets go at 07:00 on the changed clock"):
        assert not night(home, "2026-03-29T05:00:00Z", {"TZ": "Europe/Paris"})["held"]
        assert not night(home, "2026-10-25T06:00:00Z", {"TZ": "Europe/Paris"})["held"]
    with when("the hours end at 02:30, a time that comes twice in autumn, and the step asks the second time at 02:10"):
        home.step_from_mod("set", "pr.quiet_hours", "22:00-02:30")
        again = night(home, "2026-10-25T01:10:00Z", {"TZ": "Europe/Paris"})
    with then("it waits until 02:30"):
        assert again["held"] and again["until"] == "02:30"


def test_the_utc_commit_method_names_every_command_that_writes_commits(home):
    with given("a public repo, a zone that is not UTC, and the method's text"):
        home.install()
        method = section_text(shipped_skill(home), "pr.instructions.utc_commits")
    with then("it asks for TZ=UTC before each command that writes a commit, not only before git commit"):
        for command in ("rebase", "cherry-pick", "revert", "merge", "pull", "am", "commit"):
            assert f"git {command}`" in method or f"git {command} " in method, command
        assert "TZ=UTC git commit" in method and "`--continue`" in method


# The skill's commands as Claude runs them, in a real repo. Only GitHub is a fake.

RECORDING_GH = """#!/bin/sh
printf '%s\\n' "$*" >> "$HUB_GH_LOG"
echo "gh is not reachable in this test" >&2
exit 1
"""


def skill_command(home, name):
    """The shell words the linked hub-pr skill gives for one of its commands."""
    found = re.findall(r"`(python3 -I \S+ " + name + r")[^`]*`", linked_skill(home))
    assert found, name
    return shlex.split(found[0])


def with_recording_gh(home):
    """A gh first on PATH that records each call and reaches nothing. Returns the log path."""
    folder = os.path.join(home.root, "gh-bin")
    os.makedirs(folder)
    with open(os.path.join(folder, "gh"), "w") as handle:
        handle.write(RECORDING_GH)
    os.chmod(os.path.join(folder, "gh"), 0o755)
    home.env["PATH"] = folder + os.pathsep + home.env["PATH"]
    home.env["HUB_GH_LOG"] = os.path.join(home.root, "gh-calls.log")
    return home.env["HUB_GH_LOG"]


def calls(log):
    return read(log).splitlines() if os.path.exists(log) else []


def shop_repo(home):
    """A real repo on a feature branch, with a PR template and a nested source folder."""
    repo = os.path.join(home.root, "work", "shop")
    os.makedirs(os.path.join(repo, ".github"))
    os.makedirs(os.path.join(repo, "src", "upload"))
    home.git("init", "-q", cwd=repo)
    with open(os.path.join(repo, ".github", "pull_request_template.md"), "w") as handle:
        handle.write("## Summary\n\n<!-- what and why -->\n\n## How to test\n\n## Risks\n")
    with open(os.path.join(repo, "src", "upload", "retry.py"), "w") as handle:
        handle.write("TRIES = 1\n")
    home.git("add", ".", cwd=repo)
    home.git("commit", "-q", "-m", "Start the shop", cwd=repo)
    home.git("checkout", "-q", "-b", "feat/upload-retry", cwd=repo)
    with open(os.path.join(repo, "src", "upload", "retry.py"), "w") as handle:
        handle.write("TRIES = 3\n")
    home.git("commit", "-q", "-am", "Retry the upload three times", cwd=repo)
    return repo


def repo_state(home, repo):
    return home.git("rev-parse", "HEAD", cwd=repo).stdout, home.git("status", "--porcelain", "--ignored", cwd=repo).stdout


def run_at(home, words, at, cwd, stdin=None):
    previous = dict(home.env)
    home.env.update({"HUB_TEST_NOW": at, "TZ": "UTC"})
    try:
        return home.run(words, cwd=cwd, stdin=stdin, check=False)
    finally:
        home.env.clear()
        home.env.update(previous)


def test_a_body_draft_goes_from_findings_to_clean_from_a_file_and_stdin_and_an_empty_body_fails_deep_in_a_real_repo(home):
    with given("hub is installed, a repo on a feature branch has its own PR template, and gh only records calls"):
        home.install()
        repo = shop_repo(home)
        gh_log = with_recording_gh(home)
        before = repo_state(home, repo)
        check = skill_command(home, "pr-check")
        deep = os.path.join(repo, "src", "upload")
    with and_("a first draft outside the repo uses hub's shape, tags a person, names a bare PR and has an em dash"):
        draft = os.path.join(home.root, "drafts", "body.md")
        os.makedirs(os.path.dirname(draft))
        text = ("## Summary\n\nThanks @sam, this retries the upload" + DASH + "three times.\n"
                "It follows #41.\n\n## How to test\n\nUpload a file with the network off for two seconds.\n")
        with open(draft, "w") as handle:
            handle.write(text)
    with when("Claude runs the check exactly as the built skill writes it, from two folders deep in the repo"):
        first = run_at(home, [*check, draft], "2026-03-02T12:00:00Z", deep)
        as_json = json.loads(run_at(home, [*check, draft, "--json"], "2026-03-02T12:00:00Z", deep).stdout)
    with then("it fails with each finding by kind and line, and takes the shape from the repo's template"):
        assert first.returncode == 1, first.stderr
        assert kinds(as_json) == [("bare_reference", 4), ("em_dash", 3), ("mention", 3), ("missing_heading", None)]
        assert [finding["heading"] for finding in as_json["findings"] if finding.get("heading")] == ["Risks"]
        assert as_json["headings_from"] == os.path.join(".github", "pull_request_template.md")
    with and_("the output names lines, never the values it found"):
        assert "Line 3 tags a person" in first.stdout and '"Risks"' in first.stdout
        assert "@sam" not in first.stdout and "#41" not in first.stdout and DASH not in first.stdout
    with when("Claude fixes the draft and passes it on stdin, as the skill allows with -"):
        fixed = ("## Summary\n\nThis retries the upload three times, then stops. It follows "
                 "[#41](https://github.com/acme/shop/pull/41).\n\n## How to test\n\nUpload a file with the "
                 "network off for two seconds. Not tested on a phone.\n\n## Risks\n\nA slow network waits up to three seconds longer.\n")
        second = run_at(home, [*check, "-"], "2026-03-02T12:00:00Z", deep, stdin=fixed)
    with then("it passes with the clean line"):
        assert second.returncode == 0 and second.stdout.strip() == quoted(home, "check_clean.md")
    with and_("the draft, the repo and its branch are as they were, and GitHub was never called"):
        assert read(draft) == text and repo_state(home, repo) == before
        assert home.git("branch", "--show-current", cwd=repo).stdout.strip() == "feat/upload-retry"
        assert calls(gh_log) == []
    with when("an empty body comes in on stdin"):
        empty = run_at(home, [*check, "-"], "2026-03-02T12:00:00Z", deep, stdin="")
        empty_json = json.loads(run_at(home, [*check, "-", "--json"], "2026-03-02T12:00:00Z", deep, stdin="").stdout)
    with then("it fails once for each heading of the template"):
        assert empty.returncode == 1
        assert [finding["heading"] for finding in empty_json["findings"]] == ["Summary", "How to test", "Risks"]


def test_the_night_hold_the_skill_names_follows_a_repos_hours_and_away_guards_zone(home):
    with given("hub is installed with the defaults, the system time zone is UTC and gh only records calls"):
        home.install()
        gh_log = with_recording_gh(home)
        night_hold = skill_command(home, "pr-night")
        outside = home.work
    with and_("a repo commits its own quiet hours, 20:00 to 08:00"):
        repo = shop_repo(home)
        home.step("set", "pr.quiet_hours", "20:00-08:00", "--project", cwd=repo)
        home.git("add", ".hub/hub.json", cwd=repo)
        home.git("commit", "-q", "-m", "Keep PR steps quiet at night", cwd=repo)

    def state(at, cwd):
        done = run_at(home, night_hold, at, cwd)
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)

    with when("Claude asks at 21:00 UTC inside the repo and in another repo"):
        inside, elsewhere = state("2026-03-02T21:00:00Z", repo), state("2026-03-02T21:00:00Z", outside)
    with then("the repo holds the steps until 08:00, and the other repo keeps the user's 22:00 start"):
        assert inside["held"] and inside["until"] == "08:00" and inside["time_zone"] == "UTC"
        assert "08:00" in inside["line"] and "send it now" in inside["line"]
        assert not elsewhere["held"]
    with when("Claude asks at 07:30 and at 08:00 UTC inside the repo"):
        late, morning = state("2026-03-03T07:30:00Z", repo), state("2026-03-03T08:00:00Z", repo)
    with then("07:30 still waits, and at 08:00 the line says the waiting steps go now"):
        assert late["held"]
        assert not morning["held"] and morning["line"] == quoted(home, "night_release.md").replace("{until}", "08:00")
    with when("the user turns on away_guard in Tokyo, nine hours ahead, and Claude asks at 23:30 UTC in the repo"):
        home.step("on", "away_guard")
        home.step_from_mod("set", "away_guard.time_zone", "Asia/Tokyo")
        tokyo = state("2026-03-02T23:30:00Z", repo)
    with then("it is 08:30 in Tokyo, so nothing waits, and the zone is Tokyo's"):
        assert not tokyo["held"] and tokyo["time_zone"] == "Asia/Tokyo"
    with and_("at 21:00 UTC, 06:00 in Tokyo, the steps wait until 08:00 Tokyo time"):
        dawn = state("2026-03-02T21:00:00Z", repo)
        assert dawn["held"] and dawn["until"] == "08:00" and "Asia/Tokyo" in dawn["line"]
    with when("the user turns the night hold method off"):
        home.step("off", "pr.instructions.night_hold")
    with then("the skill drops its night section, and the command holds nothing even at 23:00 in Tokyo"):
        # The skill writes its commands with this home's full path, and the temp folder's name may hold any word.
        assert "pr-night" not in linked_skill(home).replace(home.root, "")
        assert not state("2026-03-02T14:00:00Z", repo)["held"]
    with and_("GitHub was never called"):
        assert calls(gh_log) == []


def home_tree(home):
    """Every folder and file under the fake HOME, files with their size and change time.

    Python's byte cache in the plugin copy is left out, because python3 -I
    writes it for any script and it is not hub's state.
    """
    found = {}
    for folder, folders, names in os.walk(home.root):
        folders[:] = sorted(name for name in folders if name != "__pycache__")
        for name in folders:
            found[os.path.relpath(os.path.join(folder, name), home.root)] = "folder"
        for name in names:
            info = os.lstat(os.path.join(folder, name))
            found[os.path.relpath(os.path.join(folder, name), home.root)] = (info.st_size, info.st_mtime_ns)
    return found


def test_the_body_check_and_the_night_hold_read_settings_and_write_nothing_on_a_fresh_or_a_set_up_home(home):
    with given("hub's files are in a fresh HOME but hub was never applied, so there is no state, no settings and no link"):
        shutil.copytree(PLUGIN, home.plugin, ignore=shutil.ignore_patterns("__pycache__"))
        step = [sys.executable, "-I", os.path.join(home.plugin, "lib", "hub_switch.py")]
        check, night_hold = [*step, "pr-check"], [*step, "pr-night"]
        hub_made = [home.state, home.config, os.path.join(home.root, ".claude")]
        assert not any(os.path.exists(path) for path in hub_made)
    with and_("a repo commits quiet hours of its own, 20:00 to 08:00, written by hand in .hub/hub.json"):
        repo = shop_repo(home)
        os.makedirs(os.path.join(repo, ".hub"))
        with open(os.path.join(repo, ".hub", "hub.json"), "w") as handle:
            json.dump({"version": 1, "flags": {"pr.quiet_hours": {"by": "user", "value": "20:00-08:00"}}}, handle)
        home.git("add", ".hub/hub.json", cwd=repo)
        home.git("commit", "-q", "-m", "Keep PR steps quiet at night", cwd=repo)
    with and_("a clean draft body sits outside every repo, and a second body names a bare ticket and UTF-8"):
        draft = os.path.join(home.root, "drafts", "body.md")
        os.makedirs(os.path.dirname(draft))
        with open(draft, "w") as handle:
            handle.write(good_body())
        ticket_sentence = "It closes APP-42, and the export is UTF-8 now."
        with_ticket = good_body("\n" + ticket_sentence + "\n")
        ticket_line = with_ticket.split("\n").index(ticket_sentence) + 1
        before = home_tree(home)
    with when("Claude checks the clean draft from a repo without a template, and the second body on stdin"):
        clean = run_at(home, [*check, draft], "2026-03-02T12:00:00Z", home.work)
        ticket = run_at(home, [*check, "-", "--json"], "2026-03-02T12:00:00Z", home.work, stdin=with_ticket)
    with then("the clean draft passes in hub's own shape, and only the ticket is flagged, by the shipped lists"):
        assert clean.returncode == 0, clean.stderr
        assert clean.stdout.strip() == quoted(home, "check_clean.md")
        assert ticket.returncode == 1, ticket.stderr
        assert kinds(json.loads(ticket.stdout)) == [("bare_reference", ticket_line)]

    def state(at, cwd):
        done = run_at(home, night_hold, at, cwd)
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)

    with when("Claude asks the night hold at 21:00 UTC deep inside the repo, in another repo and outside any repo"):
        inside = state("2026-03-02T21:00:00Z", os.path.join(repo, "src", "upload"))
        elsewhere = state("2026-03-02T21:00:00Z", home.work)
        no_repo = state("2026-03-02T21:00:00Z", home.root)
    with then("the repo's own hours hold the steps until 08:00, and the shipped 22:00 start lets them go elsewhere"):
        assert inside["held"] and inside["until"] == "08:00" and inside["time_zone"] == "UTC"
        assert not elsewhere["held"] and elsewhere["until"] == "07:00"
        assert not no_repo["held"] and no_repo["until"] == "07:00"
    with when("Claude asks again at 23:30 UTC outside any repo"):
        late = state("2026-03-02T23:30:00Z", home.root)
    with then("the shipped quiet hours hold the steps until 07:00 in the system time zone"):
        assert late["held"] and late["until"] == "07:00" and late["time_zone"] == "UTC"
        assert late["line"] == quoted(home, "night_hold.md").replace("{time_zone}", "UTC").replace("{until}", "07:00")
    with and_("nothing under HOME or its XDG folders changed: no state, no resolved flags, no settings and no link"):
        assert home_tree(home) == before
        assert not any(os.path.exists(path) for path in hub_made)
    with when("the user's own settings sit under the settings folder's old name, with quiet hours from 21:00"):
        old_name = os.path.join(".config", "hubctl")
        new_name = os.path.relpath(home.config, home.root)
        os.makedirs(os.path.join(home.root, old_name))
        user_settings = json.dumps({"version": 1, "flags": {"pr.quiet_hours": {"by": "user", "value": "21:00-07:00"}}})
        with open(os.path.join(home.root, old_name, "hub.json"), "w") as handle:
            handle.write(user_settings)
        before_move = home_tree(home)
    with and_("Claude asks the night hold at 21:00 UTC outside any repo and checks the clean draft"):
        evening = state("2026-03-02T21:00:00Z", home.root)
        checked = run_at(home, [*check, draft], "2026-03-02T21:00:00Z", home.work)
    with then("the user's hours hold the steps until 07:00, and the draft still passes"):
        assert evening["held"] and evening["until"] == "07:00"
        assert checked.returncode == 0, checked.stderr
    with and_("the settings folder now has its new name with the file as it was, and nothing else was written"):

        def renamed(path):
            return new_name + path[len(old_name):] if path == old_name or path.startswith(old_name + os.sep) else path

        assert home_tree(home) == {renamed(path): value for path, value in before_move.items()}
        assert read(os.path.join(home.config, "hub.json")) == user_settings
        assert not os.path.exists(home.state) and not os.path.exists(os.path.join(home.root, ".claude"))
    with when("the user sets hub up, then deletes the link to hub's tuner agent"):
        home.step("apply")
        tuner_link = os.path.join(home.root, ".claude", "agents", "hub-tuner.md")
        assert os.path.islink(tuner_link)
        os.unlink(tuner_link)
        set_up = home_tree(home)
    with and_("Claude runs the check and the night hold as the linked skill gives them"):
        checked = run_at(home, [*skill_command(home, "pr-check"), draft], "2026-03-02T12:00:00Z", home.work)
        held = run_at(home, skill_command(home, "pr-night"), "2026-03-02T12:00:00Z", home.work)
    with then("both answer, the link stays gone, the tuner is not switched off for it, and nothing under HOME changed"):
        assert checked.returncode == 0, checked.stderr
        assert held.returncode == 0 and not json.loads(held.stdout)["held"], held.stderr
        assert not os.path.lexists(tuner_link)
        assert home_tree(home) == set_up


# the step with a count of how often it opens pr's part.json, as a last line
COUNTED_STEP = ("import runpy, sys; opened = []; sys.argv = sys.argv[1:]\n"
                "sys.addaudithook(lambda event, values: event == 'open' and str(values[0]).endswith('/pr/part.json') "
                "and opened.append(1))\n"
                "try: runpy.run_path(sys.argv[0], run_name='__main__')\n"
                "except SystemExit as end: print(len(opened)); raise\n")


def test_an_apply_does_not_read_every_part_again_for_each_section(home):
    step = os.path.join(home.plugin, "lib", "hub_switch.py")
    with given("an installed hub, whose skills and agents hold about a hundred sections"):
        home.install()
    with when("hub applies again"):
        opened = int(home.run([sys.executable, "-c", COUNTED_STEP, step, "apply"]).stdout.splitlines()[-1])
    with then("it reads a part's manifest a few times, not once for each section"):
        assert 1 <= opened <= 10, opened
    with when("a section names a value its option does not take"):
        changed = shipped_skill(home).replace("pr.open_as=draft", "pr.open_as=sideways")
        with open(part_path(home, "skill", "SKILL.md"), "w", encoding="utf-8") as handle:
            handle.write(changed)
        result = home.step("apply", check=False)
    with then("hub still names the section and the values that exist"):
        assert "pr.open_as has no value 'sideways'. It takes one of" in result.stdout + result.stderr
