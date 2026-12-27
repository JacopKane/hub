"""Behavior scenarios for the end of a private chat that started background chats of its own.

Every chat started from inside a private chat is private too. When the launcher of the first one ends, it stops
and removes each background chat that chat or its children started (`claude stop <short>`, then `claude rm
<short>`), and only then deletes the first chat's files. A worktree such a chat ran in is unlocked and removed with
its branch only when it is clean and its branch holds no commit that is on no other branch or remote. Every other
worktree stays with its lock, and sam is told which one and why. The fake claude (tests/fakes/claude_listing.py with
HUB_FAKE_BG=1, and tests/fakes/claude_chat.py) is the only stand-in. A watching `claude` first on PATH notes each
call with the first chat's record state at that moment, then runs the fake. GARDEN is the private chat started
with the launcher. Every name and site is made up.
"""
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
import uuid

import pytest
from steps import and_, given, then, when
from test_private_chat import (SHED, SKIP_HISTORY, VARIABLE, assert_only_removed, background_log,  # noqa: F401
                               chats, claude_folder, launch, look_alikes, pass_files, per_id_paths, plant,
                               plant_the_day, project_name, record_path, record_state, snapshot, with_fake_claude)

KEPT = ("hub kept the worktree {path} (branch {branch}) because it holds work that is not committed or not pushed, "
        "or a file such as a .env that git ignores. The private chat's text was not saved. The files in that folder "
        "are your own code and stay.")
STOP_KEPT = ("hub kept the worktree {path} (branch {branch}) locked, because the background chat in it could not be "
             "stopped and may still use it. The files in that folder are your own code and stay.")
CHILD_KEPT = "hub did not fully end the background chat {short}, because {reason}."
STOP_IN_KEPT = ("hub kept the worktree {path} (branch {branch}) as it is, because the background chat {short} in it "
                "could not be stopped and may still use it. The files in that folder are your own code and stay.")
ENDED_KEPT = ("hub ended the background chat {short} and deleted its files, and kept the worktree it used, because "
              "{reason}. The files in that worktree are your own code and stay.")
OWN_WORK = "its worktree holds work that is not committed or not pushed, or a file such as a .env that git ignores"
MOVED_KEPT = ("hub did not remove the worktree {path}, because it is gone or no longer on its branch {branch} in that "
              "place, so hub could not check it for work. Any files left in that folder are your own code and stay.")
UNKNOWN_KEPT = ("hub kept the worktree {path} (branch {branch}) as it is, because hub could not tell which worktree a "
                "background chat that could not be stopped still uses. The files in that folder are your own code "
                "and stay.")
ROOT_KEPT = ("hub kept the worktree {path} (branch {branch}) as it is, and did not delete private chat {id} "
             "either, because {reason}. The files in that folder are your own code and stay.")
REMOVED = "hub removed the worktree {path} (branch {branch}), because it held no work of its own."
REMOVED_WITH = (REMOVED + " These folders in it went too, since git ignores them and a build makes them again: "
                "{folders}.")
FORCE_FLAGS = ("--discard-unpushed", "--force-remove-worktree")
WATCH = '''#!{python} -I
import json, os, sys
try:
    with open({paths!r}) as handle:
        paths = json.load(handle)
except (OSError, ValueError):
    paths = None
def state(path):
    try:
        with open(path) as handle:
            return json.load(handle).get("state")
    except (OSError, ValueError):
        return None
entry = {{"args": sys.argv[1:], "root_state": state(paths["record"]) if paths else None,
         "root_file": os.path.exists(paths["planted"]) if paths else None}}
with open({log!r}, "a") as handle:
    handle.write(json.dumps(entry) + "\\n")
os.execv({real!r}, [{real!r}, *sys.argv[1:]])
'''


# the watching claude, and what it saw

def watch_claude(home):
    """A claude first on PATH that notes each call and then runs the fake one."""
    folder = os.path.join(home.root, "watch-bin")
    os.makedirs(folder)
    path = os.path.join(folder, "claude")
    with open(path, "w") as handle:
        handle.write(WATCH.format(python=sys.executable, paths=os.path.join(home.root, "watch.json"),
                                  log=os.path.join(home.root, "watch.jsonl"),
                                  real=os.path.join(home.root, "replay-bin", "claude")))
    os.chmod(path, 0o755)
    home.env["PATH"] = folder + os.pathsep + home.env["PATH"]


def watched_calls(home):
    path = os.path.join(home.root, "watch.jsonl")
    if not os.path.exists(path):
        return []
    with open(path) as handle:
        return [json.loads(line) for line in handle]


def stop_and_remove_calls(home):
    return [call for call in watched_calls(home) if call["args"][:1] in (["stop"], ["rm"])]


def calls_for(home, short):
    return [call["args"] for call in stop_and_remove_calls(home) if call["args"][1:] == [short]]


def background_entries(home, kind, short):
    return [entry for entry in background_log(home) if entry.get(kind) == short]


# GARDEN, its files and its background chats

def start_garden(home, launch, *args):
    """hub, the fake claude with background chats on and the watching claude, then GARDEN from the launcher, with
    one of its own files planted so a test can see when the launcher deletes it."""
    with_fake_claude(home)
    home.env["HUB_FAKE_BG"] = "1"
    watch_claude(home)
    garden = launch(*args)
    planted = os.path.join(claude_folder(home), "session-env", garden.session)
    plant(planted)
    home.write_json(os.path.join(home.root, "watch.json"), {"record": record_path(home, garden.session),
                                                            "planted": planted})
    assert record_state(home, garden.session) == "running"
    return garden, planted


def started_entry(home, stdout):
    """The fake's log line for the background chat whose short id the command printed."""
    found = re.search(r"backgrounded · (\w+)", stdout)
    assert found, stdout
    return next(entry for entry in background_log(home) if entry.get("short") == found.group(1))


def background_from_garden(home, garden, words):
    answer = garden.tool("Bash", {"command": f"claude --bg {words}"}, run=True)
    return started_entry(home, answer["response"]["stdout"])


def matches(matcher, tool_name):
    if not matcher:
        return True
    if re.fullmatch(r"[\w|]+", matcher):
        return tool_name in matcher.split("|")
    return re.search(matcher, tool_name) is not None


def child_bash_hooks(home, child, event, command, **fields):
    """What a background chat's hooks of the event print for one Bash call, run as Claude Code runs them."""
    with open(os.path.join(home.plugin, "hooks", "hooks.json")) as handle:
        groups = json.load(handle)["hooks"].get(event, [])
    data = json.dumps({"session_id": child["started"], "cwd": child["cwd"], "permission_mode": "default",
                       "transcript_path": os.path.join(claude_folder(home), "projects", project_name(child["cwd"]),
                                                       child["started"] + ".jsonl"),
                       "hook_event_name": event, "tool_name": "Bash", "tool_input": {"command": command},
                       "tool_use_id": "toolu_fakebackground00000001", **fields})
    env = dict(child["env"], CLAUDE_PLUGIN_ROOT=home.plugin, CLAUDE_PROJECT_DIR=child["cwd"])
    return [subprocess.run(["sh", "-c", hook["command"]], cwd=child["cwd"], env=env, input=data,
                           capture_output=True, text=True, timeout=60).stdout
            for group in groups if matches(group.get("matcher", ""), "Bash") for hook in group["hooks"]]


def pre_tool_use_command(home, child, command):
    """The command a background chat's Bash call runs: its PreToolUse hooks run first, as Claude Code runs them,
    and the first updatedInput they hand back replaces the command."""
    outputs = child_bash_hooks(home, child, "PreToolUse", command)
    updated = [answer.get("hookSpecificOutput", {}).get("updatedInput")
               for answer in (json.loads(out) for out in outputs if out.strip().startswith("{"))
               if isinstance(answer, dict)]
    return next((value["command"] for value in updated if isinstance(value, dict)), command)


def background_from_child(home, child, words):
    """A background chat's own Bash call starts one more background chat."""
    command = pre_tool_use_command(home, child, f"claude --bg {words}")
    done = subprocess.run(["sh", "-c", command], cwd=child["cwd"], env=child["env"], stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=90)
    return started_entry(home, done.stdout)


def forget_background_chat(home, short):
    """Claude Code no longer knows the chat, so `claude stop <short>` fails with exit 1."""
    path = home.env["HUB_FAKE_LISTING"] + ".bg.jsonl"
    kept = [entry for entry in background_log(home) if entry.get("short") != short]
    with open(path, "w") as handle:
        handle.write("".join(json.dumps(entry) + "\n" for entry in kept))


def plant_child_files(home, child):
    """What Claude Code leaves under a background chat's id, and beside each path one with a look-alike name or
    SHED's id that must stay. Returns (the chat's own paths, the paths that must stay)."""
    session = child["started"]
    own = [*per_id_paths(home, session), *pass_files(home, session)]
    others = [os.path.join(os.path.dirname(path), os.path.basename(path).replace(session, other))
              for path in own for other in look_alikes(session)]
    for path in own + others:
        plant(path)
    return own, others


def large_output_from_child(home, child, name):
    """A background chat's Bash call whose output Claude Code saved under the chat's project, as it saves a large
    one, and the PostToolUse hooks that name its path. Returns the path."""
    path = os.path.join(os.path.realpath(claude_folder(home)), "projects", project_name(child["cwd"]),
                        f"folder-{name}", "tool-results", f"bash-{name}.txt")
    plant(path, "rows of seed packets from garden.example.com\n" * 100)
    child_bash_hooks(home, child, "PostToolUse", "cat seed-rows.csv",
                     tool_response={"stdout": "rows of seed packets", "stderr": "", "interrupted": False,
                                    "persistedOutputPath": path})
    return path


# what hub keeps

def root_record(home, garden):
    with open(record_path(home, garden.session)) as handle:
        return json.load(handle)


def listed_under(home, garden):
    return [child.get("id") for child in root_record(home, garden).get("children", [])]


def stored(home, session):
    return os.path.exists(os.path.join(home.state, "sessions", session + ".json"))


def kept_files_lines(home):
    path = os.path.join(home.state, "doctor.log")
    if not os.path.exists(path):
        return []
    with open(path) as handle:
        return [line for line in handle if "kept the files" in line]


def assert_private_child(home, garden, child):
    assert child["env"].get(VARIABLE) == garden.session and child["env"].get(SKIP_HISTORY) == "1", child["env"]
    assert child["started"] in listed_under(home, garden), root_record(home, garden)
    assert not stored(home, child["started"]), child["started"]


# what sam sees and what git keeps

def launcher_said(garden):
    with open(garden.errors) as handle:
        return [line.strip() for line in garden.printed + handle.read().splitlines()]


def worktree_path(home, name):
    return os.path.realpath(os.path.join(home.work, ".claude", "worktrees", name))


def worktree_blocks(home):
    """{realpath: the lines of its block} from git worktree list --porcelain."""
    text = home.git("worktree", "list", "--porcelain").stdout
    blocks = [block.splitlines() for block in text.strip().split("\n\n") if block.strip()]
    return {os.path.realpath(block[0].split(" ", 1)[1]): block for block in blocks}


def git_ok(home, *args, cwd=None):
    done = home.git(*args, cwd=cwd)
    assert done.returncode == 0, done.stderr
    return done


def has_branch(home, branch):
    return bool(home.git("branch", "--list", branch).stdout.strip())


def commit_in(home, folder, name):
    with open(os.path.join(folder, name), "w") as handle:
        handle.write("seed rows for garden.example.com\n")
    git_ok(home, "add", name, cwd=folder)
    git_ok(home, "commit", "-q", "-m", f"add {name}", cwd=folder)


