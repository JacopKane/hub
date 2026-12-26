"""The computer part's commands in hub's step: the block list, and the blocking and unblocking of an app.

    computer list
    computer block "Seed Planner"
    computer unblock "Seed Planner" --words "<the user's words>"
    computer reset
    computer reset --words "<the user's words>"

The computer tools reach every installed app but the blocked ones. hub ships
block-list.json empty, so no app is blocked until the user names one. The
user's own computer-blocked.json in hub's state holds the apps they blocked and
the shipped rows they lifted, never a copy of the shipped rows, with a fingerprint
the launcher checks. An app on the user's own never list, computer-never.json,
comes off only when the user edits that file.

block finds the app in the Mac's app folders and reads its bundle id from its
Info.plist, so the app does not start, and needs no words, since it only
narrows what a chat reaches. An unblock of a shipped row from a chat always
needs the user's words. An unblock of the user's own block needs them while the
user turns on computer_control.blocks.app_words, and so does a reset that drops
one of their blocks. A chat's unblock or reset works only with the pass that
handler.py leaves for the chat that speaks for the user. One whole sentence of
the user's newest message there must be the request and nothing else, such as
"Unblock Seed Planner" or "please unblock Seed Planner for the computer tools".
The words after --words must be in that message. In the user's own Terminal no
words are needed. When hub cannot read whether the block is on, a command that
would need it is refused. A chat's computer tools read the blocks again at
their next call.

Every change goes into the file's own log and hub's history, with the time, who
made it (by model in a tool call, else by user) and the calling chat's id, so
hub's undo takes it back through undo_change.
"""
import os
import re
import shlex
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import launch  # noqa: E402  it puts hub's lib on the path too
from handler import APP_WORDS, WORDS_PASS  # noqa: E402
from hub import board, files, history, private_chats  # noqa: E402

LOG_LENGTH = 200  # the newest changes the file keeps
USAGE = ('use computer list, computer block "<App name>", computer unblock "<App name>" --words "<the user\'s words>" '
         'or computer reset --words "<the user\'s words>"')
RESET_WORDS = "Reset the block list"
OLD_LIST = ("Every installed app is reachable now, so there is no app list to add to or take from. To keep the "
            'computer tools out of an app, run computer block "<App name>". To see what is blocked, run computer list.')
LISTS = r"(?:computer apps|computer tools|computer blocks|block list|blocked apps|apps|list)"
# The whole sentence, with a few small words around the app's name. A question is no request.
UNBLOCK_REQUEST = re.compile(r"(?:(?:please|now) )*unblock (?:(?:the|my) )*([\w .&+-]+?)(?: app)?"
                             rf"(?: (?:for|in|from|on) (?:(?:the|my) )?{LISTS})?"
                             r"(?: (?:please|now))*[.!]*", re.IGNORECASE)
RESET_REQUEST = re.compile(rf"(?:(?:please|now) )*reset (?:(?:the|my) )?(?:computer )?{LISTS}"
                           r"(?: (?:please|now))*[.!]*", re.IGNORECASE)


class Refused(Exception):
    pass


app_folders, bundle_id = launch.app_folders, launch.bundle_id  # the launcher's scan finds apps the same way


def blocks_path():
    return os.path.join(files.state_dir(), launch.STATE_BLOCKED)


def never_path():
    return os.path.join(files.state_dir(), launch.STATE_NEVER)


def current_blocks():
    """(the user's own blocks, the shipped rows they lifted), refused while the file cannot be read."""
    blocked, lifted, why = launch.user_blocks(files.state_dir())
    if why:
        raise Refused(f"{why} Nothing was changed. Tell the user.")
    return blocked, lifted


def own_never():
    never, why = launch.own_never_list(files.state_dir())
    if never is None:
        raise Refused(f"{why} Nothing was changed. Tell the user.")
    return never


def current_log():
    """The log of earlier changes, which a broken file keeps when it can be read."""
    try:
        data = files.read_json(blocks_path())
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


