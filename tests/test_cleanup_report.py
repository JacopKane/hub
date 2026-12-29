"""The cleanup report lists code and texts nothing uses, and parts with few scenarios.

tests/cleanup_report.py uses no model and always exits 0, so CI can show it in
the job summary without ever failing a build. A text that no code reads yet but
a tests/test_*_texts.py file names, as in a texts-first PR, waits for the code
that reads it, so the report lists it on its own with that test, and never as a
text to remove. The scenario runs the real script on a copy of the repo in a
temporary folder.
"""
import json
import os
import re
import shutil
import subprocess
import sys

from conftest import REPO
from steps import and_, given, then, when

PORCH = os.path.join("plugins", "hub", "parts", "porch")
PORCH_ROW = ("| porch | Turns the porch lights on at dusk, a made-up part for this scenario | on "
             "| \"turn off porch\" |\n")
HANDLER = '''"""The porch part, made up for this scenario."""


def handle(event, hook_input, flags, answer):
    return None


def dim_the_porch_lights():
    return 0


def count_porch_lights():
    return 2
'''
PORCH_TESTS = '''"""The porch part's scenarios."""
from handler import count_porch_lights


def test_the_lights_go_on_at_dusk():
    assert count_porch_lights() == 2


def test_the_lights_go_off_at_dawn():
    pass
'''
PORCH_TEXTS_TESTS = '''"""Pins the porch words before the code that reads them lands."""
import os

TEXT = os.path.join(os.path.dirname(__file__), "..", "plugins", "hub", "parts", "porch", "text")


def test_the_porch_words_say_the_lights_go_on_soon():
    with open(os.path.join(TEXT, "porch_soon.md"), encoding="utf-8") as handle:
        assert "soon" in handle.read()
'''
PORCH_BELL_TESTS = '''"""The porch bell, in a plain test that is not a texts test."""
import os

TEXT = os.path.join(os.path.dirname(__file__), "..", "plugins", "hub", "parts", "porch", "text")


def test_the_porch_has_a_bell():
    with open(os.path.join(TEXT, "porch_bell.md"), encoding="utf-8") as handle:
        assert "bell" in handle.read()
'''


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def copy_of_the_repo(folder):
    """The files the report reads, copied, with no git, no media and not this file, whose strings name the porch."""
    ignore = shutil.ignore_patterns("__pycache__", "node_modules", "fixtures", "test_cleanup_report.py")
    os.makedirs(folder)
    for name in ("plugins", "tests"):
        shutil.copytree(os.path.join(REPO, name), os.path.join(folder, name), ignore=ignore)
    os.makedirs(os.path.join(folder, "docs"))
    for page in ("tests-by-feature.md", "feature-flags.md"):
        shutil.copy(os.path.join(REPO, "docs", page), os.path.join(folder, "docs"))
    return folder


def add_the_porch_part(folder):
    """A made-up part with a row in the flags table, a handler, one text and two scenarios."""
    flags = read(os.path.join(folder, "docs", "feature-flags.md"))
    last_row = re.findall(r"^\| computer_control \|.*\n", flags, re.MULTILINE)[0]
    write(os.path.join(folder, "docs", "feature-flags.md"), flags.replace(last_row, last_row + PORCH_ROW, 1))
    write(os.path.join(folder, PORCH, "handler.py"), HANDLER)
    write(os.path.join(folder, PORCH, "text", "porch_hello.md"), "The porch lights are on.\n")
    write(os.path.join(folder, "tests", "test_porch.py"), PORCH_TESTS)
    map_path = os.path.join(folder, "tests", "feature_map.json")
    write(map_path, read(map_path).replace("{\n", '{\n"tests/test_porch.py": ["porch"],\n', 1))


def report(folder):
    return subprocess.run([sys.executable, "-I", os.path.join(folder, "tests", "cleanup_report.py")],
                          cwd=folder, capture_output=True, text=True, timeout=120)


def section(output, heading):
    return output.split(f"\n## {heading}\n", 1)[1].split("\n## ", 1)[0]


