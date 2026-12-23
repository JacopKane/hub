"""The computer part's commands in hub's step: the app list, and the adding and removing of an app.

    computer list
    computer add "Seed Planner" --words "<the user's words>"
    computer remove "Seed Planner"
    computer reset
    computer reset --words "<the user's words>"

add finds the app in the Mac's app folders and reads its bundle id from its
Info.plist, so the app does not start. An app on the never list is never added.
A chat needs no words of the user's to add an app or reset the list, until the
user turns on computer_control.blocks.app_words. While it is on, a chat's add
works only with the pass that handler.py leaves for the chat that speaks for the
user. One whole sentence of the user's newest message there must be the request
and nothing else, such as "Add Seed Planner" or "please add Seed Planner to the
computer apps". The words after --words must be in that message. In the user's
own Terminal it needs no words. remove needs no words, since it only narrows
what a chat reaches. While the block is on, reset needs none only when every app
on hub's default list is already on the user's list, so it gives back no app.
Otherwise a chat needs the pass and the user's words, such as "Reset the
computer apps", as for add. When hub cannot read whether the block is on, add
and reset are refused. A chat's computer tools read the list again at their
next call.

Every change goes into the list's own log and hub's history, with the time, who
made it (by model in a tool call, else by user) and the calling chat's id, so
hub's undo takes it back through undo_change.
"""
import os
import plistlib
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import launch  # noqa: E402  it puts hub's lib on the path too
from handler import APP_WORDS, WORDS_PASS  # noqa: E402
from hub import board, files, history, private_chats  # noqa: E402

FOLDERS = ("/Applications", "/System/Applications", "/System/Applications/Utilities", "~/Applications")
LOG_LENGTH = 200  # the newest changes the list keeps
USAGE = ('use computer list, computer add "<App name>" --words "<the user\'s words>", computer remove "<App name>" '
         'or computer reset --words "<the user\'s words>"')
RESET_WORDS = "Reset the computer apps"
# The whole sentence, with a few small words around the app's name. A question is no request.
REQUEST = re.compile(r"(?:(?:please|now) )*add (?:(?:the|my) )*([\w .&+-]+?)(?: app)?"
                     r"(?: to (?:(?:the|my) )?(?:computer apps|computer tools|app list|apps|list))?"
                     r"(?: (?:please|now))*[.!]*", re.IGNORECASE)
RESET_REQUEST = re.compile(r"(?:(?:please|now) )*reset (?:(?:the|my) )?(?:computer apps|computer tools|app list|apps|list)"
                           r"(?: (?:please|now))*[.!]*", re.IGNORECASE)


class Refused(Exception):
    pass


def app_folders():
    test_folders = os.environ.get("HUB_TEST_APP_FOLDERS")
    return test_folders.split(os.pathsep) if test_folders else [os.path.expanduser(folder) for folder in FOLDERS]


def bundle_id(app_path):
    """The bundle id in the app's Info.plist, or None when it has no usable one."""
    try:
        with open(os.path.join(app_path, "Contents", "Info.plist"), "rb") as handle:
            found = plistlib.load(handle).get("CFBundleIdentifier")
    except (OSError, ValueError, AttributeError, plistlib.InvalidFileException):
        return None
    return found if isinstance(found, str) and re.fullmatch(r"[A-Za-z0-9.-]+", found) else None


def found_app(name):
    """The app called name, in any letter case, from the first app folder that has it."""
    wanted = name.lower().removesuffix(".app") + ".app"
    for folder in app_folders():
        try:
            entries = sorted(os.listdir(folder))
        except OSError:
            continue
        for entry in (entry for entry in entries if entry.lower() == wanted):
            bundle = bundle_id(os.path.join(folder, entry))
            if bundle:
                return {"name": entry[:-len(".app")], "bundle_id": bundle}
    raise Refused(f"No app called {name} is in {', '.join(app_folders())}, so nothing was added.")


def list_path():
    return os.path.join(files.state_dir(), launch.STATE_LIST)


def current_apps():
    apps, _, why = launch.app_list(files.state_dir())
    if why:
        raise Refused(f"{why} Nothing was changed. Tell the user.")
    return apps


def current_log():
    """The log of earlier changes, which a broken list keeps when it can be read."""
    try:
        data = files.read_json(list_path())
    except (OSError, ValueError):
        return []
    log = data.get("log") if isinstance(data, dict) else None
    return log if isinstance(log, list) else []


