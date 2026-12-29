"""The test map lists every scenario under the part it checks.

tests/feature_map.json names the parts of each test file. tests/make_test_map.py
reads it with the scenario names in the test files and writes
docs/tests-by-feature.md and the short table of parts in docs/feature-flags.md. Its check names
what is out of step and never fails, so no map entry blocks a merge. The
scenario runs the real script on a copy of the repo in a temporary folder, so
it never writes the repo's own files.
"""
import json
import os
import re
import shutil
import subprocess
import sys

from conftest import REPO
from steps import and_, given, then, when

PAGE = os.path.join("docs", "tests-by-feature.md")
MAP = os.path.join("tests", "feature_map.json")
FLAGS = os.path.join("docs", "feature-flags.md")
PORCH_ROW = ("| porch | Turns the porch lights on at dusk, a made-up part for this scenario | on "
             "| \"turn off porch\" |\n")


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def write(path, text):
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def copy_of_the_repo(folder):
    """The files the script reads, copied, with no git and no media."""
    shutil.copytree(os.path.join(REPO, "tests"), os.path.join(folder, "tests"),
                    ignore=shutil.ignore_patterns("__pycache__", "fixtures"))
    shutil.copytree(os.path.join(REPO, "plugins", "hub", "mod", "tests"),
                    os.path.join(folder, "plugins", "hub", "mod", "tests"))
    os.makedirs(os.path.join(folder, "docs"))
    shutil.copy(os.path.join(REPO, FLAGS), os.path.join(folder, "docs"))
    if os.path.exists(os.path.join(REPO, PAGE)):
        shutil.copy(os.path.join(REPO, PAGE), os.path.join(folder, "docs"))
    return folder


def run(folder, *args):
    return subprocess.run([sys.executable, "-I", os.path.join(folder, "tests", "make_test_map.py"), *args],
                          cwd=folder, capture_output=True, text=True, timeout=60)


def scenario_file(names):
    return '"""A made-up part\'s scenarios."""\n' + "".join(f"\n\ndef test_{name}():\n    pass\n" for name in names)


def add_the_porch_part(folder, names):
    """A made-up part with a row in the flags table, a test file and its map entry."""
    flags = read(os.path.join(folder, FLAGS))
    last_row = re.findall(r"^\| computer_control \|.*\n", flags, re.MULTILINE)[0]
    write(os.path.join(folder, FLAGS), flags.replace(last_row, last_row + PORCH_ROW, 1))
    write(os.path.join(folder, "tests", "test_porch.py"), scenario_file(names))
    entries = json.loads(read(os.path.join(folder, MAP)))
    entries["tests/test_porch.py"] = ["porch"]
    write(os.path.join(folder, MAP), json.dumps(entries))


def porch_row(folder, part="porch"):
    return [line for line in read(os.path.join(folder, FLAGS)).split("\n")
            if line.startswith(f"| [{part}](")]


def section(folder, part):
    return read(os.path.join(folder, PAGE)).split(f"\n## {part}\n", 1)[1].split("\n## ", 1)[0]


def with_map_entry(folder, path, value):
    entries = json.loads(read(os.path.join(folder, MAP)))
    entries[path] = value
    write(os.path.join(folder, MAP), json.dumps(entries))


