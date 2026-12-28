"""The daily prune of the task list: done tasks older than seven days go, in small batches, after one copy.

Each scenario writes task files the way the hooks write them, into a fresh HOME, and runs the real `tasks`
command or the real dispatcher. Nothing is mocked.
"""
import fcntl
import json
import os
import subprocess
import sys
import tarfile
import time

from steps import and_, given, then, when
from test_task_list import NOON, PART, listed, payload, send, store, task_files, tasks_on  # noqa: F401

DAY = 86400
COPY = "tasks-before-first-prune.tar.gz"
STATE = "prune.json"
BATCH = 200


def tasks_folder(home):
    return os.path.join(store(home), "tasks")


def a_done_task(home):
    """A done agent as the hooks write it, to copy with other ids and times."""
    send(home, payload(home, "PostToolUse.Agent.foreground.json"))
    return next(task for task in listed(home) if task["state"] == "done")


def write_tasks(home, template, prefix, count, **changes):
    names = []
    for number in range(count):
        task_id = f"{prefix}{number:05d}"
        task = dict(template, id=task_id, source=dict(template["source"], key=task_id), **changes)
        with open(os.path.join(tasks_folder(home), f"{task_id}.json"), "w", encoding="utf-8") as handle:
            json.dump(task, handle)
        names.append(f"{task_id}.json")
    return names


def prune_state(home):
    path = os.path.join(store(home), STATE)
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def prune(home, check=True):
    return home.step("tasks", "prune", check=check)


def copied_names(home):
    with tarfile.open(os.path.join(store(home), COPY), "r:gz") as archive:
        return sorted(member.name for member in archive if member.isfile())


def a_store_with_every_kind(home):
    """Old and recent done tasks, an open task older than seven days and a recent open one. Returns the names."""
    done = a_done_task(home)
    now = NOON + 30 * DAY
    home.env["HUB_NOW"] = str(now)
    return {
        "old": write_tasks(home, done, "old", 30, ended=now - 8 * DAY, started=now - 8 * DAY - 60),
        "unended": write_tasks(home, done, "unended", 2, ended=None),
        "recent": write_tasks(home, done, "recent", 20, ended=now - 6 * DAY, started=now - 6 * DAY - 60),
        "open_old": write_tasks(home, done, "openold", 3, state="running", outcome=None, ended=None,
                                started=now - 20 * DAY),
        "waiting": write_tasks(home, done, "waiting", 2, state="waiting_on_you", outcome=None, ended=None,
                               started=now - 9 * DAY, kind="question"),
        "first": [f"{done['id']}.json"],  # done 30 days before now, so it is old too
    }


def test_the_first_prune_copies_every_task_file_then_drops_only_done_tasks_older_than_seven_days(tasks_on):
    home = tasks_on
    with given("a task list with done tasks from 8 and 6 days ago, done tasks with no end time, and open tasks "
               "that started 20 and 9 days ago"):
        names = a_store_with_every_kind(home)
        before = task_files(home)
    with when("the prune runs for the first time"):
        result = prune(home)
    with then("one compressed copy of every task file sits beside the store, it opens, and its count matches"):
        assert copied_names(home) == before
        state = prune_state(home)
        assert state["copy"]["tasks"] == len(before) and state["copy"]["file"] == os.path.join(store(home), COPY)
        assert state["copy"]["bytes"] == os.path.getsize(os.path.join(store(home), COPY)) > 0
        assert f"{len(before)} task files" in result.stdout and COPY in result.stdout
    with and_("the done tasks older than seven days, and the done ones with no end time, are gone"):
        left = set(task_files(home))
        assert not left & set(names["old"] + names["unended"] + names["first"])
    with and_("every open task stays, however old, and so does every done task of the last seven days"):
        assert left == set(names["recent"] + names["open_old"] + names["waiting"])
        assert state["pruned"] == len(names["old"] + names["unended"] + names["first"])
        assert f"Pruned {state['pruned']} done tasks" in result.stdout
    with when("the prune runs again, a day later, after more tasks got old"):
        home.env["HUB_NOW"] = str(NOON + 31 * DAY)
        copied_at = os.stat(os.path.join(store(home), COPY)).st_mtime_ns
        prune(home)
    with then("the copy is not made again, and the tasks done 6 days ago are still there, now 7 days old"):
        assert os.stat(os.path.join(store(home), COPY)).st_mtime_ns == copied_at
        assert set(task_files(home)) == set(names["recent"] + names["open_old"] + names["waiting"])
    with when("two more days pass"):
        home.env["HUB_NOW"] = str(NOON + 33 * DAY)
        prune(home)
    with then("those go too, and the open tasks stay"):
        assert set(task_files(home)) == set(names["open_old"] + names["waiting"])


