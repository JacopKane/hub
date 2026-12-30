"""The notes folder's command, run by a chat or by hub as `notes`. None of it is a terminal command.

    notes run
    notes status

run writes the copies of hub's text files into the folder that notes_folder.folder names (lib/hub/notes_folder.py).
A run that finds another run going ends at once, and the next run picks up what it missed. status names the folder
and counts the copies. While the part is off, hub's step prints text/off.md instead (the command's off_text).
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(os.path.dirname(os.path.dirname(HERE)), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import clock, mail, notes_folder, resolve  # noqa: E402

TEXT = os.path.join(HERE, "text")


def text(name, /, **values):
    with open(os.path.join(TEXT, name + ".md"), encoding="utf-8") as handle:
        return handle.read().strip().format(**values)


def counted(kind, count):
    with open(os.path.join(TEXT, "counts.md"), encoding="utf-8") as handle:
        rows = dict(line.split("=", 1) for line in handle.read().strip().split("\n"))
    return rows[kind] if count == 1 else rows[kind + "_many"].format(count=count)


def settings():
    """value(flag_id) for this folder's settings."""
    flags = resolve.in_memory(os.getcwd())["claude_code"]["flags"]
    return lambda flag_id: mail.value(flags, flag_id)


def run():
    value = settings()
    folder = notes_folder.folder_from(value)
    if folder is None:
        return [text("no_folder")]
    summary = notes_folder.run(folder, notes_folder.listed(value), lambda source: text("mark", source=source),
                               text("readme") + "\n", clock.epoch())
    if summary is None:
        return []
    return [*(text("kept", copy=copy) for copy in summary["kept"]),
            *(text("moved", copy=copy, place=place) for copy, place in summary["moved"]),
            text("run_done", folder=folder, total=counted("copy", summary["total"]), written=summary["written"])]


def status():
    state = notes_folder.status()
    folder = state.get("folder") or notes_folder.folder_from(settings())
    if folder is None:
        return [text("no_folder")]
    return [text("status", folder=folder, copies=counted("copy", len(state.get("copies", {}))),
                 edited=counted("edited", len(state.get("kept", []))),
                 when=mail.time_of(state["last_run"]) if state.get("last_run") else "-")]


def main(argv):
    top = argparse.ArgumentParser(prog="notes", description="Keep copies of hub's text files in a notes folder.")
    top.add_argument("command", choices=["run", "status"])
    arguments = top.parse_args(argv)
    for line in (run() if arguments.command == "run" else status()):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