def write_file(path, text):
    """A file at path whatever its name, with its folders."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write(text)


def assert_removed(home, name):
    path, branch = worktree_path(home, name), f"worktree-{name}"
    assert not os.path.exists(path), path
    assert not has_branch(home, branch), branch
    assert path not in worktree_blocks(home), worktree_blocks(home)


def assert_kept(home, garden, name):
    path, branch = worktree_path(home, name), f"worktree-{name}"
    assert os.path.isdir(path), path
    assert has_branch(home, branch), branch
    block = worktree_blocks(home).get(path)
    assert block is not None, worktree_blocks(home)
    assert any(line.startswith("locked") for line in block), block
    assert KEPT.format(path=path, branch=branch) in launcher_said(garden), launcher_said(garden)


def assert_no_kept_line_for(garden, home, name):
    assert not any(worktree_path(home, name) in line for line in launcher_said(garden)), launcher_said(garden)


def assert_removed_line(garden, path, branch, folders=()):
    """sam got one line for a worktree hub removed, which names it and every ignored build folder that went with
    it, and no other line names it."""
    line = REMOVED_WITH.format(path=path, branch=branch, folders=", ".join(folders)) if folders \
        else REMOVED.format(path=path, branch=branch)
    assert [said for said in launcher_said(garden) if path in said] == [line], launcher_said(garden)


def assert_stopped_then_removed_before_the_root_delete(home, children):
    for child in children:
        short = child["short"]
        assert calls_for(home, short) == [["stop", short], ["rm", short]], stop_and_remove_calls(home)
    assert all(call["root_state"] == "running" and call["root_file"] for call in stop_and_remove_calls(home)), \
        stop_and_remove_calls(home)


def assert_no_force_flag(home):
    assert all(entry["args"] == ["rm", entry["removed"]] for entry in background_log(home) if "removed" in entry), \
        background_log(home)
    assert not [call for call in watched_calls(home) if set(FORCE_FLAGS) & set(call["args"])], watched_calls(home)


def assert_root_deleted(home, garden, planted):
    assert record_state(home, garden.session) == "deleted"
    assert not os.path.exists(planted), planted


# the scenarios

def test_the_end_stops_then_removes_a_child_and_its_nested_child_before_garden_is_deleted_with_no_force_flag(
        home, launch):
    with given("GARDEN, started with private-chat"):
        garden, planted = start_garden(home, launch)
    with when("GARDEN's shell starts a background chat, and that chat's own shell starts one more"):
        child = background_from_garden(home, garden, "'water the plum tree'")
        nested = background_from_child(home, child, "'count the seed packets'")
        assert nested["short"] != child["short"]
    with and_("GARDEN ends"):
        assert garden.end() == 0
    with then("each background chat got claude stop and then claude rm, both while GARDEN's files were still there"):
        assert_stopped_then_removed_before_the_root_delete(home, [child, nested])
    with and_("each stop ran the chat's SessionEnd, and no rm carried a force flag"):
        assert all(background_entries(home, "stopped", entry["short"])[0]["answers"] for entry in (child, nested))
        assert_no_force_flag(home)
    with and_("GARDEN itself was deleted after them"):
        assert_root_deleted(home, garden, planted)


def test_a_clean_worktree_with_no_unique_commit_goes_and_an_untracked_file_a_local_commit_or_an_unpushed_commit_keeps_it_locked_with_the_line(
        home, launch):
    with given("GARDEN, started with private-chat, in a repo with a remote"):
        garden, planted = start_garden(home, launch)
        origin = os.path.join(home.root, "origin.git")
        git_ok(home, "init", "-q", "--bare", origin, cwd=home.root)
        git_ok(home, "remote", "add", "origin", origin)
        git_ok(home, "push", "-q", "origin", "main")
    with when("GARDEN's shell starts six background chats, each in its own worktree"):
        names = ("tidy", "merged", "shipped", "untracked", "local", "ahead")
        children = [background_from_garden(home, garden, f"--worktree {name} 'look after the {name} bed'")
                    for name in names]
        assert all(entry["cwd"] == worktree_path(home, name) for entry, name in zip(children, names))
    with and_("tidy is untouched, merged's commit is also on main, and shipped's branch is pushed"):
        commit_in(home, worktree_path(home, "merged"), "merged.txt")
        git_ok(home, "merge", "-q", "--ff-only", "worktree-merged")
        commit_in(home, worktree_path(home, "shipped"), "shipped.txt")
        git_ok(home, "push", "-q", "-u", "origin", "worktree-shipped", cwd=worktree_path(home, "shipped"))
    with and_("untracked holds a new file, local a commit on no other branch, ahead a commit after its push"):
        plant(os.path.join(worktree_path(home, "untracked"), "notes.txt"), "plum notes")
        commit_in(home, worktree_path(home, "local"), "local.txt")
        commit_in(home, worktree_path(home, "ahead"), "ahead.txt")
        git_ok(home, "push", "-q", "-u", "origin", "worktree-ahead", cwd=worktree_path(home, "ahead"))
        commit_in(home, worktree_path(home, "ahead"), "ahead-two.txt")
    with and_("GARDEN ends"):
        assert garden.end() == 0
    with then("the chats of tidy, merged and shipped were stopped and removed before GARDEN's delete"):
        assert_stopped_then_removed_before_the_root_delete(home, children[:3])
        assert_no_force_flag(home)
    with and_("the chats of untracked, local and ahead were stopped, but claude rm never ran for them"):
        for child in children[3:]:
            assert calls_for(home, child["short"]) == [["stop", child["short"]]], stop_and_remove_calls(home)
    with and_("tidy, merged and shipped are gone with their branches and entries, and sam sees one line for each "
              "that hub removed it"):
        for name in ("tidy", "merged", "shipped"):
            assert_removed(home, name)
            assert_removed_line(garden, worktree_path(home, name), f"worktree-{name}")
    with and_("untracked, local and ahead stay locked with their branches, each with its own line"):
        for name in ("untracked", "local", "ahead"):
            assert_kept(home, garden, name)
    with and_("each of their chats was ended with its job folder and has a line that its worktree stays, and no chat "
              "stays on GARDEN's record"):
        reason = OWN_WORK
        for child in children[3:]:
            assert not os.path.lexists(os.path.dirname(job_state_path(home, child))), child["short"]
            assert ENDED_KEPT.format(short=child["short"], reason=reason) in launcher_said(garden), \
                launcher_said(garden)
        assert listed_under(home, garden) == [], root_record(home, garden)
    with and_("GARDEN was deleted"):
        assert_root_deleted(home, garden, planted)


def test_a_worktree_with_only_rebuildable_ignored_folders_goes_and_one_with_an_ignored_env_or_local_config_even_beside_them_or_in_an_odd_named_folder_stays_with_the_line(
        home, launch):
    with given("a repo whose .gitignore, committed on main, ignores build folders, .env and local config"):
        write_file(os.path.join(home.work, ".gitignore"),
                   "node_modules/\n.venv/\n__pycache__/\ndist/\n.next/\n.env\nsettings.local.json\nlogs/\nbuild\n")
        git_ok(home, "add", ".gitignore")
        git_ok(home, "commit", "-q", "-m", "ignore build folders")
    with and_("GARDEN, started with private-chat, whose shell starts six background chats, each in its own worktree"):
        garden, planted = start_garden(home, launch)
        names = ("built", "secrets", "config", "mixed", "logged", "scripted")
        children = [background_from_garden(home, garden, f"--worktree {name} 'water the {name} bed'")
                    for name in names]
    with and_("built holds only rebuildable folders, also nested ones; secrets holds a .env; config a local config"):
        built = worktree_path(home, "built")
        for name in ("node_modules/left-pad/index.js", ".venv/bin/python", "web/.next/cache.json",
                     "src/__pycache__/beds.cpython-313.pyc", "dist/garden.js"):
            write_file(os.path.join(built, name), "rebuilt on the next install")
        write_file(os.path.join(worktree_path(home, "secrets"), ".env"), "API_KEY=not-a-real-key")
        write_file(os.path.join(worktree_path(home, "config"), "app", "settings.local.json"), "{}")
    with and_("mixed holds node_modules beside a .env; logged an ignored logs folder; scripted only a file named "
              "build that is not a folder"):
        write_file(os.path.join(worktree_path(home, "mixed"), "node_modules", "left-pad", "index.js"), "rebuilt")
        write_file(os.path.join(worktree_path(home, "mixed"), ".env"), "API_KEY=not-a-real-key")
        write_file(os.path.join(worktree_path(home, "logged"), "logs", "porch.log"), "kept by sam")
        write_file(os.path.join(worktree_path(home, "scripted"), "tools", "build"), "a script sam wrote")
    with and_("each worktree is clean for plain git status"):
        for name in names:
            assert git_ok(home, "status", "--porcelain", cwd=worktree_path(home, name)).stdout == "", name
    with and_("GARDEN ends"):
        assert garden.end() == 0
    with then("built's chat was stopped and removed before GARDEN's delete, with no force flag"):
        assert_stopped_then_removed_before_the_root_delete(home, children[:1])
        assert_no_force_flag(home)
    with and_("built is gone with its branch and its rebuildable folders, and sam sees a line that names built and "
              "each folder that went with it"):
        assert_removed(home, "built")
        assert_removed_line(garden, built, "worktree-built",
                            (".venv/", "dist/", "node_modules/", "src/__pycache__/", "web/.next/"))
    with and_("secrets, config, mixed, logged and scripted stay locked with their branches and their ignored files, "
              "each with its own line"):
        for name in names[1:]:
            assert_kept(home, garden, name)
        assert os.path.isfile(os.path.join(worktree_path(home, "secrets"), ".env"))
        assert os.path.isfile(os.path.join(worktree_path(home, "config"), "app", "settings.local.json"))
        assert os.path.isfile(os.path.join(worktree_path(home, "mixed"), "node_modules", "left-pad", "index.js"))
        assert os.path.isfile(os.path.join(worktree_path(home, "scripted"), "tools", "build"))
    with and_("their chats were stopped and claude rm never ran for them, but each was ended with its job folder, "
              "with a line that its worktree stays"):
        reason = OWN_WORK
        for child in children[1:]:
            assert calls_for(home, child["short"]) == [["stop", child["short"]]], stop_and_remove_calls(home)
            assert not os.path.lexists(os.path.dirname(job_state_path(home, child))), child["short"]
            assert ENDED_KEPT.format(short=child["short"], reason=reason) in launcher_said(garden), \
                launcher_said(garden)
        assert listed_under(home, garden) == [], root_record(home, garden)
    with and_("GARDEN was deleted"):
        assert_root_deleted(home, garden, planted)


def test_an_ignored_file_inside_a_tracked_build_or_dist_folder_keeps_the_worktree_while_a_wholly_ignored_dist_folder_goes(
        home, launch):
    with given("a repo that ignores dist/ and build/ but tracks one file in each, committed on main"):
        write_file(os.path.join(home.work, ".gitignore"), "dist/\nbuild/\n")
        write_file(os.path.join(home.work, "dist", "README.md"), "the porch pages go here")
        write_file(os.path.join(home.work, "build", "keep.txt"), "keep")
        git_ok(home, "add", ".gitignore")
        git_ok(home, "add", "-f", "dist/README.md", "build/keep.txt")
        git_ok(home, "commit", "-q", "-m", "track dist and build")
    with and_("GARDEN, started with private-chat, whose shell starts three background chats, each in its own worktree"):
        garden, planted = start_garden(home, launch)
        names = ("rebuilt", "certs", "envs")
        children = [background_from_garden(home, garden, f"--worktree {name} 'paint the {name} fence'")
                    for name in names]
    with and_("rebuilt holds a wholly ignored web/dist folder; certs a dist/cert.p12; envs a build/.env"):
        write_file(os.path.join(worktree_path(home, "rebuilt"), "web", "dist", "porch.js"), "rebuilt on the next build")
        write_file(os.path.join(worktree_path(home, "certs"), "dist", "cert.p12"), "not a real cert")
        write_file(os.path.join(worktree_path(home, "envs"), "build", ".env"), "API_KEY=not-a-real-key")
        for name in names:
            assert git_ok(home, "status", "--porcelain", cwd=worktree_path(home, name)).stdout == "", name
    with when("GARDEN ends"):
        assert garden.end() == 0
    with then("rebuilt's chat was stopped and removed, and rebuilt is gone with its branch, with a line that names "
              "its web/dist folder"):
        assert_stopped_then_removed_before_the_root_delete(home, children[:1])
        assert_removed(home, "rebuilt")
        assert_removed_line(garden, worktree_path(home, "rebuilt"), "worktree-rebuilt", ("web/dist/",))
    with and_("certs and envs stay locked with their branches and their files, and claude rm never ran for them"):
        for name, child, kept in zip(names[1:], children[1:], ("dist/cert.p12", "build/.env")):
            assert_kept(home, garden, name)
            assert os.path.isfile(os.path.join(worktree_path(home, name), kept)), kept
            assert calls_for(home, child["short"]) == [["stop", child["short"]]], stop_and_remove_calls(home)
        assert_no_force_flag(home)
    with and_("GARDEN was deleted"):
        assert_root_deleted(home, garden, planted)


def test_a_worktree_whose_chat_switched_it_to_another_branch_is_kept_as_it_is_with_no_rm_and_a_line_and_so_is_the_launchers_own(
        home, launch):
    with given("GARDEN, started with private-chat, whose shell starts two background chats, each in its own worktree"):
        garden, planted = start_garden(home, launch)
        children = [background_from_garden(home, garden, f"--worktree {name} 'prune the {name} bed'")
                    for name in ("tidy", "switched")]
    with and_("the chat in switched moved its worktree to a new branch fix/porch with a new file on it"):
        switched = worktree_path(home, "switched")
        git_ok(home, "switch", "-q", "-c", "fix/porch", cwd=switched)
        write_file(os.path.join(switched, "porch.txt"), "new porch boards")
    with when("GARDEN ends"):
        assert garden.end() == 0
    with then("tidy's chat was stopped and removed, and tidy is gone with its branch, with a line that hub removed it"):
        assert_stopped_then_removed_before_the_root_delete(home, children[:1])
        assert_removed(home, "tidy")
        assert_removed_line(garden, worktree_path(home, "tidy"), "worktree-tidy")
    with and_("switched's chat was stopped, but claude rm never ran for it"):
        short = children[1]["short"]
        assert calls_for(home, short) == [["stop", short]], stop_and_remove_calls(home)
        assert_no_force_flag(home)
    with and_("switched stays with its new file, its branch and both branches, and sam sees why"):
        assert os.path.isfile(os.path.join(switched, "porch.txt"))
        assert has_branch(home, "worktree-switched") and has_branch(home, "fix/porch")
        assert switched in worktree_blocks(home), worktree_blocks(home)
        assert MOVED_KEPT.format(path=switched, branch="worktree-switched") in launcher_said(garden), \
            launcher_said(garden)
        reason = "its worktree is no longer on its branch in that place"
        assert ENDED_KEPT.format(short=short, reason=reason) in launcher_said(garden), launcher_said(garden)
        assert not os.path.lexists(os.path.dirname(job_state_path(home, children[1]))), short
        assert listed_under(home, garden) == [], root_record(home, garden)
    with and_("GARDEN was deleted"):
        assert_root_deleted(home, garden, planted)
    with when("sam starts SHED with private-chat --worktree bed, switches it to fix/shed, and it ends"):
        shed = launch("--worktree", "bed")
        bed = worktree_path(home, "bed")
        git_ok(home, "switch", "-q", "-c", "fix/shed", cwd=bed)
        assert shed.end() == 0
    with then("bed stays with both branches, and sam sees the same line for it"):
        assert os.path.isdir(bed) and bed in worktree_blocks(home), worktree_blocks(home)
        assert has_branch(home, "worktree-bed") and has_branch(home, "fix/shed")
        assert MOVED_KEPT.format(path=bed, branch="worktree-bed") in launcher_said(shed), launcher_said(shed)
        assert record_state(home, shed.session) == "deleted"


def own_worktree(home, name, folder):
    """A worktree sam made himself, <repo>/.claude/worktrees/<name> on the branch <name> with no commit of its own,
    and a folder in it. hub's record of a chat started in that folder names no worktree."""
    path = os.path.join(home.work, ".claude", "worktrees", name)
    git_ok(home, "worktree", "add", "-q", path, "-b", name)
    os.makedirs(os.path.join(path, folder))
    return os.path.realpath(path)


def background_in(home, garden, folder, words):
    answer = garden.tool("Bash", {"command": f"cd {folder} && claude --bg {words}"}, run=True)
    return started_entry(home, answer["response"]["stdout"])


def job_state_path(home, child):
    return os.path.join(claude_folder(home), "jobs", child["short"], "state.json")


JOB_FOLDER_KEPT = "hub kept the job folder of private chat {id}, because its job folder is not named by its id."


def kept_job_folder_lines(home, child):
    """The doctor lines that name a background chat's full id, without their time."""
    return [line.strip().partition(" ")[2] for line in doctor_lines(home) if child["started"] in line]


def test_a_background_chat_in_a_worktree_hub_did_not_record_gets_the_work_check_before_rm_and_one_whose_worktree_is_unknown_gets_no_rm(
        home, launch):
    with given("GARDEN, started with private-chat, in a repo whose .env files git ignores"):
        garden, planted = start_garden(home, launch)
        write_file(os.path.join(home.work, ".git", "info", "exclude"), ".env\n")
    with and_("sam's own worktrees: loft with an ignored beds/.env, shelf clean, attic with a new file"):
        loft, shelf, attic = (own_worktree(home, name, folder) for name, folder in
                              (("loft", "beds"), ("shelf", "pots"), ("attic", "boxes")))
        write_file(os.path.join(loft, "beds", ".env"), "TOKEN=only-on-this-disk\n")
        write_file(os.path.join(attic, "attic.txt"), "old lamps")
    with when("GARDEN's shell starts a background chat in loft/beds and one in shelf/pots, below each worktree's top"):
        in_loft = background_in(home, garden, os.path.join(loft, "beds"), "'water the beds'")
        in_shelf = background_in(home, garden, os.path.join(shelf, "pots"), "'stack the pots'")
        assert (in_loft["cwd"], in_shelf["cwd"]) == (os.path.join(loft, "beds"), os.path.join(shelf, "pots"))
        assert "worktree" not in root_record(home, garden)["children"][0], root_record(home, garden)
    with and_("one more that Claude Code's job state then puts in attic, as for a chat that entered it mid-chat"):
        moved = background_from_garden(home, garden, "'sort the attic'")
        with open(job_state_path(home, moved)) as handle:
            job = json.load(handle)
        write_file(job_state_path(home, moved), json.dumps(dict(job, worktreePath=attic, worktreeBranch="attic")))
    with and_("one more whose job state no one can read"):
        unknown = background_from_garden(home, garden, "'oil the gate'")
        write_file(job_state_path(home, unknown), "{")
    with and_("one more in loft/beds whose job folder is a link to a folder outside the jobs folder"):
        linked = background_in(home, garden, os.path.join(loft, "beds"), "'rake the beds'")
        job, elsewhere = os.path.dirname(job_state_path(home, linked)), os.path.join(home.root, "elsewhere")
        os.makedirs(elsewhere)
        os.rename(job, os.path.join(elsewhere, linked["short"]))
        os.symlink(os.path.join(elsewhere, linked["short"]), job)
    with and_("the chat in loft left files under its own id, beside look-alike names that must stay"):
        own, others = plant_child_files(home, in_loft)
    with and_("GARDEN ends"):
        assert garden.end() == 0
    with then("the chat in shelf was stopped and removed, and sam's clean shelf stays, with no line"):
        assert_stopped_then_removed_before_the_root_delete(home, [in_shelf])
        assert os.path.isdir(shelf) and shelf in worktree_blocks(home), worktree_blocks(home)
        assert_no_kept_line_for(garden, home, "shelf")
    with and_("the chats in loft and attic, the unknown one and the linked one were stopped, but claude rm never "
              "ran for them"):
        for child in (in_loft, moved, unknown, linked):
            assert calls_for(home, child["short"]) == [["stop", child["short"]]], stop_and_remove_calls(home)
        assert_no_force_flag(home)
    with and_("loft keeps its .env and attic its new file"):
        assert os.path.isfile(os.path.join(loft, "beds", ".env")) and loft in worktree_blocks(home)
        assert os.path.isfile(os.path.join(attic, "attic.txt")) and attic in worktree_blocks(home)
    with and_("each of the first two is still ended: its job folder, which holds its prompt, and its own files "
              "went, while the look-alike names stay"):
        for child in (in_loft, moved):
            assert not os.path.lexists(os.path.dirname(job_state_path(home, child))), child["short"]
        assert not [path for path in own if os.path.lexists(path)], own
        assert all(os.path.exists(path) for path in others), others
    with and_("sam sees for each of the two that hub ended it and kept the worktree it used for its work, and "
              "neither stays on GARDEN's record"):
        work = OWN_WORK
        for child in (in_loft, moved):
            assert ENDED_KEPT.format(short=child["short"], reason=work) in launcher_said(garden), \
                launcher_said(garden)
        assert listed_under(home, garden) == [unknown["started"], linked["started"]], root_record(home, garden)
    with and_("the unknown one keeps its job folder, because its state names no id, and sam sees why it stays"):
        assert os.path.isfile(job_state_path(home, unknown)), unknown["short"]
        assert CHILD_KEPT.format(short=unknown["short"], reason="hub could not tell which worktree it used") in \
            launcher_said(garden), launcher_said(garden)
        assert kept_job_folder_lines(home, unknown) == [JOB_FOLDER_KEPT.format(id=unknown["started"])]
    with and_("the linked job folder and the folder it leads to stay, and sam sees why that chat stays"):
        assert os.path.islink(job) and os.path.isfile(os.path.join(elsewhere, linked["short"], "state.json"))
        assert CHILD_KEPT.format(short=linked["short"], reason=work) in launcher_said(garden), launcher_said(garden)
        with open(os.path.join(home.state, "doctor.log")) as handle:
            lines = [line.strip().partition(" ")[2] for line in handle if linked["started"] in line]
        assert lines == [f"hub kept the job folder of private chat {linked['started']}, because its job folder is "
                         "not a plain folder of its own."], lines
    with and_("GARDEN was deleted"):
        assert_root_deleted(home, garden, planted)


