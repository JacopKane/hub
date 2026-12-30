"""The notes bridge's command, run by a chat or by hub as `notes`. None of it is a terminal command.

    notes run
    notes status

run moves edits both ways between the allowed files and their pages (lib/hub/notes_bridge/sync.py). A run that finds
another run going ends at once, and the next run picks up what it missed. status names files, sections and counts,
never the text held back. While the part is off, hub's step prints text/off.md instead (the command's off_text).
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(os.path.dirname(os.path.dirname(HERE)), "lib")
for folder in (LIB, os.path.join(os.path.dirname(HERE), "coordinator")):
    if folder not in sys.path:
        sys.path.insert(0, folder)

import ledger_cli  # noqa: E402
from hub import clock, mail, resolve  # noqa: E402
from hub.notes_bridge import sync  # noqa: E402

TEXT = os.path.join(HERE, "text")
# The line a phone copy page gets, by why it was made. Any other reason is the same line changed on both sides.
COPY_TEXT = {"heading": "phone_copy_heading", "refused": "phone_copy_refused"}


def text(name, /, **values):
    with open(os.path.join(TEXT, name + ".md"), encoding="utf-8") as handle:
        return handle.read().strip().format(**values)


def counted(kind, count):
    with open(os.path.join(TEXT, "counts.md"), encoding="utf-8") as handle:
        rows = dict(line.split("=", 1) for line in handle.read().strip().split("\n"))
    return rows[kind] if count == 1 else rows[kind + "_many"].format(count=count)


def settings():
    flags = resolve.in_memory(os.getcwd())["claude_code"]["flags"]
    ledger_name = os.path.basename(str(mail.value(flags, ledger_cli.LEDGER_NAME_FLAG) or "ledger.md"))
    return flags, ledger_name, list(mail.value(flags, "notes_bridge.files", [])), \
        list(mail.value(flags, "notes_bridge.leave_out", []))


def tell_the_coordinator(flags, outcome, at):
    if not mail.runs(flags, "mail"):
        return
    lines = counted("line", outcome["landed"])
    sections = ", ".join(dict.fromkeys(outcome["sections"]))
    body = text("mail_body", lines=lines, file=outcome["path"], sections=sections) if sections \
        else text("mail_body_note", lines=lines, file=outcome["path"])
    mail.create(mail.new_note("hub", True, mail.COORDINATOR, text("mail_title", file=outcome["name"]), body, at))


def run():
    flags, ledger_name, named, leave_out = settings()
    paths, sections = sync.allowed(ledger_name, named, leave_out)
    at = clock.epoch()
    context = {"sections": sections, "ledger_name": ledger_name,
               "page_name": lambda **values: text("page_name", **values),
               "copy_name": lambda page: text("phone_copy_title", page=page, when=mail.time_of(at))}
    summary = sync.run(paths, context, at)
    if summary is None:
        return []
    if not summary["connected"]:
        return [text("not_connected")]
    if summary["closed"]:
        return [text("status_closed", when=mail.time_of(at))]
    said = []
    for outcome in summary["outcomes"]:
        for page, why in outcome["copies"]:
            said.append(text(COPY_TEXT.get(why, "phone_copy"), file=outcome["name"], page=page))
        if outcome["landed"]:
            tell_the_coordinator(flags, outcome, at)
    copies = sum(len(outcome["copies"]) for outcome in summary["outcomes"])
    landed = sum(outcome["landed"] for outcome in summary["outcomes"])
    return said + [text("run_done", files=counted("file", len(summary["outcomes"])),
                        lines=counted("line", landed), copies=counted("copy", copies))]


def status():
    _flags, _ledger_name, _named, leave_out = settings()
    if sync.connected_target() is None:
        return [text("not_connected")]
    state = sync.status()
    if state.get("closed_at"):
        return [text("status_closed", when=mail.time_of(state["closed_at"]))]
    return [text("status_connected", files=counted("file", state.get("sent", 0)),
                 when=mail.time_of(state["last_run"]) if state.get("last_run") else "-",
                 held=counted("line", state.get("held", 0)), left_out=counted("name", len(leave_out)))]


def main(argv):
    top = argparse.ArgumentParser(prog="notes", description="Move edits between hub's md files and a notes app.")
    top.add_argument("command", choices=["run", "status"])
    arguments = top.parse_args(argv)
    for line in (run() if arguments.command == "run" else status()):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
