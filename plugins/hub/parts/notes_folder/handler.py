"""notes_folder: after a tool call that changed a file that goes, a run in its own process brings the copies up to date.

The check compares the change stamps of the listed files with the ones the last run saved, so a call that changed
nothing starts nothing, and no tool call waits for the copies. With no notes folder it starts a run only while the
last run left copies in a folder that is still there, so that run can move them out. A chat on a Claude folder other
than ~/.claude starts nothing.
"""
import os

from hub import notes_folder


def handle(event, hook_input, flags, answer):
    if event != "PostToolUse" or not notes_folder.default_claude():
        return
    folder = notes_folder.texts_folder(notes_folder.folder_from(flags.value))
    if folder is None:
        if os.path.isdir(notes_folder.status().get("folder") or ""):
            notes_folder.start_run()
    elif notes_folder.changed(folder, notes_folder.listed(flags.value, flags.runs)):
        notes_folder.start_run()