def made_by():
    """(by, chat): by model with the calling chat's id inside a tool call, else by user with no chat.

    A private chat's id is left out too, since hub keeps nothing of that chat."""
    if not files.in_tool_call():
        return "user", None
    return "model", None if private_chats.in_calling_chat() else board.calling_chat()


def log_entry(change, app=None, words=None):
    """One line of the list's log. A private chat's words are left out, since hub keeps nothing of that chat."""
    named = {"name": app["name"], "bundle_id": app["bundle_id"]} if app else {}
    said = {"words": words} if words and not private_chats.in_calling_chat() else {}
    by, chat = made_by()
    return {"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "change": change, **named, **said,
            "by": by, "chat": chat}


def write_list(apps, entries):
    files.write_json(list_path(), {"apps": apps, "fingerprint": launch.fingerprint(apps),
                                   "log": [*current_log(), *entries][-LOG_LENGTH:]})


def change_list(change, apps_before, apps_after, entries, action="computer_apps", undoes=None):
    """Write the new list and its log, and the same change into hub's history, so undo can take it back."""
    write_list(apps_after, entries)
    by, chat = made_by()
    history.add_action(action, history.STEP_DOOR, undoes=undoes, change=change, apps_before=apps_before,
                       apps_after=apps_after, by=by, chat=chat)


def filled_text(file_name, **fields):
    return launch.read_text(file_name).format(**fields)


def app_words_on():
    """Whether the user blocks adds and resets without their words. Refused when hub cannot read its settings."""
    flags = launch.read_flags()
    if flags is None:
        raise Refused(f"hub could not read its settings, so it cannot tell whether the user blocks adding apps "
                      f"without their words ({APP_WORDS}). Nothing was changed. Tell the user.")
    return bool(flags.get(APP_WORDS, {}).get("runs"))


def matches(app, name):
    return name.lower() in (app["name"].lower(), app["bundle_id"].lower())


def list_apps():
    apps = current_apps()
    source = "hub's default list" if apps == launch.default_apps() else "the user's own list"
    if not apps:
        print("The app list is empty, so the computer tools are off.")
        return
    width = max(len(app["name"]) for app in apps)
    print(f"The computer tools work in these apps, from {source}:")
    print("\n".join(f"  {app['name'].ljust(width)}  {app['bundle_id']}" for app in apps))


def ask_the_user(answer):
    return f"Ask the user in the question dialog, with \"{answer}\" as an answer to pick."


def newest_words(words, answer, nothing, only):
    """The text of the user's newest message here that holds the words after --words, when the chat has the pass.

    A dialog is one message with a text for each answer the user picked in it.

    answer is the one the user picks in the question dialog, nothing says what did not happen, and only says
    which chat may run the command."""
    from hub import user_words
    transcript = user_words.take_pass(WORDS_PASS, os.environ.get("CLAUDE_CODE_SESSION_ID"))
    if transcript is None:
        raise Refused(f"{nothing.capitalize()}. {only} That chat is the coordinator, or a chat the user types in while "
                      "no coordinator runs, and never an agent.")
    try:
        newest = user_words.newest_with(transcript, words)
    except OSError:
        newest = ""
    if not newest:
        raise Refused(f"The words after --words are not in the user's newest message here, or another answer of that "
                      f"dialog may take them back, so {nothing}. "
                      f"{ask_the_user(answer)}")
    return newest


def check_add_words(name, words):
    """Refuse a chat's add unless the user's newest message there asks for exactly this."""
    from hub import user_words
    newest = newest_words(words, f"Add {name}", "nothing was added",
                          "Only the chat that speaks for the user adds an app, and one command adds one app.")
    if name.lower() not in {request[1].lower() for request in user_words.requests(newest, REQUEST)}:
        raise Refused(f"The user's newest message does not plainly ask to add {name} and nothing else, so nothing was "
                      f"added. {ask_the_user(f'Add {name}')}")


def check_reset_words(words):
    """Refuse a chat's reset that gives back apps unless the user's newest message there asks for it."""
    from hub import user_words
    newest = newest_words(words, RESET_WORDS, "nothing was changed",
                          "A reset that gives back apps needs the user's words, and only the chat that speaks for "
                          "the user has them.")
    if not user_words.requests(newest, RESET_REQUEST):
        raise Refused("The user's newest message does not plainly ask to reset the computer apps, so nothing was "
                      f"changed. {ask_the_user(RESET_WORDS)}")


