"""notes_folder: after a tool call that changed a file that goes, a run in its own process brings the copies up to date.

The check compares the change stamps of the listed files with the ones the last run saved, so a call that changed
nothing starts nothing, and no tool call waits for the copies. With no notes folder it does nothing.
"""
from hub import notes_folder


def handle(event, hook_input, flags, answer):
    if event != "PostToolUse":
        return
    folder = notes_folder.texts_folder(notes_folder.folder_from(flags.value))
    if folder is not None and notes_folder.changed(folder, notes_folder.listed(flags.value, flags.runs)):
        notes_folder.start_run()