def test_a_background_chat_whose_job_state_names_a_worktree_moved_to_another_branch_a_gone_one_or_the_main_checkout_gets_no_rm_and_the_branch_with_its_own_commit_stays(
        home, launch):
    with given("GARDEN, started with private-chat, and sam's worktrees barn and loom, each with a commit only its "
               "branch has"):
        garden, planted = start_garden(home, launch)
        base = git_ok(home, "rev-parse", "HEAD").stdout.strip()
        barn, loom = (own_worktree(home, name, folder) for name, folder in (("barn", "hay"), ("loom", "yarn")))
        commit_in(home, barn, "barn.txt")
        commit_in(home, loom, "loom.txt")
    with and_("sam switched barn to a new branch barn-fix from the base, and took the loom folder away but kept its "
              "branch"):
        git_ok(home, "switch", "-q", "-c", "barn-fix", base, cwd=barn)
        git_ok(home, "worktree", "remove", loom)
    with and_("GARDEN's shell starts three background chats, whose job states name barn on branch barn, loom on "
              "branch loom, and the repo's main checkout"):
        main_branch = git_ok(home, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        children = [background_from_garden(home, garden, f"'{words}'")
                    for words in ("sweep the barn", "wind the loom", "mop the porch")]
        for child, (path, branch) in zip(children, ((barn, "barn"), (loom, "loom"),
                                                    (os.path.realpath(home.work), main_branch))):
            with open(job_state_path(home, child)) as handle:
                job = json.load(handle)
            write_file(job_state_path(home, child), json.dumps(dict(job, worktreePath=path, worktreeBranch=branch)))
    with when("GARDEN ends"):
        assert garden.end() == 0
    with then("each chat was stopped, but claude rm never ran for it"):
        for child in children:
            assert calls_for(home, child["short"]) == [["stop", child["short"]]], stop_and_remove_calls(home)
        assert_no_force_flag(home)
    with and_("barn stays on barn-fix, and the branches barn and loom stay with the commit only each has"):
        assert os.path.isdir(barn) and barn in worktree_blocks(home), worktree_blocks(home)
        assert git_ok(home, "symbolic-ref", "--short", "HEAD", cwd=barn).stdout.strip() == "barn-fix"
        for branch, name in (("barn", "barn.txt"), ("loom", "loom.txt")):
            assert git_ok(home, "log", "-1", "--format=%s", branch).stdout.strip() == f"add {name}", branch
    with and_("each chat is still ended: its job folder went, sam sees why hub kept the worktree it used, and none "
              "stays on GARDEN's record"):
        for child in children:
            assert not os.path.lexists(os.path.dirname(job_state_path(home, child))), child["short"]
            assert ENDED_KEPT.format(short=child["short"], reason="hub could not tell which worktree it used") \
                in launcher_said(garden), launcher_said(garden)
        assert listed_under(home, garden) == [], root_record(home, garden)
    with and_("GARDEN was deleted"):
        assert_root_deleted(home, garden, planted)


def test_a_clean_worktree_that_claude_rm_removes_because_the_job_state_names_it_gets_a_line_that_names_it_and_its_ignored_build_folders(
        home, launch):
    with given("GARDEN, started with private-chat, in a repo whose node_modules folders git ignores"):
        garden, planted = start_garden(home, launch)
        write_file(os.path.join(home.work, ".git", "info", "exclude"), "node_modules/\n")
    with and_("sam's own worktree cellar, clean but for an ignored node_modules folder"):
        cellar = own_worktree(home, "cellar", "jars")
        write_file(os.path.join(cellar, "node_modules", "left-pad", "index.js"), "rebuilt on the next install")
    with and_("GARDEN's shell starts a background chat whose job state names cellar on branch cellar"):
        child = background_from_garden(home, garden, "'stack the jars'")
        with open(job_state_path(home, child)) as handle:
            job = json.load(handle)
        write_file(job_state_path(home, child), json.dumps(dict(job, worktreePath=cellar, worktreeBranch="cellar")))
    with when("GARDEN ends"):
        assert garden.end() == 0
    with then("the chat was stopped and removed before GARDEN's delete, with no force flag"):
        assert_stopped_then_removed_before_the_root_delete(home, [child])
        assert_no_force_flag(home)
    with and_("claude rm took cellar with its node_modules folder, and sam sees a line that names both"):
        assert not os.path.exists(cellar) and cellar not in worktree_blocks(home), worktree_blocks(home)
        assert_removed_line(garden, cellar, "cellar", ("node_modules/",))
    with and_("GARDEN was deleted"):
        assert_root_deleted(home, garden, planted)


def test_the_launcher_takes_worktree_and_removes_its_own_clean_worktree_and_keeps_a_dirty_one_locked_with_the_line(
        home, launch):
    with given("GARDEN, started with private-chat --worktree plot"):
        garden, planted = start_garden(home, launch, "--worktree", "plot")
        assert os.path.isdir(worktree_path(home, "plot"))
    with when("GARDEN ends with the worktree untouched"):
        assert garden.end() == 0
    with then("plot is gone with its branch and entry, sam sees a line that hub removed it, and GARDEN was deleted"):
        assert_removed(home, "plot")
        assert_removed_line(garden, worktree_path(home, "plot"), "worktree-plot")
        assert_root_deleted(home, garden, planted)
    with when("sam starts a second private chat with --worktree bed and leaves a new file in it"):
        shed = launch("--worktree", "bed")
        plant(os.path.join(worktree_path(home, "bed"), "notes.txt"), "plum notes")
    with and_("it ends"):
        assert shed.end() == 0
    with then("bed stays locked with its branch, and sam sees the line"):
        assert_kept(home, shed, "bed")
        assert_no_force_flag(home)
        assert record_state(home, shed.session) == "deleted"


FAILING_GIT = '''#!/bin/sh
case " $* " in
  *" worktree remove "*) echo "fatal: the seed order is still open in it" >&2; exit 128;;
esac
exec {git} "$@"
'''
REMOVE_FAILED = ("hub could not remove the worktree {path} (branch {branch}). git said: {said}. The branch and its "
                 "commits stay.")


@pytest.mark.parametrize("lock_kind", ["claude's reason", "no reason"])
def test_a_clean_launcher_worktree_whose_remove_fails_is_locked_again_as_before_with_its_reason_or_with_none_and_sam_sees_git_s_reason(
        home, launch, lock_kind):
    with given("a git first on PATH that fails only `git worktree remove`, with a reason"):
        folder = os.path.join(home.root, "failing-git")
        write_file(os.path.join(folder, "git"), FAILING_GIT.format(git=shutil.which("git")))
        os.chmod(os.path.join(folder, "git"), 0o755)
        home.env["PATH"] = folder + os.pathsep + home.env["PATH"]
    with and_(f"GARDEN, started with private-chat --worktree plot, which leaves no work in it, locked with "
              f"{lock_kind}"):
        garden, planted = start_garden(home, launch, "--worktree", "plot")
        path, branch = worktree_path(home, "plot"), "worktree-plot"
        if lock_kind == "no reason":
            home.git("worktree", "unlock", path)
            home.git("worktree", "lock", path)
        lock = [line for line in worktree_blocks(home)[path] if line.startswith("locked")]
        assert lock and (lock_kind != "no reason" or lock == ["locked"]), worktree_blocks(home)
    with when("GARDEN ends"):
        assert garden.end() == 0
    with then("plot stays with its branch, locked again as it was before the end"):
        assert os.path.isdir(path) and has_branch(home, branch), path
        assert [line for line in worktree_blocks(home)[path] if line.startswith("locked")] == lock, \
            worktree_blocks(home)
    with and_("sam sees one true line with git's reason, and not the line about work that is not committed"):
        line = REMOVE_FAILED.format(path=path, branch=branch, said="fatal: the seed order is still open in it")
        assert [said for said in launcher_said(garden) if path in said] == [line], launcher_said(garden)
        assert_root_deleted(home, garden, planted)


UNLISTED_GIT = '''#!/bin/sh
if [ -e {marker} ]; then
  case " $* " in
    *" worktree list "*) echo "fatal: the water plan is busy" >&2; exit 128;;
    *" worktree remove "*) echo "fatal: the seed order is still open in it" >&2; exit 128;;
  esac
fi
exec {git} "$@"
'''


@pytest.mark.parametrize("lock_kind", ["claude's reason", "no reason"])
def test_a_clean_launcher_worktree_whose_remove_fails_after_git_could_not_list_the_worktrees_keeps_its_lock_as_it_was(
        home, launch, lock_kind):
    marker = os.path.join(home.root, "git-fails")
    with given("a git first on PATH that, once a marker file is there, fails `git worktree list` and "
               "`git worktree remove`"):
        folder = os.path.join(home.root, "failing-git")
        write_file(os.path.join(folder, "git"), UNLISTED_GIT.format(marker=shlex.quote(marker),
                                                                     git=shutil.which("git")))
        os.chmod(os.path.join(folder, "git"), 0o755)
        home.env["PATH"] = folder + os.pathsep + home.env["PATH"]
    with and_(f"GARDEN, started with private-chat --worktree plot, which leaves no work in it, locked with "
              f"{lock_kind}"):
        garden, planted = start_garden(home, launch, "--worktree", "plot")
        path, branch = worktree_path(home, "plot"), "worktree-plot"
        if lock_kind == "no reason":
            home.git("worktree", "unlock", path)
            home.git("worktree", "lock", path)
        lock = [line for line in worktree_blocks(home)[path] if line.startswith("locked")]
        assert lock and (lock_kind != "no reason" or lock == ["locked"]), worktree_blocks(home)
    with when("git starts failing, and GARDEN ends"):
        write_file(marker, "")
        assert garden.end() == 0
        os.remove(marker)
    with then("plot stays with its branch and the lock it had before the end, since hub could not tell its lock"):
        assert os.path.isdir(path) and has_branch(home, branch), path
        assert [line for line in worktree_blocks(home)[path] if line.startswith("locked")] == lock, \
            worktree_blocks(home)
    with and_("sam sees one true line with git's reason for the failed remove"):
        line = REMOVE_FAILED.format(path=path, branch=branch, said="fatal: the seed order is still open in it")
        assert [said for said in launcher_said(garden) if path in said] == [line], launcher_said(garden)
        assert_root_deleted(home, garden, planted)


def test_a_clean_launcher_worktree_stays_locked_with_a_line_while_its_chat_is_still_open_in_another_process(
        home, launch):
    with given("GARDEN, started with private-chat --worktree plot, which leaves no work in it"):
        garden, planted = start_garden(home, launch, "--worktree", "plot")
        path, branch = worktree_path(home, "plot"), "worktree-plot"
    with and_("a sessions file names GARDEN for another live process, as after /background"):
        home.write_json(os.path.join(claude_folder(home), "sessions", f"{os.getpid()}.json"),
                        {"pid": os.getpid(), "sessionId": garden.session, "cwd": path, "kind": "bg"})
    with when("the launcher ends"):
        assert garden.end() == 0
    with then("plot stays with its branch and its lock, and sam sees why"):
        assert os.path.isdir(path) and has_branch(home, branch), path
        assert any(line.startswith("locked") for line in worktree_blocks(home).get(path, [])), worktree_blocks(home)
        line = ROOT_KEPT.format(path=path, branch=branch, id=garden.session,
                                reason="a sessions file names it for another process")
        assert line in launcher_said(garden), launcher_said(garden)
    with and_("GARDEN itself was not deleted either"):
        assert record_state(home, garden.session) == "running"
        assert os.path.exists(planted)


def normal_chats_worktree(home, name):
    """<repo>/.claude/worktrees/<name> on the branch worktree-<name>, locked as Claude Code locks the worktree of a
    normal chat that still runs in it: by a claude session of that name and that chat's pid. The test's own process
    stands in for that chat, so the pid is live and no private chat's."""
    path = os.path.join(home.work, ".claude", "worktrees", name)
    git_ok(home, "worktree", "add", "-q", path, "-b", f"worktree-{name}")
    reason = f"claude session {name} (pid {os.getpid()})"
    git_ok(home, "worktree", "lock", "--reason", reason, path)
    return os.path.realpath(path), f"locked {reason}"


def assert_left_alone(home, garden, path, lock):
    assert os.path.isdir(path) and has_branch(home, "worktree-" + os.path.basename(path)), path
    assert lock in worktree_blocks(home).get(path, []), worktree_blocks(home)
    assert not any(path in line for line in launcher_said(garden)), launcher_said(garden)


def test_a_private_background_chat_started_inside_a_worktree_a_live_normal_chat_made_leaves_that_worktree_alone(
        home, launch):
    with given("a clean worktree porch that a normal chat made and still runs in"):
        porch, lock = normal_chats_worktree(home, "porch")
    with and_("GARDEN, started with private-chat"):
        garden, planted = start_garden(home, launch)
    with when("GARDEN's shell starts a background chat inside porch"):
        answer = garden.tool("Bash", {"command": f"cd {porch} && claude --bg 'sweep the porch'"}, run=True)
        child = started_entry(home, answer["response"]["stdout"])
        assert child["cwd"] == porch, child
    with then("GARDEN's record does not name porch as that chat's worktree"):
        assert "worktree" not in root_record(home, garden)["children"][0], root_record(home, garden)
    with when("GARDEN ends"):
        assert garden.end() == 0
    with then("the background chat was stopped and removed"):
        assert calls_for(home, child["short"]) == [["stop", child["short"]], ["rm", child["short"]]], \
            stop_and_remove_calls(home)
    with and_("porch stays with its branch and the normal chat's lock, and sam gets no line about it"):
        assert_left_alone(home, garden, porch, lock)
    with and_("GARDEN was deleted"):
        assert_root_deleted(home, garden, planted)


def test_a_private_chat_started_inside_a_worktree_a_live_normal_chat_made_leaves_that_worktree_alone(home, launch):
    with given("a clean worktree deck that a normal chat made and still runs in"):
        deck, lock = normal_chats_worktree(home, "deck")
    with and_("hub and the fake claude"):
        with_fake_claude(home)
    with when("sam starts GARDEN with private-chat inside deck, with no --worktree"):
        garden = launch(cwd=deck)
        assert record_state(home, garden.session) == "running"
    with then("GARDEN's record names no worktree"):
        assert "worktree" not in root_record(home, garden), root_record(home, garden)
    with when("GARDEN ends"):
        assert garden.end() == 0
    with then("deck stays with its branch and the normal chat's lock, and sam gets no line about it"):
        assert_left_alone(home, garden, deck, lock)
        assert record_state(home, garden.session) == "deleted"


def test_clear_deletes_garden_at_once_and_the_launchers_end_still_stops_and_removes_its_background_chat(
        home, launch):
    with given("GARDEN, started with private-chat, with one background chat"):
        garden, planted = start_garden(home, launch)
        child = background_from_garden(home, garden, "'rake the leaves'")
    with when("sam runs /clear, and the new chat ends"):
        cleared = garden.send(clear=True)
        assert cleared["id"] != garden.session
        assert garden.end() == 0
    with then("GARDEN's own files are gone"):
        assert_root_deleted(home, garden, planted)
    with and_("its background chat was still stopped and then removed, with no force flag"):
        assert calls_for(home, child["short"]) == [["stop", child["short"]], ["rm", child["short"]]], \
            stop_and_remove_calls(home)
        assert_no_force_flag(home)


def test_a_kill_9_of_gardens_claude_with_no_session_end_still_stops_removes_and_deletes(home, launch):
    with given("GARDEN, started with private-chat, with a background chat in a clean worktree"):
        garden, planted = start_garden(home, launch)
        child = background_from_garden(home, garden, "--worktree tidy 'sweep the path'")
    with when("GARDEN's claude is killed with SIGKILL, so it sends no SessionEnd"):
        os.kill(garden.pid, signal.SIGKILL)
        assert garden.finish() == 128 + signal.SIGKILL
    with then("the launcher still stopped and removed the background chat before GARDEN's delete"):
        assert_stopped_then_removed_before_the_root_delete(home, [child])
        assert_no_force_flag(home)
    with and_("its clean worktree went, and GARDEN was deleted"):
        assert_removed(home, "tidy")
        assert_root_deleted(home, garden, planted)


def test_a_kill_9_of_both_the_launcher_and_gardens_claude_leaves_everything_the_doctor_names_the_running_record_and_an_end_with_no_known_process_ends_it_by_the_records_pid(
        home, launch):
    with given("GARDEN, started with private-chat, with a background chat in a clean worktree, and PORCH running"):
        garden, planted = start_garden(home, launch)
        child = background_from_garden(home, garden, "--worktree tidy 'sweep the path'")
        porch = launch()
    with when("GARDEN's launcher and then GARDEN's claude are killed with SIGKILL, so nothing sends an end"):
        os.kill(garden.process.pid, signal.SIGKILL)
        garden.process.wait(timeout=30)
        os.kill(garden.pid, signal.SIGKILL)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and process_runs(garden.pid):
            time.sleep(0.2)
        assert not process_runs(garden.pid)
    with then("nothing was stopped, removed or deleted, and GARDEN's record still says running"):
        assert stop_and_remove_calls(home) == [], stop_and_remove_calls(home)
        assert os.path.isdir(worktree_path(home, "tidy"))
        assert os.path.exists(planted), planted
        assert record_state(home, garden.session) == "running"
        assert listed_under(home, garden) == [child["started"]], root_record(home, garden)
    with when("sam runs hub doctor"):
        doctor = home.step("doctor", check=False).stdout
    with then("the doctor names GARDEN's record and says hub did not finish ending it, and says nothing of PORCH"):
        line = (f"private chat {garden.session} still says \"running\" in {record_path(home, garden.session)}, but its "
                "launcher and the chat are gone, so hub did not finish ending it. Some of its files and the background "
                "chats listed there may still be left.")
        assert line in doctor, doctor
        assert porch.session not in doctor, doctor
    with and_("the doctor deleted nothing either"):
        assert stop_and_remove_calls(home) == [], stop_and_remove_calls(home)
        assert os.path.exists(planted) and record_state(home, garden.session) == "running"
    with and_("PORCH still ends as usual"):
        assert porch.end() == 0
        assert record_state(home, porch.session) == "deleted"
    with when("the end then runs on its own for GARDEN with no known chat process"):
        run_end_after_exit(home, garden.session, "0", "")
    with then("it took the pid and start on GARDEN's record, found that process gone and ended everything"):
        assert_stopped_then_removed_before_the_root_delete(home, [child])
        assert_no_force_flag(home)
        assert_removed(home, "tidy")
        assert_root_deleted(home, garden, planted)


def test_a_kill_9_of_only_gardens_launcher_lets_gardens_own_end_stop_and_remove_its_background_chat_then_delete_it(
        home, launch):
    with given("GARDEN, started with private-chat, with a background chat in a clean worktree"):
        garden, planted = start_garden(home, launch)
        child = background_from_garden(home, garden, "--worktree porch 'sweep the porch'")
    with when("only the launcher is killed with SIGKILL, and GARDEN then ends on its own with its SessionEnd"):
        end_garden_without_its_launcher(garden)
    with then("GARDEN's end stopped and removed the background chat while GARDEN's files were still there"):
        wait_for_the_end(home, garden)
        assert_stopped_then_removed_before_the_root_delete(home, [child])
        assert_no_force_flag(home)
    with and_("its clean worktree went, and GARDEN was deleted"):
        assert_removed(home, "porch")
        assert_root_deleted(home, garden, planted)
    with and_("the doctor log has no line that names the removed worktree or its branch"):
        named = [line for line in doctor_lines(home)
                 if worktree_path(home, "porch") in line or "worktree-porch" in line]
        assert not named, doctor_lines(home)


def test_with_the_launcher_gone_a_stop_that_takes_longer_than_the_session_end_hooks_timeout_still_ends_the_background_chat_and_deletes_garden(
        home, launch):
    with given("Claude Code kills a SessionEnd hook after 3 seconds, and each claude stop takes 6"):
        home.env["HUB_FAKE_SESSION_END_TIMEOUT"] = "3"
        home.env["HUB_FAKE_STOP_DELAY"] = "6"
    with and_("GARDEN, started with private-chat, with a background chat in a clean worktree"):
        garden, planted = start_garden(home, launch)
        child = background_from_garden(home, garden, "--worktree shed 'oil the hinges'")
    with when("only the launcher is killed with SIGKILL, and GARDEN then ends on its own with its SessionEnd"):
        end_garden_without_its_launcher(garden)
    with then("the end went on after the hook's time: the background chat was stopped, then removed"):
        wait_for_the_end(home, garden)
        assert_stopped_then_removed_before_the_root_delete(home, [child])
        assert_no_force_flag(home)
    with and_("its clean worktree went, and GARDEN was deleted with nothing left on its record for the end"):
        assert_removed(home, "shed")
        assert_root_deleted(home, garden, planted)
        assert not {"children", "launcher_pid", "worktree"} & set(root_record(home, garden)), root_record(home, garden)


# The command GARDEN's SessionEnd starts on its own when the launcher is gone (private_chats.END_AFTER_EXIT).
END_AFTER_EXIT = ("import sys; sys.path.insert(0, sys.argv[1]); from hub import private_chats; "
                  "private_chats.end_after_exit(*sys.argv[2:])")


def run_end_after_exit(home, session, pid, start):
    """Run that end for the chat id with the pid and start, as the SessionEnd hook passes them, until it returns."""
    subprocess.run([sys.executable, "-I", "-c", END_AFTER_EXIT, os.path.join(home.plugin, "lib"), session,
                    os.path.realpath(claude_folder(home)), pid, start], env=home.env, capture_output=True, timeout=60,
                   check=True)


def process_stat(pid):
    return subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()


def process_start(home, pid):
    """The start of the process as hub reads it, the form the SessionEnd hook passes on."""
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from hub import sessions; "
            "print((sessions.process_info(int(sys.argv[2])) or {}).get('start', ''))")
    return subprocess.run([sys.executable, "-I", "-c", code, os.path.join(home.plugin, "lib"), str(pid)],
                          capture_output=True, text=True, check=True).stdout.strip()


