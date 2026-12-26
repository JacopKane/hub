"""own_repos: a chat in a repo the user named may ship its own PRs there.

At the start of a main chat it finds the git repo of the chat's folder and reads only its origin remote, with
`git config`, so nothing that reads the index runs, such as a repo's fsmonitor. When that address is on the
user's list it adds both texts. They name the repo in its clean form, host/owner/name with no login, port or
scheme, and owner/name alone on GitHub. Any other chat, and every agent, gets nothing. The address never goes into
a log: an error is logged by its type alone and skipped.

A list item with two parts, such as sam/garden, is on GitHub. One with three or more starts with its host, such
as example.com/sam/garden. Hosts must match exactly, and the login and port in an address do not count.

Only the user's words add a repo. Before a shell call that sets the list, the chat that speaks for the user
leaves a pass, as computer_control does for computer add. changes.set_flag asks refusal() whether a chat's change
may add repos. It takes the pass and checks each new repo against the user's newest message there. Taking a repo
out needs no pass. While the part is off its shell hook is not loaded, so no pass is ever left, and the refusal
says to turn the part on instead of sending the chat to the question dialog. A call that leaves no pass, such as
an undo, an agent's call or a call from a chat that does not speak for the user, is told to tell the user, because
the dialog there could never give a pass.

doctor(flags) notes a list with no repo, and names the listed ones in their clean form.
"""
import os
import re
import sys
import urllib.parse

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import files, resolve, settings, user_words, zone  # noqa: E402

PART = "own_repos"
LIST = "own_repos.repos"
TEXTS = ("own_repos.delivers", "own_repos.still_asks")
SETS_LIST = re.compile(r"\bset\b.*\bown_repos\.repos\b")
WORDS_PASS = "own-repos-words"  # the folder of the pass in hub's state, which refusal() takes
REQUEST = re.compile(r"(?:(?:please|now) )*add (?:the )?(?:repo )?([\w.:/@-]+?)"
                     r"(?: to (?:(?:the|my) )?(?:own repos|own-repos list|list))?(?: (?:please|now))*[.!]*",
                     re.IGNORECASE)
SCHEMES = {"http", "https", "ssh", "git", "git+ssh"}
SCP_FORM = re.compile(r"(?:[^@/:]+@)?([^@/:]+):(.+)")  # [user@]host:path, with no / before the first :
GITHUB = "github.com"


def handle(event, hook_input, flags, answer):
    if event == "PreToolUse":
        command = (hook_input.get("tool_input") or {}).get("command")
        if isinstance(command, str) and SETS_LIST.search(command):
            leave_words_pass(hook_input, flags)
        return
    if event != "SessionStart" or hook_input.get("agent_id"):
        return
    try:
        repo = listed_repo(hook_input.get("cwd"), flags.value(LIST) or [])
        if repo is not None:
            answer.add_context("\n\n".join(text.replace("{repos}", repo) for text in map(flags.text, TEXTS) if text))
    except Exception as error:  # noqa: BLE001  one part never costs the others their answer
        log_error(error)


def leave_words_pass(hook_input, flags):
    session, transcript = hook_input.get("session_id"), hook_input.get("transcript_path")
    user_words.take_pass(WORDS_PASS, session)  # an earlier pass never serves a later call, such as one from an agent
    if isinstance(transcript, str) and user_words.speaks_for_user(hook_input, flags):
        user_words.leave_pass(WORDS_PASS, session, transcript)


def listed_repo(cwd, repos):
    """The clean form of the origin of the repo holding cwd when the list names it, or None."""
    repo = settings.find_repo(cwd) if repos else None
    if repo is None:
        return None
    done = zone.git(repo, "config", "--get", "remote.origin.url")
    if done is None or done.returncode != 0:
        return None
    origin = remote_key(done.stdout.strip())
    return shown(origin) if origin is not None and any(item_key(item) == origin for item in repos) else None


def remote_key(address):
    """host/owner/name in lower case for a remote address, or None for a local path or another scheme."""
    if "://" in address:
        try:
            parts = urllib.parse.urlsplit(address)
            host = parts.hostname  # lower case, with no login and no port
        except ValueError:
            return None
        if parts.scheme.lower() not in SCHEMES:
            return None
        path = parts.path
    else:
        match = SCP_FORM.fullmatch(address)
        if match is None:
            return None
        host, path = match.group(1).lower(), match.group(2)
    path = path.strip("/").lower()
    path = path[:-len(".git")].strip("/") if path.endswith(".git") else path
    return f"{host}/{path}" if host and path.count("/") >= 1 else None


def item_key(item):
    """host/owner/name in lower case for a list item, where owner/name alone is on GitHub."""
    if "://" in item or SCP_FORM.fullmatch(item):
        return remote_key(item)
    path = item.strip().strip("/").lower()
    path = path[:-len(".git")].strip("/") if path.endswith(".git") else path
    segments = path.split("/")
    if len(segments) < 2 or not all(segments):
        return None
    return f"{GITHUB}/{path}" if len(segments) == 2 else path


def shown(key):
    """The key as the texts show it, owner/name on GitHub and host/owner/name elsewhere, with no login or token."""
    return key[len(GITHUB) + 1:] if key.startswith(GITHUB + "/") else key


def same(item):
    return item_key(item) or item


def ask_the_user(item):
    return f"Ask the user in the question dialog, with \"Add {item}\" as an answer to pick."


def refusal(old, value, part_runs):
    """Why a chat may not change the list from old to value, or None when it may.

    part_runs tells whether the part runs now. Each repo the change adds must be in the user's newest message,
    in a chat that speaks for the user and left the pass."""
    transcript = user_words.take_pass(WORDS_PASS, os.environ.get("CLAUDE_CODE_SESSION_ID"))
    kept = {same(item) for item in old or []}
    added = [item for item in value if same(item) not in kept]
    if not added:
        return None
    if not part_runs():
        return ("own_repos is off, so nothing was changed. The part must be turned on before a repo can be added. "
                "Tell the user.")
    if transcript is None:
        return (f"Only the coordinator chat, or a chat the user types in while no coordinator runs, adds a repo with "
                f"`set {LIST}`, and never an agent. Nothing was changed. Tell the user.")
    try:
        newest = user_words.newest_texts(transcript)
    except OSError:
        newest = []
    asked = set() if user_words.any_takes_back(newest) else {
        same(match[1]) for text in newest for match in user_words.requests(text, REQUEST)}
    for item in added:
        if same(item) not in asked:
            return (f"The user's newest message does not plainly ask to add {item}, so nothing was changed. "
                    f"{ask_the_user(item)}")
    return None


def log_error(error):
    """The error's type alone, so no remote address or token reaches the log."""
    try:
        files.append_text(files.state_path("errors.log"), f"{resolve.now()} {PART} {type(error).__name__}\n")
    except OSError:
        pass


def doctor(flags):
    repos = list(dict.fromkeys(shown(key) for key in map(item_key, flags.value(LIST) or []) if key))
    if not repos:
        return [("note", f"it is on, but {LIST} names no repo, so no chat gets its texts.")]
    return [("note", f"chats in {', '.join(repos)} may push, open and merge their own PRs there.")]
