#!/usr/bin/env python3
"""The host's check of a README take: no refused shape and no private word in what can reach the screen.

    scan_screens.py --repo WORKTREE FILE...

It scans each file twice. First with tests/scrub_scan.py, with the em dash allowed, since Claude Code prints its
own. Then with a list of private words built here on the host for this run: the user's login and full name, the
host's names, the global git name and email, the time zone's name, the whole names of the folders next to the
main checkout of WORKTREE, and hub's core.private_words lists. The words of the made-up story and words of three
letters or fewer are left out. The list stays in memory. Each hit prints the file, the line and its class or a
count, never the value, and the scan exits 1 when it finds anything.
"""
import argparse
import getpass
import os
import pwd
import re
import socket
import subprocess
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "tests"))
sys.path.insert(0, os.path.join(REPO, "plugins", "hub", "lib"))
sys.path.insert(0, os.path.join(REPO, "plugins", "hub", "parts", "pr"))
import scrub_scan  # noqa: E402

STORY = {"hub", "shop", "api", "docs", "sam", "alex", "garden", "example", "demo", "claude", "code", "help", "page",
         "order", "orders", "emails", "currency"}


def pieces(value):
    """The value and its parts split at spaces, dots, dashes, slashes and at signs."""
    value = (value or "").strip()
    return [value, *re.split(r"[\s./@_-]+", value)] if value else []


def git_global(key):
    found = subprocess.run(["git", "config", "--global", key], capture_output=True, text=True)
    return found.stdout.strip()


def time_zone_names():
    names = [os.environ.get("TZ", "")]
    try:
        names.append(os.path.realpath("/etc/localtime").split("zoneinfo/", 1)[1])
    except IndexError:
        pass
    return names


def folders_next_to_main_checkout(worktree):
    found = subprocess.run(["git", "-C", worktree, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                           capture_output=True, text=True)
    if found.returncode:
        return []
    projects = os.path.dirname(os.path.dirname(found.stdout.strip()))
    try:
        return sorted(name for name in os.listdir(projects)
                      if not name.startswith(".") and os.path.isdir(os.path.join(projects, name)))
    except OSError:
        return []


def hub_private_words(worktree):
    try:
        from check_body import private_words
        from hub import resolve
        return private_words(resolve.in_memory(worktree)["claude_code"]["flags"])[0]
    except Exception:  # hub's own lists are optional, and the other words still count
        return []


def word_list(worktree):
    account = pwd.getpwuid(os.getuid())
    values = [getpass.getuser(), account.pw_gecos.split(",")[0], socket.gethostname(), git_global("user.name"),
              git_global("user.email"), *time_zone_names(), *hub_private_words(worktree)]
    # A folder's name counts only as a whole. Its parts are often plain words, such as "tool" in a name like
    # star-pilot-tool, and those would flag every screen.
    words = {piece for value in values for piece in pieces(value)} | set(folders_next_to_main_checkout(worktree))
    return sorted(word for word in words if len(word) > 3 and word.lower() not in STORY)


def shape_hits(text):
    def allow(kind, match):
        return kind == "em_dash" or scrub_scan.allowed(kind, match)
    return list(scrub_scan.scan_text(text, allow))


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", required=True, help="a worktree of the repo the take was recorded from")
    parser.add_argument("files", nargs="+")
    args = parser.parse_args(argv)
    from check_body import private_word_lines
    words = word_list(os.path.abspath(args.repo))
    hits = 0
    for name, data in scrub_scan.read_files(args.files):
        if scrub_scan.is_binary(data):
            continue
        text = data.decode("utf-8", errors="replace")
        for number, kind in shape_hits(text):
            print(f"{name}:{number}: {kind}")
            hits += 1
        for number in sorted(private_word_lines(text, words)):
            print(f"{name}:{number}: private word")
            hits += 1
    print(f"scan_screens: {len(words)} private words, {hits} hit(s)", file=sys.stderr)
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