def add_app(name, words):
    apps = current_apps()
    listed = next((app for app in apps if matches(app, name)), None)
    app = listed or found_app(name)
    listed = listed or next((known for known in apps if known["bundle_id"].lower() == app["bundle_id"].lower()), None)
    if listed:
        print(f"{listed['name']} is already on the list.")
        return
    never, _ = launch.never_list(files.state_dir())  # current_apps above refused a never list it cannot read
    if app["bundle_id"].lower() in never:
        raise Refused(f"{app['name']} is on the never list, so nothing was added. A chat never gets it, also when the "
                      "user asks.")
    if app_words_on() and from_a_chat():
        check_add_words(app["name"], words)
    change_list("added", apps, [*apps, app], [log_entry("added", app, words)])
    print(filled_text("app_added.md", name=app["name"], bundle_id=app["bundle_id"]))


def remove_app(name):
    apps = current_apps()
    gone = [app for app in apps if matches(app, name)]
    if not gone:
        print(f"{name} is not on the list, so nothing changed.")
        return
    kept = [app for app in apps if not matches(app, name)]
    change_list("removed", apps, kept, [log_entry("removed", app) for app in gone])
    left = "No app is left, so the computer tools are off." if not kept else \
        "A chat's computer tools lose it at their next call."
    print(f"Removed {', '.join(app['name'] for app in gone)} from the computer apps. {left}")


def only_narrows(defaults, current):
    """Whether putting back the default list gives a chat no app it cannot reach now. A broken list gives back all."""
    return current is not None and {app["bundle_id"].lower() for app in defaults} <= \
        {app["bundle_id"].lower() for app in current}


def reset_list(words):
    apps = launch.default_apps()
    current, _, _ = launch.app_list(files.state_dir())
    in_chat = from_a_chat()
    checked = app_words_on() and in_chat and not only_narrows(apps, current)
    if checked:
        check_reset_words(words)
    elif in_chat:
        from hub import user_words
        user_words.take_pass(WORDS_PASS, os.environ.get("CLAUDE_CODE_SESSION_ID"))  # an unused pass serves no later call
    change_list("reset", current, apps, [log_entry("reset", words=words or None)])
    print(filled_text("reset_done.md", apps=", ".join(app["name"] for app in apps)))


def same_apps(first, second):
    return isinstance(first, list) and isinstance(second, list) and \
        [app["bundle_id"].lower() for app in first] == [app["bundle_id"].lower() for app in second]


def undo_change(line):
    """Put back the list from before the change in this history line, while the list still holds what it made.

    Apps that are now on the never list stay off. While app_words is on, a chat's undo that would give an app back
    is refused, since an undo cannot carry the user's words. The user's own undo, such as the strip's Undo button,
    goes through."""
    apps = current_apps()
    if not same_apps(apps, line.get("apps_after")):
        raise Refused(f"{line['id']} can not be undone, because the computer apps changed since. They are "
                      f"{', '.join(app['name'] for app in apps) or 'empty'} now. Change them again by name.")
    never, _ = launch.never_list(files.state_dir())
    before = line.get("apps_before")
    back = [app for app in before if app["bundle_id"].lower() not in never] if isinstance(before, list) else \
        launch.default_apps()  # a reset of a broken list had no list before it
    now = {app["bundle_id"].lower() for app in apps}
    given_back = [app for app in back if app["bundle_id"].lower() not in now]
    if given_back and files.in_tool_call() and app_words_on():
        raise Refused(filled_text("undo_needs_words.md", apps=", ".join(app["name"] for app in given_back)))
    change_list("undone", apps, back, [log_entry("undone")], action="undo_computer_apps", undoes=line["id"])
    return back


def from_a_chat():
    return files.in_tool_call() or not sys.stdin.isatty()


def main(words):
    try:
        if words == ["list"]:
            list_apps()
        elif words == ["reset"]:
            reset_list("")
        elif words[:2] == ["reset", "--words"] and len(words) == 3:
            reset_list(words[2])
        elif words[:1] == ["remove"] and len(words) == 2:
            remove_app(words[1])
        elif words[:1] == ["add"] and len(words) == 2:
            add_app(words[1], "")
        elif words[:1] == ["add"] and len(words) == 4 and words[2] == "--words":
            add_app(words[1], words[3])
        else:
            print(f"hub: {USAGE}.", file=sys.stderr)
            return 1
    except Refused as error:
        print(f"hub: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