def test_a_copy_that_fails_prunes_nothing_and_the_next_prune_tries_again(tasks_on):
    home = tasks_on
    with given("old done tasks, one of them a file the copy can not read"):
        names = a_store_with_every_kind(home)
        locked_out = os.path.join(tasks_folder(home), names["old"][0])
        os.chmod(locked_out, 0)
        before = task_files(home)
    try:
        with when("the prune runs"):
            result = prune(home, check=False)
    finally:
        os.chmod(locked_out, 0o600)
    with then("it says the copy failed, prunes nothing and leaves no copy or part of one behind"):
        assert result.returncode == 1 and "nothing was pruned" in result.stdout + result.stderr
        assert task_files(home) == before
        assert not [name for name in os.listdir(store(home)) if name.endswith(".gz") or name.startswith(".copy-")]
        assert "copy" not in prune_state(home) and prune_state(home)["pruned"] == 0
    with when("the file can be read again and the prune runs once more"):
        prune(home)
    with then("the copy holds every task file, and the old done tasks are gone"):
        assert copied_names(home) == before
        assert not set(task_files(home)) & set(names["old"])


# Runs tasks.py and writes down, in order, each lock and unlock and each removed file, through Python's audit hook.
LOCK_RECORDER = '''
import json, runpy, sys
folder, report, script = sys.argv[1], sys.argv[2], sys.argv[3]
events = []
def note(event, args):
    if event == "fcntl.flock":
        events.append(["flock", args[1]])
    elif event == "os.remove" and isinstance(args[0], str) and args[0].startswith(folder):
        events.append(["remove", args[0]])
sys.addaudithook(note)
sys.argv = [script, *sys.argv[4:]]
try:
    runpy.run_path(script, run_name="__main__")
except SystemExit:
    pass
with open(report, "w") as handle:
    json.dump(events, handle)
'''


def lock_holds(events):
    """The files removed in each hold of the lock, and the files removed while it was not held."""
    holds, outside, held = [], [], False
    for kind, value in events:
        if kind == "flock":
            held = bool(value & fcntl.LOCK_EX)
            if held:
                holds.append([])
        elif held:
            holds[-1].append(value)
        else:
            outside.append(value)
    return [hold for hold in holds if hold], outside


def test_the_prune_removes_old_tasks_in_small_batches_and_lets_the_lock_go_between_them(tasks_on, tmp_path):
    home = tasks_on
    with given("450 done tasks from 8 days ago and 10 open ones"):
        done = a_done_task(home)
        now = NOON + 30 * DAY
        home.env["HUB_NOW"] = str(now)
        old = write_tasks(home, done, "old", 450, ended=now - 8 * DAY)
        still_open = write_tasks(home, done, "open", 10, state="running", outcome=None, ended=None)
    with when("the prune runs"):
        recorder, report = tmp_path / "locks.py", tmp_path / "locks.json"
        recorder.write_text(LOCK_RECORDER)
        script = os.path.join(home.plugin, "lib", "hub", "tasks.py")
        started = time.monotonic()
        home.run([sys.executable, "-I", str(recorder), tasks_folder(home) + os.sep, str(report), script,
                  "--store", store(home), "prune"])
        took = time.monotonic() - started
    with then(f"each file went while the lock was held, at most {BATCH} in one hold, and the lock was let go "
              "between holds"):
        holds, outside = lock_holds(json.loads(report.read_text()))
        assert outside == [] and len(holds) >= 3 and max(len(hold) for hold in holds) <= BATCH
        assert sorted(os.path.basename(path) for hold in holds for path in hold) == sorted(old + [f"{done['id']}.json"])
    with and_("only the open tasks are left, and the run with its copy took well under a hook's 15 s"):
        assert task_files(home) == sorted(still_open) and took < 10
        assert prune_state(home)["batches"] == len(holds)


def wait_for_prune(home, started_after):
    """The prune state once a prune that started at or after that time has ended."""
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        state = prune_state(home)
        if (state.get("started") or 0) >= started_after and state.get("ended"):
            return state
        time.sleep(0.1)
    raise AssertionError(f"no prune ended: {prune_state(home)}")


