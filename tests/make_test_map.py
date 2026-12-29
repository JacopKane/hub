"""Writes the test map, which lists every scenario under the part it checks.

    python3 tests/make_test_map.py          writes docs/tests-by-feature.md and the flags page's table of parts
    python3 tests/make_test_map.py --check  names what is out of step, writes nothing

tests/feature_map.json names the parts of each test file. A list, such as
["sweep"], means every scenario of the file checks each part in it. A table
gives a part either "rest" or the names of the scenarios it owns, such as
{"sweep": "rest", "sweeper": ["the sweeper agent is read only"]}. An owned
scenario counts only for the parts that list it. The others count for each
part marked "rest". A scenario is a top level `test_` function in tests/, or a
`test(` call in the mod's own test files, named in plain words as the page
shows it. The parts come in the order of the feature flags table in
docs/feature-flags.md, which also holds the short table of parts.
The check always exits 0, so a missing map entry or a broken map never fails
a build. The functions below take the repo folder and return plain values, so
a report can read the map without writing anything.
"""
import ast
import glob
import json
import os
import re
import sys

PAGE = os.path.join("docs", "tests-by-feature.md")
MAP = os.path.join("tests", "feature_map.json")
MAP_NAME = "tests/feature_map.json"
FLAGS = os.path.join("docs", "feature-flags.md")
FLAGS_NAME = "docs/feature-flags.md"
REPO_CHECKS = "repo"
REPO_HEADING = "Checks on the repo itself, not a part"
REPO_ANCHOR = "checks-on-the-repo-itself-not-a-part"
REST = "rest"
THIN = 2
TABLE_START = "<!-- The table below is written by tests/make_test_map.py. Edit tests/feature_map.json instead. -->"
TABLE_END = "<!-- End of the table written by tests/make_test_map.py. -->"
MOD_SCENARIO = re.compile(r"""^\s*test\(\s*(['"`])((?:\\.|(?!\1).)*)\1""", re.MULTILINE)
TEMPLATE_VALUE = re.compile(r"\$\{[^}]*\}")


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def relative(root, path):
    return os.path.relpath(path, root).replace(os.sep, "/")


