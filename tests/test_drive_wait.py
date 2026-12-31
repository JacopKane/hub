"""A chat whose work stopped for a missing drive waits for it, and hub's periodic check hands the work back once the
drive mounts: to that chat, or to the coordinator when the chat has closed.

LOBBY is the coordinator and GARDEN a chat that works. Each scenario writes the HUB_TEST_VOLUMES file to plug the drive
"Moon Rover" in or take it out, since a test must never see the drives of its machine. The scenario plays the mod: it
runs the check in LOBBY, delivers each message the check hands out and reports it with `check sent`.
"""
import json
import os
import plistlib
import re
import shlex
import sys

import pytest

from chats import SESSIONS, Chats
from conftest import PLUGIN
from steps import and_, given, then, when
from test_board_kinds import coordinator_on, in_chat, row
from test_due_work import check, sent
from test_when_to_ask import clock_at, typed

sys.path.insert(0, os.path.join(PLUGIN, "lib"))
from hub import drive_waits, prompts  # noqa: E402

MARK = "From hub's drive wait, not typed by the user"
DRIVE = "Moon Rover"
WORK = "continue the export at sam's list 8"  # a quote in the work, which the message quotes for the shell
ROW = "export sam's list"
MOON = {"name": DRIVE, "mount": "/Volumes/Moon Rover", "id": "5A1E-0001", "appeared": 1000.0}
OTHER_MOON = dict(MOON, id="5A1E-0002", appeared=3000.0)


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def lobby_and_garden(home, chats):
    coordinator_on(home)
    clock_at(home, 0)
    lobby = chats.start("LOBBY", title="LOBBY", live=True, commands=True)
    return lobby, chats.start("GARDEN", title="GARDEN", live=True, commands=True)


def plug(home, *volumes):
    with open(home.env["HUB_TEST_VOLUMES"], "w", encoding="utf-8") as handle:
        json.dump(list(volumes), handle)


def wait(home, chat, *args):
    code, out, err = in_chat(home, chat, "wait", *args, check=False)
    return code, out.strip() + err.strip()


def wait_for_moon(home, garden):
    code, out = wait(home, garden, "drive", DRIVE, WORK, "--row", ROW)
    assert code == 0, out
    return re.search(r"^Wait (\w+) is saved", out)[1], out


def sends_to(found, name):
    return [send for send in found.get("sends", []) if send["session"] == SESSIONS.get(name, name)]


def delivered(home, found, name):
    """The messages for the chat in one check, each reported as delivered, as the mod does."""
    mine = sends_to(found, name)
    for send in mine:
        sent(home, send)
    return [send["text"] for send in mine]


def test_a_drive_wait_with_a_quote_in_its_work_hands_garden_the_work_once_when_the_drive_mounts_and_wait_done_ends_it(
        home, chats):
    with given("GARDEN's export stops because Moon Rover is missing, and GARDEN waits for it"):
        lobby, garden = lobby_and_garden(home, chats)
        wait_id, saved = wait_for_moon(home, garden)
        assert f'When the drive "{DRIVE}" is mounted' in saved
    with and_("GARDEN's row moves to later, waiting for the drive, so it raises no alarm while the drive is away"):
        waiting = row(home, "GARDEN", ROW)
        assert waiting["state"] == "later" and DRIVE in json.dumps(waiting)
    with when("the checks run while the drive is still missing"):
        quiet = [delivered(home, check(home, minute), "GARDEN") for minute in (5, 10)]
    with then("they hand out nothing"):
        assert quiet == [[], []]
    with when("the drive is plugged in and the next two checks run"):
        plug(home, MOON)
        first = delivered(home, check(home, 15), "GARDEN")
        second = delivered(home, check(home, 20), "GARDEN")
    with then("GARDEN gets its work once, quoted for the shell, with the already-went-on line"):
        [message] = first
        assert second == []
        assert message.startswith(MARK) and f'go on with "{WORK}"' in message
        assert f"wait done {wait_id}` and do nothing else" in message
        assert f"board task now {shlex.quote(ROW)} --waits-for none" in message
    with and_("the message is not the user's words, so no check makes it an order"):
        assert prompts.words_in_record(message) is None
    with when("GARDEN runs wait done, then wait list, then wait done again"):
        done = wait(home, garden, "done", wait_id)
        listed = wait(home, lobby, "list")
        again = wait(home, garden, "done", wait_id)
    with then("the wait ends, the list is empty, and the second done names the id and the list"):
        assert done == (0, f"Wait {wait_id} is done, so hub sends nothing more for it.")
        assert listed == (0, "No chat waits for a drive.")
        assert again[0] == 1 and f'found no open wait with the id "{wait_id}"' in again[1] and "wait list" in again[1]
        assert delivered(home, check(home, 25), "GARDEN") == []
        assert home.errors() == ""