def row(app):
    return {"name": app["name"], "bundle_id": app["bundle_id"]}


def log_entry(change, app=None, words=None):
    """One line of the file's log. A private chat's words are left out, since hub keeps nothing of that chat."""
    named = row(app) if app else {}
    said = {"words": words} if words and not private_chats.in_calling_chat() else {}
    by, chat = made_by()
    return {"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "change": change, **named, **said,
            "by": by, "chat": chat}


def write_blocks(blocked, lifted, entries):
    files.write_json(blocks_path(), {"blocked": blocked, "lifted": lifted,
                                     "fingerprint": launch.blocks_fingerprint(blocked, lifted),
                                     "log": [*current_log(), *entries][-LOG_LENGTH:]})


def change_blocks(change, before, after, entries, app=None, action="computer_blocks", undoes=None):
    """Write the new blocks and their log, and the same change into hub's history, so undo can take it back.

    before and after are (blocked, lifted) pairs, and before is (None, None) for a file that could not be read."""
    write_blocks(*after, entries)
    by, chat = made_by()
    history.add_action(action, history.STEP_DOOR, undoes=undoes, change=change, **(row(app) if app else {}),
                       blocked_before=before[0], blocked_after=after[0], lifted_before=before[1],
                       lifted_after=after[1], by=by, chat=chat)


def filled_text(file_name, **fields):
    return launch.read_text(file_name).format(**fields)


def app_words_on():
    """Whether every unblock needs the user's words. Refused when hub cannot read its settings."""
    try:
        flags = launch.part_flags()
    except Exception as error:  # a settings file that does not parse, or any other broken state
        raise Refused(f"hub could not read its settings ({error}), so it cannot tell whether the user blocks "
                      f"unblocking apps without their words ({APP_WORDS}). Nothing was changed. Tell the user.") from None
    return bool(flags.get(APP_WORDS, {}).get("runs"))


def from_a_chat():
    return files.in_tool_call() or not sys.stdin.isatty()


def take_pass():
    """The transcript of the chat that speaks for the user, when handler.py left its pass for this command."""
    from hub import user_words
    return user_words.take_pass(WORDS_PASS, os.environ.get("CLAUDE_CODE_SESSION_ID"))


def matches(app, name):
    """Whether the app is called name in any letter case, by its name or bundle id, or for one of hub's shipped
    rows by one of the other names hub lists for it."""
    return name.casefold() in (known.casefold() for known in (app["name"], app["bundle_id"], *app.get("names", [])))


def bundles(rows):
    return {app["bundle_id"].lower() for app in rows}


def without(rows, bundle):
    return [app for app in rows if app["bundle_id"].lower() != bundle]


def ask_the_user(answer):
    return f"Ask the user in the question dialog, with \"{answer}\" as an answer to pick."