def test_a_reply_end_starts_the_prune_once_a_day_and_the_list_only_hides_old_tasks(tasks_on):
    home = tasks_on
    with given("a done agent and an open one, eight days later"):
        done = a_done_task(home)
        still_open = write_tasks(home, done, "open", 1, state="running", outcome=None, ended=None)
        home.env["HUB_NOW"] = str(NOON + 8 * DAY)
    with when("the list is read"):
        shown = listed(home)
    with then("the old done agent is not on it, but its file stays until the prune has copied it"):
        assert [task["id"] for task in shown] == ["open00000"]
        assert f"{done['id']}.json" in task_files(home)
    with when("a chat's reply ends"):
        send(home, payload(home, "Stop.session_crons.json"))
        state = wait_for_prune(home, NOON + 8 * DAY)
    with then("a prune ran on its own: the copy holds every task file, the timers the reply end listed too, and "
              "only the old done agent is gone"):
        left = task_files(home)
        assert copied_names(home) == sorted(left + [f"{done['id']}.json"]) and state["pruned"] == 1
        assert still_open[0] in left and f"{done['id']}.json" not in left
    with when("another reply ends the same day"):
        os.remove(os.path.join(store(home), COPY))
        write_tasks(home, done, "old", 1, ended=NOON)
        send(home, payload(home, "Stop.session_crons.json"))
        time.sleep(1)
    with then("no second prune starts that day"):
        assert prune_state(home) == state and "old00000.json" in task_files(home)
    with when("a reply ends the next day"):
        home.env["HUB_NOW"] = str(NOON + 9 * DAY)
        send(home, payload(home, "Stop.session_crons.json"))
        state = wait_for_prune(home, NOON + 9 * DAY)
    with then("that day's prune runs, with no new copy, since the first one was made"):
        assert "old00000.json" not in task_files(home) and not os.path.exists(os.path.join(store(home), COPY))
        assert state["pruned"] == 1


# Runs tasks.py and, through Python's audit hook, stops it hard at the end of its first batch ("kill"), or holds it
# for some seconds just before its first task file goes ("pause"), so a test can start a second prune meanwhile.
STOPPER = '''
import fcntl, os, runpy, sys, time
folder, how, script = sys.argv[1], sys.argv[2], sys.argv[3]
seen = []
def note(event, args):
    if event == "os.remove" and isinstance(args[0], str) and args[0].startswith(folder):
        if how.startswith("pause") and not seen:
            open(how.split(":")[1], "w").close()
            time.sleep(3)
        seen.append(args[0])
    elif event == "fcntl.flock" and how == "kill" and seen and args[1] == fcntl.LOCK_UN:
        os._exit(137)
sys.addaudithook(note)
sys.argv = [script, *sys.argv[4:]]
runpy.run_path(script, run_name="__main__")
'''


def stopped_prune(home, tmp_path, how):
    """The prune as its own process, run through STOPPER with how ("kill" or "pause:<file it makes>")."""
    stopper = tmp_path / "stopper.py"
    stopper.write_text(STOPPER)
    script = os.path.join(home.plugin, "lib", "hub", "tasks.py")
    return subprocess.Popen([sys.executable, "-I", str(stopper), tasks_folder(home) + os.sep, how, script,
                             "--store", store(home), "prune"], env=home.env, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)


def a_store_of_old_tasks(home, old_count):
    done = a_done_task(home)
    now = NOON + 30 * DAY
    home.env["HUB_NOW"] = str(now)
    old = write_tasks(home, done, "old", old_count, ended=now - 8 * DAY) + [f"{done['id']}.json"]
    still_open = write_tasks(home, done, "open", 5, state="running", outcome=None, ended=None)
    return old, still_open


