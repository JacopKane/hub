"""Writes a report of code and texts nothing uses, for a person to check by hand.

    python3 tests/cleanup_report.py >> "$GITHUB_STEP_SUMMARY"

It lists the functions in plugins/hub/lib and plugins/hub/parts that no code
names, the texts in the parts' text folders that no file in the plugin names,
the parts that two scenarios or fewer check, what the test map is missing, and
how often tests replace a function. Each line is a lead, not a verdict, since
code can reach a function or a text by a name it builds. A text that no code
reads yet but a tests/test_*_texts.py file names, as in a texts-first PR, waits
for the PR that reads it, so it gets its own list with that test and is never
one to remove. The report uses no model and always exits 0, so it never fails a
build.
"""
import ast
import importlib.util
import os
import re
import sys

CODE_FOLDERS = (os.path.join("plugins", "hub", "lib"), os.path.join("plugins", "hub", "parts"))
CODE_FOLDERS_SLASH = tuple(folder.replace(os.sep, "/") + "/" for folder in CODE_FOLDERS)
PLUGIN = "plugins"
TESTS = "tests"
TEXT_FOLDER = "text"
SKIPPED_FOLDERS = {"__pycache__", "node_modules", ".git"}
CALLED_BY_HUB = {"main", "handle", "doctor"}
WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
MONKEYPATCH = re.compile(r"\bmonkeypatch\.setattr\(")
NOTHING = "Nothing found."
TEXTS_TEST = re.compile(r"tests/test_[^/]+_texts\.py$")
ANY_WORD = r"[A-Za-z0-9_]+"


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def relative(root, path):
    return os.path.relpath(path, root).replace(os.sep, "/")


def files_under(root, folder):
    """Every file under a folder of the repo, as a path from the repo folder, sorted."""
    return sorted(relative(root, os.path.join(base, name))
                  for base, folders, names in os.walk(os.path.join(root, folder))
                  if not SKIPPED_FOLDERS & set(relative(root, base).split("/"))
                  for name in names)


def is_text(path):
    return path.endswith(".md") and f"/{TEXT_FOLDER}/" in path and path.startswith(f"{PLUGIN}/hub/parts/")


def parsed(root, path):
    """The syntax tree of a Python file, or the line that says why it has none."""
    try:
        return ast.parse(read(os.path.join(root, path)), filename=path), None
    except SyntaxError as error:
        return None, f"{path} does not parse: {error.msg}, line {error.lineno}"
    except (OSError, UnicodeDecodeError, ValueError) as error:
        return None, f"{path} can not be read: {error}"


# Functions


def is_override(node):
    """A method of a class with a base, which the base's own code may call, as with Thread.run."""
    return any(not (isinstance(base, ast.Name) and base.id == "object") for base in node.bases)


def plain_decorators(node):
    """True when every decorator only changes how the function is called, not who calls it."""
    return all(isinstance(decorator, ast.Name) and decorator.id in {"staticmethod", "classmethod", "property"}
               for decorator in node.decorator_list)


def defined_functions(tree):
    """(name, line) of each top level function and each method of a class with no base."""
    functions = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
    methods = [method for node in tree.body if isinstance(node, ast.ClassDef) and not is_override(node)
               for method in node.body if isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef))]
    return [(node.name, node.lineno) for node in [*functions, *methods]
            if plain_decorators(node) and not (node.name.startswith("__") and node.name.endswith("__"))
            and node.name not in CALLED_BY_HUB]


def names_used(tree):
    """Every name a Python file uses: names, attributes, imported names and the words in its strings."""
    return {word for node in ast.walk(tree) for word in (
        [node.id] if isinstance(node, ast.Name) else
        [node.attr] if isinstance(node, ast.Attribute) else
        [alias.name.split(".")[-1] for alias in node.names] if isinstance(node, (ast.Import, ast.ImportFrom)) else
        WORD.findall(node.value) if isinstance(node, ast.Constant) and isinstance(node.value, str) else [])}


def words_in(root, path):
    try:
        return set(WORD.findall(read(os.path.join(root, path))))
    except (OSError, UnicodeDecodeError, ValueError):
        return set()


def used_names(root, paths, names):
    """The names that a set of files uses, Python by the names of its syntax tree and other files by their words."""
    return set().union(*(names[path] if path in names else set() if path.endswith(".py") else words_in(root, path)
                         for path in paths))


def function_lists(root, plugin_files, test_files, trees, names):
    """The functions no code names, and the ones only tests name, each as (path, line, name)."""
    defined = [(path, line, name) for path in plugin_files if path in trees and path.startswith(CODE_FOLDERS_SLASH)
               for name, line in defined_functions(trees[path])]
    in_plugin = used_names(root, [path for path in plugin_files if not is_text(path)], names)
    in_tests = used_names(root, test_files, names)
    anywhere = in_plugin | in_tests
    return ([entry for entry in defined if entry[2] not in anywhere],
            [entry for entry in defined if entry[2] not in in_plugin and entry[2] in in_tests])


# Texts


def name_slot(part):
    """The pattern for one piece of an f-string: its own text, the words of a choice such as
    {'one' if count == 1 else 'many'}, or any word."""
    if isinstance(part, ast.Constant):
        return re.escape(str(part.value))
    choice = part.value
    if isinstance(choice, ast.IfExp) and all(isinstance(side, ast.Constant) and isinstance(side.value, str)
                                             for side in (choice.body, choice.orelse)):
        return "(" + "|".join(re.escape(side.value) for side in (choice.body, choice.orelse)) + ")"
    return ANY_WORD