def newest_words(transcript, words, answer, nothing, only):
    """The text of the user's newest message here that holds the words after --words, when the chat had the pass.

    A dialog is one message with a text for each answer the user picked in it.

    answer is the one the user picks in the question dialog, nothing says what did not happen, and only, a
    sentence that starts in lower case, says which chat may run the command."""
    from hub import user_words
    if transcript is None:
        raise Refused(f"{nothing.capitalize()}, since {only} That chat is the coordinator, or a chat the user types in while "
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


def check_unblock_words(transcript, names, words):
    """Refuse a chat's unblock unless the user's newest message there asks for exactly this app.

    names are the ways the app is called, the first one as the user sees it."""
    from hub import user_words
    answer = f"Unblock {names[0]}"
    newest = newest_words(transcript, words, answer, "nothing was unblocked",
                          "only the chat that speaks for the user unblocks an app, and one command unblocks one app.")
    asked = {request[1].casefold() for request in user_words.requests(newest, UNBLOCK_REQUEST)}
    if not asked & {name.casefold() for name in names}:
        raise Refused(f"The user's newest message does not plainly ask to unblock {names[0]} and nothing else, so "
                      f"nothing was unblocked. {ask_the_user(answer)}")


def check_reset_words(transcript, words):
    """Refuse a chat's reset that drops the user's own blocks unless the user's newest message there asks for it."""
    from hub import user_words
    newest = newest_words(transcript, words, RESET_WORDS, "nothing was changed",
                          "a reset that drops the user's own blocks needs the user's words, and only the chat that "
                          "speaks for the user has them.")
    if not user_words.requests(newest, RESET_REQUEST):
        raise Refused("The user's newest message does not plainly ask to reset the block list, so nothing was "
                      f"changed. {ask_the_user(RESET_WORDS)}")


def installed():
    return launch.installed_apps(app_folders())


def never_rows():
    return [{"name": name, "bundle_id": bundle} for bundle, name in own_never().items()]


def found(name, *sources):
    """The first app in the sources, each a list of {name, bundle_id}, that matches name, or None. A .app path
    counts by its file name.

    The callers pass hub's shipped rows before the installed apps, so a shipped row is found by its other names
    even while no app of that name is installed, and an installed app that only shares one of them never hides it."""
    shown = os.path.basename(name.rstrip("/"))
    shown = shown[:-len(".app")] if shown.lower().endswith(".app") else shown
    return next((app for source in sources for app in source if matches(app, shown)), None)


def list_blocks():
    blocked, lifted = current_blocks()
    never = never_rows()
    gone, all_shipped = bundles(lifted), launch.shipped_rows()
    shipped = [app for app in all_shipped if app["bundle_id"].lower() not in gone]
    still_lifted = [app for app in lifted if app["bundle_id"].lower() in bundles(all_shipped)]
    rows = [
        *(f"  {app['name']}  {app['bundle_id']}  (blocked by hub) {app.get('reason') or ''}".rstrip()
          for app in shipped),
        *(f"  {app['name']}  {app['bundle_id']}  (blocked by the user)" for app in blocked),
        *(f"  {app['name']}  {app['bundle_id']}  (the user's never list, {never_path()})" for app in never),
    ]
    lines = (["The computer tools reach every app in the app folders but these:", *rows] if rows else
             ["The computer tools reach every app in the app folders. No app is blocked."])
    if still_lifted:
        lines += ["The user lifted these blocks that hub sets:",
                  *(f"  {app['name']}  {app['bundle_id']}" for app in still_lifted)]
    print("\n".join(lines))


def block_app(name):
    blocked, lifted = current_blocks()
    never, shipped = never_rows(), launch.shipped_rows()
    app = found(name, blocked, lifted, shipped, never, installed())
    if app is None:
        raise Refused(f"No app called {name} is in {', '.join(app_folders())}, so nothing was blocked.")
    bundle = app["bundle_id"].lower()
    if bundle in bundles(lifted) & bundles(shipped):
        back = next(lifted_row for lifted_row in lifted if lifted_row["bundle_id"].lower() == bundle)
        change_blocks("blocked", (blocked, lifted), (blocked, without(lifted, bundle)), [log_entry("blocked", back)],
                      app=back)
        print(filled_text("blocked_done.md", name=back["name"]))
        return
    if bundle in bundles(blocked) | bundles(shipped) | bundles(never):
        print(f"{app['name']} is already blocked, so nothing changed.")
        return
    change_blocks("blocked", (blocked, lifted), ([*blocked, row(app)], lifted), [log_entry("blocked", app)], app=app)
    print(filled_text("blocked_done.md", name=app["name"]))


def unblock_app(name, words):
    transcript = take_pass() if from_a_chat() else None  # an unused pass serves no later call
    blocked, lifted = current_blocks()
    never, shipped = never_rows(), launch.shipped_rows()
    gone = bundles(lifted)
    live_shipped = [app for app in shipped if app["bundle_id"].lower() not in gone]
    app = found(name, never, blocked, live_shipped, installed())
    bundle = app["bundle_id"].lower() if app else None
    if bundle in bundles(never):
        raise Refused(f"{app['name']} is on the user's own never list, {never_path()}, so nothing was unblocked. "
                      "Only the user can take it off, by editing that file.")
    own = next((known for known in blocked if known["bundle_id"].lower() == bundle), None)
    row_shipped = next((known for known in live_shipped if known["bundle_id"].lower() == bundle), None)
    if own is None and row_shipped is None:
        print(f"{app['name'] if app else name} is not blocked, so nothing changed.")
        return
    target = own or row_shipped
    needs_words = from_a_chat() and (row_shipped is not None or app_words_on())
    if needs_words:
        # Only the blocked row's own name or bundle id counts, not the name of the app the lookup found, since any
        # app can carry another app's bundle id. A shipped row may add other names in hub's own file.
        shipped_names = row_shipped.get("names", []) if target is row_shipped else []
        check_unblock_words(transcript, [target["name"], *shipped_names, target["bundle_id"]], words)
    after = (without(blocked, bundle), lifted) if own else (blocked, [*lifted, row(row_shipped)])
    change_blocks("unblocked", (blocked, lifted), after, [log_entry("unblocked", target, words or None)], app=target)
    print(filled_text("unblocked_done.md", name=target["name"]))


def reset_blocks(words):
    transcript = take_pass() if from_a_chat() else None
    blocked, lifted, why = launch.user_blocks(files.state_dir())
    drops_a_block = why is not None or bool(blocked)
    if from_a_chat() and drops_a_block and app_words_on():
        check_reset_words(transcript, words)
    change_blocks("reset", (blocked, lifted), ([], []), [log_entry("reset", words=words or None)])
    print(filled_text("reset_done.md"))


def undo_change(line):
    """Put back the blocks from before the change in this history line, while the file still holds what it made.

    A chat's undo that would lift a shipped row is refused, and so is one that drops the user's own block while
    app_words is on, since an undo cannot carry the user's words. The user's own undo, such as the strip's Undo
    button, goes through."""
    blocked, lifted = current_blocks()
    if bundles(blocked) != bundles(line.get("blocked_after") or []) or \
            bundles(lifted) != bundles(line.get("lifted_after") or []):
        raise Refused(f"{line['id']} can not be undone, because the block list changed since. Block or unblock the "
                      "apps again by name.")
    before = (line.get("blocked_before"), line.get("lifted_before"))
    if not all(launch.valid_rows(rows) for rows in before):
        raise Refused(f"{line['id']} can not be undone, because the block list could not be read before it. Block "
                      "or unblock the apps again by name.")
    if files.in_tool_call():
        lifts = [app for app in before[1] if app["bundle_id"].lower() not in bundles(lifted)]
        drops = [app for app in blocked if app["bundle_id"].lower() not in bundles(before[0])]
        given_back = lifts + (drops if drops and app_words_on() else [])
        if given_back:
            raise Refused(filled_text("undo_needs_words.md", apps=", ".join(app["name"] for app in given_back),
                                      command=f"computer unblock {shlex.quote(given_back[0]['name'])}"))
    change_blocks("undone", (blocked, lifted), before, [log_entry("undone")], action="undo_computer_blocks",
                  undoes=line["id"])
    return before


def main(words):
    try:
        if words == ["list"]:
            list_blocks()
        elif words[:1] == ["block"] and len(words) == 2:
            block_app(words[1])
        elif words[:1] == ["unblock"] and len(words) == 2:
            unblock_app(words[1], "")
        elif words[:1] == ["unblock"] and len(words) == 4 and words[2] == "--words":
            unblock_app(words[1], words[3])
        elif words == ["reset"]:
            reset_blocks("")
        elif words[:2] == ["reset", "--words"] and len(words) == 3:
            reset_blocks(words[2])
        elif words[:1] in (["add"], ["remove"]):
            print(f"hub: {OLD_LIST}", file=sys.stderr)
            return 1
        else:
            print(f"hub: {USAGE}.", file=sys.stderr)
            return 1
    except Refused as error:
        print(f"hub: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