def test_waits_saved_before_an_update_hand_out_the_installed_hubs_step_by_message_and_by_lobbys_line(home, chats):
    from test_schedule import NEWER, updated_to
    with given("GARDEN waits for Moon Rover with work that hub 0.20.244 wrote, naming its own step, and closes"):
        lobby, garden = lobby_and_garden(home, chats)
        older_step = os.path.join(os.path.dirname(home.plugin), "0.20.244", "lib", "hub_switch.py")
        work = f"run python3 -I {older_step} sweep record for list 8"
        code, out = wait(home, garden, "drive", DRIVE, work, "--row", ROW)
        assert code == 0, out
        chats.send("GARDEN", "SessionEnd", reason="exit")
        check(home, 5)
    with when("the drive comes back after an hour, and only then Claude Code updates hub to 0.20.400"):
        plug(home, MOON)
        assert sends_to(check(home, 65), "GARDEN") == []
        newer_step = updated_to(home, NEWER)
    with then("LOBBY's closed line, kept from before the update, names 0.20.400's step when LOBBY takes it"):
        [line] = closed_lines(chats)
        assert "GARDEN was waiting for it" in line
        assert f"run python3 -I {newer_step} sweep record for list 8" in line and older_step not in line
    with when("PORCH waits with the same work while the drive is away, and the drive mounts"):
        plug(home)
        porch = chats.start("PORCH", title="PORCH", live=True, commands=True)
        code, out = wait(home, porch, "drive", DRIVE, work, "--row", ROW)
        assert code == 0, out
        plug(home, MOON)
        [message] = delivered(home, check(home, 80), "PORCH")
    with then("PORCH's message names 0.20.400's step and never the older copy's"):
        assert f"run python3 -I {newer_step} sweep record for list 8" in message and older_step not in message
    with when("PORCH leaves LOBBY a note, then Claude Code updates hub to 0.20.401, and LOBBY's reply ends"):
        chats.set_listing([chats.row("LOBBY", pid=lobby.pid), chats.row("PORCH", pid=porch.pid)])
        left = in_chat(home, porch, "mail", "send", "coordinator", "Export done", "--body", "List 8 is saved.")
        note_id = re.search(r"Left note (\S+) for ", left)[1]
        newest_step = updated_to(home, "0.20.401")
        ended = chats.send("LOBBY", "Stop")
    with then("the note's notice, kept from before that update, ends LOBBY's reply with 0.20.401's step"):
        assert ended.output.get("decision") == "block", ended.output
        assert f"`python3 -I {newest_step} mail read {note_id}`" in ended.output["reason"], ended.output
        assert home.errors() == ""


def closed_lines(chats):
    return [line for line in typed(chats, "what is new?").splitlines() if "that chat has closed" in line]


def test_a_wait_whose_chat_closed_hands_its_work_to_lobby_with_the_chats_name(home, chats):
    with given("GARDEN waits for Moon Rover and then closes"):
        lobby, garden = lobby_and_garden(home, chats)
        wait_id, _ = wait_for_moon(home, garden)
        chats.send("GARDEN", "SessionEnd", reason="exit")
        check(home, 5)
    with when("the drive comes back after GARDEN has been closed for an hour"):
        plug(home, MOON)
        found = check(home, 65)
    with then("GARDEN gets nothing, and LOBBY gets the closed line with GARDEN's name and session, never the late line"):
        assert sends_to(found, "GARDEN") == []
        [line] = closed_lines(chats)
        assert "GARDEN was waiting for it" in line and f'"{WORK}"' in line
        assert f"chats resume {shlex.quote(SESSIONS.get('GARDEN', 'GARDEN'))}" in line and f"wait done {wait_id}" in line
        assert " is late" not in line
        check(home, 70)
        assert closed_lines(chats) == []
    with when("in a second run the drive leaves, PORCH waits for it, gets its message once it is back, and closes"):
        plug(home)
        porch = chats.start("PORCH", title="PORCH", live=True, commands=True)
        porch_id = re.search(r"^Wait (\w+) is saved", wait(home, porch, "drive", DRIVE, WORK, "--row", ROW)[1])[1]
        plug(home, MOON)
        [message] = delivered(home, check(home, 80), "PORCH")
        chats.send("PORCH", "SessionEnd", reason="exit")
        check(home, 85)
        found = check(home, 120)
    with then("the next check gives LOBBY the same closed line for PORCH"):
        assert porch_id in message and sends_to(found, "PORCH") == []
        [line] = closed_lines(chats)
        assert "PORCH was waiting for it" in line and f"wait done {porch_id}" in line
        assert home.errors() == ""