def test_a_new_file_is_named_without_failing_a_renamed_scenario_updates_the_page_and_a_part_of_two_is_thin(tmp_path):
    with given("a copy of the repo with a new test file that has no map entry"):
        folder = copy_of_the_repo(str(tmp_path))
        write(os.path.join(folder, "tests", "test_garden_gate.py"), scenario_file(["the_gate_closes_at_night"]))
    with when("the check runs"):
        checked = run(folder, "--check")
    with then("it names the file and says the page is out of date, and the build still passes"):
        assert checked.returncode == 0, checked.stderr
        assert "No map entry: tests/test_garden_gate.py" in checked.stdout
        assert f"{PAGE} is out of date" in checked.stdout
    with and_("the check wrote nothing"):
        assert "the gate closes at night" not in (read(os.path.join(folder, PAGE))
                                                  if os.path.exists(os.path.join(folder, PAGE)) else "")

    with when("the script writes the page"):
        written = run(folder)
    with then("the file's scenario is on the page under the files with no map entry yet"):
        assert written.returncode == 0, written.stderr
        page = read(os.path.join(folder, PAGE))
        unmapped = page.split("\n## No map entry yet\n", 1)[1]
        assert "`tests/test_garden_gate.py`" in unmapped and "- the gate closes at night" in unmapped
    with and_("a second run changes nothing"):
        before = (page, read(os.path.join(folder, FLAGS)))
        again = run(folder)
        assert again.returncode == 0, again.stderr
        assert (read(os.path.join(folder, PAGE)), read(os.path.join(folder, FLAGS))) == before
    with and_("the check names only the missing entry now"):
        checked = run(folder, "--check")
        assert checked.returncode == 0
        assert checked.stdout.strip().split("\n") == ["No map entry: tests/test_garden_gate.py"]

    with given("a scenario of the mail part renamed in its test file"):
        mail_texts = os.path.join(folder, "tests", "test_mail_texts.py")
        old = re.search(r"^def (test_\w+)\(", read(mail_texts), re.MULTILINE).group(1)
        write(mail_texts, read(mail_texts).replace(f"def {old}(", "def test_a_note_reaches_the_porch(", 1))
    with when("the script writes the page again"):
        assert run(folder).returncode == 0
    with then("the mail section lists the new name and the old one is gone"):
        page = read(os.path.join(folder, PAGE))
        mail = page.split("\n## mail\n", 1)[1].split("\n## ", 1)[0]
        assert "- a note reaches the porch" in mail
        assert f"- {old[len('test_'):].replace('_', ' ')}\n" not in page

    with given("a made-up part, porch, with two scenarios in its own test file"):
        add_the_porch_part(folder, ["the_lights_go_on_at_dusk", "the_lights_go_off_at_dawn"])
    with when("the script writes the page and the table of parts"):
        assert run(folder).returncode == 0
    with then("the table of parts lists porch as thin, links to its section and gives no count"):
        assert porch_row(folder) == ["| [porch](tests-by-feature.md#porch) | yes |"]
    with and_("the page counts its two scenarios and marks it thin, after the flags table's last part"):
        page = read(os.path.join(folder, PAGE))
        porch = page.split("\n## porch\n", 1)[1].split("\n## ", 1)[0]
        assert "2 scenarios, thin." in porch
        assert "- the lights go on at dusk" in porch and "- the lights go off at dawn" in porch
        assert page.index("\n## computer_control\n") < page.index("\n## porch\n")

    with when("porch gets a third scenario and the script runs"):
        write(os.path.join(folder, "tests", "test_porch.py"),
              scenario_file(["the_lights_go_on_at_dusk", "the_lights_go_off_at_dawn", "a_bulb_out_is_named"]))
        assert run(folder).returncode == 0
    with then("porch is no longer thin in the table of parts or on the page"):
        assert porch_row(folder) == ["| [porch](tests-by-feature.md#porch) | no |"]
        porch = read(os.path.join(folder, PAGE)).split("\n## porch\n", 1)[1].split("\n## ", 1)[0]
        assert "3 scenarios." in porch and "thin" not in porch