def test_a_prune_killed_after_its_first_batch_keeps_the_full_copy_and_the_next_run_prunes_the_rest(tasks_on,
                                                                                                   tmp_path):
    home = tasks_on
    with given("450 done tasks from 8 days ago and 5 open ones"):
        old, still_open = a_store_of_old_tasks(home, 450)
        before = task_files(home)
    with when(f"the first prune is killed right after its first batch of {BATCH}"):
        killed = stopped_prune(home, tmp_path, "kill")
        killed.communicate(timeout=60)
    with then("it stopped part way, and the state already names the full copy"):
        assert killed.returncode == 137
        assert len(before) - len(task_files(home)) == BATCH
        assert prune_state(home)["copy"]["tasks"] == len(before) and copied_names(home) == before
    with when("the prune runs again"):
        copied_at = os.stat(os.path.join(store(home), COPY)).st_mtime_ns
        result = prune(home)
    with then("the first copy stays as it was, with every task file, and the rest of the old tasks go"):
        assert os.stat(os.path.join(store(home), COPY)).st_mtime_ns == copied_at and copied_names(home) == before
        assert "task files" not in result.stdout
        assert task_files(home) == sorted(still_open)
        assert prune_state(home)["copy"]["tasks"] == len(before)
    with when("the state loses its record of the copy, and old tasks come again"):
        with open(os.path.join(tasks_folder(home), still_open[0]), encoding="utf-8") as handle:
            done = json.load(handle)
        write_tasks(home, dict(done, state="done", outcome="ok"), "later", 3, ended=NOON)
        lost = {key: value for key, value in prune_state(home).items() if key != "copy"}
        with open(os.path.join(store(home), STATE), "w", encoding="utf-8") as handle:
            json.dump(lost, handle)
        prune(home)
    with then("the prune keeps the copy it finds, names it again, and still prunes"):
        assert os.stat(os.path.join(store(home), COPY)).st_mtime_ns == copied_at and copied_names(home) == before
        assert prune_state(home)["copy"]["tasks"] == len(before)
        assert task_files(home) == sorted(still_open)


def test_a_manual_prune_while_the_day_run_holds_the_lock_makes_no_second_copy(tasks_on, tmp_path):
    home = tasks_on
    with given("450 done tasks from 8 days ago and 5 open ones"):
        old, still_open = a_store_of_old_tasks(home, 450)
        before = task_files(home)
    with when("the day's prune is held just before its first delete, and a manual prune starts meanwhile"):
        paused = tmp_path / "paused"
        day_run = stopped_prune(home, tmp_path, f"pause:{paused}")
        deadline = time.monotonic() + 30
        while not paused.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert paused.exists(), day_run.communicate(timeout=60)
        copied_at = os.stat(os.path.join(store(home), COPY)).st_mtime_ns
        manual = prune(home)
        day_run.communicate(timeout=60)
    with then("both end well, and the manual prune made no copy of its own"):
        assert day_run.returncode == 0
        assert "task files" not in manual.stdout
        assert os.stat(os.path.join(store(home), COPY)).st_mtime_ns == copied_at
    with and_("the one copy holds every task file, and only the open tasks are left"):
        assert copied_names(home) == before and prune_state(home)["copy"]["tasks"] == len(before)
        assert task_files(home) == sorted(still_open)


def test_a_copy_already_there_with_a_damaged_byte_stops_every_prune_until_it_is_fixed(tasks_on):
    home = tasks_on
    with given("40 done tasks from 8 days ago, no record of a copy, and a full copy beside the store"):
        old, still_open = a_store_of_old_tasks(home, 40)
        before = task_files(home)
        path = os.path.join(store(home), COPY)
        with tarfile.open(path, "w:gz") as archive:
            for name in before:
                archive.add(os.path.join(tasks_folder(home), name), arcname=name, recursive=False)
        with open(path, "rb") as handle:
            whole = handle.read()
    # damage from after the gzip header and its unchecked file name to the size field at the very end
    start = whole.index(b"\0", 10) + 1 if whole[3] & 0x08 else 10
    offsets = sorted({start + (len(whole) - 1 - start) * step // 11 for step in range(12)})
    said = []
    for offset in offsets:
        damaged = whole[:offset] + bytes([whole[offset] ^ 0xFF]) + whole[offset + 1:]
        with open(path, "wb") as handle:
            handle.write(damaged)
        with when(f"byte {offset} of {len(whole)} in the copy is damaged and the prune runs"):
            result = prune(home, check=False)
        with then("it says the copy can not be read and deletes nothing"):
            said.append(result.stdout + result.stderr)
            assert result.returncode == 1 and "Traceback" not in said[-1], said[-1]
            assert "nothing was pruned" in said[-1] and "can not be read" in said[-1], said[-1]
            assert task_files(home) == before
        with and_("the damaged copy stays as it was, and the state names no copy"):
            with open(path, "rb") as handle:
                assert handle.read() == damaged
            assert "copy" not in prune_state(home) and prune_state(home)["pruned"] == 0
    with then("each time it said that such a copy stops every prune until it is fixed"):
        assert all("stops every prune until it is fixed" in words for words in said), said
    with when("the copy is whole again and the prune runs"):
        with open(path, "wb") as handle:
            handle.write(whole)
        prune(home)
    with then("it keeps that copy, names it, and the old done tasks go"):
        assert copied_names(home) == before and prune_state(home)["copy"]["tasks"] == len(before)
        assert task_files(home) == sorted(still_open)