def test_a_wait_made_while_moon_rover_is_mounted_does_not_fire_when_another_moon_rover_mounts_and_wait_list_says_why(
        home, chats):
    with given("Moon Rover is mounted when GARDEN waits for it"):
        lobby, garden = lobby_and_garden(home, chats)
        plug(home, MOON)
        wait_id, saved = wait_for_moon(home, garden)
    with then("the reply says the wait fires only after the drive has left and comes back"):
        assert "only after the drive has left and is mounted again" in saved
        assert delivered(home, check(home, 5), "GARDEN") == []
    with when("the drive leaves, and another drive named Moon Rover mounts"):
        plug(home)
        check(home, 10)
        plug(home, OTHER_MOON)
        found = check(home, 15)
    with then("GARDEN gets nothing, and wait list says that drive is not the one the wait saw"):
        assert sends_to(found, "GARDEN") == []
        code, listed = wait(home, lobby, "list")
        assert code == 0 and listed.startswith(f"{wait_id} GARDEN, since")
        assert "but it is not the drive this wait saw" in listed
        assert home.errors() == ""


def test_lobby_switches_the_part_off_the_check_hands_out_nothing_and_wait_drive_says_how_to_turn_it_on(home, chats):
    with given("GARDEN waits for Moon Rover"):
        _, garden = lobby_and_garden(home, chats)
        wait_for_moon(home, garden)
    with when("LOBBY switches the drive wait off and the drive mounts"):
        home.step("off", "drive_wait")
        plug(home, MOON)
        found = check(home, 15)
        code, out = wait(home, garden, "drive", DRIVE, WORK, "--row", ROW)
    with then("the check hands out nothing, and wait drive says to turn it on in the coordinator chat"):
        assert sends_to(found, "GARDEN") == []
        assert code == 1 and 'say "turn on the drive wait" in the coordinator chat' in out


def test_the_drive_wait_needs_the_task_list_so_with_it_off_wait_drive_names_it_and_saves_no_wait(home, chats):
    with given("LOBBY has switched the board's rows off, and the drive wait itself is still on"):
        lobby, garden = lobby_and_garden(home, chats)
        home.step("off", "chat_board.tasks")
    with when("GARDEN waits for Moon Rover"):
        code, out = wait(home, garden, "drive", DRIVE, WORK, "--row", ROW)
    with then("wait drive does not run, and names the task list and its switch, not the drive wait"):
        assert code == 1 and "is saved" not in out
        assert "The drive wait needs the chat board's task list, and the task list is off" in out
        assert "on chat_board.tasks`" in out and "The drive wait is off" not in out
    with and_("once LOBBY switches the rows on again, no wait was saved, so no row waits unseen"):
        home.step("on", "chat_board.tasks")
        assert wait(home, lobby, "list") == (0, "No chat waits for a drive.")


def test_wait_drive_saves_no_wait_when_the_board_refuses_an_empty_row(home, chats):
    with given("GARDEN is a working chat"):
        lobby, garden = lobby_and_garden(home, chats)
    with when("GARDEN waits for Moon Rover with an empty row"):
        code, out = wait(home, garden, "drive", DRIVE, WORK, "--row", "")
    with then("wait drive fails with the board's own line and leaves no wait behind"):
        assert code != 0 and "is saved" not in out
        assert wait(home, lobby, "list") == (0, "No chat waits for a drive.")