def built_names(tree):
    """A pattern for each f-string that ends in .md, such as f"check_{kind}.md", for the names it can build.
    A pattern with no letters of its own, such as f"{name}.md", would match every text, so it is left out."""
    slots = [[name_slot(part) for part in node.values] for node in ast.walk(tree)
             if isinstance(node, ast.JoinedStr) and node.values and isinstance(node.values[-1], ast.Constant)
             and str(node.values[-1].value).endswith(".md")]
    return [re.compile("".join(parts) + "$") for parts in slots
            if re.search("[A-Za-z]", "".join(part for part in parts if part != ANY_WORD)[:-len(re.escape(".md"))])]


def names_text(words, patterns, path):
    """True when a file's words hold the text's name, or a name it builds can match it."""
    name = os.path.basename(path)
    return name[:-len(".md")] in words or any(pattern.match(name) for pattern in patterns)


def unread_texts(root, plugin_files, trees, names):
    """The texts whose name no file in the plugin uses and no built name can match."""
    readers = [path for path in plugin_files if not is_text(path)]
    words = used_names(root, readers, names)
    patterns = [pattern for path in readers if path in trees for pattern in built_names(trees[path])]
    return [path for path in plugin_files if is_text(path) and not names_text(words, patterns, path)]


def split_waiting(root, texts, test_files, trees, names):
    """The texts to check, and the ones that wait for their code, each as (path, the texts tests that name it).
    A text waits when a tests/test_*_texts.py file names it, as a texts-first PR leaves it before its code lands."""
    texts_tests = [(path, used_names(root, [path], names), built_names(trees[path]) if path in trees else [])
                   for path in test_files if TEXTS_TEST.match(path)]
    namers = {text: [path for path, words, patterns in texts_tests if names_text(words, patterns, text)]
              for text in texts}
    return [text for text in texts if not namers[text]], [(text, namers[text]) for text in texts if namers[text]]


# Test map and mocks


def test_map(root):
    """The test map script from the same folder, loaded so its functions can be called."""
    spec = importlib.util.spec_from_file_location("hub_test_map", os.path.join(root, TESTS, "make_test_map.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def thin_parts(module, root):
    """Each part that two scenarios or fewer check, with its count."""
    order = module.part_order(read(os.path.join(root, module.FLAGS)))
    by_part = module.scenarios_by_part(module.scenarios(root), module.feature_map(root), order)
    return [(part, module.scenario_count(by_part[part])) for part in order
            if module.scenario_count(by_part[part]) <= module.THIN]


def monkeypatch_counts(root, test_files):
    counts = [len(MONKEYPATCH.findall(read(os.path.join(root, path)))) for path in test_files if path.endswith(".py")]
    return sum(counts), sum(1 for count in counts if count)


# The report


def bullets(lines):
    return [f"- {line}" for line in lines] or [NOTHING]


def section(heading, intro, lines):
    return [f"## {heading}", "", *([intro, ""] if intro else []), *lines, ""]


def scenario_words(count):
    return f"{count} scenario" + ("" if count == 1 else "s")


def named_by(tests):
    return ", ".join(f"`{path}`" for path in tests)


def report(root):
    plugin_files, test_files = files_under(root, PLUGIN), [path for path in files_under(root, TESTS)
                                                           if path.endswith(".py")]
    results = {path: parsed(root, path) for path in [*plugin_files, *test_files] if path.endswith(".py")}
    trees = {path: tree for path, (tree, _) in results.items() if tree is not None}
    names = {path: names_used(tree) for path, tree in trees.items()}
    broken = [problem for _, problem in results.values() if problem]
    no_caller, tests_only = function_lists(root, plugin_files, test_files, trees, names)
    to_check, waiting = split_waiting(root, unread_texts(root, plugin_files, trees, names), test_files, trees, names)
    module = test_map(root)
    replaced, replacing_files = monkeypatch_counts(root, test_files)
    return "\n".join([
        "# Cleanup report", "",
        "This report uses no model and never fails the build. Each line is a lead to check by hand, because code "
        "can reach a function or a text by a name it builds, and a hook can call a function by its name.", "",
        *(section("Files the report could not read", None, bullets(broken)) if broken else []),
        *section("Functions no code calls", "No file in the plugin or the tests names these functions.",
                 bullets(f"`{path}`, line {line}: `{name}`" for path, line, name in no_caller)),
        *section("Functions only tests call", "Only the tests name these functions, so hub itself never runs them.",
                 bullets(f"`{path}`, line {line}: `{name}`" for path, line, name in tests_only)),
        *section("Texts no code reads", "No file in the plugin names these texts.",
                 bullets(f"`{path}`" for path in to_check)),
        *section("Texts that wait for the code that reads them",
                 "No code reads these texts yet, but a texts test names each one, as in a texts-first PR. Leave them "
                 "until the PR that reads them lands.",
                 bullets(f"`{path}`, named by {named_by(tests)}" for path, tests in waiting)),
        *section("Thin parts", "Two scenarios or fewer check these parts.",
                 bullets(f"{part}, {scenario_words(count)}" for part, count in thin_parts(module, root))),
        *section("Test map", None, bullets(module.out_of_step(root))),
        *section("Mocks", None, [f"Tests replace a name with `monkeypatch.setattr` {replaced} times in "
                                 f"{replacing_files} files."]),
    ]).rstrip("\n") + "\n"


def main():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        print(report(root), end="")
    except Exception as error:  # the report never fails a build, so any error becomes a line of it
        print(f"# Cleanup report\n\nThe report stopped: {type(error).__name__}: {error}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
