"""hub's record of a private chat, and the questions the other modules ask of it.

A chat is private while its record, <state>/private_chats/<session id>.json, has the state "running". The record
holds {id, state, claude_dir, temp_dir, pid, start, recorded}, which are the chat's id, its state, the realpaths
of the Claude folder it writes to and of Claude Code's temp folder, the pid and start time of its process, as
sessions.process_info gives them, and the large outputs and plan file the chat made, which record_outputs adds.
Its "child_outputs" list holds, as {id, pid, start, recorded}, the large outputs of each normal chat its shell
started with no start token (record_child_outputs). They go once that chat has ended (delete_child_outputs).
Its "children" list holds each background chat the private chat started, also further down, as {id, short, cwd}
(arm_child), and those chats are private too while the record runs. A foreground `claude -p` run is listed there as
{id, kind "foreground", cwd} and the chat /clear made as {id, kind "cleared", cwd} (arm_cleared). After /clear
deleted the record, they stay private while its launcher runs, and so does a background chat the chat /clear made
starts (keeps_children_private).
Only the record decides. A chat with no record, or with a record in any other state, and not listed by a record
that keeps its background chats private, is a normal chat and hub stores it as always.

The functions in the middle are pure and take plain values. Only read, read_all, the three after them and the
recording and delete at the end touch files.
"""
import os
import re
import sys
import traceback

from . import files

FOLDER = "private_chats"
STARTING, RUNNING, DELETED = "starting", "running", "deleted"
# A session id names one file in the folder, so it may hold only these characters.
SAFE_ID = re.compile(r"[A-Za-z0-9_-]+")


def is_safe_id(session):
    return isinstance(session, str) and SAFE_ID.fullmatch(session) is not None


def record_path(session):
    """The path of the chat's record, or None when the id could not name a file in the folder."""
    return files.state_path(os.path.join(FOLDER, session + ".json")) if is_safe_id(session) else None


def is_running(record, session):
    """Whether a record marks this chat private now."""
    return isinstance(record, dict) and record.get("id") == session and record.get("state") == RUNNING


def names_process(record, pid, start):
    """Whether a running record names this process, by its pid and its start time."""
    return isinstance(record, dict) and record.get("state") == RUNNING and record.get("pid") == pid \
        and record.get("start") == start


def id_naming_process(records, pid, start):
    """The id of the one running record that names this process, or None."""
    return next((record["id"] for record in records if names_process(record, pid, start)), None)


def error_entry(head, private):
    """The errors.log entry of the error being handled, under its head of time and step. In a private chat only
    its type, on the head's line where the doctor reads it, since the trace can hold the chat's words. The
    dispatcher uses it, and so does a part that runs in a private chat and logs its own error."""
    if private:
        return f"{head} {getattr(sys.exc_info()[0], '__name__', '')}\n"
    return f"{head}\n{traceback.format_exc()}\n"


def read(session):
    """The chat's record, or None when it has none. A record that cannot be read counts as none."""
    path = record_path(session)
    if path is None:
        return None
    try:
        return files.read_json(path)
    except (OSError, ValueError):
        return None


def read_all():
    """Every record that can be read and that is filed under its own id."""
    try:
        names = os.listdir(files.state_path(FOLDER))
    except OSError:
        return []
    sessions = [name[:-len(".json")] for name in names if name.endswith(".json")]
    return [record for record in map(read, sessions) if isinstance(record, dict) and record.get("id") in sessions]


def children_of(record):
    """The background chats a record lists, each {id, short, cwd}."""
    children = record.get("children") if isinstance(record, dict) else None
    return [child for child in children if isinstance(child, dict)] if isinstance(children, list) else []


def keeps_children_private(record, root):
    """Whether the root's background chats are private now: its record runs, or /clear deleted it and the launcher,
    which still has to end them, runs."""
    is_cleared = isinstance(record, dict) and record.get("id") == root and record.get("state") == DELETED
    return is_running(record, root) or (is_cleared and launcher_runs(record))


def lists_child(record, session):
    """Whether a record that keeps its background chats private lists this chat among them."""
    return keeps_children_private(record, record.get("id") if isinstance(record, dict) else None) \
        and any(child.get("id") == session for child in children_of(record))


def owning_record(session, environment=None):
    """The running record that makes this chat private, or None. It is the chat's own record, or for a background
    chat the record of the root whose id is in the chat's variable and that lists the chat."""
    own = read(session)
    if is_running(own, session):
        return own
    root = (os.environ if environment is None else environment).get(VARIABLE)
    if root == session or not is_safe_id(root):
        return None
    record = read(root)
    return record if lists_child(record, session) else None


def is_private(session):
    """Whether hub keeps nothing of this chat. This is the one place that decides it: the chat's own running
    record, or the running record of the root that started it in the background (owning_record)."""
    return owning_record(session) is not None


def private_id_of_process(pid, start):
    """The id of the private chat whose process this is, or None. The cli uses it when a command in a chat's own
    shell has no session id and hub finds the chat by walking up its parent processes."""
    return id_naming_process(read_all(), pid, start)


def running_ids():
    """The ids of every chat that is private now, with the background chats of each, read once for a whole list of
    chats."""
    records = read_all()
    roots = [record for record in records if children_of(record) and keeps_children_private(record, record["id"])]
    return {record["id"] for record in records if is_running(record, record["id"])} | \
        {child.get("id") for record in roots for child in children_of(record) if is_safe_id(child.get("id"))}


def open_ids():
    """The ids in running_ids whose chat may still run, which hub's listing hides, so a restart leaves them open. A
    running record whose own chat is surely gone has crashed, and the next chat start deletes it."""
    crashed = {record["id"] for record in read_all()
               if record.get("state") == RUNNING and surely_gone(record.get("pid"), record.get("start"))}
    return running_ids() - crashed


def in_calling_chat():
    """Whether the chat that runs this step is private. Its session id decides. In the chat's own shell, which has
    no id, its parent processes decide. Every step that asks this of the calling chat asks it here."""
    if not running_ids():
        return False
    return is_private(calling_session())


def calling_session():
    """The id of the chat that runs this step, or None outside a chat."""
    from . import board

    return os.environ.get("CLAUDE_CODE_SESSION_ID") or board.own_session()


# What a private chat leaves, recorded while it runs and deleted when it ends

LOCK = "private_chats.lock"
# Claude Code's answer for a large MCP output. The path runs to the end of the first line, then a full stop.
SAVED_TO = re.compile(r"Error: result \([^)\n]*\) exceeds maximum allowed tokens\. Output has been saved to (.+)\.")
PER_ID_FOLDERS = ("file-history", "session-env", "uploads", "dev-mods")
PASS_FOLDERS = ("key-remove", "computer-words")  # hub's own pass files, key_store/remove_pass.py and computer_control


def is_plain_name(name):
    return isinstance(name, str) and name not in ("", ".", "..") and os.sep not in name and "\0" not in name


def parts_under(path, root):
    """The parts of path below root, or None when path is not a plain absolute path inside root, equal to its
    normpath, with no part that is empty, "." or ".."."""
    if not all(isinstance(value, str) and os.path.isabs(value) and value == os.path.normpath(value)
               for value in (path, root)):
        return None
    prefix = root.rstrip(os.sep) + os.sep
    parts = path[len(prefix):].split(os.sep) if path.startswith(prefix) else []
    return parts if parts and all(map(is_plain_name, parts)) else None


def is_output_shape(path, claude_dir):
    """Whether path is <Claude folder>/projects/<one>/<one>/tool-results/<one>, where Claude Code saves a large
    output. The folder above tool-results has a random name, so the hook's path is the only tie to the chat."""
    parts = parts_under(path, claude_dir)
    return parts is not None and len(parts) == 5 and parts[0] == "projects" and parts[3] == "tool-results"


def is_plan_shape(path, claude_dir):
    """Whether path is <Claude folder>/plans/<one>.md, where plan mode writes its plan."""
    parts = parts_under(path, claude_dir)
    return parts is not None and len(parts) == 2 and parts[0] == "plans" and parts[1].endswith(".md") \
        and len(parts[1]) > len(".md")


def is_recordable(path, claude_dir):
    return is_output_shape(path, claude_dir) or is_plan_shape(path, claude_dir)