def test_with_the_launcher_gone_the_end_waits_for_a_chat_process_that_lives_on_an_end_with_no_record_or_for_another_users_process_deletes_nothing_with_a_doctor_line_and_a_zombies_end_deletes_nothing_and_writes_no_line(
        home, launch):
    with given("GARDEN's process lives 8 seconds after its end"):
        home.env["HUB_FAKE_EXIT_DELAY"] = "8"
    with and_("GARDEN, started with private-chat, with a background chat in a clean worktree"):
        garden, planted = start_garden(home, launch)
        child = background_from_garden(home, garden, "--worktree porch 'sand the porch'")
    with when("only the launcher is killed with SIGKILL, and GARDEN then ends on its own with its SessionEnd"):
        os.kill(garden.process.pid, signal.SIGKILL)
        garden.process.wait(timeout=30)
        garden.process.stdin.write(json.dumps({"exit": "prompt_input_exit"}) + "\n")
        garden.process.stdin.flush()
    with then("while GARDEN's process still runs, nothing is stopped, removed or deleted, and its record still lists "
              "the background chat"):
        time.sleep(3)
        assert process_runs(garden.pid)
        assert stop_and_remove_calls(home) == [], stop_and_remove_calls(home)
        assert os.path.exists(planted), planted
        assert record_state(home, garden.session) == "running"
        assert listed_under(home, garden) == [child["started"]], root_record(home, garden)
    with when("GARDEN's process exits"):
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline and process_runs(garden.pid):
            time.sleep(0.2)
        assert not process_runs(garden.pid)
    with then("its end ran then: the background chat was stopped and removed, porch went and GARDEN was deleted"):
        wait_for_the_end(home, garden)
        assert_stopped_then_removed_before_the_root_delete(home, [child])
        assert_no_force_flag(home)
        assert_removed(home, "porch")
        assert_root_deleted(home, garden, planted)
    with given("SHED, a second private chat, with a background chat of its own"):
        home.env.pop("HUB_FAKE_EXIT_DELAY")
        shed = launch()
        shed_child = background_from_garden(home, shed, "'paint the shed'")
    with when("an end runs on its own for a chat id with no record and no known chat process"):
        lost = str(uuid.uuid4())
        run_end_after_exit(home, lost, "0", "")
    with then("the doctor says hub stopped and deleted nothing for it"):
        line = (f"private chat {lost} ended, but hub could not tell its process, so hub stopped none of its "
                "background chats and deleted none of its files.")
        assert any(line in text for text in doctor_lines(home)), doctor_lines(home)
    with when("an end runs on its own for a process of another user, launchd's pid 1, and for a zombie process "
              "that nothing reaps"):
        zombie = subprocess.Popen(["true"])
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not process_stat(zombie.pid).startswith("Z"):
            time.sleep(0.1)
        ends = {"another user's": (str(uuid.uuid4()), 1), "a zombie": (str(uuid.uuid4()), zombie.pid)}
        for session, pid in ends.values():
            run_end_after_exit(home, session, str(pid), process_start(home, pid))
        zombie.wait()
    with then("the end for another user's process stops waiting, and the doctor says why hub stopped and deleted "
              "nothing"):
        session, pid = ends["another user's"]
        line = (f"private chat {session} ended, but hub cannot wait for its process {pid} to go, because it belongs "
                "to another user, so hub stopped none of its background chats and deleted none of its files.")
        assert any(line in text for text in doctor_lines(home)), doctor_lines(home)
    with and_("the zombie's end does not wait, since a zombie has exited, and with no record it writes no line"):
        session, _ = ends["a zombie"]
        assert not any(session in text for text in doctor_lines(home)), doctor_lines(home)
    with and_("SHED's background chat got no stop or rm from them, and SHED's record still lists it"):
        assert calls_for(home, shed_child["short"]) == [], stop_and_remove_calls(home)
        assert record_state(home, shed.session) == "running"
        assert listed_under(home, shed) == [shed_child["started"]], root_record(home, shed)
    with when("SHED then ends with its launcher"):
        assert shed.end() == 0
    with then("the launcher's end stops and removes SHED's background chat and deletes SHED"):
        assert calls_for(home, shed_child["short"]) == [["stop", shed_child["short"]], ["rm", shed_child["short"]]]
        assert record_state(home, shed.session) == "deleted"


def test_a_launcher_left_as_a_zombie_does_not_keep_gardens_end_which_stops_and_removes_its_background_chat_then_deletes_it(
        home, launch):
    with given("GARDEN, started with private-chat, with a background chat in a clean worktree"):
        garden, planted = start_garden(home, launch)
        child = background_from_garden(home, garden, "--worktree gate 'oil the gate'")
    with when("GARDEN's launcher is killed with SIGKILL and its parent does not reap it, so it stays a zombie"):
        launcher = garden.process.pid
        os.kill(launcher, signal.SIGKILL)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and not process_stat(launcher).startswith("Z"):
            time.sleep(0.1)
        assert process_stat(launcher).startswith("Z"), process_stat(launcher)
        assert process_runs(garden.pid)
    with and_("GARDEN then ends on its own with its SessionEnd, and its process goes"):
        garden.process.stdin.write(json.dumps({"exit": "prompt_input_exit"}) + "\n")
        garden.process.stdin.flush()
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline and process_runs(garden.pid):
            time.sleep(0.2)
        assert not process_runs(garden.pid)
    with then("GARDEN's own end stopped and removed the background chat while GARDEN's files were still there"):
        wait_for_the_end(home, garden)
        assert_stopped_then_removed_before_the_root_delete(home, [child])
        assert_no_force_flag(home)
    with and_("its clean worktree went, and GARDEN was deleted"):
        assert_removed(home, "gate")
        assert_root_deleted(home, garden, planted)
    with and_("the launcher was a zombie the whole time"):
        assert process_stat(launcher).startswith("Z"), process_stat(launcher)


def doctor_lines(home):
    path = os.path.join(home.state, "doctor.log")
    if not os.path.exists(path):
        return []
    with open(path) as handle:
        return handle.readlines()


def test_a_claude_p_run_from_gardens_shell_is_private_gets_no_stop_or_rm_and_its_files_go_with_garden_while_shed_keeps_its_own(
        home, launch):
    with given("GARDEN, started with private-chat, and SHED's files beside it"):
        garden, planted = start_garden(home, launch)
        shed = plant_print_files(home, "shed-0000-0000-0000-000000000000")
    with when("GARDEN's shell runs a foreground claude -p"):
        answer = garden.tool("Bash", {"command": "claude -p 'water the roses'"}, run=True)
        found = re.search(r"printed · ([\w-]+)", answer["response"]["stdout"])
        assert found, answer
        run = next(entry for entry in background_log(home) if entry.get("printed") == found.group(1))
    with then("that run carried GARDEN's marks, is listed under GARDEN and is not stored"):
        assert run["env"].get(VARIABLE) == garden.session and run["env"].get(SKIP_HISTORY) == "1", run["env"]
        assert run["printed"] in listed_under(home, garden), root_record(home, garden)
    with and_("its own process env, without the --settings env, still had the history switch on, and no root id"):
        assert run["process_env"].get(SKIP_HISTORY) == "1", run["process_env"]
        assert VARIABLE not in run["process_env"], run["process_env"]
        assert not stored(home, run["printed"])
    with and_("its files are still there after its own end"):
        assert all(os.path.exists(path) for path in run["files"]), run["files"]
    with when("the launcher ends"):
        assert garden.end() == 0
    with then("the run got no claude stop and no claude rm, and its files are gone"):
        assert stop_and_remove_calls(home) == [], stop_and_remove_calls(home)
        assert not [path for path in run["files"] if os.path.exists(path)], run["files"]
    with and_("SHED's files stay, GARDEN was deleted, and no doctor line says hub kept the files of a chat"):
        assert all(os.path.exists(path) for path in shed), shed
        assert_root_deleted(home, garden, planted)
        assert "children" not in root_record(home, garden), root_record(home, garden)
        assert kept_files_lines(home) == []


def test_a_claude_p_run_from_a_background_chats_shell_is_listed_as_a_run_not_as_that_background_chat_which_gets_one_stop_and_one_rm(
        home, launch):
    with given("GARDEN, started with private-chat, and a background chat its shell started"):
        garden, planted = start_garden(home, launch)
        child = background_from_garden(home, garden, "'sort the seed tray'")
        assert child["env"].get("CLAUDE_JOB_DIR"), child["env"]
    with when("the background chat's own shell runs claude -p"):
        command = pre_tool_use_command(home, child, "claude -p 'count the seed packets'")
        done = subprocess.run(["sh", "-c", command], cwd=child["cwd"], env=child["env"], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=90)
        found = re.search(r"printed · ([\w-]+)", done.stdout)
        assert found, (done.stdout, done.stderr)
        run = next(entry for entry in background_log(home) if entry.get("printed") == found.group(1))
    with then("the run had no job folder of its own in its process env and is listed under GARDEN as a -p run"):
        assert "CLAUDE_JOB_DIR" not in run["process_env"], run["process_env"]
        entries = {entry.get("id"): entry for entry in root_record(home, garden).get("children", [])}
        assert entries.get(run["printed"], {}).get("kind") == "foreground", root_record(home, garden)
    with when("GARDEN ends"):
        assert garden.end() == 0
    with then("the background chat got one claude stop and one claude rm, and the run got none"):
        assert calls_for(home, child["short"]) == [["stop", child["short"]], ["rm", child["short"]]], \
            stop_and_remove_calls(home)
        assert len(stop_and_remove_calls(home)) == 2, stop_and_remove_calls(home)
    with and_("GARDEN was deleted"):
        assert_root_deleted(home, garden, planted)


STAND_IN_TIMEOUT = '''#!/bin/sh
# A stand-in for timeout, which a Mac does not have. It skips the options and the time limit and runs the rest.
while :; do
  case "$1" in
    -k|-s|--kill-after|--signal) shift 2;;
    -*) shift;;
    *) break;;
  esac
done
shift
exec "$@"
'''


def rewritten_command(answer):
    """The one updatedInput command the hooks gave for a Bash call, or None."""
    found = [entry["answer"]["hookSpecificOutput"]["updatedInput"]["command"] for entry in answer["answers"]
             if isinstance(entry["answer"], dict)
             and "updatedInput" in (entry["answer"].get("hookSpecificOutput") or {})]
    return found[0] if len(found) == 1 else None


def test_a_claude_p_run_or_a_background_chat_started_under_timeout_or_time_from_gardens_shell_is_private_with_the_wrapper_kept_in_front(
        home, launch):
    with given("a timeout on PATH, and GARDEN, started with private-chat"):
        folder = os.path.join(home.root, "stand-ins")
        write_file(os.path.join(folder, "timeout"), STAND_IN_TIMEOUT)
        os.chmod(os.path.join(folder, "timeout"), 0o755)
        home.env["PATH"] = folder + os.pathsep + home.env["PATH"]
        garden, planted = start_garden(home, launch)
    runs = []
    for wrapper, prompt in [("timeout 60", "water the roses"), ("timeout -k 5 60", "feed the hens"),
                            ("time", "count the seed packets")]:
        with when(f"GARDEN's shell runs {wrapper} claude -p"):
            answer = garden.tool("Bash", {"command": f"{wrapper} claude -p '{prompt}'"}, run=True)
        with then("hub rewrote it with the wrapper still in front of the env prefix and claude"):
            command = rewritten_command(answer)
            assert command and command.startswith(f"{wrapper} env -u "), (command, answer["answers"])
        with and_("the run carried GARDEN's marks, kept the history switch in its process env and is listed under "
                  "GARDEN as a -p run"):
            found = re.search(r"printed · ([\w-]+)", answer["response"]["stdout"])
            assert found, answer
            run = next(entry for entry in background_log(home) if entry.get("printed") == found.group(1))
            assert run["env"].get(VARIABLE) == garden.session and run["env"].get(SKIP_HISTORY) == "1", run["env"]
            assert run["process_env"].get(SKIP_HISTORY) == "1", run["process_env"]
            entries = {entry.get("id"): entry for entry in root_record(home, garden).get("children", [])}
            assert entries.get(run["printed"], {}).get("kind") == "foreground", root_record(home, garden)
            runs = [*runs, run]
    with when("GARDEN's shell starts a background chat under timeout --kill-after=5 30"):
        answer = garden.tool("Bash", {"command": "timeout --kill-after=5 30 claude --bg 'sort the seed tray'"},
                             run=True)
        child = started_entry(home, answer["response"]["stdout"])
    with then("that chat carried GARDEN's marks too and is listed under GARDEN"):
        assert child["env"].get(VARIABLE) == garden.session and child["env"].get(SKIP_HISTORY) == "1", child["env"]
        assert child["short"] in json.dumps(root_record(home, garden).get("children", [])), root_record(home, garden)
    with when("GARDEN ends"):
        assert garden.end() == 0
    with then("the background chat got one claude stop and one claude rm, the runs got none, and their files are "
              "gone"):
        assert calls_for(home, child["short"]) == [["stop", child["short"]], ["rm", child["short"]]], \
            stop_and_remove_calls(home)
        assert len(stop_and_remove_calls(home)) == 2, stop_and_remove_calls(home)
        assert not [path for run in runs for path in run["files"] if os.path.exists(path)], runs
    with and_("GARDEN was deleted"):
        assert_root_deleted(home, garden, planted)


STAND_IN_CAFFEINATE = '''#!/bin/sh
# A stand-in for caffeinate that keeps nothing awake. It skips the options, with the values of -w and -t, and runs
# the rest.
while :; do
  case "$1" in
    -w|-t) shift 2;;
    -*) shift;;
    *) break;;
  esac
done
exec "$@"
'''


def test_a_claude_p_run_started_under_nice_from_gardens_shell_is_private_and_its_files_go_with_garden(home, launch):
    with given("GARDEN, started with private-chat"):
        garden, planted = start_garden(home, launch)
    with when("GARDEN's shell runs nice -n 5 claude -p"):
        answer = garden.tool("Bash", {"command": "nice -n 5 claude -p 'water the roses'"}, run=True)
    with then("hub rewrote it with nice still in front of the env prefix and claude"):
        command = rewritten_command(answer)
        assert command and command.startswith("nice -n 5 env -u "), (command, answer["answers"])
    with and_("the run carried GARDEN's marks and is listed under GARDEN as a -p run"):
        found = re.search(r"printed · ([\w-]+)", answer["response"]["stdout"])
        assert found, answer
        run = next(entry for entry in background_log(home) if entry.get("printed") == found.group(1))
        assert run["env"].get(VARIABLE) == garden.session and run["env"].get(SKIP_HISTORY) == "1", run["env"]
        assert run["process_env"].get(SKIP_HISTORY) == "1", run["process_env"]
        entries = {entry.get("id"): entry for entry in root_record(home, garden).get("children", [])}
        assert entries.get(run["printed"], {}).get("kind") == "foreground", root_record(home, garden)
    with when("GARDEN ends"):
        assert garden.end() == 0
    with then("the run's files are gone, and GARDEN was deleted"):
        assert not [path for path in run["files"] if os.path.exists(path)], run
        assert_root_deleted(home, garden, planted)


