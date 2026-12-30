"""Keeps the link to a paired phone up: starts KDE Connect on this computer once per login when it is not running.

After a login KDE Connect may not run, and then the phone is not reachable. At a chat's start hub checks that its
daemon runs and starts it in the background if not. It acts only when a phone was paired once, which it tells from
KDE Connect's list of trusted devices being there. It never opens that file, never pairs and never stops KDE Connect.

It acts once per login. After hub starts KDE Connect, or sees it running, it saves a key for this login in its state
folder. A later chat start then leaves KDE Connect alone, so a user who quit it keeps it quit. The key is the boot
time on a Mac and the boot id on Linux.

HUB_TEST_SYSTEM, HUB_TEST_APP_FOLDERS, HUB_TEST_PROCESSES, HUB_TEST_PROC and HUB_TEST_BOOT_ID stand in for the system
name, the app folders, the process list and Linux's boot id, as in the computer and terminal code, so a test never
starts the real app.
"""
import os
import platform
import shutil
import subprocess

from hub import files
from hub.adapters import terminal

CHILD = "sweep.phone_notifications"
DAEMON = "kdeconnectd"
MAC_APP = "KDE Connect.app"
MAC_APP_FOLDERS = ("/Applications", "~/Applications")
LINUX_PLACES = ("/usr/libexec", "/usr/lib/libexec", "/usr/lib/x86_64-linux-gnu/libexec",
                "/usr/lib/aarch64-linux-gnu/libexec", "/usr/lib64/libexec")
LINUX_BOOT_ID = "/proc/sys/kernel/random/boot_id"
MARK = "phone-link.json"  # {"login": the key of the last login in which hub started KDE Connect or saw it run}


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


def start_command(system_name):
    """The command that starts KDE Connect, or None when it is not installed. On a Mac, open starts the app in the
    background, and the app starts its own message bus and then the daemon. open starts one copy however many chats
    ask at once. On Linux it is the daemon."""
    if system_name == "Darwin":
        bundles = [os.path.join(folder, MAC_APP) for folder in app_folders()]
        bundle = next((bundle for bundle in bundles if os.path.isdir(bundle)), None)
        return [shutil.which("open") or "/usr/bin/open", "-g", bundle] if bundle else None
    programs = [shutil.which(DAEMON)] + [os.path.join(place, DAEMON) for place in LINUX_PLACES]
    program = next((program for program in programs if program and os.access(program, os.X_OK)), None)
    return [program] if program else None


def login_key(system_name):
    """A text that stays the same until the computer starts again, or None when it can not be read."""
    try:
        if system_name == "Darwin":
            result = subprocess.run([shutil.which("sysctl") or "/usr/sbin/sysctl", "-n", "kern.boottime"],
                                    capture_output=True, text=True, timeout=5, check=False)
            boot_time = result.stdout.split("}")[0].strip()
            return boot_time if result.returncode == 0 and boot_time else None
        with open(os.environ.get("HUB_TEST_BOOT_ID") or LINUX_BOOT_ID) as handle:
            return handle.read().strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def handled_login():
    """The key of the login in which hub last started KDE Connect or saw it run, or None."""
    try:
        mark = files.read_json(files.state_path(MARK))
    except ValueError:
        return None
    return mark.get("login") if isinstance(mark, dict) else None


def is_running(processes):
    """Whether the daemon is among [(pid, words)]. ps splits a path with spaces, so the last word of it counts."""
    return any(word.endswith("/" + DAEMON) or word == DAEMON for _pid, words in processes for word in words)


def keep_running():
    """Starts KDE Connect in the background when a phone was paired, it is not running and hub has not started it or
    seen it run in this login. Returns the command it ran, or None."""
    system_name = system()
    if not os.path.exists(trusted_devices(system_name)):
        return None
    login = login_key(system_name)
    if login is None or handled_login() == login:
        return None
    processes = terminal.machine_processes()
    if processes is None:
        return None
    if is_running(processes):
        files.write_json(files.state_path(MARK), {"login": login})
        return None
    command = start_command(system_name)
    if command is None:
        return None
    files.write_json(files.state_path(MARK), {"login": login})
    subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, close_fds=True)
    return command