def saved_to(text):
    """The path in Claude Code's answer for a large MCP output, cut from its first line without the full stop."""
    match = SAVED_TO.fullmatch(text.split("\n", 1)[0]) if isinstance(text, str) else None
    return match.group(1) if match else None


def named_paths(hook_input):
    """(shape check, path) for each file a PostToolUse names that the delete at the end may take: a large output
    in persistedOutputPath or in an MCP tool's answer text, and the file of a Write that made a new file."""
    response, tool = hook_input.get("tool_response"), hook_input.get("tool_name")
    tool_input = hook_input.get("tool_input") if isinstance(hook_input.get("tool_input"), dict) else {}
    if isinstance(response, dict):
        made = tool == "Write" and response.get("type") == "create"
        return [(is_output_shape, response.get("persistedOutputPath")),
                *([(is_plan_shape, tool_input.get("file_path"))] if made else [])]
    if isinstance(response, str) and isinstance(tool, str) and tool.startswith("mcp__"):
        return [(is_output_shape, saved_to(response))]
    return []


def real_form(path):
    """The path with the links in its folder resolved and its own name kept, or None when it is no plain absolute
    path. Claude Code names large outputs by their realpath, and the stored Claude folder is one too."""
    if not (isinstance(path, str) and os.path.isabs(path) and path == os.path.normpath(path)):
        return None
    folder, name = os.path.split(path)
    return os.path.join(os.path.realpath(folder), name)


def paths_to_record(hook_input, claude_dir):
    """The paths of the hook input that have their exact shape inside the stored Claude folder, each once."""
    found = [(fits, real_form(path)) for fits, path in named_paths(hook_input) if path is not None]
    return list(dict.fromkeys(real for fits, real in found if real is not None and fits(real, claude_dir)))


def recorded_of(record):
    recorded = record.get("recorded") if isinstance(record, dict) else None
    return [path for path in recorded if isinstance(path, str)] if isinstance(recorded, list) else []


def record_outputs(hook_input):
    """Add to a running record the large outputs and the new plan file a PostToolUse of the chat or its subagents
    names, each once and only in its exact shape. Returns the paths it added."""
    session = hook_input.get("session_id")
    if record_path(session) is None or not any(path for _, path in named_paths(hook_input)):
        return []
    owner = (owning_record(session) or {}).get("id")  # a background chat's outputs go on its root's record
    if record_path(owner) is None:
        return []
    with files.locked(), files.locked(LOCK):
        record = read(owner)
        if (owner == session and not is_running(record, owner)) or (owner != session and not lists_child(record,
                                                                                                         session)):
            return []
        known = recorded_of(record)
        added = [path for path in paths_to_record(hook_input, record.get("claude_dir")) if path not in known]
        if added:
            files.write_json(record_path(owner), dict(record, recorded=[*known, *added]))
        return added


def child_outputs_of(record):
    """The child_outputs entries, each {id, pid, start, recorded}. Each is for a normal chat that a private chat's
    shell started with no start token, and its large outputs go once that chat has ended."""
    entries = record.get("child_outputs") if isinstance(record, dict) else None
    return [entry for entry in entries if isinstance(entry, dict)] if isinstance(entries, list) else []


def holds_child_outputs(record, root, claude_dir):
    return isinstance(record, dict) and record.get("id") == root and record.get("state") in (RUNNING, DELETED) \
        and isinstance(claude_dir, str) and record.get("claude_dir") == claude_dir


def entry_of(entries, child, pid, start):
    """The entry of this chat and process, or None."""
    return next((entry for entry in entries if (entry.get("id"), entry.get("pid"), entry.get("start"))
                 == (child, pid, start)), None)


def with_added(entries, entry, child, pid, start, added):
    """The entries with the paths added to the entry, or with a new entry for the chat and process when none."""
    if entry is None:
        return [*entries, {"id": child, "pid": pid, "start": start, "recorded": added}]
    return [dict(item, recorded=[*recorded_of(item), *added]) if item is entry else item for item in entries]


def record_child_outputs(hook_input, environment):
    """Record the large outputs of a normal chat on the running or deleted record of the root whose shell started
    it. That chat has the root's id and the history switch but no start token. It can be a plain `claude`, the
    chat after /clear once the launcher is gone, or a resumed chat. The paths go under the chat's id and process,
    so the delete can wait until that process is gone. Returns the paths it added."""
    from . import links, sessions

    session, root = hook_input.get("session_id"), environment.get(VARIABLE)
    if environment.get(SKIP_HISTORY) != "1" or not is_safe_id(session) or session == root or record_path(root) is None:
        return []
    claude_dir = os.path.realpath(links.claude_dir())
    pid, info = sessions.chat_process()
    if pid is None:
        return []  # an entry with no process could never be deleted
    with files.locked(), files.locked(LOCK):
        record = read(root)
        if not holds_child_outputs(record, root, claude_dir):
            return []
        entries, start = child_outputs_of(record), info.get("start")
        entry = entry_of(entries, session, pid, start)
        known = recorded_of(entry)
        added = [path for path in paths_to_record(hook_input, claude_dir)
                 if is_output_shape(path, claude_dir) and path not in known]  # only large outputs, not plan files
        if added:
            files.write_json(record_path(root), dict(
                record, child_outputs=with_added(entries, entry, session, pid, start, added)))
        return added


def start_kind(start):
    """The format of a start time from sessions.process_info: "us" (sysctl), "ticks" (Linux) or "lstart" (ps)."""
    kind, colon, _ = start.partition(":")
    return kind if colon and kind in ("us", "ticks") else "lstart"


def surely_gone(pid, start):
    """Whether the process is surely gone: no process has the pid, the one with the pid is a zombie, or it started
    at another time, read in the same format as start. A zombie has exited and cannot write, and its pid is not
    used again until it is reaped. A process hub cannot see, or a start it cannot read, counts as running."""
    from . import sessions

    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except (OSError, OverflowError):
        return False
    if sessions.is_zombie(pid):
        return True
    now = (sessions.process_info(pid) or {}).get("start")
    return isinstance(now, str) and isinstance(start, str) and bool(now) and bool(start) \
        and start_kind(now) == start_kind(start) and now != start


def has_ended(record, process):
    """Whether the chat has ended for this caller. process is (pid, start) of the chat the caller holds: its own
    chat for SessionEnd, the child that exited for the launcher. A running record must name it, or name a process
    that is surely gone. A deleted record holds no process, so the caller's must be gone."""
    pid, start = process if process else (None, None)
    if record.get("state") == RUNNING:
        named = pid is not None and (record.get("pid"), record.get("start")) == (pid, start)
        return named or surely_gone(record.get("pid"), record.get("start"))
    return surely_gone(pid, start)


def session_file_pids(claude_dir, session):
    """The pids of Claude Code's sessions/<pid>.json files that name the chat, or None when the folder cannot be
    read."""
    from . import phone_names

    folder = os.path.join(claude_dir, "sessions")
    try:
        names = os.listdir(folder)
    except FileNotFoundError:
        return []
    except OSError:
        return None
    stems = [name[:-len(".json")] for name in names if re.fullmatch(r"[0-9]+\.json", name)]
    return [int(stem) for stem in stems
            if phone_names.read_file(os.path.join(folder, stem + ".json")).get("sessionId") == session]


def why_open_elsewhere(record, session, claude_dir, process):
    """Why another process may still have the chat open, or None when nobody else has it. It asks Claude Code's
    listing uncached, since the cached one hides private rows, and its sessions files."""
    from . import sessions

    ours = {record.get("pid"), process[0] if process else None} - {None}
    rows, failure = sessions.run_listing()
    if rows is None:
        return f"the chat listing failed ({failure})"
    if any(isinstance(row, dict) and row.get("sessionId") == session and isinstance(row.get("pid"), int)
           and row["pid"] not in ours for row in rows):
        return "the chat listing shows it in another process"
    pids = session_file_pids(claude_dir, session)
    if pids is None:
        return "Claude Code's sessions folder could not be read"
    if any(pid not in ours and not surely_gone(pid, None) for pid in pids):
        return "a sessions file names it for another process"
    return None


def why_kept(record, session, claude_dir, process):
    """Why the delete must not start, or None when it may."""
    if not isinstance(record, dict) or record.get("id") != session:
        return "it has no record"
    if record.get("state") not in (RUNNING, DELETED):
        return "its record is neither running nor deleted"
    if not isinstance(claude_dir, str) or record.get("claude_dir") != claude_dir:
        return "its record names another Claude folder"
    if not has_ended(record, process):
        return "its process may still run"
    return why_open_elsewhere(record, session, claude_dir, process)