def test_a_part_that_owns_one_scenario_of_a_shared_file_is_thin_and_a_broken_map_is_named_without_failing(tmp_path):
    with given("a made-up part, lantern, that owns one of the three scenarios of a file it shares with mail"):
        folder = copy_of_the_repo(str(tmp_path))
        flags = read(os.path.join(folder, FLAGS))
        last_row = re.findall(r"^\| computer_control \|.*\n", flags, re.MULTILINE)[0]
        write(os.path.join(folder, FLAGS),
              flags.replace(last_row, last_row + PORCH_ROW.replace("porch", "lantern"), 1))
        write(os.path.join(folder, "tests", "test_garden_lights.py"),
              scenario_file(["a_note_lights_the_path", "a_note_waits_at_the_door", "the_lantern_lights_at_dusk"]))
        with_map_entry(folder, "tests/test_garden_lights.py", {"mail": "rest", "lantern": ["the lantern lights at dusk"]})
    with when("the script writes the page and the table of parts"):
        written = run(folder)
        assert written.returncode == 0, written.stderr
    with then("lantern is thin in the table of parts, and its section counts and lists only its own scenario"):
        assert porch_row(folder, "lantern") == ["| [lantern](tests-by-feature.md#lantern) | yes |"]
        lantern = section(folder, "lantern")
        assert "1 scenario, thin." in lantern
        assert "- the lantern lights at dusk" in lantern
        assert "a note lights the path" not in lantern and "listed under" not in lantern
    with and_("mail lists the other two scenarios of the file and not lantern's one"):
        mail = section(folder, "mail")
        garden = mail.split("`tests/test_garden_lights.py`", 1)[1].split("\n`", 1)[0]
        assert "- a note lights the path" in garden and "- a note waits at the door" in garden
        assert "the lantern lights at dusk" not in garden
    with and_("the check finds nothing out of step"):
        assert run(folder, "--check").stdout.strip() == "The test map is up to date."

    with given("a mod test whose name holds a template value"):
        write(os.path.join(folder, "plugins", "hub", "mod", "tests", "lantern.test.tsx"),
              "test(`the lantern from ${place} lights up`, async () => {})\n")
        with_map_entry(folder, "plugins/hub/mod/tests/lantern.test.tsx", ["lantern"])
    with when("the script writes the page"):
        assert run(folder).returncode == 0
    with then("the page shows the template value as an ellipsis, not as the code inside it"):
        assert "- the lantern from … lights up" in section(folder, "lantern")

    with given("the map names a scenario the file no longer has, and gives one file a word instead of a list"):
        with_map_entry(folder, "tests/test_garden_lights.py", {"mail": "rest", "lantern": ["the lantern hums"]})
        with_map_entry(folder, "tests/test_mail_texts.py", "mail")
    with when("the check runs"):
        checked = run(folder, "--check")
    with then("it names both in plain lines and still passes"):
        assert checked.returncode == 0, checked.stderr
        lines = checked.stdout.strip().split("\n")
        assert "The map names a scenario that tests/test_garden_lights.py does not have: 'the lantern hums'" in lines
        assert "The map entry for tests/test_mail_texts.py is not a list of parts or a table of them" in lines
        assert not any("which is not a part" in line for line in lines)

    with given("a test file that does not parse"):
        write(os.path.join(folder, "tests", "test_garden_gate.py"), "def test_half(:\n")
    with when("the check runs"):
        checked = run(folder, "--check")
    with then("it names the file and still passes"):
        assert checked.returncode == 0, checked.stderr
        assert "tests/test_garden_gate.py does not parse" in checked.stdout
        write(os.path.join(folder, "tests", "test_garden_gate.py"), scenario_file(["the_gate_closes"]))

    with given("a test file the script can not open, because it is a folder"):
        os.makedirs(os.path.join(folder, "tests", "test_garden_shed.py"))
    with when("the check runs"):
        checked = run(folder, "--check")
    with then("it names the file in one line and still passes"):
        assert checked.returncode == 0, checked.stderr
        assert checked.stdout.strip().startswith("tests/test_garden_shed.py can not be read")
        assert len(checked.stdout.strip().split("\n")) == 1
        os.rmdir(os.path.join(folder, "tests", "test_garden_shed.py"))

    with given("a test file that is not UTF-8 text"):
        with open(os.path.join(folder, "tests", "test_garden_gate.py"), "wb") as handle:
            handle.write(b"def test_the_gate_closes():\n    pass\n# \xff\n")
    with when("the check runs"):
        checked = run(folder, "--check")
    with then("it says so in one line and still passes"):
        assert checked.returncode == 0, checked.stderr
        assert checked.stdout.strip().startswith("A file the script reads is not UTF-8 text")
        assert len(checked.stdout.strip().split("\n")) == 1
        write(os.path.join(folder, "tests", "test_garden_gate.py"), scenario_file(["the_gate_closes"]))

    with given("a flags page whose end marker for the table of parts comes before its start marker"):
        flags = read(os.path.join(folder, FLAGS))
        start, end = re.findall(r"<!-- The table below .*? -->|<!-- End of the table .*? -->", flags)
        write(os.path.join(folder, FLAGS), flags.replace(end, "").replace(start, end + "\n" + start))
    with when("the check runs"):
        checked = run(folder, "--check")
    with then("it says so in one line and still passes"):
        assert checked.returncode == 0, checked.stderr
        assert checked.stdout.strip() == ("In docs/feature-flags.md, the end marker for the table of parts comes "
                                          "before its start marker.")
        write(os.path.join(folder, FLAGS), flags)

    with given("a map that is not JSON"):
        write(os.path.join(folder, MAP), '{"tests/test_mail.py": ["mail"],\n')
    with when("the check runs"):
        checked = run(folder, "--check")
    with then("it names the map and still passes"):
        assert checked.returncode == 0, checked.stderr
        assert "tests/feature_map.json does not parse" in checked.stdout