def test_a_background_chat_started_under_caffeinate_from_gardens_shell_is_private_and_goes_with_garden(home, launch):
    with given("a caffeinate on PATH that only runs the rest, and GARDEN, started with private-chat"):
        folder = os.path.join(home.root, "stand-ins")
        write_file(os.path.join(folder, "caffeinate"), STAND_IN_CAFFEINATE)
        os.chmod(os.path.join(folder, "caffeinate"), 0o755)
        home.env["PATH"] = folder + os.pathsep + home.env["PATH"]
        garden, planted = start_garden(home, launch)
    with when("GARDEN's shell starts a background chat under caffeinate -i"):
        answer = garden.tool("Bash", {"command": "caffeinate -i claude --bg 'sort the seed tray'"}, run=True)
    with then("hub rewrote it with caffeinate still in front of the env prefix and claude"):
        command = rewritten_command(answer)
        assert command and command.startswith("caffeinate -i env -u "), (command, answer["answers"])
    with and_("that chat carried GARDEN's marks and is listed under GARDEN"):
        child = started_entry(home, answer["response"]["stdout"])
        assert child["env"].get(VARIABLE) == garden.session and child["env"].get(SKIP_HISTORY) == "1", child["env"]
        assert child["short"] in json.dumps(root_record(home, garden).get("children", [])), root_record(home, garden)
    with when("GARDEN ends"):
        assert garden.end() == 0
    with then("the background chat got one claude stop and one claude rm, and GARDEN was deleted"):
        assert calls_for(home, child["short"]) == [["stop", child["short"]], ["rm", child["short"]]], \
            stop_and_remove_calls(home)
        assert_root_deleted(home, garden, planted)


def test_a_claude_p_run_or_a_background_chat_on_the_line_after_a_backslash_that_follows_and_and_a_setting_or_timeout_is_private_as_the_shell_joins_the_lines(
        home, launch):
    with given("a timeout on PATH, and GARDEN, started with private-chat"):
        folder = os.path.join(home.root, "stand-ins")
        write_file(os.path.join(folder, "timeout"), STAND_IN_TIMEOUT)
        os.chmod(os.path.join(folder, "timeout"), 0o755)
        home.env["PATH"] = folder + os.pathsep + home.env["PATH"]
        garden, planted = start_garden(home, launch)
    runs = []
    for before, prompt in [(f"cd {shlex.quote(home.root)} && \\\n  ", "water the roses"),
                           ("SEED=1 \\\n  ", "feed the hens")]:
        with when(f"GARDEN's shell runs claude -p after {before.split()[-2]} and a backslash at the end of the line"):
            answer = garden.tool("Bash", {"command": f"{before}claude -p '{prompt}'"}, run=True)
        with then("hub rewrote it with the backslash and the line break kept and the env prefix in front of claude"):
            command = rewritten_command(answer)
            assert command and command.startswith(f"{before}env -u "), (command, answer["answers"])
        with and_("the run carried GARDEN's marks, kept the history switch in its process env and is listed under "
                  "GARDEN as a -p run"):
            found = re.search(r"printed · ([\w-]+)", answer["response"]["stdout"])
            assert found, answer
            run = next(entry for entry in background_log(home) if entry.get("printed") == found.group(1))
            assert run["env"].get(VARIABLE) == garden.session and run["env"].get(SKIP_HISTORY) == "1", run["env"]
            assert run["process_env"].get(SKIP_HISTORY) == "1", run["process_env"]
            entries = {entry.get("id"): entry for entry in root_record(home, garden).get("children", [])}
            assert entries.get(run["printed"], {}).get("kind") == "foreground", root_record(home, garden)
            runs = [*runs, run]
    with when("GARDEN's shell starts a background chat under timeout 600 with claude on the next line"):
        answer = garden.tool("Bash", {"command": "timeout 600 \\\n  claude --bg 'sort the seed tray'"}, run=True)
        command = rewritten_command(answer)
    with then("hub rewrote it with timeout and the line break still in front of the env prefix and claude"):
        assert command and command.startswith("timeout 600 \\\n  env -u "), (command, answer["answers"])
    with and_("that chat carried GARDEN's marks and is listed under GARDEN"):
        child = started_entry(home, answer["response"]["stdout"])
        assert child["env"].get(VARIABLE) == garden.session and child["env"].get(SKIP_HISTORY) == "1", child["env"]
        assert child["short"] in json.dumps(root_record(home, garden).get("children", [])), root_record(home, garden)
    with when("GARDEN ends"):
        assert garden.end() == 0
    with then("the background chat got one claude stop and one claude rm, the runs got none, and their files are "
              "gone"):
        assert calls_for(home, child["short"]) == [["stop", child["short"]], ["rm", child["short"]]], \
            stop_and_remove_calls(home)
        assert len(stop_and_remove_calls(home)) == 2, stop_and_remove_calls(home)
        assert not [path for run in runs for path in run["files"] if os.path.exists(path)], runs
    with and_("GARDEN was deleted"):
        assert_root_deleted(home, garden, planted)


def test_a_claude_p_run_on_the_line_after_a_quoted_an_unquoted_or_a_tab_stripped_heredoc_with_a_lone_quote_is_private_while_a_claude_bg_line_inside_a_heredoc_stays_as_typed_with_no_token_in_the_file(
        home, launch):
    with given("GARDEN, started with private-chat"):
        garden, planted = start_garden(home, launch)
    prompt = os.path.join(home.root, "prompt.md")
    runs = []
    for heredoc, text in [(f"cat > {prompt} <<'EOF'\nCheck the seed order. Don't touch the tests.\nEOF\n",
                           "Check the seed order. Don't touch the tests.\n"),
                          (f"cat > {prompt} <<EOF\nCheck the frost plan. Don't water at night.\nEOF\n",
                           "Check the frost plan. Don't water at night.\n"),
                          (f"cat > {prompt} <<-EOF\n\tSort the seed tray. Don't mix the rows.\n\tEOF\n",
                           "Sort the seed tray. Don't mix the rows.\n")]:
        with when(f"GARDEN's shell writes a prompt with {heredoc.split()[3]} and runs claude -p on the line after "
                  "the delimiter"):
            answer = garden.tool("Bash", {"command": f'{heredoc}claude -p "$(cat {prompt})"'}, run=True)
        with then("hub rewrote it with the heredoc kept as typed and the env prefix in front of claude"):
            command = rewritten_command(answer)
            assert command and command.startswith(f"{heredoc}env -u "), (command, answer["answers"])
        with and_("the file holds the heredoc's text, and the run carried GARDEN's marks and is listed under GARDEN "
                  "as a -p run"):
            with open(prompt) as handle:
                assert handle.read() == text
            found = re.search(r"printed · ([\w-]+)", answer["response"]["stdout"])
            assert found, answer
            run = next(entry for entry in background_log(home) if entry.get("printed") == found.group(1))
            assert run["env"].get(VARIABLE) == garden.session and run["env"].get(SKIP_HISTORY) == "1", run["env"]
            entries = {entry.get("id"): entry for entry in root_record(home, garden).get("children", [])}
            assert entries.get(run["printed"], {}).get("kind") == "foreground", root_record(home, garden)
            runs = [*runs, run]
    notes = os.path.join(home.root, "notes.md")
    heredoc = f"cat > {notes} <<'EOF'\nclaude --bg 'sort the seed tray'\nEOF\n"
    with when("GARDEN's shell writes a claude --bg line into a file with a heredoc, then runs claude -p"):
        answer = garden.tool("Bash", {"command": f"{heredoc}claude -p 'water the roses'"}, run=True)
    with then("hub left the heredoc exactly as typed and rewrote only the claude -p after it"):
        command = rewritten_command(answer)
        assert command and command.startswith(f"{heredoc}env -u "), (command, answer["answers"])
    with and_("the file holds the line as typed, with no env prefix and no hub token"):
        with open(notes) as handle:
            written = handle.read()
        assert written == "claude --bg 'sort the seed tray'\n", written
        assert "CLAUDE_HUB_PRIVATE_START" not in written and "env -u" not in written, written
    with when("GARDEN ends"):
        assert garden.end() == 0
    with then("the runs got no claude stop or rm, their files are gone, and GARDEN was deleted"):
        assert stop_and_remove_calls(home) == [], stop_and_remove_calls(home)
        assert not [path for run in runs for path in run["files"] if os.path.exists(path)], runs
        assert_root_deleted(home, garden, planted)


def test_a_claude_p_run_in_a_command_substitution_or_backticks_inside_an_unquoted_heredoc_is_private_while_the_same_text_in_a_quoted_heredoc_and_a_plain_claude_bg_line_stay_as_typed(
        home, launch):
    with given("GARDEN, started with private-chat"):
        garden, planted = start_garden(home, launch)
    summary = os.path.join(home.root, "summary.md")
    text = ("# Summary\nDon't skip a row.\n$(claude -p 'sum up the seed order')\n"
            "Frost: `claude -p 'count the frost checks'`\n")
    runs = []
    for kind, heredoc in (("<<EOF", f"cat > {summary} <<EOF\n{text}EOF"),
                          ("<<-EOF", f"cat > {summary} <<-EOF\n{text}\tEOF"),
                          ("<<EOF inside x=$(...)", f"x=$(cat <<EOF\n{text}EOF\n)\nprintf '%s\\n' \"$x\" > {summary}")):
        with when(f"GARDEN's shell runs claude -p in $(...) and in backticks inside the text of a {kind} heredoc, "
                  "after a lone quote"):
            answer = garden.tool("Bash", {"command": heredoc}, run=True)
        with then("hub put the env prefix in front of both claude words and changed nothing else"):
            command = rewritten_command(answer)
            assert command and command.count("env -u ") == 2, (command, answer["answers"])
            assert "\n$(env -u " in command and "Frost: `env -u " in command, command
            assert re.sub(r"env -u .*? (?=claude )| --settings '[^']*'", "", command) == heredoc, command
        with and_("the file holds two -p runs, each with GARDEN's marks and listed under GARDEN as a -p run"):
            with open(summary) as handle:
                written = handle.read()
            printed = re.findall(r"printed · ([\w-]+)", written)
            assert len(printed) == 2 and written.startswith("# Summary\nDon't skip a row.\n"), written
            entries = {entry.get("id"): entry for entry in root_record(home, garden).get("children", [])}
            for session in printed:
                run = next(entry for entry in background_log(home) if entry.get("printed") == session)
                assert run["env"].get(VARIABLE) == garden.session and run["env"].get(SKIP_HISTORY) == "1", run["env"]
                assert entries.get(session, {}).get("kind") == "foreground", root_record(home, garden)
                runs = [*runs, run]
    for delimiter in ("'EOF'", '"EOF"', "\\EOF", "E'O'F"):
        with when(f"GARDEN's shell types the same text in a heredoc with the delimiter {delimiter}"):
            answer = garden.tool("Bash", {"command": f"cat > {summary} <<{delimiter}\n{text}EOF"})
        with then("hub left the command as typed, since the shell runs nothing in that text"):
            assert rewritten_command(answer) is None, answer["answers"]
    with when("GARDEN's shell types a plain claude --bg line inside an unquoted heredoc"):
        answer = garden.tool("Bash", {"command": f"cat > {summary} <<EOF\nclaude --bg 'sort the seed tray'\nEOF"})
    with then("hub left it as typed, since the shell does not run that line"):
        assert rewritten_command(answer) is None, answer["answers"]
    with when("GARDEN ends"):
        assert garden.end() == 0
    with then("the runs got no claude stop or rm, their files are gone, and GARDEN was deleted"):
        assert stop_and_remove_calls(home) == [], stop_and_remove_calls(home)
        assert not [path for run in runs for path in run["files"] if os.path.exists(path)], runs
        assert_root_deleted(home, garden, planted)


def test_a_claude_p_run_on_the_line_after_a_heredoc_inside_a_double_quoted_command_substitution_whose_text_holds_a_lone_quote_is_private(
        home, launch):
    with given("GARDEN, started with private-chat"):
        garden, planted = start_garden(home, launch)
    # The fake chat runs each command with bash, and the bash some systems ship (3.2) cannot parse a heredoc inside
    # "$(...)", while zsh and bash 5 can. So this checks hub's rewrite and does not run the command.
    notes = os.path.join(home.root, "notes.md")
    text = 'Sam said "water at dawn. Don\'t skip a row.\n'
    for kind, heredoc in (("<<EOF", f"<<EOF\n{text}EOF\n"), ("<<'EOF'", f"<<'EOF'\n{text}EOF\n"),
                          ("<<-EOF", f"<<-EOF\n\t{text}\tEOF\n")):
        before = f"note=\"$(cat {heredoc})\"\nprintf '%s\\n' \"$note\" > {notes}\n"
        typed = f"{before}claude -p 'sum up the water plan'"
        with when(f"GARDEN's shell keeps a {kind} heredoc's text in a variable with \"$(...)\", writes it to a file "
                  "and runs claude -p on the next line"):
            answer = garden.tool("Bash", {"command": typed})
        with then("hub rewrote it with everything before claude kept as typed and the env prefix in front of claude"):
            command = rewritten_command(answer)
            assert command and command.startswith(f"{before}env -u "), (command, answer["answers"])
            assert re.sub(r"env -u .*? (?=claude )| --settings '[^']*'", "", command) == typed, command
            assert f'"{VARIABLE}": "{garden.session}"' in command, command
    with when("GARDEN ends"):
        assert garden.end() == 0
    with then("GARDEN was deleted"):
        assert_root_deleted(home, garden, planted)


def test_a_claude_p_run_inside_a_double_quoted_command_substitution_is_private_while_a_quoted_mention_stays_as_typed(
        home, launch):
    with given("GARDEN, started with private-chat"):
        garden, planted = start_garden(home, launch)
    notes = os.path.join(home.root, "notes.md")
    runs = []
    for kind, typed in (
            ("a variable", f"out=\"$(claude -p 'sum up the seed order')\"\nprintf '%s\\n' \"$out\" > {notes}"),
            ("an echo", f"echo \"Rows: $(claude -p 'count the seed rows')\" > {notes}")):
        with when(f"GARDEN's shell runs claude -p inside \"$(...)\" in {kind}"):
            answer = garden.tool("Bash", {"command": typed}, run=True)
        with then("hub put the env prefix and GARDEN's settings on that claude -p and changed nothing else"):
            command = rewritten_command(answer)
            assert command and command.count("env -u ") == 1 and "$(env -u " in command, (command, answer["answers"])
            assert re.sub(r"env -u .*? (?=claude )| --settings '[^']*'", "", command) == typed, command
        with and_("the file holds the run's output, and the run carried GARDEN's marks and is listed under GARDEN "
                  "as a -p run"):
            with open(notes) as handle:
                printed = re.findall(r"printed · ([\w-]+)", handle.read())
            assert len(printed) == 1, printed
            run = next(entry for entry in background_log(home) if entry.get("printed") == printed[0])
            assert run["env"].get(VARIABLE) == garden.session and run["env"].get(SKIP_HISTORY) == "1", run["env"]
            entries = {entry.get("id"): entry for entry in root_record(home, garden).get("children", [])}
            assert entries.get(printed[0], {}).get("kind") == "foreground", root_record(home, garden)
            runs = [*runs, run]
    with when("GARDEN's shell only mentions claude -p in a double-quoted string"):
        answer = garden.tool("Bash", {"command": "echo \"run claude -p 'sum up the seed order' later\""})
    with then("hub left it as typed"):
        assert rewritten_command(answer) is None, answer["answers"]
    with when("GARDEN ends"):
        assert garden.end() == 0
    with then("the runs got no claude stop or rm, their files are gone, and GARDEN was deleted"):
        assert stop_and_remove_calls(home) == [], stop_and_remove_calls(home)
        assert not [path for run in runs for path in run["files"] if os.path.exists(path)], runs
        assert_root_deleted(home, garden, planted)


def test_a_claude_p_run_in_a_command_substitution_after_a_comment_with_a_closing_paren_or_in_a_case_branch_inside_an_unquoted_heredoc_is_private_while_a_plain_claude_bg_line_after_it_stays_as_typed(
        home, launch):
    with given("GARDEN, started with private-chat"):
        garden, planted = start_garden(home, launch)
    # The fake chat runs each command with bash, and the bash some systems ship (3.2) cannot parse a case inside a
    # heredoc's $(...), while zsh and bash 5 can. So this checks hub's rewrite and does not run the command.
    summary = os.path.join(home.root, "summary.md")
    plain = "claude --bg 'sort the seed tray'\n"
    for kind, substitution, start in (
            ("a # comment that holds a )", "Frost: $(echo 3 # frost checks, see part 1)\n"
                                            "claude -p 'count the frost checks')\n", "\nenv -u "),
            ("a case branch", "$(case winter in\n  winter) claude -p 'plan the frost check' ;;\n"
                              "  *) echo 'no frost check' ;;\nesac)\n", "winter) env -u ")):
        heredoc = f"cat > {summary} <<EOF\n# Summary\n{substitution}{plain}EOF"
        with when(f"GARDEN's shell runs claude -p in $(...) after {kind}, inside the text of an unquoted heredoc "
                  "that also holds a plain claude --bg line"):
            answer = garden.tool("Bash", {"command": heredoc})
        with then("hub put the env prefix and GARDEN's settings on the claude -p only and changed nothing else"):
            command = rewritten_command(answer)
            assert command and command.count("env -u ") == 1 and start in command, (command, answer["answers"])
            assert re.sub(r"env -u .*? (?=claude )| --settings '[^']*'", "", command) == heredoc, command
            assert f'"{VARIABLE}": "{garden.session}"' in command, command
            assert command.endswith(f"\n{plain}EOF"), command
    with when("GARDEN ends"):
        assert garden.end() == 0
    with then("GARDEN was deleted"):
        assert_root_deleted(home, garden, planted)