def python_scenarios(text, name="<test file>"):
    return [node.name[len("test_"):].replace("_", " ") for node in ast.parse(text, filename=name).body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_")]


def mod_scenarios(text):
    """The names of a mod test file's scenarios, with each template value shown as an ellipsis."""
    return [re.sub(r"\\(.)", r"\1", TEMPLATE_VALUE.sub("…", match.group(2))) for match in MOD_SCENARIO.finditer(text)]


def scenarios(root):
    """Each test file, as a path from the repo folder, with its scenarios in plain words."""
    python_files = [relative(root, path)
                    for path in glob.glob(os.path.join(root, "tests", "**", "test_*.py"), recursive=True)]
    mod_files = [relative(root, path) for path in glob.glob(os.path.join(root, "plugins", "hub", "mod", "tests",
                                                                         "*.test.tsx"))]
    return dict(sorted([*((path, python_scenarios(read(os.path.join(root, path)), path)) for path in python_files),
                        *((path, mod_scenarios(read(os.path.join(root, path)))) for path in mod_files)]))


def read_map(root):
    """The map as its JSON says, of any shape, or an empty table when there is no map."""
    path = os.path.join(root, MAP)
    return json.loads(read(path)) if os.path.exists(path) else {}


def feature_map(root):
    loaded = read_map(root)
    return loaded if isinstance(loaded, dict) else {}


def part_order(flags_page):
    """The parts of the feature flags table, in its order."""
    flags = flags_page.split("\n## Feature flags\n", 1)[-1].split("\n## ", 1)[0]
    return [match.group(1) for match in re.finditer(r"^\| (\w+) \|", flags, re.MULTILINE) if match.group(1) != "Part"]


def known_parts(order):
    return [*order, REPO_CHECKS]


def well_shaped(value):
    return isinstance(value, (list, dict))


def named_parts(value):
    """The parts a map entry names, in its own order, or none when the entry has another shape."""
    if isinstance(value, list):
        return [part for part in value if isinstance(part, str)]
    return list(value) if isinstance(value, dict) else []


def owned(value):
    """The scenarios that the parts of a table entry list as their own."""
    return {name for names in value.values() if isinstance(names, list) for name in names if isinstance(name, str)} \
        if isinstance(value, dict) else set()


def scenarios_of_part(file_scenarios, value, part):
    """The scenarios of one file that count for one part, in the file's order."""
    if isinstance(value, list):
        return list(file_scenarios) if part in value else []
    if not isinstance(value, dict) or part not in value:
        return []
    if value[part] == REST:
        mine = owned(value)
        return [name for name in file_scenarios if name not in mine]
    names = value[part] if isinstance(value[part], list) else []
    return [name for name in file_scenarios if name in names]


def parts_of(entries, order, path):
    """The known parts a test file counts for, in the map entry's order."""
    return [part for part in named_parts(entries.get(path)) if part in known_parts(order)]


def scenarios_by_part(found, entries, order):
    """Each known part with the test files that count for it and the scenarios of each that check it."""
    return {part: [(path, scenarios_of_part(found[path], entries[path], part))
                   for path in found if part in parts_of(entries, order, path)]
            for part in known_parts(order)}


def scenario_count(files):
    return sum(len(names) for _, names in files)


def thin_parts(root):
    """The parts of the flags table that two scenarios or fewer check."""
    order = part_order(read(os.path.join(root, FLAGS)))
    by_part = scenarios_by_part(scenarios(root), feature_map(root), order)
    return [part for part in order if scenario_count(by_part[part]) <= THIN]


def leftover(found, entries, order, path):
    """The scenarios of a file that count for no known part."""
    counted = {name for part in parts_of(entries, order, path)
               for name in scenarios_of_part(found[path], entries[path], part)}
    return [name for name in found[path] if name not in counted]


def unmapped(found, entries, order):
    return [path for path in found if not parts_of(entries, order, path)]


def heading(part):
    return REPO_HEADING if part == REPO_CHECKS else part


def anchor(part):
    return REPO_ANCHOR if part == REPO_CHECKS else part


def count_words(count):
    return f"{count} scenario" + ("" if count == 1 else "s")


def count_line(count):
    return count_words(count) + (", thin." if count <= THIN else ".")


def file_block(found, entries, order, part, path, names):
    """A file's scenarios for a part, or a pointer to the first part that lists the same ones."""
    home = next(other for other in parts_of(entries, order, path)
                if scenarios_of_part(found[path], entries[path], other) == names)
    if home == part:
        return [f"`{path}`", "", *(f"- {words}" for words in names), ""]
    return [f"`{path}`, {count_words(len(names))}, listed under [{heading(home)}](#{anchor(home)}).", ""]


def part_section(found, entries, order, part, files):
    count = scenario_count(files)
    count_text = f"{count_words(count)}." if part == REPO_CHECKS else count_line(count)
    blocks = [line for path, names in files for line in file_block(found, entries, order, part, path, names)]
    return [f"## {heading(part)}", "", count_text, "", *blocks]


def missing_section(found, entries, order):
    files = [(path, leftover(found, entries, order, path)) for path in found]
    blocks = [line for path, names in files if names
              for line in [f"`{path}`", "", *(f"- {words}" for words in names), ""]]
    return ["## No map entry yet", "", *blocks] if blocks else []


def page(found, entries, order):
    by_part = scenarios_by_part(found, entries, order)
    sections = [line for part in known_parts(order)
                for line in part_section(found, entries, order, part, by_part[part])]
    intro = ["# Tests by feature", "",
             "This page lists every scenario under the part it checks, in the order of the "
             "[feature flags table](feature-flags.md#feature-flags). Each line is one scenario, named for what it checks. A part is thin when two scenarios or fewer "
             "check it.", "",
             "A test file can check more than one part, and `tests/feature_map.json` says which of its scenarios "
             "count for each one. When several parts count the same scenarios, they are listed once, under the first "
             "of those parts, and the other parts link there.", "",
             "`tests/make_test_map.py` writes this page from `tests/feature_map.json`, which names the parts of each "
             "test file. Do not edit the page by hand.", ""]
    return "\n".join([*intro, *sections, *missing_section(found, entries, order)]).rstrip("\n") + "\n"


def parts_table(found, entries, order):
    by_part = scenarios_by_part(found, entries, order)
    rows = [f"| [{part}](tests-by-feature.md#{part}) | "
            f"{'yes' if scenario_count(by_part[part]) <= THIN else 'no'} |" for part in order]
    return "\n".join([TABLE_START, "", "| Part | Thin |", "|---|---|", *rows, "", TABLE_END])


def flags_with_table(flags_page, table):
    """The flags page with its table replaced, or as it was when it has no place for one."""
    if TABLE_START not in flags_page or TABLE_END not in flags_page:
        return flags_page
    before, rest = flags_page.split(TABLE_START, 1)
    return before + table + rest.split(TABLE_END, 1)[1]


def made(root):
    """The page and the flags page as the map and the test files make them."""
    found, entries = scenarios(root), feature_map(root)
    flags_page = read(os.path.join(root, FLAGS))
    order = part_order(flags_page)
    return page(found, entries, order), flags_with_table(flags_page, parts_table(found, entries, order))


def entry_problems(found, path, value, order):
    """Plain lines for each thing wrong with one map entry."""
    if not well_shaped(value):
        return [f"The map entry for {path} is not a list of parts or a table of them"]
    table = value if isinstance(value, dict) else {}
    return [*(f"The map names {part!r}, which is not a part, for {path}" for part in named_parts(value)
              if part not in known_parts(order)),
            *(f"The map gives {part!r} in {path} neither \"rest\" nor a list of scenario names"
              for part, names in table.items()
              if names != REST and not (isinstance(names, list) and all(isinstance(name, str) for name in names))),
            *(f"The map names a scenario that {path} does not have: {name!r}"
              for name in sorted(owned(table)) if path in found and name not in found[path])]


def map_problems(found, entries, order):
    return [*(f"No map entry: {path}" for path in found if path not in entries),
            *(f"The map names a file that is gone: {path}" for path in entries if path not in found),
            *(line for path, value in entries.items() for line in entry_problems(found, path, value, order)),
            *(f"No part in the map counts these scenarios of {path}: "
              + ", ".join(repr(name) for name in leftover(found, entries, order, path))
              for path in found if path in entries and well_shaped(entries[path])
              and parts_of(entries, order, path) and leftover(found, entries, order, path))]


def out_of_step_lines(root):
    found, loaded = scenarios(root), read_map(root)
    entries = loaded if isinstance(loaded, dict) else {}
    flags_page = read(os.path.join(root, FLAGS))
    order = part_order(flags_page)
    new_page, new_flags_page = made(root)
    page_path = os.path.join(root, PAGE)
    old_page = read(page_path) if os.path.exists(page_path) else None
    return [*([f"{MAP_NAME} is not a table of test files."] if not isinstance(loaded, dict) else []),
            *map_problems(found, entries, order),
            *([f"{PAGE} is out of date. Run python3 tests/make_test_map.py."] if old_page != new_page else []),
            *([f"{FLAGS_NAME} has no place for the table of parts."] if TABLE_START not in flags_page else []),
            *([f"The table of parts in {FLAGS_NAME} is out of date. Run python3 tests/make_test_map.py."]
              if TABLE_START in flags_page and new_flags_page != flags_page else [])]


def out_of_step(root):
    """Plain lines for each thing the map, the page or the table of parts does not match. It never raises for a
    map or a test file that does not parse, a file it can not open or read as text, or table markers out of order."""
    try:
        return out_of_step_lines(root)
    except json.JSONDecodeError as error:
        return [f"{MAP_NAME} does not parse: {error}"]
    except SyntaxError as error:
        return [f"{error.filename} does not parse: {error.msg}, line {error.lineno}"]
    except OSError as error:
        name = relative(root, error.filename) if error.filename else "A file the script reads"
        return [f"{name} can not be read: {error.strerror or error}"]
    except UnicodeDecodeError as error:
        return [f"A file the script reads is not UTF-8 text: {error}"]
    except ValueError as error:
        return [f"A file the script reads holds a value it can not use: {error}"]
    except IndexError:
        return [f"In {FLAGS_NAME}, the end marker for the table of parts comes before its start marker."]


def write(path, text):
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def main(arguments):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if arguments == ["--check"]:
        print("\n".join(out_of_step(root)) or "The test map is up to date.")
        return 0
    if arguments:
        print(__doc__.strip().split("\n\n", 1)[0], file=sys.stderr)
        return 2
    new_page, new_flags_page = made(root)
    os.makedirs(os.path.join(root, "docs"), exist_ok=True)
    write(os.path.join(root, PAGE), new_page)
    write(os.path.join(root, FLAGS), new_flags_page)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
