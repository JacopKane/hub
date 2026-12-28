"""Drive waits: a chat whose work stopped for a missing drive waits for it, and hub hands the work back once it mounts.

Each wait is one file, <state>/drive_waits/<id>.json, with the chat's session, the drive's name, the row and the work,
the time, and the volume id (volume_id) and appearance time when the drive was mounted as the wait was made. The periodic check
reads them through the drive kind of due work (parts/drive_wait/due_drive.py) and writes nothing, since it looks
outside its lock.

mounted() reads every volume as {name, mount, id, appeared}. On macOS the name and id come from `diskutil info -plist`
and the appearance time from DiskArbitration's DAAppearanceTime, read through ctypes. On Linux only `mount` is read, so
a volume has no id and the name decides. When HUB_TEST_VOLUMES is set, mounted() reads that JSON file instead, and a
missing file means no volume, so a test never sees the drives of the machine it runs on.

A wait with a saved id counts only that volume, and fires once the volume shows another appearance time, so a drive
that left and came back between two checks fires too. A wait with an id and no time fires while that volume is
mounted. A wait with no id fires at the first volume of its name.
"""
import json
import os
import plistlib
import re
import secrets
import subprocess
import sys

from . import files, resolve

FOLDER = "drive_waits"
TIME_UNREADABLE = "drive_waits_time_unreadable"  # a mark in the state folder, so the log gets that line once
LINUX_MOUNT = re.compile(r"^(?P<device>\S+) on (?P<mount>.+) type (?P<type>\S+) \(")
MAC_MOUNT = re.compile(r"^(?P<device>\S+) on (?P<mount>.+) \((?P<type>[^,)]+)[,)]")
SYSTEM_MOUNTS = ("/System/Volumes/",)


# reading what is mounted: pure parsers, then the impure edge

def mounts_in(mount_output):
    """[{device, mount, name}] for each disk volume in `mount` output, macOS or Linux. The name is the mount folder's
    own name, which diskutil replaces on macOS."""
    lines = (LINUX_MOUNT.match(line) or MAC_MOUNT.match(line) for line in mount_output.splitlines())
    return [{"device": found["device"], "mount": found["mount"], "name": os.path.basename(found["mount"])}
            for found in lines
            if found and found["device"].startswith("/dev/") and found["mount"] != "/"
            and not found["mount"].startswith(SYSTEM_MOUNTS)]


def volume_in_diskutil(plist_bytes):
    """{name, id} from `diskutil info -plist` output, or {} when it holds neither."""
    try:
        info = plistlib.loads(plist_bytes)
    except (plistlib.InvalidFileException, ValueError):
        return {}
    fields = {"name": info.get("VolumeName"), "id": info.get("VolumeUUID")} if isinstance(info, dict) else {}
    return {key: value for key, value in fields.items() if isinstance(value, str) and value}


def appearance_time(device):
    """DAAppearanceTime of a BSD device such as /dev/disk4s1, as a number, or None when it cannot be read."""
    try:
        import ctypes
        import ctypes.util
        pointer = ctypes.c_void_p
        foundation = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreFoundation"))
        arbitration = ctypes.cdll.LoadLibrary(ctypes.util.find_library("DiskArbitration"))
        for library, name, result, arguments in (
                (arbitration, "DASessionCreate", pointer, [pointer]),
                (arbitration, "DADiskCreateFromBSDName", pointer, [pointer, pointer, ctypes.c_char_p]),
                (arbitration, "DADiskCopyDescription", pointer, [pointer]),
                (foundation, "CFStringCreateWithCString", pointer, [pointer, ctypes.c_char_p, ctypes.c_uint32]),
                (foundation, "CFDictionaryGetValue", pointer, [pointer, pointer]),
                (foundation, "CFNumberGetValue", ctypes.c_bool, [pointer, ctypes.c_int, pointer]),
                (foundation, "CFRelease", None, [pointer])):
            getattr(library, name).restype = result
            getattr(library, name).argtypes = arguments
        session = arbitration.DASessionCreate(None)
        disk = arbitration.DADiskCreateFromBSDName(None, session, os.path.basename(device).encode())
        description = arbitration.DADiskCopyDescription(disk) if disk else None
        key = foundation.CFStringCreateWithCString(None, b"DAAppearanceTime", 0x08000100)  # UTF-8
        number = foundation.CFDictionaryGetValue(description, key) if description else None
        value = ctypes.c_double()
        read = bool(number) and foundation.CFNumberGetValue(number, 13, ctypes.byref(value))  # kCFNumberDoubleType
        for held in (key, description, disk, session):
            if held:
                foundation.CFRelease(held)
        return value.value if read else None
    except (OSError, AttributeError, TypeError, ValueError):
        return None