def test_a_claude_p_run_after_a_hash_inside_a_word_or_an_escaped_quote_in_a_dollar_quote_at_the_top_level_or_in_a_double_quoted_command_substitution_is_private_while_a_dollar_dollar_before_a_paren_stays_as_typed(
        home, launch):
    with given("GARDEN, started with private-chat"):
        garden, planted = start_garden(home, launch)
    run = "claude -p 'sum up the seed order'"
    for place, rows in (
            ('"$(...)" with', (
                ("a # right after a nested $(...)", 'x="$(echo $(whoami)#tag)"; '),
                ("a # right after a $((...))", 'x="$(echo $((1+1))#)"; '),
                ("a comment right after a subshell's )", "x=\"$( (cd seeds)#it's\n)\"; "),
                ("a comment right after a case pattern's )", "x=\"$(case a in a)#it's\necho b;; esac)\"; "),
                ("an escaped quote in a $'...' string", "x=\"$(echo $'it\\'s')\"; "),
                ("$$ before a real $(...)", 'echo "$$$(echo seeds)"; '),
                ("a # in a [[ =~ ]] pattern", 'x="$([[ a =~ (a|b)#c ]] && echo y)"; '),
                ("a # comment inside backticks", 'x="$(echo `echo a #b`)"; '),
                ("a # in a ${...} pattern", 'x="$(echo ${x/ #/})"; '),
                ("a zsh (#i) glob flag", 'x="$(print -l /usr/(#i)BIN)"; '),
                ("a ## in $((...))", 'x="$(( ##a ))"; '))),
            ("a top-level command with", (
                ("a # right after a nested $(...)", "echo $(whoami)#tag; "),
                ("an escaped quote in a $'...' string", "echo $'it\\'s'; "),
                ("a zsh (#i) glob flag", "print -l /usr/(#i)BIN; "),
                ("a # in a [[ =~ ]] pattern", "[[ a =~ (a|b)#c ]]; ")))):
        for kind, before in rows:
            typed = before + run
            with when(f"GARDEN's shell runs claude -p after {place} {kind}"):
                answer = garden.tool("Bash", {"command": typed})
            with then("hub put the env prefix and GARDEN's settings on that claude -p and changed nothing else"):
                command = rewritten_command(answer)
                assert command and command.count("env -u ") == 1, (command, answer["answers"])
                assert command.startswith(f"{before}env -u "), command
                assert re.sub(r"env -u .*? (?=claude )| --settings '[^']*'", "", command) == typed, command
                assert f'"{VARIABLE}": "{garden.session}"' in command, command
    typed = f"cat <<EOF\n$(echo `echo a #b`)\nit's $({run})\nEOF"
    with when("GARDEN's shell runs claude -p in an unquoted heredoc's $(...) after a $(...) with a # comment inside "
              "backticks"):
        answer = garden.tool("Bash", {"command": typed})
    with then("hub put the env prefix and GARDEN's settings on that claude -p and changed nothing else"):
        command = rewritten_command(answer)
        assert command and command.count("env -u ") == 1 and "it's $(env -u " in command, (command, answer["answers"])
        assert re.sub(r"env -u .*? (?=claude )| --settings '[^']*'", "", command) == typed, command
        assert f'"{VARIABLE}": "{garden.session}"' in command, command
    for kind, typed in (("double quotes", f'echo "$$({run})"'), ("an unquoted heredoc", f"cat <<EOF\n$$({run})\nEOF")):
        with when(f"GARDEN's shell types $$ right before ({run}) in {kind}, which the shell reads as its process id "
                  "and plain text"):
            answer = garden.tool("Bash", {"command": typed})
        with then("hub left it as typed, since the shell starts no claude there"):
            assert rewritten_command(answer) is None, answer["answers"]
    with when("GARDEN ends"):
        assert garden.end() == 0
    with then("GARDEN was deleted"):
        assert_root_deleted(home, garden, planted)


def test_a_claude_p_run_inside_another_claude_p_runs_settings_is_left_as_typed_when_hub_takes_those_settings_out_and_is_private_when_they_stay(
        home, launch):
    with given("GARDEN, started with private-chat"):
        garden, planted = start_garden(home, launch)
    inner, task = "--settings \"$(claude -p 'list the seeds')\"", "'sum up the seed order'"
    typed = f"claude -p {inner} --settings '{{}}' {task}"
    with when("GARDEN's shell runs claude -p in the $(...) of one --settings of a claude -p whose last --settings "
              "hub can read"):
        answer = garden.tool("Bash", {"command": typed})
    with then("hub made the outer claude -p private and took out both --settings, the inner start with them, so it "
              "added no marks into the text it took out"):
        command = rewritten_command(answer)
        assert command and command.count("env -u ") == 1 and command.startswith("env -u "), (command, answer["answers"])
        assert re.sub(r"env -u .*? (?=claude )| --settings '[^']*'", "", command) == f"claude -p {task}", command
        assert command.count(f'"{VARIABLE}": "{garden.session}"') == 1, command
    typed = f"claude -p {inner} --settings \"$SEED_DIR/settings.json\" {task}"
    with when("GARDEN's shell runs the same, but hub cannot read the last --settings, a path with a shell variable "
              "in it"):
        answer = garden.tool("Bash", {"command": typed})
    with then("hub kept both --settings as typed and made both claude -p runs private, the inner one in its $(...)"):
        command = rewritten_command(answer)
        assert command and command.count("env -u ") == 2 and command.startswith("env -u "), (command, answer["answers"])
        assert '--settings "$(env -u ' in command, command
        assert re.sub(r"env -u .*? (?=claude )| --settings '[^']*'", "", command) == typed, command
        assert command.count(f'"{VARIABLE}": "{garden.session}"') == 2, command
    with when("GARDEN ends"):
        assert garden.end() == 0
    with then("GARDEN was deleted"):
        assert_root_deleted(home, garden, planted)


def test_a_claude_p_run_after_env_with_an_attached_or_long_unset_or_ignore_environment_and_one_whose_settings_hold_a_backslash_and_line_break_inside_double_quotes_are_private(
        home, launch):
    with given("GARDEN, started with private-chat"):
        garden, planted = start_garden(home, launch)
    for before in ("env -uSEED ", "env --unset=SEED ", "env --ignore-environment "):
        with when(f"GARDEN's shell types {before.strip()} claude -p"):
            answer = garden.tool("Bash", {"command": f"{before}claude -p 'water the roses'"})
        with then("hub rewrote it with the env option kept and the env prefix in front of claude"):
            command = rewritten_command(answer)
            assert command and command.startswith(f"{before}env -u "), (command, answer["answers"])
    with when("GARDEN's shell runs claude -p with inline --settings that a backslash and line break split inside "
              "double quotes"):
        typed = 'claude -p \'water the roses\' --settings "{\\"env\\": \\\n {\\"GARDEN_ZONE\\": \\"north\\"}}"'
        answer = garden.tool("Bash", {"command": typed}, run=True)
    with then("hub read the settings as the shell joins them, so one --settings holds both theirs and ours"):
        command = rewritten_command(answer)
        assert command and command.count("--settings") == 1, (command, answer["answers"])
        found = re.search(r"printed · ([\w-]+)", answer["response"]["stdout"])
        assert found, answer
        run = next(entry for entry in background_log(home) if entry.get("printed") == found.group(1))
        assert run["env"].get("GARDEN_ZONE") == "north" and run["env"].get(VARIABLE) == garden.session, run["env"]
    with when("GARDEN ends"):
        assert garden.end() == 0
    with then("GARDEN was deleted"):
        assert_root_deleted(home, garden, planted)


def test_with_chat_board_and_context_budget_off_a_claude_p_run_and_a_claude_print_run_from_gardens_shell_are_still_private_and_their_files_go_with_garden(
        home, launch):
    with given("GARDEN, started with private-chat, after sam turned chat_board and context_budget off"):
        garden, planted = start_garden(home, launch)
        home.step("off", "chat_board")
        home.step("off", "context_budget")
    with when("GARDEN's shell runs claude -p and claude --print"):
        runs = []
        for flag, prompt in (("-p", "'water plan'"), ("--print", "'frost check'")):
            answer = garden.tool("Bash", {"command": f"claude {flag} {prompt}"}, run=True)
            found = re.search(r"printed · ([\w-]+)", answer["response"]["stdout"])
            assert found, answer
            runs.append(next(entry for entry in background_log(home) if entry.get("printed") == found.group(1)))
    with then("each run carried GARDEN's marks and is listed under GARDEN"):
        for run in runs:
            assert run["env"].get(VARIABLE) == garden.session, run["env"]
            assert run["printed"] in listed_under(home, garden), root_record(home, garden)
    with when("the launcher ends"):
        assert garden.end() == 0
    with then("the files of both runs are gone, and GARDEN was deleted"):
        assert not [path for run in runs for path in run["files"] if os.path.exists(path)], runs
        assert_root_deleted(home, garden, planted)


def plant_print_files(home, session):
    """The files a claude -p run of a normal chat would leave."""
    folder = claude_folder(home)
    paths = [os.path.join(folder, "session-env", session, "sessionstart-hook-0.sh"),
             os.path.join(folder, "debug", session + ".txt")]
    for path in paths:
        plant(path)
    return paths


def end_garden_without_its_launcher(garden):
    """Kill only the launcher with SIGKILL, so GARDEN's claude still runs, then let GARDEN end with its SessionEnd
    and wait until its process is gone."""
    os.kill(garden.process.pid, signal.SIGKILL)
    garden.process.wait(timeout=30)
    assert process_runs(garden.pid)
    garden.process.stdin.write(json.dumps({"exit": "prompt_input_exit"}) + "\n")
    garden.process.stdin.flush()
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline and process_runs(garden.pid):
        time.sleep(0.2)
    assert not process_runs(garden.pid)


def wait_for_the_end(home, garden):
    """Wait until GARDEN's end has run to its last step, which takes the launcher's keys off the deleted record.
    With its launcher gone, GARDEN's end runs on after its SessionEnd hook has returned."""
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline and not (record_state(home, garden.session) == "deleted"
                                               and "launcher_pid" not in root_record(home, garden)):
        time.sleep(0.2)


