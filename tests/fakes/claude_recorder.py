#!/usr/bin/env python3
"""Stand-in for the `claude` program that records each call.

It appends its arguments as one JSON line to $HOME/claude-calls.jsonl.
`claude plugin uninstall <id>` and `claude plugin update <id>` exit 0 and
print nothing. Three more calls work, for the README's recording seed:

- `claude plugin marketplace add <folder>` notes the folder's marketplace in
  $CLAUDE_CODE_PLUGIN_CACHE_DIR/known_marketplaces.json.
- `claude plugin install <plugin>@<marketplace>` copies that plugin into
  $CLAUDE_CODE_PLUGIN_CACHE_DIR/cache/<marketplace>/<plugin>/<version>, where
  Claude Code puts its own copy.
- A chat start, `claude` with only options, prints the scripted replies of
  the mock_api.py script in $CLAUDE_RECORDER_SCRIPT, one line for each text
  and each tool call.

Every other call fails as the replay does, so a test can never reach the
real program.
"""
import json
import os
import shutil
import sys

ARGS = sys.argv[1:]
NOT_A_CHAT = {"-p", "--print", "-v", "--version", "-h", "--help"}


def cache_folder():
    return os.environ.get("CLAUDE_CODE_PLUGIN_CACHE_DIR") or os.path.join(os.environ["HOME"], ".claude", "plugins")


def read_json(path, default):
    try:
        with open(path) as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return default


def add_marketplace(folder):
    manifest = read_json(os.path.join(folder, ".claude-plugin", "marketplace.json"), None)
    if not manifest:
        return f"no marketplace in {folder}"
    path = os.path.join(cache_folder(), "known_marketplaces.json")
    known = read_json(path, {})
    os.makedirs(cache_folder(), exist_ok=True)
    with open(path, "w") as handle:
        json.dump({**known, manifest["name"]: {"installLocation": os.path.abspath(folder)}}, handle)
    print(f"Successfully added marketplace: {manifest['name']}")
    return None


def install(plugin_id):
    plugin, _, market = plugin_id.partition("@")
    known = read_json(os.path.join(cache_folder(), "known_marketplaces.json"), {})
    folder = known.get(market, {}).get("installLocation")
    manifest = read_json(os.path.join(folder or "", ".claude-plugin", "marketplace.json"), {})
    entry = next((item for item in manifest.get("plugins", []) if item.get("name") == plugin), None)
    if entry is None:
        return f"no plugin {plugin_id}"
    source = os.path.normpath(os.path.join(folder, entry["source"]))
    version = read_json(os.path.join(source, ".claude-plugin", "plugin.json"), {}).get("version", "unknown")
    target = os.path.join(cache_folder(), "cache", market, plugin, version)
    shutil.rmtree(target, ignore_errors=True)
    shutil.copytree(source, target, symlinks=True)
    print(f"Successfully installed plugin: {plugin_id}")
    return None


def step_lines(step):
    for part in step.get("blocks", [step]):
        if "tool" in part:
            yield f"{part['tool']} {json.dumps(part['input'])}"
        elif part.get("text"):
            yield part["text"]


def play_chat():
    script = read_json(os.environ.get("CLAUDE_RECORDER_SCRIPT", ""), None)
    if script is None:
        return "no script in CLAUDE_RECORDER_SCRIPT"
    for rule in script.get("rules", []):
        print(f"> {rule['match']}")
        steps = rule["reply"] if isinstance(rule["reply"], list) else [rule["reply"]]
        for step in steps:
            for line in step_lines(step):
                print(line)
    return None


def answer(args):
    """None when the call worked, or the reason it failed."""
    if args[:1] == ["plugin"] and args[1:2] in (["uninstall"], ["update"]) and len(args) == 3:
        return None
    if args[:3] == ["plugin", "marketplace", "add"] and len(args) == 4:
        return add_marketplace(args[3])
    if args[:2] == ["plugin", "install"] and len(args) == 3:
        return install(args[2])
    if all(arg.startswith("-") or index and args[index - 1].startswith("--") for index, arg in enumerate(args)) \
            and not NOT_A_CHAT & set(args):
        return play_chat()
    return f"nothing recorded for '{' '.join(args)}'"


with open(os.path.join(os.environ["HOME"], "claude-calls.jsonl"), "a") as handle:
    handle.write(json.dumps(ARGS) + "\n")
failure = answer(ARGS)
if failure:
    print(f"claude recorder: {failure}", file=sys.stderr)
    sys.exit(97)