def names_in(folder):
    """The plain names directly in a folder, [] when it is missing, or None when it cannot be read."""
    try:
        return [name for name in sorted(os.listdir(folder)) if is_plain_name(name)]
    except FileNotFoundError:
        return []
    except OSError:
        return None


def is_folder_path(value):
    return isinstance(value, str) and os.path.isabs(value) and value == os.path.normpath(value)


def per_id_targets(record, session):
    """(root, parts) of every path of the delete list for the id, or None when a folder to look in cannot be read.
    Each one is built from a stored root and the exact id, never from a prefix or a glob over names."""
    claude_dir, temp_dir = record["claude_dir"], record.get("temp_dir")
    project_names = names_in(os.path.join(claude_dir, "projects"))
    telemetry_names = names_in(os.path.join(claude_dir, "telemetry"))
    temp_names = names_in(temp_dir) if is_folder_path(temp_dir) else []
    if None in (project_names, telemetry_names, temp_names):
        return None
    telemetry = re.compile(r"1p_failed_events\." + re.escape(session) + r"\.[A-Za-z0-9-]+\.json")
    return [*[(claude_dir, ["projects", name, end]) for name in project_names for end in (session + ".jsonl", session)],
            *[(claude_dir, [folder, session]) for folder in PER_ID_FOLDERS],
            (claude_dir, ["debug", session + ".txt"]),
            *[(claude_dir, ["telemetry", name]) for name in telemetry_names if telemetry.fullmatch(name)],
            *[(temp_dir, [name, session]) for name in temp_names],
            *[(files.state_dir(), [folder, session + ".json"]) for folder in PASS_FOLDERS]]


def locate(root, parts):
    """What is at root/parts, checked from the root down with lstat: ("absent", None), ("there", mode), or
    ("linked", None) when a link above the last part leads to something there. Only the last part may be a link."""
    import stat

    path = root
    for index, part in enumerate(["", *parts]):
        path = os.path.join(path, part) if part else path
        try:
            mode = os.lstat(path).st_mode
        except FileNotFoundError:
            return "absent", None
        is_last = index == len(parts)
        if is_last:
            return "there", mode
        if stat.S_ISLNK(mode):
            return ("linked", None) if os.path.lexists(os.path.join(root, *parts)) else ("absent", None)
        if not stat.S_ISDIR(mode):
            return "absent", None
    return "absent", None


def remove_folder(path):
    """Remove a folder and what is in it, bottom up, without following a link: links and files are unlinked and
    folders removed with rmdir."""
    for folder, folders, names in os.walk(path, topdown=False, followlinks=False):
        for name in names:
            os.unlink(os.path.join(folder, name))
        for name in folders:
            child = os.path.join(folder, name)
            (os.unlink if os.path.islink(child) else os.rmdir)(child)
    os.rmdir(path)


def remove_exact(root, parts):
    """Remove the one path root/parts. Returns None when nothing is left there, or why it stays."""
    import stat

    try:
        found, mode = locate(root, parts)
        if found == "linked":
            return "a link sits above one of its paths"
        if found == "there":
            path = os.path.join(root, *parts)
            (remove_folder if stat.S_ISDIR(mode) else os.unlink)(path)
    except FileNotFoundError:
        pass
    except OSError:
        return "one of its paths could not be removed"
    return None


def remove_empty_output_folders(claude_dir, parts):
    """rmdir the tool-results folder of a recorded output and the folder above it, which fails while either
    still holds a file hub did not record, so nothing else goes. A link above either folder stops it."""
    for depth in (4, 3):
        if locate(claude_dir, parts[:depth])[0] != "there":
            return
        try:
            os.rmdir(os.path.join(claude_dir, *parts[:depth]))
        except OSError:
            return


def why_child_kept(record, root, child, claude_dir, stopped):
    """Why the delete of a background chat's own files must not start, or None when it may. The chat must be
    stopped, have an id of its own, be listed on the root's running or deleted record, and be open in no process."""
    if not stopped:
        return "it could not be stopped"
    if not is_safe_id(child) or child == root or not any(entry.get("id") == child for entry in children_of(record)):
        return "its parent chat's record does not list it"
    if record.get("id") != root or record.get("state") not in (RUNNING, DELETED):
        return "its parent chat's record is neither running nor deleted"
    if not isinstance(claude_dir, str) or record.get("claude_dir") != claude_dir:
        return "its parent chat's record names another Claude folder"
    return why_open_elsewhere({}, child, claude_dir, None)


JOB_NOT_NAMED = "its job folder is not named by its id"
JOB_NOT_PLAIN = "its job folder is not a plain folder of its own"


def job_folder(claude_dir, session, job):
    """([(root, parts)] of jobs/<job>, why it stays or None) for a stopped background chat that got no `claude rm`.
    Its state.json holds the chat's prompt. The name must be the one Claude Code builds from the chat's exact id,
    and the path a folder right in the jobs folder, not a link and with no link above it. Its state.json must be a
    plain file whose sessionId is that exact id, since two ids can start with the same eight characters."""
    import stat

    if job is None:
        return [], None
    if not is_plain_name(job) or job != session[:8]:
        return [], JOB_NOT_NAMED
    found, mode = locate(claude_dir, ["jobs", job])
    if found == "absent":
        return [], None
    if found == "linked" or not stat.S_ISDIR(mode):
        return [], JOB_NOT_PLAIN
    if job_state_id(claude_dir, job) != session:
        return [], JOB_NOT_NAMED
    return [(claude_dir, ["jobs", job])], None


def job_state_id(claude_dir, job):
    """The sessionId in jobs/<job>/state.json when that is a plain file of JSON, else None."""
    import json
    import stat

    found, mode = locate(claude_dir, ["jobs", job, "state.json"])
    if found != "there" or not stat.S_ISREG(mode):
        return None
    try:
        with open(os.path.join(claude_dir, "jobs", job, "state.json"), encoding="utf-8") as handle:
            state = json.load(handle)
    except (OSError, ValueError):
        return None
    return state.get("sessionId") if isinstance(state, dict) else None


def remove_and_look_again(record, session, job=None):
    """Remove every per-id path and recorded file, and the job folder job_folder allows, then look at each again.
    Returns None when all are gone, or why something stays."""
    claude_dir = record["claude_dir"]
    targets = per_id_targets(record, session)
    if targets is None:
        return "a folder of its paths could not be read"
    if not all(is_recordable(path, claude_dir) for path in recorded_of(record)):
        return "a recorded path has another shape"
    recorded = [parts_under(path, claude_dir) for path in recorded_of(record)]
    job_target, job_reason = job_folder(claude_dir, session, job)
    everything = [*targets, *((claude_dir, parts) for parts in recorded), *job_target]
    reasons = [reason for reason in (*(remove_exact(root, parts) for root, parts in everything), job_reason)
               if reason]
    for parts in recorded:
        if parts[0] == "projects":
            remove_empty_output_folders(claude_dir, parts)
    if reasons:
        return reasons[0]
    if any(locate(root, parts)[0] != "absent" for root, parts in everything):
        return "one of its paths is still there"
    return None


def mark_deleted(session, record):
    """Mark a running record deleted, keeping only the id, the state, the two stored roots, what the launcher's
    end still needs (CASCADE_KEYS) and the large outputs of chats its shell started that may still run, when it
    still names the process the delete checked. Returns None, or why the record stays as it was."""
    current = read(session)
    if not is_running(current, session) or (current.get("pid"), current.get("start")) != (record.get("pid"),
                                                                                           record.get("start")):
        return "its record changed during the delete"
    kept = {key: current[key] for key in ("id", "claude_dir", "temp_dir", *CASCADE_KEYS, "child_outputs")
            if key in current}
    files.write_json(record_path(session), dict(kept, state=DELETED))
    return None


