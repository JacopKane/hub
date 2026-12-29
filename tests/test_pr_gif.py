"""The pr_gif part: the hub-pr-gif skill, which says how to record, check, upload and embed a GIF in a PR.

Every scenario installs hub in a temporary HOME and runs the real apply, switch and session start.
"""
import os
import re
import shlex
import shutil
import subprocess

import pytest
from conftest import DASH, PLUGIN
from steps import and_, given, then, when
from test_start_text_and_links import read, session_start

PART = "pr_gif"
SKILL_NAME = "hub-pr-gif"
# One phrase for each step of the skill's outline, in order.
OUTLINE = [
    "needs a GIF or an image",
    "Record the product in use",
    "a test run only when",
    "invented demo data",
    "every frame that differs from the one before",
    "record again",
    "outside the repo",
    "Never `git add`",
    "the repo's own README shows",
    "GitHub attachment",
    "waits for the user's order",
    "night hold",
    "Never press Comment",
    "one-line caption",
    "Never write a link to a file that was not uploaded",
    "A screenshot is fine when motion adds nothing",
    "When nothing fits, leave it out and tell the user why",
]
# Words that tie a skill to one machine or one person's setup.
NOT_GENERIC = ["~/.claude", "/Users/", "/home/", "/opt/homebrew", "chrome-lock", "scratchpad", "hubctl", "<!-- hub:"]


def skill_link(home):
    return os.path.join(home.root, ".claude", "skills", f"hub-{PART}")


def front_matter(text):
    head = text.split("---\n")[1]
    return dict(line.split(": ", 1) for line in head.strip().splitlines() if ": " in line)


def listed_skills(home):
    """{name: description} of each skill folder under ~/.claude/skills, read from its front matter."""
    folder = os.path.join(home.root, ".claude", "skills")
    heads = [front_matter(read(os.path.join(folder, entry, "SKILL.md"))) for entry in sorted(os.listdir(folder))
             if os.path.isfile(os.path.join(folder, entry, "SKILL.md"))]
    return {head["name"]: head.get("description", "") for head in heads}


def out_of_order(words, phrases):
    """The phrases not found after the one before them, each searched from where the one before it starts."""
    position, missing = 0, []
    for phrase in phrases:
        found = words.find(phrase, position)
        if found == -1:
            missing.append(phrase)
        else:
            position = found
    return missing


def offered(home):
    return [offer["id"] for offer in home.state_file("offers.json")["offers"]]


def test_a_new_install_lists_hub_pr_gif_and_its_text_walks_from_recording_to_the_caption(home):
    with given("hub is installed in a fresh HOME"):
        home.install()
    with then("pr_gif runs by default in both tools, and nothing offers it"):
        flags = home.show("--all")["flags"]
        assert flags[PART]["runs"] and flags[PART]["value"] == "on" and flags[PART]["by"] == "default"
        assert PART not in offered(home)
    with when("a session starts"):
        _, output = session_start(home)
    with then("the dispatcher asks Claude Code to read the skills again"):
        assert output["hookSpecificOutput"]["reloadSkills"] is True
    with and_("the skill listing holds hub-pr-gif, with a description that says when to use it"):
        description = listed_skills(home)[SKILL_NAME]
        assert "GIF" in description and "pull request" in description and "Use it" in description
    with and_("it asks for no line in the body that says why none fits"):
        assert "No GIF fits" not in read(os.path.join(skill_link(home), "SKILL.md")) and "why none" not in description
    with and_("its text loads through the link and walks each step of the outline in order"):
        text = read(os.path.join(skill_link(home), "SKILL.md"))
        words = " ".join(text.split())
        assert out_of_order(words, OUTLINE) == []
    with and_("it stays generic, with no machine paths, no setup of one person, no em dash and no sections"):
        assert [word for word in NOT_GENERIC if word in text] == []
        assert DASH not in text and len(text.splitlines()) <= 90
    with when("the user turns pr_gif off"):
        home.step("off", PART)
    with then("the link is gone and the listing no longer has the skill"):
        assert not os.path.lexists(skill_link(home))
        assert SKILL_NAME not in listed_skills(home)
    with when("the user turns it on again"):
        home.step("on", PART)
    with then("the same text is back"):
        assert read(os.path.join(skill_link(home), "SKILL.md")) == text


