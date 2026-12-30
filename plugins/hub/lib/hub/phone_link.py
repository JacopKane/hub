"""Keeps the link to a paired phone up: starts KDE Connect on this computer when it is not running.

After a login KDE Connect may not run, and then the phone is not reachable. At a chat's start hub checks that its
daemon runs and starts it in the background if not. It acts only when a phone was paired once, which it tells from
KDE Connect's list of trusted devices being there. It never opens that file, never pairs and never stops KDE Connect.

HUB_TEST_SYSTEM, HUB_TEST_APP_FOLDERS, HUB_TEST_PROCESSES and HUB_TEST_PROC stand in for the system name, the app
folders and the process list, as in the computer and terminal code, so a test never starts the real app.
"""
import os
import platform
import shutil
import subprocess

from hub.adapters import terminal

CHILD = "sweep.phone_notifications"
DAEMON = "kdeconnectd"
MAC_APP = "KDE Connect.app"
MAC_APP_FOLDERS = ("/Applications", "~/Applications")
LINUX_PLACES = ("/usr/libexec", "/usr/lib/libexec", "/usr/lib/x86_64-linux-gnu/libexec",
                "/usr/lib/aarch64-linux-gnu/libexec", "/usr/lib64/libexec")


def system():
    return os.environ.get("HUB_TEST_SYSTEM") or platform.system()


def trusted_devices(system_name):
    """Where KDE Connect lists the devices paired with this computer."""
    if system_name == "Darwin":
        config = os.path.expanduser("~/Library/Preferences")
    else:
        config = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(config, "kdeconnect", "trusted_devices")


def app_folders():
    test_folders = os.environ.get("HUB_TEST_APP_FOLDERS")
    return test_folders.split(os.pathsep) if test_folders else [os.path.expanduser(folder) for folder in MAC_APP_FOLDERS]


def start_program(system_name):
    """The program that starts KDE Connect, or None when it is not installed. On a Mac it is the app itself, which
    starts its own message bus and then the daemon. On Linux it is the daemon."""
    if system_name == "Darwin":
        programs = [os.path.join(folder, MAC_APP, "Contents", "MacOS", "KDE Connect") for folder in app_folders()]
    else:
        programs = [shutil.which(DAEMON)] + [os.path.join(place, DAEMON) for place in LINUX_PLACES]
    return next((program for program in programs if program and os.access(program, os.X_OK)), None)


def is_running(processes):
    """Whether the daemon is among [(pid, words)]. ps splits a path with spaces, so the last word of it counts."""
    return any(word.endswith("/" + DAEMON) or word == DAEMON for _pid, words in processes for word in words)


def keep_running():
    """Starts KDE Connect in the background when a phone was paired and it is not running. Returns what was
    started, or None."""
    system_name = system()
    if not os.path.exists(trusted_devices(system_name)):
        return None
    processes = terminal.machine_processes()
    program = start_program(system_name)
    if processes is None or is_running(processes) or program is None:
        return None
    subprocess.Popen([program], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, close_fds=True)
    return program
