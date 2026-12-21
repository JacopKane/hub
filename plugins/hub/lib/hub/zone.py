"""Checks who could read a file before a chat writes it.

The learn skill runs `zone <path> --for sync` before each write. The first
line of the answer is the bare word `ok` or `ask`, and the text for the chat
follows. `ok` means the file's folder stays on this machine. `ask` comes with
one question for the user, to keep the file in the chat's memory folder or
skip it. When the memory folder would be shared too, the question offers to
show the rule in the chat instead. The check only reads, so it writes nothing.
"""
import os
import re
import subprocess

from . import files

TEXT_DIR = os.path.join(files.PARTS_DIR, "core", "text")
GIT_TIMEOUT = 10
# git prints this when a folder is in no repo, so the folder stays on this machine.
NO_REPO = "(or any of the parent directories)"
# The user name and token some remotes carry, as in https://sam:token@example.com/...
USER_IN_URL = re.compile(r"(?<=://)[^/@\s]+@")
# The git variables that name config files. The check keeps them.
CONFIG_FILES = ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM")


def text(file_name, **values):
    with open(os.path.join(TEXT_DIR, file_name), encoding="utf-8") as handle:
        return handle.read().strip().format(**values)


def quiet_env():
    """The environment without git's own variables, so a chat's GIT_DIR never points git at another repo.

    The variables that name config files stay, so the check reads the config the user's own git reads.
    LC_ALL=C keeps git's messages in English, so NO_REPO can be found in them.
    """
    kept = {name: value for name, value in os.environ.items()
            if not name.startswith("GIT_") or name in CONFIG_FILES}
    return {**kept, "LC_ALL": "C"}


def git(folder, *args):
    """The finished git call in this folder, or None when git could not run."""
    try:
        return subprocess.run(["git", *args], cwd=folder, env=quiet_env(), capture_output=True, text=True,
                              timeout=GIT_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None


def nearest_folder(path):
    """The folder of the path, or its nearest parent that exists."""
    folder = os.path.dirname(path)
    while not os.path.isdir(folder) and os.path.dirname(folder) != folder:
        folder = os.path.dirname(folder)
    return folder


def remote_urls(listed):
    """The URLs in `git config --get-regexp` lines, each without a user name or token."""
    return [USER_IN_URL.sub("", line.split(None, 1)[1]) for line in listed.splitlines() if len(line.split(None, 1)) == 2]


def reach(path):
    """("local", None), ("share", the first remote) or ("unknown", None) for the folder the path would be in."""
    real = os.path.realpath(path)
    folder = nearest_folder(real)
    top = git(folder, "rev-parse", "--show-toplevel")
    if top is None:
        return "unknown", None
    if top.returncode != 0:
        return ("local", None) if NO_REPO in top.stderr else ("unknown", None)
    # Every config git reads in this folder, with the files they include, as `git push` would see them.
    listed = git(folder, "config", "--includes", "--get-regexp", r"^remote\..*\.url$")
    if listed is None or listed.returncode not in (0, 1):
        return "unknown", None
    urls = remote_urls(listed.stdout)
    if not urls:
        return "local", None
    ignored = git(folder, "-c", "core.fsmonitor=false", "check-ignore", "-q", "--", real)
    if ignored is not None and ignored.returncode == 0:
        return "local", None
    return "share", urls[0]


def reach_text(found):
    kind, remote = found
    return text({"local": "reach_local.md", "share": "reach_share.md", "unknown": "reach_unknown.md"}[kind],
                remote=remote)


def answer(path, zone, memory_folder, projects):
    """(first word, text) for writing path. memory_folder is the chat's own, or None when hub can not find it."""
    found = reach(path)
    values = {"path": path, "name": os.path.basename(path), "zone": zone, "reach": reach_text(found)}
    if found[0] == "local":
        return "ok", text("zone_ok.md", **values)
    # The memory folder's index and the file "Keep it local" would write must both stay on this machine.
    checked = [reach(os.path.join(memory_folder or projects, name)) for name in ("MEMORY.md", values["name"])]
    instead_found = next((place for place in checked if place[0] != "local"), checked[0])
    instead = os.path.join(memory_folder, values["name"]) if memory_folder else \
        text("instead_unknown.md", name=values["name"], projects=projects)
    if instead_found[0] != "local":
        return "ask", text("zone_no_local.md", instead=instead, instead_reach=reach_text(instead_found), **values)
    return "ask", text("zone_question.md", instead=instead, **values)