def delete(session, claude_dir, process, child=None, stopped=False, job=None, still_applies=None):
    """Delete what a private chat left under its id, and mark its running record deleted. This and
    delete_child_outputs are the only functions that delete. claude_dir is the realpath of the Claude folder the
    caller holds, and process the (pid, start) of the chat it holds. With child, the id of a background chat the
    root's launcher ended, only that chat's own paths go, under the root's stored roots, and stopped says whether its stop worked. job is the short id
    of such a chat that was stopped but got no `claude rm`, so its job folder goes here too. still_applies, from the
    sweep, says whether its plan still holds for the record as read again under the locks. When it does not, as
    when a background chat armed on the record meanwhile, nothing is deleted and the doctor gets no line. Every
    other check that fails deletes nothing more, keeps the record and writes one doctor line with the id and the
    reason, never the chat's text. Returns whether everything is gone."""
    from . import sessions

    with files.locked(), files.locked(LOCK):
        record = read(session)
        if still_applies is not None and not still_applies(record or {}):
            return False
        if child is not None:
            reason = why_child_kept(record, session, child, claude_dir, stopped) or remove_and_look_again(
                {"claude_dir": record["claude_dir"], "temp_dir": record.get("temp_dir")}, child, job)
        else:
            reason = why_kept(record, session, claude_dir, process) or remove_and_look_again(record, session)
            if reason is None and record.get("state") == RUNNING:
                reason = mark_deleted(session, record)
    named = session if child is None else child
    if reason is not None:
        kept = "the job folder" if reason in (JOB_NOT_NAMED, JOB_NOT_PLAIN) else "the files"  # the rest went
        sessions.doctor_line(f"hub kept {kept} of private chat {named if is_safe_id(named) else '(no safe id)'}"
                             f", because {reason}.")
    return reason is None


CHILD_MAY_RUN = "its chat may still run"  # the chat goes on, so the doctor gets no line


def why_child_outputs_stay(entry, claude_dir):
    """Delete the large outputs of one child_outputs entry once its chat's process is surely gone and no other
    process has the chat open. Returns None when they are gone, or why they stay."""
    child, recorded = entry.get("id"), recorded_of(entry)
    if not surely_gone(entry.get("pid"), entry.get("start")):
        return CHILD_MAY_RUN
    reason = why_open_elsewhere({"pid": entry.get("pid")}, child, claude_dir, None)
    if reason is None and not all(is_output_shape(path, claude_dir) for path in recorded):
        reason = "a recorded path has another shape"
    if reason is not None:
        return reason
    parts = [parts_under(path, claude_dir) for path in recorded]
    reasons = [reason for reason in (remove_exact(claude_dir, each) for each in parts) if reason]
    for each in parts:
        remove_empty_output_folders(claude_dir, each)
    if reasons:
        return reasons[0]
    return "one of its paths is still there" if any(locate(claude_dir, each)[0] != "absent" for each in parts) else None


def delete_child_outputs(session, claude_dir):
    """Delete the large outputs that record_child_outputs put on the private chat's record, for each chat whose
    process is gone. A chat that may still run keeps its entry, with no line. When outputs stay, the entry stays and
    the doctor gets one line with both ids and the reason. A record that is not the chat's, is neither running nor
    deleted, or names another Claude folder is left alone. The delete of the chat itself already writes a line for
    it. Returns whether no entry is left."""
    from . import sessions

    with files.locked(), files.locked(LOCK):
        record = read(session)
        if not holds_child_outputs(record, session, claude_dir):
            return False
        entries = child_outputs_of(record)
        reasons = [why_child_outputs_stay(entry, claude_dir) for entry in entries]
        left = [entry for entry, reason in zip(entries, reasons) if reason is not None]
        if left != entries:
            kept = {key: value for key, value in record.items() if key != "child_outputs"}
            files.write_json(record_path(session), dict(kept, child_outputs=left) if left else kept)
    for entry, reason in zip(entries, reasons):
        if reason not in (None, CHILD_MAY_RUN):
            child = entry.get("id")
            sessions.doctor_line(f"hub kept the large outputs of chat {child if is_safe_id(child) else '(no safe id)'}"
                                 f" started from private chat {session}, because {reason}.")
    return not left


VARIABLE = "CLAUDE_HUB_PRIVATE_CHAT"  # the launcher puts the chat's id in claude's environment
SKIP_HISTORY = "CLAUDE_CODE_SKIP_PROMPT_HISTORY"  # Claude Code's switch: no transcript and no prompt history
START_MARK = "CLAUDE_HUB_PRIVATE_START"  # a one-time token, only in the --settings of a start hub rewrote


def reported_temp_root(session, notes_dir):
    """The temp root from CLAUDE_CODE_CHILD_NOTES_DIR, <root>/<project>/<id>/started, three levels above its
    "started", or None unless its id part is the chat's id."""
    if not is_folder_path(notes_dir):
        return None
    folder, started = os.path.split(notes_dir)
    if started != "started" or os.path.basename(folder) != session:
        return None
    return os.path.realpath(os.path.dirname(os.path.dirname(folder)))


def launched_by(info, record):
    """Whether the chat process's parent is the launcher that wrote the starting record."""
    from . import sessions

    parent = info.get("ppid") if isinstance(info, dict) else None
    if not isinstance(parent, int) or parent != record.get("launcher_pid"):
        return False
    return (sessions.process_info(parent) or {}).get("start") == record.get("launcher_start") is not None


def arm(hook_input, environment):
    """Mark the launcher's starting record running at the chat's first SessionStart. It must be a startup of the
    id in the launcher's variable, not in an agent, from a claude whose parent is that launcher. A startup of
    another id is a background chat the private chat may have started (arm_child). Returns whether it armed."""
    from . import sessions

    session = hook_input.get("session_id")
    if hook_input.get("source") == "clear" and not hook_input.get("agent_id") and record_path(session) is not None:
        return arm_cleared(hook_input, environment)
    if hook_input.get("source") != "startup" or hook_input.get("agent_id") or record_path(session) is None:
        return False
    if environment.get(VARIABLE) != session:
        return arm_child(hook_input, environment)
    with files.locked(), files.locked(LOCK):
        record = read(session)
        if not isinstance(record, dict) or record.get("id") != session or record.get("state") != STARTING:
            return False
        pid, info = sessions.chat_process()
        if pid is None or not launched_by(info, record):
            return False
        temp_dir = reported_temp_root(session, environment.get("CLAUDE_CODE_CHILD_NOTES_DIR")) \
            or record.get("temp_dir")
        files.write_json(record_path(session), dict(record, state=RUNNING, pid=pid, start=info["start"],
                                                    temp_dir=temp_dir, **worktree_of(hook_input.get("cwd"), pid)))
        return True


def child_entry(session, job_dir, cwd):
    """What a root's record keeps of a background chat: its id, the short id `claude stop` and `claude rm` take,
    which is the name of its job folder, its folder, and the worktree Claude Code made for it, if any. Claude Code
    locks that worktree with the pid of the background chat's own process, which is the hook's chat process."""
    from . import sessions

    short = os.path.basename(os.path.normpath(job_dir))
    return {"id": session, "short": short if is_plain_name(short) else session[:8], "cwd": cwd,
            **worktree_of(cwd, sessions.chat_process()[0])}


# Chats a root lists that are not background jobs: a foreground `claude -p` run and the chat /clear made. They have
# no short id, so they get no `claude stop` and no `claude rm`, and only their own files go at the end.
FOREGROUND, CLEARED = "foreground", "cleared"


def is_background(child):
    return child.get("kind") not in (FOREGROUND, CLEARED)


def arm_cleared(hook_input, environment):
    """List the chat /clear made in a private chat on the root's deleted record, at its SessionStart, when the chat
    is the launcher's own child (is_cleared_chat). It is private then while the launcher runs, and the launcher's
    end deletes its files. Returns whether it is listed."""
    session, root = hook_input.get("session_id"), environment.get(VARIABLE)
    if not is_cleared_chat(session, environment):
        return False
    cwd = hook_input.get("cwd") if isinstance(hook_input.get("cwd"), str) else os.getcwd()
    with files.locked(), files.locked(LOCK):
        record = read(root)
        if not keeps_children_private(record, root):
            return False
        if not lists_child(record, session):
            files.write_json(record_path(root), dict(
                record, children=[*children_of(record), {"id": session, "kind": CLEARED, "cwd": cwd}]))
        return True


def start_tokens_of(record):
    tokens = record.get("start_tokens") if isinstance(record, dict) else None
    return [token for token in tokens if isinstance(token, str)] if isinstance(tokens, list) else []


