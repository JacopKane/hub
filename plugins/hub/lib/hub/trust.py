"""Whether Claude Code already trusts a folder, read from its own record. hub never writes that record.

Claude Code saves a trusted folder as projects["<folder>"].hasTrustDialogAccepted in .claude.json. Inside a
git repo hub counts only the key of the repo's own root, and for a worktree the root of its main checkout.
Outside a repo a trusted folder also covers the folders under it, so a git repo nested there counts only when
its own root is trusted. Trust in the home folder is never saved, so home is never trusted here.
"""
import json
import os
import subprocess

from hub import files, keys

GIT_SECONDS = 5


def trusted_folders():
    """The real paths of the folders the record trusts. A missing or damaged record trusts none."""
    try:
        with open(keys.global_config_file(), encoding="utf-8") as handle:
            projects = json.load(handle).get("projects")
    except (OSError, ValueError, AttributeError):
        return frozenset()
    if not isinstance(projects, dict):
        return frozenset()
    return frozenset(os.path.realpath(folder) for folder, entry in projects.items()
                     if isinstance(entry, dict) and entry.get("hasTrustDialogAccepted") is True)


def repo_root(folder):
    """The root of the main checkout of the git repo folder is in, or None outside a repo."""
    try:
        found = subprocess.run(["git", "-C", folder, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                               capture_output=True, text=True, timeout=GIT_SECONDS)
    except (OSError, subprocess.SubprocessError):
        return None
    common = found.stdout.strip()
    return os.path.realpath(os.path.dirname(common)) if found.returncode == 0 and common else None


def folder_and_parents(folder):
    parent = os.path.dirname(folder)
    return (folder,) if parent == folder else (folder, *folder_and_parents(parent))


def trusted(folder, known=None):
    """Whether a new chat started in folder opens with no trust window."""
    if not isinstance(folder, str) or not folder or not os.path.isdir(folder):
        return False
    folder, home = os.path.realpath(folder), os.path.realpath(files.home())
    known = trusted_folders() if known is None else known
    root = repo_root(folder)
    keys_checked = (root,) if root else folder_and_parents(folder)
    return folder != home and any(key in known for key in keys_checked if key != home)


def first_trusted(folders):
    """The first of folders that Claude Code trusts, as given, or None."""
    known = trusted_folders()
    return next((folder for folder in folders if trusted(folder, known)), None)