def process_runs(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_a_background_chat_whose_stop_fails_with_an_unknown_short_does_not_stop_the_rest_or_gardens_delete(
        home, launch):
    with given("GARDEN, started with private-chat, with two background chats"):
        garden, planted = start_garden(home, launch)
        forgotten = background_from_garden(home, garden, "'trim the hedge'")
        other = background_from_garden(home, garden, "'oil the shed door'")
    with and_("Claude Code no longer knows the first one"):
        forget_background_chat(home, forgotten["short"])
    with when("GARDEN ends"):
        assert garden.end() == 0
    with then("hub tried to stop the first one, and its stop failed"):
        assert ["stop", forgotten["short"]] in calls_for(home, forgotten["short"]), stop_and_remove_calls(home)
        assert background_entries(home, "stopped", forgotten["short"]) == [
            {"stopped": forgotten["short"], "args": ["stop", forgotten["short"]], "answers": []}]
    with and_("the second one was still stopped and then removed, with no force flag"):
        assert calls_for(home, other["short"]) == [["stop", other["short"]], ["rm", other["short"]]], \
            stop_and_remove_calls(home)
        assert_no_force_flag(home)
    with and_("GARDEN was still deleted"):
        assert_root_deleted(home, garden, planted)


def test_a_background_chat_whose_stop_fails_keeps_its_worktree_locked_with_its_branch_and_sam_sees_why(home, launch):
    with given("GARDEN, started with private-chat, with a background chat in the worktree hedge"):
        garden, planted = start_garden(home, launch)
        forgotten = background_from_garden(home, garden, "--worktree hedge 'trim the hedge'")
        assert forgotten["cwd"] == worktree_path(home, "hedge")
    with and_("Claude Code no longer knows it, so its stop fails"):
        forget_background_chat(home, forgotten["short"])
    with when("GARDEN ends"):
        assert garden.end() == 0
    with then("hub tried the stop and never removed the chat"):
        assert calls_for(home, forgotten["short"]) == [["stop", forgotten["short"]]], stop_and_remove_calls(home)
        assert_no_force_flag(home)
    with and_("hedge is still there with its branch and its lock"):
        path = worktree_path(home, "hedge")
        assert os.path.isdir(path) and has_branch(home, "worktree-hedge"), path
        assert any(line.startswith("locked") for line in worktree_blocks(home)[path]), worktree_blocks(home)
    with and_("sam sees the line that names hedge, its branch and the failed stop, and not the uncommitted-work line"):
        assert STOP_KEPT.format(path=path, branch="worktree-hedge") in launcher_said(garden), launcher_said(garden)
        assert KEPT.format(path=path, branch="worktree-hedge") not in launcher_said(garden)
    with and_("GARDEN was still deleted"):
        assert_root_deleted(home, garden, planted)


def test_a_background_chat_that_cannot_be_stopped_below_the_top_of_the_launchers_worktree_keeps_that_worktree_locked_with_a_line(
        home, launch):
    with given("GARDEN, started with private-chat --worktree plot, with a folder rows in plot"):
        garden, planted = start_garden(home, launch, "--worktree", "plot")
        plot = worktree_path(home, "plot")
        os.makedirs(os.path.join(plot, "rows"))
    with and_("a background chat started in plot/rows, which Claude Code then no longer knows, so its stop fails"):
        forgotten = background_in(home, garden, os.path.join(plot, "rows"), "'hoe the rows'")
        forget_background_chat(home, forgotten["short"])
    with when("GARDEN ends"):
        assert garden.end() == 0
    with then("hub tried the stop and never removed the chat"):
        assert calls_for(home, forgotten["short"]) == [["stop", forgotten["short"]]], stop_and_remove_calls(home)
    with and_("plot, which that chat may still use, stays with its branch and its lock"):
        assert os.path.isdir(plot) and has_branch(home, "worktree-plot"), plot
        assert any(line.startswith("locked") for line in worktree_blocks(home)[plot]), worktree_blocks(home)
    with and_("sam sees a line that names plot and the chat, and not the uncommitted-work line"):
        assert STOP_IN_KEPT.format(path=plot, branch="worktree-plot", short=forgotten["short"]) in \
            launcher_said(garden), launcher_said(garden)
        assert KEPT.format(path=plot, branch="worktree-plot") not in launcher_said(garden)
    with and_("GARDEN was still deleted"):
        assert_root_deleted(home, garden, planted)


def test_two_background_chats_in_one_worktree_where_one_stop_fails_keep_the_worktree_locked_skip_rm_for_both_end_the_stopped_one_and_keep_only_the_other_on_the_record_with_a_line_each(
        home, launch):
    with given("GARDEN, started with private-chat, with a background chat in the worktree hedge"):
        garden, planted = start_garden(home, launch)
        first = background_from_garden(home, garden, "--worktree hedge 'trim the hedge'")
        path = worktree_path(home, "hedge")
    # hedge's lock names the first chat's process, so hub records hedge only with the first chat. The second chat
    # runs in hedge with no worktree on its record, and its failed-stop line names hedge from its folder.
    with and_("a second background chat started in hedge too, which hub does not record with hedge"):
        answer = garden.tool("Bash", {"command": f"cd '{path}' && claude --bg 'rake under the hedge'"}, run=True)
        second = started_entry(home, answer["response"]["stdout"])
        assert second["cwd"] == path == first["cwd"]
    with and_("Claude Code no longer knows the second one, so its stop fails"):
        forget_background_chat(home, second["short"])
    with when("GARDEN ends"):
        assert garden.end() == 0
    with then("both were asked to stop, and claude rm ran for neither"):
        for child in (first, second):
            assert calls_for(home, child["short"]) == [["stop", child["short"]]], stop_and_remove_calls(home)
        assert_no_force_flag(home)
    with and_("hedge is still there with its branch and its lock, and sam sees the line that names hedge and the "
              "chat that could not be stopped"):
        assert os.path.isdir(path) and has_branch(home, "worktree-hedge"), path
        assert any(line.startswith("locked") for line in worktree_blocks(home)[path]), worktree_blocks(home)
        assert STOP_IN_KEPT.format(path=path, branch="worktree-hedge", short=second["short"]) in \
            launcher_said(garden), launcher_said(garden)
    with and_("the stopped chat was ended with its job folder, and sam sees that hedge stays for the other one"):
        assert not os.path.lexists(os.path.dirname(job_state_path(home, first))), first["short"]
        assert ENDED_KEPT.format(short=first["short"], reason="a background chat that could not be stopped still "
                                 "uses its worktree") in launcher_said(garden), launcher_said(garden)
    with and_("the chat that could not be stopped has its own kept line and alone stays on GARDEN's record"):
        assert CHILD_KEPT.format(short=second["short"], reason="it could not be stopped") in launcher_said(garden), \
            launcher_said(garden)
        assert listed_under(home, garden) == [second["started"]], root_record(home, garden)
    with and_("GARDEN was still deleted"):
        assert_root_deleted(home, garden, planted)


def test_a_background_chat_that_cannot_be_stopped_and_whose_job_state_names_the_launchers_worktree_keeps_it_locked_with_a_line(
        home, launch):
    with given("GARDEN, started with private-chat --worktree plot"):
        garden, planted = start_garden(home, launch, "--worktree", "plot")
        plot = worktree_path(home, "plot")
    with and_("a background chat started in the repo's main folder, which later entered plot, so its job state "
              "names plot"):
        wanderer = background_in(home, garden, os.path.realpath(home.work), "'weed the plot'")
        with open(job_state_path(home, wanderer)) as handle:
            job = json.load(handle)
        write_file(job_state_path(home, wanderer), json.dumps(dict(job, worktreePath=plot,
                                                                   worktreeBranch="worktree-plot")))
    with and_("Claude Code no longer knows it, so its stop fails"):
        forget_background_chat(home, wanderer["short"])
    with when("GARDEN ends"):
        assert garden.end() == 0
    with then("hub tried the stop and never removed the chat"):
        assert calls_for(home, wanderer["short"]) == [["stop", wanderer["short"]]], stop_and_remove_calls(home)
    with and_("plot, which that chat may still use, stays with its branch and its lock"):
        assert os.path.isdir(plot) and has_branch(home, "worktree-plot"), plot
        assert any(line.startswith("locked") for line in worktree_blocks(home)[plot]), worktree_blocks(home)
    with and_("sam sees a line that names plot and the chat"):
        assert STOP_IN_KEPT.format(path=plot, branch="worktree-plot", short=wanderer["short"]) in \
            launcher_said(garden), launcher_said(garden)
    with and_("GARDEN was still deleted"):
        assert_root_deleted(home, garden, planted)


def test_when_hub_cannot_tell_the_worktree_of_a_chat_it_could_not_stop_no_worktree_is_removed_and_sam_sees_each_one_kept(
        home, launch):
    with given("GARDEN, started with private-chat --worktree plot"):
        garden, planted = start_garden(home, launch, "--worktree", "plot")
        plot = worktree_path(home, "plot")
    with and_("a background chat in the clean worktree hedge, which stops as it should"):
        tidy = background_in(home, garden, os.path.realpath(home.work), "--worktree hedge 'trim the hedge'")
        hedge = worktree_path(home, "hedge")
        assert tidy["cwd"] == hedge
    with and_("a background chat started in the folder porch, which is then taken away, and which Claude Code no "
              "longer knows, so its stop fails"):
        porch = os.path.join(home.root, "porch")
        os.makedirs(porch)
        lost = background_in(home, garden, porch, "'sweep the porch'")
        os.rmdir(porch)
        forget_background_chat(home, lost["short"])
    with when("GARDEN ends"):
        assert garden.end() == 0
    with then("both chats were asked to stop, and claude rm ran for neither"):
        for child in (tidy, lost):
            assert calls_for(home, child["short"]) == [["stop", child["short"]]], stop_and_remove_calls(home)
        assert_no_force_flag(home)
    with and_("plot and hedge both stay with their branches, and plot keeps its lock"):
        assert os.path.isdir(plot) and has_branch(home, "worktree-plot"), plot
        assert os.path.isdir(hedge) and has_branch(home, "worktree-hedge"), hedge
        assert any(line.startswith("locked") for line in worktree_blocks(home)[plot]), worktree_blocks(home)
    with and_("sam sees that plot stays and why, and that the stopped chat was ended and hedge kept"):
        reason = "hub could not tell which worktree a background chat that could not be stopped still uses"
        assert UNKNOWN_KEPT.format(path=plot, branch="worktree-plot") in launcher_said(garden), launcher_said(garden)
        assert ENDED_KEPT.format(short=tidy["short"], reason=reason) in launcher_said(garden), launcher_said(garden)
        assert not os.path.lexists(os.path.dirname(job_state_path(home, tidy))), tidy["short"]
    with and_("GARDEN was still deleted"):
        assert_root_deleted(home, garden, planted)


def test_a_stopped_background_chat_whose_recorded_short_is_not_its_id_prefix_keeps_the_job_folder_of_that_name_with_a_doctor_line(
        home, launch):
    with given("GARDEN, started with private-chat, with a background chat in the worktree hedge, which has a new "
               "file"):
        garden, planted = start_garden(home, launch)
        child = background_from_garden(home, garden, "--worktree hedge 'trim the hedge'")
        write_file(os.path.join(worktree_path(home, "hedge"), "notes.txt"), "prune in spring\n")
    with and_("GARDEN's record and Claude Code both name that chat by porch123, which is not its id's prefix, and "
              "jobs/porch123 holds another chat's state"):
        other_job = os.path.join(claude_folder(home), "jobs", "porch123", "state.json")
        write_file(other_job, json.dumps({"prompt": "paint the porch"}))
        record = root_record(home, garden)
        home.write_json(record_path(home, garden.session), dict(record, children=[
            dict(entry, short="porch123") if entry.get("id") == child["started"] else entry
            for entry in record.get("children", [])]))
        listing = home.env["HUB_FAKE_LISTING"] + ".bg.jsonl"
        renamed = [dict(entry, short="porch123") if entry.get("short") == child["short"] else entry
                   for entry in background_log(home)]
        write_file(listing, "".join(json.dumps(entry) + "\n" for entry in renamed))
    with when("GARDEN ends"):
        assert garden.end() == 0
    with then("hub stopped the chat by that name and ran no claude rm, because hedge holds work"):
        assert calls_for(home, "porch123") == [["stop", "porch123"]], stop_and_remove_calls(home)
    with and_("jobs/porch123 is still there with the other chat's state"):
        assert os.path.exists(other_job), other_job
    with and_("the doctor says hub kept the chat's job folder and why, and not that it kept all of its files"):
        with open(os.path.join(home.state, "doctor.log")) as handle:
            lines = [line.strip().partition(" ")[2] for line in handle if child["started"] in line]
        assert lines == [f"hub kept the job folder of private chat {child['started']}, because its job folder is not "
                         "named by its id."], lines
    with and_("GARDEN was still deleted"):
        assert_root_deleted(home, garden, planted)


def test_a_stopped_background_chat_whose_job_state_names_another_id_with_the_same_start_or_no_id_keeps_its_job_folder_with_a_doctor_line(
        home, launch):
    with given("GARDEN, started with private-chat, with a background chat in the worktree hedge and one in fence, "
               "each with a new file"):
        garden, planted = start_garden(home, launch)
        twin = background_from_garden(home, garden, "--worktree hedge 'trim the hedge'")
        nameless = background_from_garden(home, garden, "--worktree fence 'paint the fence'")
        for name in ("hedge", "fence"):
            write_file(os.path.join(worktree_path(home, name), "notes.txt"), "prune in spring\n")
    with and_("hedge's job state names another chat whose id starts with the same eight characters, and fence's "
              "names no chat at all"):
        other = twin["short"] + "-0000-4000-8000-000000000000"
        assert other != twin["started"]
        states = {}
        for child in (twin, nameless):
            with open(job_state_path(home, child)) as handle:
                job = {key: value for key, value in json.load(handle).items() if key != "sessionId"}
            states[child["short"]] = dict(job, sessionId=other) if child is twin else job
            write_file(job_state_path(home, child), json.dumps(states[child["short"]]))
    with when("GARDEN ends"):
        assert garden.end() == 0
    with then("hub stopped each chat and ran no claude rm, because each worktree holds work"):
        for child in (twin, nameless):
            assert calls_for(home, child["short"]) == [["stop", child["short"]]], stop_and_remove_calls(home)
    with and_("both job folders stay with the state each held"):
        for child in (twin, nameless):
            with open(job_state_path(home, child)) as handle:
                assert json.load(handle) == states[child["short"]], child["short"]
    with and_("the doctor says for each that hub kept its job folder and why, sam sees that neither was fully "
              "ended, and both stay on GARDEN's record"):
        work = OWN_WORK
        for child in (twin, nameless):
            assert kept_job_folder_lines(home, child) == [JOB_FOLDER_KEPT.format(id=child["started"])], \
                doctor_lines(home)
            assert CHILD_KEPT.format(short=child["short"], reason=work) in launcher_said(garden), \
                launcher_said(garden)
        assert listed_under(home, garden) == [twin["started"], nameless["started"]], root_record(home, garden)
    with and_("GARDEN was still deleted"):
        assert_root_deleted(home, garden, planted)


def test_a_background_chats_large_output_goes_with_gardens_delete_and_its_own_session_end_notes_no_kept_files(
        home, launch):
    with given("GARDEN, started with private-chat, with a background chat"):
        garden, planted = start_garden(home, launch)
        child = background_from_garden(home, garden, "'count the seed rows'")
    with when("the background chat's Bash call leaves a large output"):
        output = large_output_from_child(home, child, "rows")
    with then("the output is on GARDEN's record, and still on disk while GARDEN runs"):
        assert output in root_record(home, garden).get("recorded", []), root_record(home, garden)
        assert os.path.exists(output)
    with when("GARDEN ends, and the stop runs the background chat's own SessionEnd"):
        assert garden.end() == 0
        assert background_entries(home, "stopped", child["short"])[0]["answers"]
    with then("the output is gone, with its tool-results folder and the folder above it"):
        assert not os.path.exists(output)
        assert not os.path.exists(os.path.dirname(os.path.dirname(output)))
    with and_("no doctor line says hub kept the files of any chat"):
        assert kept_files_lines(home) == []
    with and_("GARDEN was deleted"):
        assert_root_deleted(home, garden, planted)


def test_after_clear_an_earlier_background_chat_stays_private_one_from_the_cleared_chat_is_private_at_once_and_the_launchers_end_stops_and_removes_all(
        home, launch):
    with given("GARDEN, started with private-chat, with one background chat"):
        garden, planted = start_garden(home, launch)
        earlier = background_from_garden(home, garden, "'rake the leaves'")
    with when("sam runs /clear"):
        cleared = garden.send(clear=True)
        assert cleared["id"] != garden.session
        assert record_state(home, garden.session) == "deleted"
    with and_("the earlier background chat's own shell starts one more"):
        nested = background_from_child(home, earlier, "'bag the leaves'")
    with then("that one carries GARDEN's marks, is listed under GARDEN and is not stored"):
        assert_private_child(home, garden, nested)
    with when("the chat /clear made starts a background chat"):
        late = background_from_garden(home, garden, "'sweep the porch'")
    with then("it carries GARDEN's marks at once, is listed under GARDEN and is not stored"):
        assert_private_child(home, garden, late)
    with when("that late chat's Bash call leaves a large output"):
        output = large_output_from_child(home, late, "porch")
    with then("the output is on GARDEN's record"):
        assert output in root_record(home, garden).get("recorded", []), root_record(home, garden)
    with when("the launcher ends"):
        assert garden.end() == 0
    with then("all three background chats got claude stop and then claude rm, with no force flag"):
        for entry in (earlier, nested, late):
            assert calls_for(home, entry["short"]) == [["stop", entry["short"]], ["rm", entry["short"]]], \
                stop_and_remove_calls(home)
        assert_no_force_flag(home)
    with and_("the late chat's output is gone, GARDEN stays deleted, and its record lists no chat any more"):
        assert not os.path.exists(output)
        assert_root_deleted(home, garden, planted)
        assert "children" not in root_record(home, garden), root_record(home, garden)
    with and_("no doctor line says hub kept the files of any chat"):
        assert kept_files_lines(home) == []


def test_the_end_deletes_each_stopped_background_chats_own_files_keeps_look_alike_names_and_keeps_the_files_of_one_whose_stop_failed_with_a_doctor_line(
        home, launch):
    with given("GARDEN, started with private-chat, with a background chat, its nested chat and one more"):
        garden, planted = start_garden(home, launch)
        child = background_from_garden(home, garden, "'water the plum tree'")
        nested = background_from_child(home, child, "'count the seed packets'")
        forgotten = background_from_garden(home, garden, "'trim the hedge'")
    with and_("each one left its own files under its id, beside look-alike names and SHED's files"):
        child_files, child_others = plant_child_files(home, child)
        nested_files, nested_others = plant_child_files(home, nested)
        forgotten_files, forgotten_others = plant_child_files(home, forgotten)
    with and_("Claude Code no longer knows the last one, so its stop fails"):
        forget_background_chat(home, forgotten["short"])
    with when("GARDEN ends"):
        assert garden.end() == 0
    with then("the files under the ids of the two stopped chats are gone"):
        assert [path for path in child_files + nested_files if os.path.lexists(path)] == []
    with and_("every look-alike name and SHED's files stay"):
        others = child_others + nested_others + forgotten_others
        assert [path for path in others if not os.path.exists(path)] == []
    with and_("the chat whose stop failed keeps its files, and the doctor names it and why"):
        assert [path for path in forgotten_files if not os.path.exists(path)] == []
        assert [line.strip().partition(" ")[2] for line in kept_files_lines(home)] == [
            f"hub kept the files of private chat {forgotten['started']}, because it could not be stopped."], \
            kept_files_lines(home)
    with and_("GARDEN was deleted after them"):
        assert_root_deleted(home, garden, planted)


# the sweep at the next chat start

PORCH = "00000000-0000-4000-8000-00000000e005"


def gone_pid():
    """The pid of a process that ran and was reaped, so no process has it now."""
    process = subprocess.Popen(["true"])
    process.wait()
    return process.pid


def crashed_record(home, session, claude_dir=None, **extra):
    """A running record whose chat process is gone, as a crash leaves it, with one file planted under its id in
    its Claude folder. Returns that file."""
    claude_dir = claude_dir or os.path.realpath(claude_folder(home))
    home.write_json(record_path(home, session), {"id": session, "state": "running", "claude_dir": claude_dir,
                                                 "pid": gone_pid(), "start": "us:1", **extra})
    path = os.path.join(claude_dir, "session-env", session)
    plant(path)
    return path


def kill_launcher_then_claude(garden):
    """SIGKILL to GARDEN's launcher and then to its claude, so nothing sends an end or runs the launcher's end."""
    os.kill(garden.process.pid, signal.SIGKILL)
    garden.process.wait(timeout=30)
    os.kill(garden.pid, signal.SIGKILL)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and process_runs(garden.pid):
        time.sleep(0.2)
    assert not process_runs(garden.pid)


def test_the_next_chat_start_deletes_a_crashed_garden_and_its_recorded_large_output_skips_its_own_record_one_under_another_claude_folder_and_one_with_a_background_chat_or_worktree_drops_a_starting_record_with_its_files_kept_and_a_failed_listing_deletes_nothing(
        home, chats, launch):
    with given("GARDEN, started with private-chat, with one large output it recorded, and its day beside SHED's "
               "files and look-alike names"):
        garden, planted = start_garden(home, launch)
        output = garden.tool("Bash", {"command": "cat seed-rows.csv"}, large=True)["path"]
        assert output in root_record(home, garden).get("recorded", []), root_record(home, garden)
        plant_the_day(home, garden.session)
    with and_("a starting record whose launcher is gone, and crashed records with a background chat, with a "
              "worktree and under another Claude folder, each with a file under its id"):
        starting = str(uuid.uuid4())
        home.write_json(record_path(home, starting), {"id": starting, "state": "starting",
                                                      "claude_dir": os.path.realpath(claude_folder(home)),
                                                      "launcher_pid": gone_pid(), "launcher_start": "us:1"})
        starting_file = os.path.join(claude_folder(home), "session-env", starting)
        plant(starting_file)
        with_child, with_worktree, elsewhere = (str(uuid.uuid4()) for _ in range(3))
        child_file = crashed_record(home, with_child, children=[{"id": str(uuid.uuid4()), "short": "frost1",
                                                                 "cwd": home.work}])
        worktree_file = crashed_record(home, with_worktree, worktree=worktree_path(home, "seed-order"))
        elsewhere_file = crashed_record(home, elsewhere, os.path.realpath(os.path.join(home.root, "other-claude")))
    with and_("DOCS, started from GARDEN's shell, with a large output on GARDEN's record"):
        docs = chat_from_shell(home, chats, "DOCS", variable=garden.session)
        large_output_in(home, chats, docs, "docs")
        assert [entry["id"] for entry in root_record(home, garden).get("child_outputs", [])] == [docs.session]
        before = snapshot(home)
    with when("GARDEN's launcher and then its claude are killed with SIGKILL, so nothing sends an end, and DOCS too"):
        kill_launcher_then_claude(garden)
        os.kill(docs.pid, signal.SIGKILL)
        docs.process.wait(timeout=30)
    with and_("LOBBY starts while Claude Code's chat listing fails"):
        chats.set_listing([], exit_code=1)
        chats.start("LOBBY", title="LOBBY")
    with then("nothing is deleted, GARDEN's record still says running, and the doctor names GARDEN and why"):
        assert_only_removed(before, snapshot(home), [])
        assert record_state(home, garden.session) == "running"
        assert any(line.strip().partition(" ")[2].startswith(
            f"hub kept the files of private chat {garden.session}, because the chat listing failed")
            for line in kept_files_lines(home)), kept_files_lines(home)
    with and_("DOCS's output stays on the record, and the doctor names DOCS and why"):
        assert [entry["id"] for entry in root_record(home, garden).get("child_outputs", [])] == [docs.session]
        assert [line.startswith(CHILD_OUTPUTS_KEPT.format(child=docs.session, root=garden.session)
                                + "the chat listing failed (") for line in child_output_lines(home)] == [True], \
            child_output_lines(home)
    with and_("the starting record is dropped, since its chat never became private, and its file stays"):
        assert not os.path.exists(record_path(home, starting))
        assert os.path.exists(starting_file)
    with when("the listing works again and SHED starts"):
        chats.set_listing([])
        chats.start(SHED, title="SHED")
    with then("GARDEN's per-id paths and its recorded output are gone with the output's folders, which it left "
              "empty, and nothing else changed, SHED's files and the look-alike names included"):
        output_folder = os.path.dirname(os.path.dirname(output))
        docs_folder = os.path.join(claude_folder(home), "projects", project_name(home.work), "folder-docs")
        assert_only_removed(before, snapshot(home), per_id_paths(home, garden.session) + [output_folder, docs_folder])
        assert not os.path.exists(planted)
    with and_("GARDEN's record is marked deleted, with no large outputs of DOCS left on it"):
        assert record_state(home, garden.session) == "deleted"
        assert "child_outputs" not in root_record(home, garden), root_record(home, garden)
    with and_("the crashed records with a background chat or a worktree keep their files and still say running, "
              "since only their launcher's end may stop that chat or end that worktree"):
        assert [os.path.exists(path) for path in (child_file, worktree_file)] == [True, True]
        assert [record_state(home, session) for session in (with_child, with_worktree)] == ["running", "running"]
    with and_("the record under another Claude folder keeps its file and still says running"):
        assert os.path.exists(elsewhere_file) and record_state(home, elsewhere) == "running"
    with when("PORCH, whose own record is crashed too, starts"):
        porch_file = crashed_record(home, PORCH)
        chats.start(PORCH, title="PORCH")
    with then("GARDEN's deleted record is dropped"):
        assert not os.path.exists(record_path(home, garden.session))
    with and_("PORCH's own record and file stay, since a chat's start never deletes the chat itself"):
        assert os.path.exists(porch_file) and record_state(home, PORCH) == "running"


# The sweep of a chat start, with a background chat arming on the crashed record after the sweep planned to delete it
# and before the delete takes the locks.
ARMED_AFTER_PLAN = "\n".join([
    "import sys",
    "sys.path.insert(0, sys.argv[1])",
    "from hub import files, private_chats",
    "session, child, cwd = sys.argv[2:5]",
    "read_all = private_chats.read_all",
    "def planned_then_armed():",
    "    records = read_all()",
    "    record = private_chats.read(session)",
    "    files.write_json(private_chats.record_path(session),",
    "                     dict(record, children=[{'id': child, 'short': 'frost1', 'cwd': cwd}]))",
    "    return records",
    "private_chats.read_all = planned_then_armed",
    "private_chats.sweep(sys.argv[5])"])


def test_a_crashed_record_that_gains_a_background_chat_after_the_sweep_planned_its_delete_keeps_its_files(home, chats):
    with given("hub, a working chat listing and SHED's crashed record with no background chat"):
        with_fake_claude(home)
        chats.set_listing([])
        shed_file = crashed_record(home, SHED)
        child = str(uuid.uuid4())
    with when("PORCH's start sweeps, and a background chat arms on SHED's record between the plan and the delete"):
        subprocess.run([sys.executable, "-I", "-c", ARMED_AFTER_PLAN, os.path.join(home.plugin, "lib"), SHED, child,
                        home.work, PORCH], env=home.env, capture_output=True, timeout=60, check=True)
    with then("SHED's file stays, and its record still says running and lists the background chat"):
        assert os.path.exists(shed_file)
        assert record_state(home, SHED) == "running"
        with open(record_path(home, SHED)) as handle:
            assert [entry.get("id") for entry in json.load(handle).get("children", [])] == [child]


def test_after_clear_a_crash_of_the_new_chat_and_the_launcher_keeps_the_new_chats_files_at_the_next_chat_start_and_the_doctor_names_gardens_record(
        home, chats, launch):
    with given("GARDEN, started with private-chat, and sam runs /clear in it"):
        garden, _ = start_garden(home, launch)
        new = garden.send(clear=True)["id"]
    with and_("GARDEN's record says deleted and lists the new chat, whose files are there"):
        assert record_state(home, garden.session) == "deleted"
        assert [child.get("id") for child in root_record(home, garden).get("children", [])] == [new]
        before = snapshot(home)
        assert [path for path in before if new in os.path.basename(path)]
    with when("the launcher and then the claude of the new chat are killed with SIGKILL, so nothing sends an end"):
        kill_launcher_then_claude(garden)
    with and_("SHED starts"):
        chats.start(SHED, title="SHED")
    with then("nothing is deleted, and GARDEN's record still says deleted and lists the new chat"):
        assert_only_removed(before, snapshot(home), [])
        assert record_state(home, garden.session) == "deleted"
        assert [child.get("id") for child in root_record(home, garden).get("children", [])] == [new]
    with when("sam runs hub doctor"):
        doctor = home.step("doctor", check=False).stdout
    with then("the doctor names GARDEN's record and says the files of the chats it lists may be left"):
        line = (f"private chat {garden.session} is deleted, but its launcher is gone and "
                f"{record_path(home, garden.session)} still lists the chat /clear made or background chats, so hub "
                "did not delete their files. Some of them may still be left.")
        assert line in doctor, doctor


def test_a_garden_whose_claude_dies_while_its_launcher_is_stopped_and_a_chat_whose_process_stays_a_zombie_are_deleted_at_the_next_chat_start_and_the_launcher_then_exits(
        home, chats, launch):
    with given("GARDEN, started with private-chat"):
        garden, planted = start_garden(home, launch)
    with and_("SHED's crashed record, which names a process that has exited and that nothing reaps, with its start"):
        zombie = subprocess.Popen(["true"])
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not process_stat(zombie.pid).startswith("Z"):
            time.sleep(0.1)
        assert process_stat(zombie.pid).startswith("Z"), process_stat(zombie.pid)
        shed_file = crashed_record(home, SHED, pid=zombie.pid, start=process_start(home, zombie.pid))
    with when("GARDEN's launcher is stopped with SIGSTOP and its claude killed with SIGKILL, so the launcher cannot "
              "reap it"):
        os.kill(garden.process.pid, signal.SIGSTOP)
        os.kill(garden.pid, signal.SIGKILL)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and process_stat(garden.pid)[:1] not in ("", "Z"):
            time.sleep(0.1)
        assert process_stat(garden.pid)[:1] in ("", "Z"), process_stat(garden.pid)  # macOS hides it, Linux shows Z
    with and_("PORCH starts"):
        chats.start(PORCH, title="PORCH")
    with then("GARDEN is deleted, since its claude has exited and cannot write"):
        assert_root_deleted(home, garden, planted)
    with and_("SHED is deleted too, since a zombie has exited and cannot write"):
        assert not os.path.exists(shed_file) and record_state(home, SHED) == "deleted"
        zombie.wait()
    with when("the launcher goes on with SIGCONT"):
        os.kill(garden.process.pid, signal.SIGCONT)
    with then("it exits with its claude's SIGKILL, and GARDEN's record stays deleted"):
        assert garden.finish() == 128 + signal.SIGKILL
        assert record_state(home, garden.session) == "deleted"


def uninstall_from(home, session):
    """hub's uninstall as a command in the chat with this id runs it, with the id in the environment."""
    saved = dict(home.env)
    home.env["CLAUDE_CODE_SESSION_ID"] = session
    try:
        return home.step("uninstall").stdout
    finally:
        home.env.clear()
        home.env.update(saved)


def test_uninstall_first_deletes_a_crashed_garden_and_its_recorded_large_output_and_names_a_running_chat_one_with_a_background_chat_and_the_calling_chats_own_record_whose_files_stay(
        home, chats, launch):
    with given("GARDEN, started with private-chat, with one large output it recorded"):
        garden, planted = start_garden(home, launch)
        output = garden.tool("Bash", {"command": "cat seed-rows.csv"}, large=True)["path"]
        assert output in root_record(home, garden).get("recorded", []), root_record(home, garden)
    with and_("a record whose chat still runs, a crashed record with a background chat and PORCH's own crashed "
              "record, each with a file under its id"):
        running = str(uuid.uuid4())
        running_file = crashed_record(home, running, pid=os.getpid(), start=process_start(home, os.getpid()))
        with_child = str(uuid.uuid4())
        child_file = crashed_record(home, with_child, children=[{"id": str(uuid.uuid4()), "short": "frost2",
                                                                 "cwd": home.work}])
        porch_file = crashed_record(home, PORCH)
    with when("GARDEN's launcher and then its claude are killed with SIGKILL, so nothing sends an end"):
        kill_launcher_then_claude(garden)
    with and_("sam uninstalls hub from PORCH"):
        printed = uninstall_from(home, PORCH)
    with then("GARDEN's per-id paths and its recorded output are gone"):
        assert [path for path in [*per_id_paths(home, garden.session), planted, output]
                if os.path.lexists(path)] == []
    with and_("the other three keep their files, PORCH's own included, since uninstall never deletes the chat it "
              "runs in"):
        assert [os.path.exists(path) for path in (running_file, child_file, porch_file)] == [True, True, True]
    with and_("one line names each of the three with its Claude folder, and GARDEN, whose files went, has none"):
        lines = printed.splitlines()
        named = {session: [line for line in lines if session in line] for session in (running, with_child, PORCH)}
        assert all(len(found) == 1 and os.path.realpath(claude_folder(home)) in found[0]
                   for found in named.values()), named
        assert garden.session not in printed, printed


# a chat started from a private chat's shell with no start token, such as a plain `claude`

CHILD_OUTPUTS_KEPT = "hub kept the large outputs of chat {child} started from private chat {root}, because "


def chat_from_shell(home, chats, name, variable=None, skip_history="1"):
    """A live chat started as a `claude` typed in a private chat's shell. It gets the root's id in the variable and
    the history switch, but no start token, so it stays a normal chat. A value of None leaves that variable out."""
    saved = dict(home.env)
    for key, value in ((VARIABLE, variable), (SKIP_HISTORY, skip_history)):
        if value is None:
            home.env.pop(key, None)
        else:
            home.env[key] = value
    try:
        return chats.start(name, title=name, live=True, commands=True)
    finally:
        home.env.clear()
        home.env.update(saved)


def large_output_in(home, chats, chat, name, path=None):
    """A Bash call of the chat whose output Claude Code saved as a large one, at path or under the chat's project,
    and its PostToolUse hook run through pre_check.sh as the chat's own child. Returns the path."""
    path = path or os.path.join(os.path.realpath(claude_folder(home)), "projects", project_name(home.work),
                                f"folder-{name}", "tool-results", f"bash-{name}.txt")
    plant(path, "rows of seed packets from garden.example.com\n" * 100)
    data = chats.input(chat.session, "PostToolUse", "Bash", {"command": "cat seed-rows.csv"},
                       tool_response={"stdout": "rows of seed packets", "stderr": "", "interrupted": False,
                                      "persistedOutputPath": path})
    input_file = os.path.join(home.root, f"post-{name}.json")
    home.write_json(input_file, data)
    pre_check = os.path.join(home.plugin, "lib", "hub", "pre_check.sh")
    command = f"exec sh {shlex.quote(pre_check)} PostToolUse < {shlex.quote(input_file)}"  # exec: one shell less
    code, _, stderr = chat.run(["sh", "-c", command])
    assert code == 0, stderr
    errors = os.path.join(home.state, "errors.log")
    assert not os.path.exists(errors), open(errors).read()
    return path


def child_outputs(home, garden):
    return root_record(home, garden).get("child_outputs", [])


def child_output_lines(home):
    return [line.strip().partition(" ")[2] for line in doctor_lines(home) if "kept the large outputs" in line]


def test_a_chat_started_from_gardens_shell_with_no_start_token_gets_its_large_outputs_on_gardens_record_only_with_gardens_id_and_the_history_switch_and_only_in_their_exact_shape(
        home, chats, launch):
    with given("GARDEN, started with private-chat, and a running record under another Claude folder"):
        garden, _ = start_garden(home, launch)
        other = str(uuid.uuid4())
        crashed_record(home, other, os.path.realpath(os.path.join(home.root, "other-claude")))
        with open(record_path(home, other)) as handle:
            other_record = json.load(handle)
    with when("LOBBY, started from GARDEN's shell with its id and the history switch, leaves a large output twice"):
        lobby = chat_from_shell(home, chats, "LOBBY", variable=garden.session)
        output = large_output_in(home, chats, lobby, "lobby")
        large_output_in(home, chats, lobby, "lobby")
    with then("GARDEN's record holds one entry for LOBBY's process with the path once"):
        assert child_outputs(home, garden) == [{"id": lobby.session, "pid": lobby.pid,
                                                "start": process_start(home, lobby.pid), "recorded": [output]}]
        assert output not in root_record(home, garden).get("recorded", [])
    with when("chats with no root id, with no history switch, with the id of a chat that has no record and with "
              "the id of the record under another Claude folder each leave a large output"):
        stray = str(uuid.uuid4())
        outside = [large_output_in(home, chats, chat_from_shell(home, chats, name, variable=variable,
                                                                skip_history=switch), name.lower())
                   for name, variable, switch in (("WEB", None, "1"), ("API", garden.session, None),
                                                  ("MAIL", stray, "1"), ("CI", other, "1"))]
    with then("nothing more is recorded, no record appears for the stray id, and the other record is unchanged"):
        assert [entry["id"] for entry in child_outputs(home, garden)] == [lobby.session]
        assert [path for path in outside if path in json.dumps(root_record(home, garden))] == []
        assert not os.path.exists(record_path(home, stray))
        with open(record_path(home, other)) as handle:
            assert json.load(handle) == other_record
        assert all(os.path.exists(path) for path in outside)
    with when("a chat with GARDEN's own id and variable leaves a large output"):
        own = large_output_in(home, chats, chat_from_shell(home, chats, garden.session, variable=garden.session),
                              "own")
    with then("it goes on GARDEN's own recorded list, not on the list of chats started from it"):
        assert own in root_record(home, garden).get("recorded", []), root_record(home, garden)
        assert [entry["recorded"] for entry in child_outputs(home, garden)] == [[output]]
    with when("LOBBY names paths one level too deep, one level short, outside the Claude folder and with .."):
        project = os.path.join(os.path.realpath(claude_folder(home)), "projects", project_name(home.work))
        odd = [os.path.join(project, "folder-deep", "tool-results", "more", "bash-deep.txt"),
               os.path.join(project, "tool-results", "bash-short.txt"),
               os.path.join(home.root, "elsewhere", "projects", "shed", "folder-out", "tool-results", "bash-out.txt"),
               os.path.join(project, "folder-up", "..", "folder-dots", "tool-results", "bash-dots.txt")]
        for index, path in enumerate(odd):
            large_output_in(home, chats, lobby, f"odd{index}", path=path)
    with then("none of them is recorded, and their files stay"):
        assert [entry["recorded"] for entry in child_outputs(home, garden)] == [[output]]
        assert all(os.path.exists(path) for path in odd)


def test_the_large_outputs_of_chats_started_from_gardens_shell_go_once_each_chat_has_ended_at_gardens_end_or_at_a_later_chat_start_and_a_failed_listing_keeps_them_with_a_line(
        home, chats, launch):
    with given("GARDEN, started with private-chat, and LOBBY and DOCS started from its shell, each with a large "
               "output"):
        garden, planted = start_garden(home, launch)
        lobby = chat_from_shell(home, chats, "LOBBY", variable=garden.session)
        docs = chat_from_shell(home, chats, "DOCS", variable=garden.session)
        lobby_output = large_output_in(home, chats, lobby, "lobby")
        docs_output = large_output_in(home, chats, docs, "docs")
        docs_entry = next(entry for entry in child_outputs(home, garden) if entry["id"] == docs.session)
    with when("LOBBY ends, then GARDEN's launcher ends"):
        lobby.end()
        assert garden.end() == 0
    with then("LOBBY's output, its folders and its entry are gone"):
        assert not os.path.exists(os.path.dirname(os.path.dirname(lobby_output)))
        assert child_outputs(home, garden) == [docs_entry]
    with and_("DOCS's output stays while DOCS runs, GARDEN is deleted, and no line says hub kept anything"):
        assert os.path.exists(docs_output)
        assert_root_deleted(home, garden, planted)
        assert child_output_lines(home) == [] and kept_files_lines(home) == []
    with when("SHED starts while DOCS still runs"):
        chats.start(SHED, title="SHED")
    with then("everything stays"):
        assert os.path.exists(docs_output) and child_outputs(home, garden) == [docs_entry]
    with when("DOCS ends, and PORCH starts while Claude Code's chat listing fails"):
        docs.end()
        chats.set_listing([], exit_code=1)
        chats.start(PORCH, title="PORCH")
    with then("DOCS's output and entry stay, and the doctor names DOCS, GARDEN and why"):
        assert os.path.exists(docs_output) and child_outputs(home, garden) == [docs_entry]
        assert [line.startswith(CHILD_OUTPUTS_KEPT.format(child=docs.session, root=garden.session)
                                + "the chat listing failed (") for line in child_output_lines(home)] == [True], \
            child_output_lines(home)
    with when("the listing works again and WEB starts"):
        chats.set_listing([])
        chats.start("WEB", title="WEB")
    with then("DOCS's output and its folders are gone, and the record stays without the entry"):
        assert not os.path.exists(os.path.dirname(os.path.dirname(docs_output)))
        assert record_state(home, garden.session) == "deleted"
        assert "child_outputs" not in root_record(home, garden), root_record(home, garden)
    with when("API starts"):
        chats.start("API", title="API")
    with then("GARDEN's record is dropped"):
        assert not os.path.exists(record_path(home, garden.session))
