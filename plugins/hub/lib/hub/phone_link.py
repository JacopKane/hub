"""Keeps a paired phone linked: starts KDE Connect on this computer once per restart when it is not running.

After the computer restarts KDE Connect may not run, and then the phone is not reachable. At a chat's start hub checks
that its daemon runs and starts it in the background if not. It acts only when a phone was paired once, which it tells
from KDE Connect's list of trusted devices being there. It never opens that file, never pairs and never stops KDE
Connect.

It acts once per restart. After hub starts KDE Connect, or sees it running, it saves this boot's key in its state
folder. A later chat start then leaves KDE Connect alone until the computer restarts, so a user who quit it keeps it
quit. The key is the boot session id on a Mac and the boot id on Linux, and neither moves when the clock is set.

HUB_TEST_SYSTEM, HUB_TEST_APP_FOLDERS, HUB_TEST_PROCESSES, HUB_TEST_SYSCTL, HUB_TEST_OPEN and HUB_TEST_BOOT_ID stand in
for the system name, the app folders, ps, sysctl, open and Linux's boot id, as in the computer and terminal code, so a
test never starts the real app.
"""
import os
import platform
import subprocess

from hub import files

CHILD = "sweep.phone_notifications"
DAEMON = "kdeconnectd"
MAC_APP = "KDE Connect.app"
MAC_APP_FOLDERS = ("/Applications", "~/Applications")
LINUX_PLACES = ("/usr/libexec", "/usr/lib/libexec", "/usr/lib/x86_64-linux-gnu/libexec",
                "/usr/lib/aarch64-linux-gnu/libexec", "/usr/lib64/libexec")
LINUX_BOOT_ID = "/proc/sys/kernel/random/boot_id"
MARK = "phone-link.json"  # {"boot": the key of the last boot in which hub started KDE Connect or saw it run}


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
    ask at once. On Linux it is the daemon, from a fixed folder first and else from a folder on PATH. Only absolute
    paths count, since the start runs in the home folder."""
    if system_name == "Darwin":
        bundles = [os.path.join(folder, MAC_APP) for folder in app_folders()]
        bundle = next((bundle for bundle in bundles if os.path.isdir(bundle)), None)
        return [os.environ.get("HUB_TEST_OPEN") or "/usr/bin/open", "-g", bundle] if bundle else None
    folders = LINUX_PLACES + tuple(os.environ.get("PATH", "").split(os.pathsep))
    programs = (os.path.join(folder, DAEMON) for folder in folders if os.path.isabs(folder))
    program = next((program for program in programs if os.path.isfile(program) and os.access(program, os.X_OK)), None)
    return [program] if program else None


def run(command):
    """What `command` prints, or None when it fails."""
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout if result.returncode == 0 else None


def boot_key(system_name):
    """A text that stays the same until the computer starts again, or None when it can not be read."""
    if system_name == "Darwin":
        output = run([os.environ.get("HUB_TEST_SYSCTL") or "/usr/sbin/sysctl", "-n", "kern.bootsessionuuid"])
        return (output or "").strip() or None
    try:
        with open(os.environ.get("HUB_TEST_BOOT_ID") or LINUX_BOOT_ID) as handle:
            return handle.read().strip() or None
    except OSError:
        return None


def handled_boot():
    """The key of the boot in which hub last started KDE Connect or saw it run, or None."""
    try:
        mark = files.read_json(files.state_path(MARK))
    except ValueError:
        return None
    return mark.get("boot") if isinstance(mark, dict) else None


def own_programs():
    """The program of each of the user's own processes, without its arguments, or None when ps fails. On a Mac it is
    the whole path, spaces and all, and on Linux the name."""
    output = run([os.environ.get("HUB_TEST_PROCESSES") or "ps", "-U", str(os.getuid()), "-o", "comm="])
    return None if output is None else [line.strip() for line in output.splitlines() if line.strip()]


def is_running(programs):
    """Whether the daemon, or on a Mac the app that starts it, is among the programs."""
    return any(os.path.basename(program) == DAEMON or f"/{MAC_APP}/" in program for program in programs)


def keep_running():
    """Starts KDE Connect in the background when a phone was paired, it is not running and hub has not started it or
    seen it run since the computer started. Returns the command it ran, or None."""
    system_name = system()
    if not os.path.exists(trusted_devices(system_name)):
        return None
    boot = boot_key(system_name)
    if boot is None or handled_boot() == boot:
        return None
    programs = own_programs()
    if programs is None:
        return None
    if is_running(programs):
        files.write_json(files.state_path(MARK), {"boot": boot})
        return None
    command = start_command(system_name)
    if command is None:
        return None
    files.write_json(files.state_path(MARK), {"boot": boot})
    subprocess.Popen(command, cwd=os.path.expanduser("~"), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
    return command