def test_an_update_that_brings_pr_gif_turns_it_on_and_links_the_skill_and_an_off_takes_it_away(home):
    with given("hub from before pr_gif shipped is installed, with pr on by default"):
        shutil.copytree(PLUGIN, home.plugin, ignore=shutil.ignore_patterns("__pycache__", PART))
        home.step("apply")
        before = home.show("--all")["flags"]
        assert PART not in before and before["pr"]["runs"]
        session_start(home)
    with when("the update adds the pr_gif part and apply runs"):
        shutil.copytree(os.path.join(PLUGIN, "parts", PART), os.path.join(home.plugin, "parts", PART),
                        ignore=shutil.ignore_patterns("__pycache__"))
        home.step("apply")
        _, output = session_start(home)
    with then("pr_gif runs by its default, the update names it once, nothing offers it, and the PR part still runs"):
        flags = home.show("--all")["flags"]
        assert (flags[PART]["value"], flags[PART]["runs"], flags[PART]["by"]) == ("on", True, "default")
        assert [change["id"] for change in home.state_file("update-summary.json")["changes"]] == [PART]
        assert offered(home) == []
        assert flags["pr"]["runs"]
    with and_("its skill is linked, and the session reads the skills again"):
        assert SKILL_NAME in listed_skills(home)
        assert output["hookSpecificOutput"]["reloadSkills"] is True
    with when("the user turns pr_gif off, hub applies again and a session starts"):
        home.step("off", PART)
        home.step("apply")
        session_start(home)
    with then("no skill is linked for it, and nothing offers it"):
        assert not os.path.lexists(skill_link(home)) and SKILL_NAME not in listed_skills(home)
        assert offered(home) == []
    with when("the user turns it on again and a session starts"):
        home.step("on", PART)
        _, output = session_start(home)
    with then("pr_gif runs, pinned on by the user, and the session reads the skills again"):
        assert home.show()["flags"][PART]["runs"]
        assert home.settings()["flags"][PART] == {"by": "user", "value": "on"}
        assert output["hookSpecificOutput"]["reloadSkills"] is True
    with and_("the listing holds hub-pr-gif, and its text is the shipped one"):
        assert SKILL_NAME in listed_skills(home)
        shipped = read(os.path.join(home.plugin, "parts", PART, "skill", "SKILL.md"))
        assert read(os.path.join(skill_link(home), "SKILL.md")) == shipped


# Two GIFs of 40 frames, with the pictures the check needs. The first is white, and four frames show something else:
# a small dot in the last corner, a red screen, a small dot at the left edge and a pale box the size of a word.
# In the second a square moves, so every frame differs.
FLASHES = ["x=317:y=197:w=3:h=3:color=gray:t=fill:enable='between(t,0.65,0.75)'",
           "x=0:y=0:w=320:h=200:color=red:t=fill:enable='between(t,1.55,1.65)'",
           "x=0:y=100:w=3:h=3:color=gray:t=fill:enable='between(t,2.45,2.55)'",
           "x=200:y=150:w=30:h=8:color=0xf4f4f4:t=fill:enable='between(t,3.15,3.25)'"]
GIFS = [("color=white:s=320x200:r=10:d=4", ",".join("drawbox=" + flash for flash in FLASHES), 2 * len(FLASHES) + 1),
        ("color=white:s=320x200:r=10:d=4,split[back][over];[over]crop=20:20:0:0,negate[square];"
         "[back][square]overlay=x=7*n:y=50", "null", 40)]
SHORT_FRAMES = {7, 16, 25, 32}  # the four flashes
# The block before each frame: its marks, one byte of flags, the frame's time in 0.01 seconds, a color and an end byte.
FRAME_TIME = re.compile(rb"(\x21\xf9\x04.)..(.\x00)", re.S)


def with_uneven_times(gif):
    """Give the short frames 0.1 seconds and every other frame 1 second, as a recorder that waits for changes does."""
    with open(gif, "rb") as handle:
        data = handle.read()
    assert len(FRAME_TIME.findall(data)) == 40
    times = iter((10 if number in SHORT_FRAMES else 100).to_bytes(2, "little") for number in range(40))
    with open(gif, "wb") as handle:
        handle.write(FRAME_TIME.sub(lambda match: match.group(1) + next(times) + match.group(2), data))


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="the skill's frame commands need ffmpeg")
def test_the_skills_own_commands_give_a_picture_of_a_flash_of_a_tenth_of_a_second(home):
    with given("hub is installed, and frames of a tenth of a second stand between frames of a second"):
        home.install()
        text = read(os.path.join(skill_link(home), "SKILL.md"))
        block = re.search(r"```bash\n(.*?)```", text, re.S).group(1)
    for number, (source, filters, wanted) in enumerate(GIFS):
        folder = os.path.join(home.root, f"recording-{number}")
        os.makedirs(folder)
        gif = os.path.join(folder, "demo.gif")
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", source, "-vf", filters, gif], check=True)
        with_uneven_times(gif)
        with when("Claude runs the skill's commands on the GIF"):
            for command in block.strip().splitlines():
                subprocess.run(shlex.split(command.replace("<scratch folder>", folder)), check=True)
        with then("there is one picture for each change, however short it shows"):
            assert len(os.listdir(os.path.join(folder, "frames"))) == wanted, source