def new_start_token(root):
    """A one-time token for one start hub rewrote. It goes on the root's record while the root keeps its background
    chats private, so the chat that start makes can arm once (arm_child)."""
    import secrets

    token = secrets.token_hex(16)
    with files.locked(), files.locked(LOCK):
        record = read(root)
        if keeps_children_private(record, root):
            files.write_json(record_path(root), dict(record, start_tokens=[*start_tokens_of(record), token]))
    return token


def arm_child(hook_input, environment):
    """Add a background chat or a foreground -p run to the running record of the root in its variable, at its
    first SessionStart. Only a background job has CLAUDE_JOB_DIR, so a chat without it is listed as a -p run. Only a
    start hub rewrote has a token in START_MARK that is still on the root's record. The first chat that shows it
    takes it off. So a chat that only inherits the variables or a used token, from a private chat's shell or from a
    daemon such a shell started, stays a normal chat, and so does one whose root no longer keeps its background
    chats private. Returns whether it added the chat."""
    session, root, job_dir = hook_input.get("session_id"), environment.get(VARIABLE), environment.get("CLAUDE_JOB_DIR")
    token = environment.get(START_MARK)
    if not is_safe_id(root) or not isinstance(token, str):
        return False
    is_job = isinstance(job_dir, str) and bool(job_dir.strip())
    cwd = hook_input.get("cwd") if isinstance(hook_input.get("cwd"), str) else os.getcwd()
    with files.locked(), files.locked(LOCK):
        record = read(root)
        if not keeps_children_private(record, root):
            return False
        if lists_child(record, session):
            return True
        if token not in start_tokens_of(record):
            return False
        entry = child_entry(session, job_dir, cwd) if is_job else {"id": session, "kind": FOREGROUND, "cwd": cwd}
        files.write_json(record_path(root), dict(
            record, children=[*children_of(record), entry],
            start_tokens=[unused for unused in start_tokens_of(record) if unused != token]))
        return True


# The worktree a chat ran in, and its background chats, at the launcher's end

# The launcher's pid and start stay on a record /clear deleted, so its background chats stay private until it ends.
CASCADE_KEYS = ("children", "start_tokens", "worktree", "branch", "repo", "launcher_pid", "launcher_start")
WORKTREE_KEPT = ("hub kept the worktree {worktree} (branch {branch}) because it holds work that is not committed or "
                 "not pushed, or a file such as a .env that git ignores. The private chat's text was not saved. The "
                 "files in that folder are your own code and stay.")
STOP_FAILED_KEPT = ("hub kept the worktree {worktree} (branch {branch}) locked, because the background chat in it "
                    "could not be stopped and may still use it. The files in that folder are your own code and stay.")
STOP_FAILED_IN_KEPT = ("hub kept the worktree {worktree} (branch {branch}) as it is, because the background chat "
                       "{short} in it could not be stopped and may still use it. The files in that folder are your own "
                       "code and stay.")
MOVED_KEPT = ("hub did not remove the worktree {worktree}, because it is gone or no longer on its branch {branch} in "
              "that place, so hub could not check it for work. Any files left in that folder are your own code and "
              "stay.")
MOVED = "its worktree is no longer on its branch in that place"
CHILD_KEPT = "hub did not fully end the background chat {short}, because {reason}."
ENDED_KEPT = ("hub ended the background chat {short} and deleted its files, and kept the worktree it used, because "
              "{reason}. The files in that worktree are your own code and stay.")
NOT_STOPPED = "it could not be stopped"
RM_FAILED = "claude rm failed"
REMOVED = "hub removed the worktree {worktree} (branch {branch}), because it held no work of its own."
REMOVED_WITH = (REMOVED + " These folders in it went too, since git ignores them and a build makes them again: "
                "{folders}.")
REMOVE_FAILED = "hub could not remove the worktree {worktree} (branch {branch}).{said} The branch and its commits stay."