def test_the_report_finds_an_unused_function_an_unread_text_and_a_thin_part_and_skips_words_that_wait(tmp_path):
    with given("a copy of the repo and a made-up part, porch"):
        folder = copy_of_the_repo(str(tmp_path / "repo"))
        add_the_porch_part(folder)
    with when("the report runs"):
        ran = report(folder)
    with then("it exits 0 and prints a report"):
        assert ran.returncode == 0, ran.stderr
        assert ran.stdout.startswith("# Cleanup report\n")
    with and_("it names the function no code calls, with its file and line"):
        assert "- `plugins/hub/parts/porch/handler.py`, line 8: `dim_the_porch_lights`" in section(
            ran.stdout, "Functions no code calls")
    with and_("it names the function only a test calls apart from the ones nothing calls"):
        assert "`count_porch_lights`" in section(ran.stdout, "Functions only tests call")
        assert "count_porch_lights" not in section(ran.stdout, "Functions no code calls")
    with and_("it leaves out the handler, because hub calls each part's handle"):
        assert "porch/handler.py`, line 4:" not in ran.stdout
    with and_("it names the text no code reads, and nothing waits for its code"):
        assert "- `plugins/hub/parts/porch/text/porch_hello.md`\n" in section(ran.stdout, "Texts no code reads")
        assert "porch" not in section(ran.stdout, "Texts that wait for the code that reads them")
    with and_("it names porch as a thin part with its two scenarios"):
        assert "- porch, 2 scenarios" in section(ran.stdout, "Thin parts")
    with and_("it counts the functions tests replace"):
        assert re.search(r"`monkeypatch\.setattr` \d+ times in \d+ files", section(ran.stdout, "Mocks"))

    with given("two new porch texts with no code, one named by a texts test as a texts-first PR leaves it, and one "
               "named only by a plain test"):
        write(os.path.join(folder, PORCH, "text", "porch_soon.md"), "The porch lights go on soon.\n")
        write(os.path.join(folder, "tests", "test_porch_texts.py"), PORCH_TEXTS_TESTS)
        write(os.path.join(folder, PORCH, "text", "porch_bell.md"), "The porch has a bell.\n")
        write(os.path.join(folder, "tests", "test_porch_bell.py"), PORCH_BELL_TESTS)
    with when("the report runs"):
        ran = report(folder)
    with then("it lists the text the texts test names as waiting for its code, with that test, and not as one to "
              "remove"):
        assert ran.returncode == 0, ran.stderr
        waiting = section(ran.stdout, "Texts that wait for the code that reads them")
        unread = section(ran.stdout, "Texts no code reads")
        assert "- `plugins/hub/parts/porch/text/porch_soon.md`, named by `tests/test_porch_texts.py`" in waiting
        assert "porch_soon" not in unread
    with and_("the text that only a plain test names is one to check"):
        assert "- `plugins/hub/parts/porch/text/porch_bell.md`\n" in unread
        assert "porch_bell" not in waiting
    with and_("the text no test names stays one to check"):
        assert "- `plugins/hub/parts/porch/text/porch_hello.md`\n" in unread
        assert "porch_hello" not in waiting
    with and_("the new texts test has no map entry, and the report says so"):
        assert "No map entry: tests/test_porch_texts.py" in section(ran.stdout, "Test map")

    with given("the code that reads the porch texts, one by a name it builds, and a file that does not parse"):
        write(os.path.join(folder, PORCH, "handler.py"), HANDLER + '''

def greeting(when):
    return text("porch_hello.md") if when == "now" else text(f"porch_{when}.md")
''')
        write(os.path.join(folder, PORCH, "broken.py"), "def half(:\n")
    with when("the report runs"):
        ran = report(folder)
    with then("it still exits 0, and no porch text is listed any more"):
        assert ran.returncode == 0, ran.stderr
        assert not re.search(r"porch_(hello|soon|bell)\.md", ran.stdout)
    with and_("it names the file that does not parse"):
        assert "- plugins/hub/parts/porch/broken.py does not parse" in section(
            ran.stdout, "Files the report could not read")


def test_ci_shows_the_report_in_a_workflow_of_its_own_that_no_branch_rule_asks_for():
    with given("the workflows and the rule for main"):
        workflows = os.path.join(REPO, ".github", "workflows")
        with open(os.path.join(workflows, "cleanup-report.yml")) as handle:
            workflow = handle.read()
        with open(os.path.join(workflows, "ci.yml")) as handle:
            checks = handle.read()
        with open(os.path.join(REPO, ".github", "rulesets", "main.json")) as handle:
            required = [check["context"] for rule in json.load(handle)["rules"]
                        if rule["type"] == "required_status_checks"
                        for check in rule["parameters"]["required_status_checks"]]
    with then("it writes the report to the job summary for each push to main and each pull request"):
        assert "\n  push:\n    branches: [main]\n  pull_request:\n" in workflow
        assert '\n        run: python3 -I tests/cleanup_report.py >> "$GITHUB_STEP_SUMMARY"\n' in workflow
    with and_("its job never fails a run, and the rule for main does not ask for it"):
        assert "\n  cleanup-report:\n    runs-on: ubuntu-latest\n    continue-on-error: true\n" in workflow
        assert "cleanup-report" not in required
    with and_("the tests workflow keeps only the checks the rule asks for"):
        assert "cleanup_report" not in checks