def log_once(line):
    """One line in errors.log, the first time only, so a check every five minutes does not fill the log."""
    try:
        os.close(os.open(files.state_path(TIME_UNREADABLE), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    except FileExistsError:
        return
    except OSError:
        pass
    files.append_text(files.state_path("errors.log"), f"{resolve.now()} drive wait: {line}\n")


def output_of(args):
    try:
        return subprocess.run(args, capture_output=True, timeout=20, stdin=subprocess.DEVNULL).stdout
    except (OSError, subprocess.TimeoutExpired):
        return b""


def mac_volume(entry):
    """A mount entry with the name and id diskutil gives and its appearance time. An unreadable time is logged once,
    and the volume then counts by its id alone."""
    info = volume_in_diskutil(output_of(["diskutil", "info", "-plist", entry["device"]]))
    appeared = appearance_time(entry["device"])
    if appeared is None and info.get("id"):
        log_once(f"DAAppearanceTime of {entry['device']} could not be read, so waits use the volume id alone")
    return {"name": info.get("name", entry["name"]), "mount": entry["mount"], "id": info.get("id"),
            "appeared": appeared}


def mounted():
    """Every mounted volume as {name, mount, id, appeared}, from HUB_TEST_VOLUMES when it is set."""
    stand_in = os.environ.get("HUB_TEST_VOLUMES")
    if stand_in is not None:
        found = files.read_json(stand_in, []) if stand_in else []
        return [volume for volume in found if isinstance(volume, dict) and isinstance(volume.get("name"), str)] \
            if isinstance(found, list) else []
    entries = mounts_in(output_of(["mount"]).decode("utf-8", "replace"))
    if sys.platform == "darwin":
        return [mac_volume(entry) for entry in entries]
    return [{"name": entry["name"], "mount": entry["mount"], "id": None, "appeared": None} for entry in entries]


# when a wait fires: pure

def fires_on(wait, volumes):
    """The volume that fires the wait, or None. With a saved id only that volume counts, and with a saved time it must
    show another one."""
    def counts(volume):
        if wait.get("volume_id"):
            return volume.get("id") == wait["volume_id"] and (
                wait.get("appeared") is None or volume.get("appeared") != wait["appeared"])
        return volume.get("name") == wait["volume"]
    return next((volume for volume in volumes if counts(volume)), None)


def other_drive(wait, volumes):
    """Whether a drive of the wait's name is mounted that is not the drive the wait saw."""
    return bool(wait.get("volume_id")) and any(volume.get("name") == wait["volume"]
                                               and volume.get("id") != wait["volume_id"]
                                        for volume in volumes)


def new_wait(session, volume_name, work, row, volumes, now):
    """A wait record, with the id and time of the drive when it is mounted now."""
    present = next((volume for volume in volumes if volume.get("name") == volume_name), None)
    seen = {"volume_id": present["id"], "appeared": present.get("appeared")} if present and present.get("id") else {}
    return {"id": secrets.token_hex(3), "session": session, "volume": volume_name, "work": work, "row": row,
            "since": now, **seen}


# the records: the impure edge

def folder():
    return files.state_path(FOLDER)


def path_of(wait_id):
    return os.path.join(folder(), f"{wait_id}.json") if re.fullmatch(r"[0-9a-f]{6}", wait_id or "") else None


def waits():
    """Every open wait, oldest first. A file that is not a wait is left out."""
    try:
        names = sorted(name for name in os.listdir(folder()) if name.endswith(".json"))
    except OSError:
        return []
    found = [files.read_json(os.path.join(folder(), name), None) for name in names]
    return sorted((wait for wait in found if isinstance(wait, dict) and isinstance(wait.get("id"), str)
                   and all(isinstance(wait.get(key), str) for key in ("session", "volume", "work", "row"))),
                  key=lambda wait: wait.get("since", 0))


def wait_of(wait_id):
    path = path_of(wait_id)
    return files.read_json(path, None) if path else None


def save(wait):
    os.makedirs(folder(), mode=0o700, exist_ok=True)
    files.write_json(path_of(wait["id"]), wait)


def remove(wait_id):
    """Removes the wait and returns it, or None when no open wait has that id."""
    wait = wait_of(wait_id)
    if not isinstance(wait, dict):
        return None
    os.remove(path_of(wait_id))
    return wait