def git_run(folder, *words):
    """The finished git step in a folder, or None when git could not run."""
    import subprocess

    try:
        return subprocess.run(["git", "-C", folder, *words], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None


def git(folder, *words):
    """git's output in a folder, or None when it fails."""
    done = git_run(folder, *words)
    return done.stdout if done is not None and done.returncode == 0 else None


def git_said(done):
    """git's own reason for a step that failed, on one line, as " git said: <reason>." or "" when it gave none."""
    reason = " ".join((done.stderr or "").split()).rstrip(".") if done is not None else ""
    return f" git said: {reason}." if reason else ""


def lock_reason(repo, worktree):
    """The lock reason of a worktree, "" when it is locked with no reason, or None when it is not locked or git
    cannot list it."""
    listing = git(repo, "worktree", "list", "--porcelain")
    blocks = [block.splitlines() for block in (listing or "").split("\n\n") if block.strip()]
    found = [block for block in blocks if os.path.realpath(block[0].partition(" ")[2]) == worktree]
    if listing is None or not found:
        return None
    return next((line.partition(" ")[2] for line in found[0] if line.split(" ")[0] == "locked"), None)


def worktree_shape(folder):
    """{worktree, branch, repo} when the folder is the top of a linked worktree at <repo>/.claude/worktrees/<name>
    on the branch worktree-<name>, the shape `claude --worktree <name>` makes. {} for every other folder."""
    if not isinstance(folder, str) or not os.path.isabs(folder) or not os.path.isdir(folder):
        return {}
    top, common = git(folder, "rev-parse", "--show-toplevel"), git(folder, "rev-parse", "--path-format=absolute",
                                                                     "--git-common-dir")
    branch = git(folder, "symbolic-ref", "--short", "HEAD")
    if None in (top, common, branch):
        return {}
    worktree, repo = os.path.realpath(top.strip()), os.path.dirname(os.path.realpath(common.strip()))
    name = os.path.basename(worktree)
    if not is_plain_name(name) or worktree != os.path.join(repo, ".claude", "worktrees", name) \
            or worktree != os.path.realpath(folder) or branch.strip() != f"worktree-{name}":
        return {}
    return {"worktree": worktree, "branch": branch.strip(), "repo": repo}


def worktree_of(folder, pid):
    """The worktree Claude Code made for the chat that starts in this folder: the shape of worktree_shape, locked
    as Claude Code locks it, by a claude session of that name and the pid of the chat's own process. {} for every
    other folder, so a worktree sam made, or one another chat made and may still use, is never recorded."""
    shape = worktree_shape(folder)
    name = os.path.basename(shape.get("worktree", ""))
    reason = lock_reason(shape["repo"], shape["worktree"]) if shape and isinstance(pid, int) else None
    locked_by = re.match(rf"claude session {re.escape(name)} \(pid (\d+)\b", reason or "")
    return shape if locked_by and int(locked_by.group(1)) == pid else {}


# Folders a build or an install makes again, so a git-ignored file inside one is not work of sam's own.
REBUILDABLE_FOLDERS = frozenset(("node_modules", ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache",
                                 ".ruff_cache", ".cache", ".next", "dist", "build", "target", "coverage"))


def is_rebuildable(ignored_path):
    """Whether a path git ignores is a wholly ignored folder whose own name is one a build makes again. A file, even
    one inside such a folder that git tracks (build/.env), and a folder of another name count as work."""
    return ignored_path.endswith("/") and ignored_path.rstrip("/").split("/")[-1] in REBUILDABLE_FOLDERS


def ignored_paths(status):
    """The git-ignored paths of `git status --porcelain -z --ignored=matching` output. Matching mode names each path
    an ignore rule matches, so a folder that holds only ignored files is not named in their place."""
    return [entry[3:] for entry in status.split("\0") if entry.startswith("!! ")]


def unrebuildable_ignored(status):
    """The git-ignored paths that no build makes again, such as a .env or a local config."""
    return [path for path in ignored_paths(status) if not is_rebuildable(path)]


def build_folders(worktree):
    """The git-ignored folders in a worktree that a build makes again, which a remove with no force flag takes with
    it. [] when git cannot tell."""
    status = git(worktree, "status", "--porcelain", "-z", "--ignored=matching", "--untracked-files=normal")
    return [path for path in ignored_paths(status or "") if is_rebuildable(path)]


def removed_line(entry, folders):
    """The line for sam that hub removed a worktree, naming each ignored build folder that went with it."""
    template = REMOVED_WITH if folders else REMOVED
    return template.format(worktree=entry["worktree"], branch=entry["branch"], folders=", ".join(folders))


def holds_own_work(entry):
    """Whether the worktree holds work no other place keeps: a change or new file, a git-ignored file that no build
    makes again, or a commit of its branch that no other branch and no remote holds. A git step that fails counts as
    work."""
    status = git(entry["worktree"], "status", "--porcelain", "--untracked-files=all")
    ignored = git(entry["worktree"], "status", "--porcelain", "-z", "--ignored=matching", "--untracked-files=normal")
    unique = git(entry["repo"], "log", "--format=%H", entry["branch"], "--not", f"--exclude={entry['branch']}",
                 "--branches", "--remotes")
    return None in (status, ignored, unique) or bool(status.strip()) or bool(unrebuildable_ignored(ignored)) \
        or bool(unique.strip())


def end_worktree(entry):
    """Check a recorded worktree that still has its recorded shape for work of its own. When it holds none, unlock
    it and remove it and its branch, with no force flag. One with work keeps its lock, and so does one whose remove
    fails, which hub locks again as it was, with its old reason or with none. When git cannot list the worktrees,
    hub does not know the lock, so it does not unlock, and a locked one stays as it was. A recorded worktree that
    lost that shape, such as after `git switch` in it, cannot be checked for work, so it stays as it is. Returns the
    line for sam: why it stays, or that hub removed it, with the ignored build folders that went with it."""
    recorded = {key: entry.get(key) for key in ("worktree", "branch", "repo")}
    if not isinstance(recorded["worktree"], str):
        return None
    if worktree_shape(recorded["worktree"]) != recorded:
        return MOVED_KEPT.format(**recorded)
    if holds_own_work(recorded):
        return WORKTREE_KEPT.format(**recorded)
    folders, lock = build_folders(recorded["worktree"]), lock_reason(recorded["repo"], recorded["worktree"])
    if lock is not None:  # None is also git failing to list, so hub unlocks only a lock it saw
        git(recorded["repo"], "worktree", "unlock", recorded["worktree"])
    removed = git_run(recorded["repo"], "worktree", "remove", recorded["worktree"])
    if removed is None or removed.returncode != 0:
        if lock is not None:
            git(recorded["repo"], "worktree", "lock", *(("--reason", lock) if lock else ()), recorded["worktree"])
        return REMOVE_FAILED.format(**recorded, said=git_said(removed))
    git(recorded["repo"], "branch", "-d", recorded["branch"])
    return removed_line(recorded, folders)


def kept_after_failed_stop(child, claude_dir):
    """The line for sam when a background chat that could not be stopped ran in a worktree that still has its
    recorded shape, else one line for each linked worktree its folder sits in or its job state names. The worktree
    stays as it is, lock and all."""
    recorded = {key: child.get(key) for key in ("worktree", "branch", "repo")}
    if isinstance(recorded["worktree"], str) and worktree_shape(recorded["worktree"]) == recorded:
        return [STOP_FAILED_KEPT.format(**recorded)]
    found = [linked_worktree(child.get("cwd")) or {}, job_worktree(claude_dir, child) or {}]
    return [STOP_FAILED_IN_KEPT.format(short=child.get("short"), **entry)
            for entry in {entry["worktree"]: entry for entry in found if entry}.values()]


def held_worktrees(child, claude_dir):
    """The worktrees a background chat that could not be stopped may still use: the one hub recorded, the linked
    worktree its folder sits in and the one its job state names, which may be one it entered later. Returns those hub
    can tell, and whether it could tell them all. It cannot when the folder is gone or the job state cannot be
    read."""
    found = [linked_worktree(child.get("cwd")), job_worktree(claude_dir, child)]
    return {child.get("worktree"), *((entry or {}).get("worktree") for entry in found)} - {None}, None not in found


def run_claude(*words):
    """Whether `claude <words>` exited 0. Plain words, no force flag."""
    import subprocess

    try:
        return subprocess.run(["claude", *words], stdin=subprocess.DEVNULL, capture_output=True,
                              timeout=120).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def stop_child(child):
    """`claude stop <short>`. Returns whether the stop worked. A -p run or the chat /clear made is no background job,
    so it gets no stop, and the delete's check that no process has it open stays."""
    if not is_background(child):
        return True
    short = child.get("short")
    return is_plain_name(short) and not short.startswith("-") and run_claude("stop", short)


UNKNOWN_WORKTREE = "hub could not tell which worktree it used"
HELD_UNKNOWN = "hub could not tell which worktree a background chat that could not be stopped still uses"
HELD_UNKNOWN_KEPT = ("hub kept the worktree {worktree} (branch {branch}) as it is, because " + HELD_UNKNOWN +
                     ". The files in that folder are your own code and stay.")
ROOT_KEPT = ("hub kept the worktree {worktree} (branch {branch}) as it is, and did not delete private chat {id} "
             "either, because {reason}. The files in that folder are your own code and stay.")


def in_git_folder(folder):
    """Whether the folder or a folder above it holds a .git."""
    parent = os.path.dirname(folder)
    return os.path.lexists(os.path.join(folder, ".git")) or (parent != folder and in_git_folder(parent))


def linked_worktree(folder):
    """{worktree, branch, repo} of the linked worktree the folder sits in, at any depth, whoever made it. {} when it
    sits in none, as in a repo's main folder or outside a repo. None when that cannot be told: the folder is gone, a
    git step fails, or the worktree is on no branch."""
    if not isinstance(folder, str) or not os.path.isabs(folder) or not os.path.isdir(folder):
        return None
    if not in_git_folder(os.path.realpath(folder)):
        return {}
    paths = git(folder, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-dir", "--git-common-dir")
    branch = git(folder, "symbolic-ref", "--short", "HEAD")
    lines = (paths or "").splitlines()
    if len(lines) != 3:
        return None
    top, git_dir, common = (os.path.realpath(line) for line in lines)
    if git_dir == common:
        return {}
    return {"worktree": top, "branch": branch.strip(), "repo": os.path.dirname(common)} if branch else None


def job_worktree(claude_dir, child):
    """The linked worktree a background chat's job state names in worktreePath, the one `claude rm` removes with the
    branch named in worktreeBranch (lab, Claude Code 2.1.357). It may also name one the chat entered after its
    start. {} when it names none. None when the state cannot be read, or when what it names is not still that
    worktree on that branch: a folder that is gone, one that is no linked worktree, such as a main checkout, or one
    now on another branch. rm would then take a branch hub has not checked."""
    import json

    short = child.get("short")
    if not isinstance(claude_dir, str) or not is_plain_name(short):
        return None
    try:
        with open(os.path.join(claude_dir, "jobs", short, "state.json")) as handle:
            state = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(state, dict):
        return None
    path = state.get("worktreePath")
    if path is None:
        return {}
    if not isinstance(path, str) or not os.path.isabs(path) or not os.path.lexists(path):
        return None
    found = linked_worktree(path)
    named = found and found["worktree"] == os.path.realpath(path) and found["branch"] == state.get("worktreeBranch")
    return found if named else None


def why_not_removed(child, stopped, held, claude_dir):
    """Why `claude rm` must not run for a background chat, or None. held is the worktrees of the chats that could
    not be stopped, or None when hub cannot tell them, and then rm runs only for a chat that used no worktree.
    Every worktree the chat may have used is checked before rm, so rm never takes work: the one hub recorded, the
    one its folder sits in and the one its job state names. One that lost its recorded shape, or one hub cannot
    tell, cannot be checked, so rm never runs for it."""
    recorded = {key: child.get(key) for key in ("worktree", "branch", "repo")}
    has_shape = isinstance(recorded["worktree"], str) and worktree_shape(recorded["worktree"]) == recorded
    if not stopped:
        return NOT_STOPPED
    if isinstance(recorded["worktree"], str) and not has_shape:
        return MOVED
    found = [recorded if has_shape else {}, *((linked_worktree(child.get("cwd")), job_worktree(claude_dir, child))
                                               if is_background(child) else ())]
    if None in found:
        return UNKNOWN_WORKTREE
    worktrees = list({entry["worktree"]: entry for entry in found if entry}.values())
    if held is None and worktrees:
        return HELD_UNKNOWN
    if any(entry["worktree"] in (held or ()) for entry in worktrees):
        return "a background chat that could not be stopped still uses its worktree"
    if any(holds_own_work(entry) for entry in worktrees):
        return "its worktree holds work that is not committed or not pushed, or a file such as a .env that git ignores"
    return None


def end_cascade(record, root_kept):
    """Stop every background chat the record lists. Then `claude rm` each one that may go, and then end each
    worktree once, the chat's own too, unless a chat that could not be stopped or could not be removed still has
    it. When hub cannot tell every worktree a chat that could not be stopped may use, no worktree is removed in this
    run, and sam gets a line for each. The chat's own worktree also stays, with a line, while root_kept() gives the
    reason the chat's own delete will keep it, such as the chat still being open in another process. Returns each
    background chat with why it was kept or None, and the lines for sam, with one for each worktree that went, by
    hub's own remove or by `claude rm`."""
    children = children_of(record)
    claude_dir = record.get("claude_dir")
    stopped = [stop_child(child) for child in children]
    holds = [held_worktrees(child, claude_dir) for child, done in zip(children, stopped) if not done]
    held = {path for paths, _ in holds for path in paths}
    told = all(known for _, known in holds)
    reasons = [why_not_removed(child, done, held if told else None, claude_dir)
               for child, done in zip(children, stopped)]
    # rm takes the worktree the job state names, with its ignored build folders, so hub reads them first.
    named = [job_worktree(claude_dir, child) if reason is None and is_background(child) else None
             for child, reason in zip(children, reasons)]
    before_rm = [(entry, build_folders(entry["worktree"])) for entry in named if entry]
    reasons = [reason if reason is not None or not is_background(child) or run_claude("rm", child.get("short"))
               else RM_FAILED for child, reason in zip(children, reasons)]
    taken = {entry["worktree"]: removed_line(entry, folders) for entry, folders in before_rm
             if not os.path.lexists(entry["worktree"])}
    skipped = held | set(taken) | {child.get("worktree") for child, reason in zip(children, reasons)
                                   if reason == RM_FAILED}
    own = record.get("worktree")
    own_kept = root_kept() if isinstance(own, str) and own not in skipped else None
    entries = [*children, record]
    worktrees = [path for path in dict.fromkeys(entry.get("worktree") for entry in entries)
                 if isinstance(path, str) and path not in skipped and not (own_kept and path == own)]
    failed_stop = [line for child, done in zip(children, stopped) if not done
                   for line in kept_after_failed_stop(child, claude_dir)]
    open_kept = [ROOT_KEPT.format(worktree=own, branch=record.get("branch"), id=record.get("id"), reason=own_kept)
                 ] if own_kept else []
    recorded = [next(entry for entry in entries if entry.get("worktree") == path) for path in worktrees]
    ended = [end_worktree(entry) if told else HELD_UNKNOWN_KEPT.format(worktree=entry["worktree"],
                                                                       branch=entry.get("branch"))
             for entry in recorded]
    return list(zip(children, reasons)), [line for line in (*failed_stop, *open_kept, *taken.values(), *ended) if line]


def drop_cascade_keys(session, files_gone, kept_children):
    """Take what the cascade needed off a deleted record, once the cascade ran. The background chats hub kept stay
    listed. When the delete took every file, the outputs background chats recorded after /clear go off the record
    too."""
    dropped = (*CASCADE_KEYS, *(("recorded",) if files_gone else ()))
    with files.locked(), files.locked(LOCK):
        record = read(session)
        if isinstance(record, dict) and record.get("id") == session and record.get("state") == DELETED:
            kept = {key: value for key, value in record.items() if key not in dropped}
            files.write_json(record_path(session), dict(kept, children=kept_children) if kept_children else kept)


def end_of_launch(session, claude_dir, process):
    """What the launcher does once its claude exited: a record that never armed is dropped and nothing deleted. For
    a running or deleted one, every background chat it lists is stopped and removed and the worktrees end
    (end_cascade). Then each of them and the chat itself go through the checked delete. A chat that was stopped but
    got no `claude rm` for its worktree loses its job folder there too, and sam gets a line that the worktree stays.
    A background chat hub kept stays listed on the record, with one line for sam. Returns the state the record had
    and the lines for sam."""
    record = read(session)
    state = record.get("state") if isinstance(record, dict) and record.get("id") == session else None
    lines = []
    if state == STARTING:
        drop_record(session, lambda current: current.get("state") == STARTING)
    elif state in (RUNNING, DELETED):
        ended, lines = end_cascade(record, lambda: why_kept(read(session), session, claude_dir, process))
        gone = [delete(session, claude_dir, None, child=child.get("id"), stopped=reason != NOT_STOPPED,
                       job=child.get("short") if kept_its_worktree(child, reason) else None) for child, reason in ended]
        kept = [(child, reason or "hub could not delete all of its files") for (child, reason), done in zip(ended, gone)
                if not done or reason in (NOT_STOPPED, RM_FAILED)]
        drop_cascade_keys(session, delete(session, claude_dir, process), [child for child, _ in kept])
        delete_child_outputs(session, claude_dir)
        lines = [*lines,
                 *(ENDED_KEPT.format(short=child.get("short"), reason=reason) for (child, reason), done
                   in zip(ended, gone) if done and kept_its_worktree(child, reason)),
                 *(CHILD_KEPT.format(short=child.get("short"), reason=reason) for child, reason in kept
                   if is_background(child))]  # the delete's doctor line names the others
    return state, lines


def drop_record(session, still_applies):
    """Remove the chat's record, when still_applies holds for the record as read again under the locks."""
    with files.locked(), files.locked(LOCK):
        if still_applies(read(session) or {}):
            os.unlink(record_path(session))


def kept_its_worktree(child, reason):
    """Whether a background chat was stopped but got no `claude rm` because of the worktree it used. Its job folder
    then goes with its own files, and the worktree stays."""
    return is_background(child) and reason not in (None, NOT_STOPPED, RM_FAILED)


def is_cleared_chat(session, environment):
    """Whether this normal chat is the one /clear made in a private chat whose launcher still runs: the root in its
    variable is deleted, and the chat's process is that launcher's child. Its background chats are private too."""
    from . import sessions

    root = environment.get(VARIABLE)
    if root == session or not is_safe_id(root):
        return False
    record = read(root)
    if not (isinstance(record, dict) and record.get("id") == root and record.get("state") == DELETED):
        return False
    _, info = sessions.chat_process()
    return launched_by(info, record)


def filled(text, record):
    """A text with the record's id and stored roots in place of {id}, {claude_dir} and {temp_dir}."""
    values = {"{id}": record["id"], "{claude_dir}": str(record.get("claude_dir") or ""),
              "{temp_dir}": str(record.get("temp_dir") or "")}
    for placeholder, value in values.items():
        text = text.replace(placeholder, value)
    return text


def uninstall_lines():
    """For uninstall: one line for each record not marked deleted, then its recorded files, one per line."""
    line = (files.read_text(os.path.join(files.PARTS_DIR, "core", "text", "private_chat_uninstall.md")) or "").strip()
    kept = [record for record in read_all() if record.get("state") != DELETED]
    return [text for record in kept for text in (filled(line, record), *(f"  {path}" for path in recorded_of(record)))]


def launcher_runs(record):
    """Whether the launcher that wrote a starting record still runs, by its pid and its start time."""
    from . import sessions

    pid, start = record.get("launcher_pid"), record.get("launcher_start")
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0 or not isinstance(start, str):
        return False
    return (sessions.process_info(pid) or {}).get("start") == start


def never_armed_lines():
    """For the doctor: one line for each starting record whose launcher is gone, so it never became private, and one
    for each running record whose launcher and chat are both gone, as after a kill -9 of both or an end whose last
    delete failed. The record cannot tell which, so the line does not say what was done. One more for each deleted
    record whose launcher is gone while it still lists chats, such as the chat /clear made, whose files the sweep
    leaves (sweep_action)."""
    records = [record for record in read_all() if not launcher_runs(record)]
    stuck = [record for record in records if record.get("state") == STARTING]
    orphaned = [record for record in records
                if record.get("state") == RUNNING and surely_gone(record.get("pid"), record.get("start"))]
    left = [record for record in records if record.get("state") == DELETED and record.get("children")]
    left_line = (files.read_text(os.path.join(files.PARTS_DIR, "core", "text", "private_chat_cleared_left.md"))
                 or "").strip()
    return [*(f"private chat {record['id']} never became private, so hub deleted none of its files. Its record "
              f"{record_path(record['id'])} still says \"starting\", and you can delete it by hand."
              for record in stuck),
            *(f"private chat {record['id']} still says \"running\" in {record_path(record['id'])}, but its launcher "
              "and the chat are gone, so hub did not finish ending it. Some of its files and the background chats "
              "listed there may still be left."
              for record in orphaned),
            *(left_line.replace("{id}", record["id"]).replace("{record}", record_path(record["id"]))
              for record in left)]


DROP, DELETE, FORGET = "drop", "delete", "forget"


def sweep_action(record):
    """What the sweep at a chat start does with another chat's record: drop a starting record whose launcher is
    surely gone, delete a running one whose chat is surely gone, forget a deleted one that nothing needs any more,
    such as large outputs of chats started from its shell, or None to leave it."""
    state = record.get("state")
    if state == STARTING:
        return DROP if surely_gone(record.get("launcher_pid"), record.get("launcher_start")) else None
    if state == RUNNING:
        # A crashed chat with background chats or a worktree is left to its launcher's end (end_cascade). A plain
        # delete would leave its background chats no longer private, and that end has no lock here, so two chats
        # that start at once could run it twice. Its files stay, and the doctor names it (never_armed_lines).
        if record.get("children") or record.get("worktree"):
            return None
        return DELETE if surely_gone(record.get("pid"), record.get("start")) else None
    if state == DELETED:
        # After /clear the launcher still runs, and its delete after the chat exits needs the record. The large
        # outputs of a chat started from its shell need it too, until that chat has ended (delete_child_outputs).
        # When the launcher is gone too, the files of the chats it lists stay, and the doctor names it
        # (never_armed_lines).
        needed = record.get("children") or record.get("recorded") or record.get("child_outputs") \
            or launcher_runs(record)
        return None if needed else FORGET
    return None


def sweep(caller_session):
    """At every chat start, private or not, end what crashed private chats in this Claude folder left. Each record
    gets at most one action per sweep, so a crashed chat is deleted at one start and its record forgotten at a later
    one. A record that is not dropped or forgotten also loses the large outputs of each chat started from its shell
    that has ended (delete_child_outputs). The caller's own record is never touched. The listing is read only for a
    record that may be deleted or forgotten, or for such a chat. When it fails, the files stay and the doctor gets a
    line."""
    from . import links

    claude_dir = os.path.realpath(links.claude_dir())
    planned = [(record, sweep_action(record)) for record in read_all()
               if record["id"] != caller_session and record.get("claude_dir") == claude_dir]
    def still_planned(action):
        return lambda current: current.get("claude_dir") == claude_dir and sweep_action(current) == action

    for record, action in planned:
        session = record["id"]
        if action == DELETE:
            delete(session, claude_dir, (record.get("pid"), record.get("start")), still_applies=still_planned(action))
        elif action == DROP or (action == FORGET and why_open_elsewhere({}, session, claude_dir, None) is None):
            drop_record(session, still_planned(action))
        if action not in (DROP, FORGET) and record.get("child_outputs"):
            delete_child_outputs(session, claude_dir)


def leaves_end_to_launcher(record, reason):
    """Whether a chat's SessionEnd leaves its delete to its launcher, which still runs: the chat has background
    chats or a worktree, and the launcher ends those first (end_cascade). A /clear deletes at once, since the
    launcher's end still sees the deleted record's children. A launcher that is a zombie has exited, so the chat's own
    end takes over, as for a launcher that is gone."""
    from . import sessions

    return reason != "clear" and is_running(record, record.get("id")) \
        and bool(children_of(record) or record.get("worktree")) and launcher_runs(record) \
        and not sessions.is_zombie(record.get("launcher_pid"))


def delete_at_session_end(session, reason=None):
    """The delete at the chat's own SessionEnd, with its own chat process and its Claude folder. A background chat
    has no record of its own, and its root's launcher ends it, so its SessionEnd deletes nothing and notes nothing.
    Nor does the end of a chat whose launcher ends its background chats first (leaves_end_to_launcher). When that
    launcher is gone, the chat's own end starts the launcher's end in a process of its own and returns
    (start_end_after_exit)."""
    from . import links, sessions

    own = read(session)
    is_own = isinstance(own, dict) and own.get("id") == session
    if (not is_own and owning_record(session) is not None) or (is_own and leaves_end_to_launcher(own, reason)):
        return False
    pid, info = sessions.chat_process()
    claude_dir, process = os.path.realpath(links.claude_dir()), (pid, info["start"]) if info else None
    if is_own and reason != "clear" and is_running(own, session) and (children_of(own) or own.get("worktree")):
        return start_end_after_exit(session, claude_dir, process)
    return delete(session, claude_dir, process)


# Code for a python3 -I -c that runs end_after_exit with the words after it: hub's lib folder, then its arguments.
END_AFTER_EXIT = "import sys; sys.path.insert(0, sys.argv[1]); from hub import private_chats; " \
                 "private_chats.end_after_exit(*sys.argv[2:])"
EXIT_POLL = 2  # seconds between two looks at the chat's process while the end waits for it to go


def start_end_after_exit(session, claude_dir, process):
    """Start end_after_exit in a process of its own session, with no tie to the hook, and return at once. Each
    claude stop and claude rm may take longer than the SessionEnd hook's 15 s, and Claude Code kills a hook at its
    timeout. When that process cannot start, the end runs here, as far as the hook's time allows. Returns whether it
    started."""
    import subprocess

    from . import sessions

    pid, start = process if process else (0, "")
    lib = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        subprocess.Popen([sys.executable, "-I", "-c", END_AFTER_EXIT, lib, session, claude_dir, str(pid), start],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, close_fds=True)
    except OSError:
        for line in to_act_on(end_of_launch(session, claude_dir, process)[1]):
            sessions.doctor_line(line)
        return False
    return True


def to_act_on(lines):
    """The end's lines that sam must act on, for the doctor log when the launcher is gone. A line saying hub removed
    a worktree names its path and branch and asks nothing of sam, so it goes only to the launcher's terminal. That
    way a private chat leaves no lasting trace of it."""
    removed = REMOVED.partition("{")[0]
    return [line for line in lines if not line.startswith(removed)]


def recorded_process(session):
    """(pid, start) that the chat's running record names, or None."""
    record = read(session) if is_safe_id(session) else None
    if not isinstance(record, dict) or record.get("id") != session or record.get("state") != RUNNING:
        return None
    pid, start = record.get("pid"), record.get("start")
    known = isinstance(pid, int) and not isinstance(pid, bool) and pid > 0 and isinstance(start, str) and start
    return (pid, start) if known else None


def why_wait_cannot_end(pid):
    """Why hub cannot see the process go, however long it waits, or None: it belongs to another user, so hub cannot
    look at it."""
    try:
        os.kill(pid, 0)
    except PermissionError:
        return "it belongs to another user"
    except (OSError, OverflowError):
        pass
    return None


def end_after_exit(session, claude_dir, pid, start):
    """The launcher's end for a chat whose launcher is gone, run after the chat's SessionEnd hook returned. Like the
    launcher, it waits for the chat's process to go, however long that takes, looking every EXIT_POLL seconds. Then
    it runs end_of_launch and writes each line sam must act on to the doctor log (to_act_on). With no process from
    the hook it waits for the one the chat's running record names. With none known, or for a process it cannot see
    go, it writes one doctor line and ends nothing."""
    import time

    from . import sessions

    named = session if is_safe_id(session) else "(no safe id)"
    given = (int(pid), start) if pid.isdigit() and int(pid) > 0 and start else None
    process = given or recorded_process(session)
    if process is None:
        sessions.doctor_line(f"private chat {named} ended, but hub could not tell its process, so hub stopped none "
                             "of its background chats and deleted none of its files.")
        return
    while not surely_gone(*process):
        reason = why_wait_cannot_end(process[0])
        if reason:
            sessions.doctor_line(f"private chat {named} ended, but hub cannot wait for its process {process[0]} to "
                                 f"go, because {reason}, so hub stopped none of its background chats and deleted "
                                 "none of its files.")
            return
        time.sleep(EXIT_POLL)
    try:
        _, lines = end_of_launch(session, claude_dir, process)
    except Exception as error:  # no hook is left to log it, so the doctor log names it
        lines = [f"hub could not finish the end of private chat {session if is_safe_id(session) else '(no safe id)'}"
                 f" ({type(error).__name__})."]
    for line in to_act_on(lines):
        sessions.doctor_line(line)