def test_a_wait_drive_whose_save_fails_leaves_gardens_row_as_it_was_and_saves_no_wait(home, chats):
    with given("GARDEN works on its row, and the folder of drive waits cannot be written"):
        lobby, garden = lobby_and_garden(home, chats)
        in_chat(home, garden, "board", "task", "now", ROW)
        with open(os.path.join(home.state, drive_waits.FOLDER), "w", encoding="utf-8") as handle:
            handle.write("a file where the folder should be")
    with when("GARDEN waits for Moon Rover"):
        code, out = wait(home, garden, "drive", DRIVE, WORK, "--row", ROW)
    with then("wait drive fails and the row still works on the band, so it never waits for a drive no wait watches"):
        assert code != 0 and "is saved" not in out
        assert row(home, "GARDEN", ROW)["state"] == "working"
        assert wait(home, lobby, "list") == (0, "No chat waits for a drive.")


def test_a_wait_made_while_moon_rover_is_mounted_hands_out_nothing_until_the_drive_leaves_and_comes_back(home, chats):
    with given("Moon Rover is mounted when GARDEN waits for it"):
        _, garden = lobby_and_garden(home, chats)
        plug(home, MOON)
        wait_id, _ = wait_for_moon(home, garden)
    with when("the checks see the same drive, then the drive with a new appearance time, never seeing it gone"):
        same = delivered(home, check(home, 5), "GARDEN")
        plug(home, dict(MOON, appeared=2000.0))
        back = delivered(home, check(home, 10), "GARDEN")
    with then("only the check after the quick unplug hands GARDEN its work"):
        assert same == []
        [message] = back
        assert message.startswith(MARK) and f"wait done {wait_id}" in message


MAC_MOUNT = """/dev/disk3s1s1 on / (apfs, sealed, local, read-only, journaled)
devfs on /dev (devfs, local, nobrowse)
/dev/disk3s6 on /System/Volumes/VM (apfs, local, noexec, journaled, noatime, nobrowse)
/dev/disk4s1 on /Volumes/Moon Rover (apfs, local, nodev, nosuid, journaled, noowners)
/dev/disk5s2 on /Volumes/Star Pilot 1 (exfat, local, nodev, nosuid, noowners)
"""
LINUX_MOUNT = """sysfs on /sys type sysfs (rw,nosuid,nodev,noexec,relatime)
/dev/nvme0n1p2 on / type ext4 (rw,relatime)
/dev/sdb1 on /media/sam/Moon Rover type vfat (rw,nosuid,nodev,relatime)
"""


def test_the_readers_turn_real_mount_and_diskutil_output_into_volumes():
    with when("hub reads mount output from macOS and from Linux"):
        mac = drive_waits.mounts_in(MAC_MOUNT)
        linux = drive_waits.mounts_in(LINUX_MOUNT)
    with then("only the drives are left, with spaces in their names kept"):
        assert mac == [{"device": "/dev/disk4s1", "mount": "/Volumes/Moon Rover", "name": "Moon Rover"},
                       {"device": "/dev/disk5s2", "mount": "/Volumes/Star Pilot 1", "name": "Star Pilot 1"}]
        assert linux == [{"device": "/dev/sdb1", "mount": "/media/sam/Moon Rover", "name": "Moon Rover"}]
    with when("hub reads diskutil's plist for the second drive, and output that is not a plist"):
        info = drive_waits.volume_in_diskutil(plistlib.dumps(
            {"VolumeName": "Star Pilot", "VolumeUUID": "5A1E-0003", "MountPoint": "/Volumes/Star Pilot 1"}))
        broken = drive_waits.volume_in_diskutil(b"Could not find disk")
    with then("the volume keeps its own name and id, and broken output gives nothing"):
        assert info == {"name": "Star Pilot", "id": "5A1E-0003"} and broken == {}
    with then("a wait counts only its own volume, and a new appearance time of that volume"):
        seen = {"volume": DRIVE, "volume_id": MOON["id"], "appeared": MOON["appeared"]}
        assert drive_waits.fires_on(seen, [MOON]) is None
        assert drive_waits.fires_on(seen, [OTHER_MOON]) is None and drive_waits.other_drive(seen, [OTHER_MOON])
        assert drive_waits.fires_on(seen, [dict(MOON, appeared=2000.0)])["id"] == MOON["id"]
        assert drive_waits.fires_on(dict(seen, appeared=None), [MOON]) == MOON
        assert drive_waits.fires_on({"volume": DRIVE}, [OTHER_MOON]) == OTHER_MOON
