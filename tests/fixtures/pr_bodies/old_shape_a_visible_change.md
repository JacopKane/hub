A restart now closes a dialog that hub opened itself, such as a timed job's Add dialog, before it stops the chat. The coordinator opens that dialog again after every turn, so a restart could wait on it for days.

As a user, when I restart my chats, I expect hub's Add dialog to close and come back in the restarted chat, so the restart does not wait for my answer.

As a user, when the model in a chat has asked me something, I expect the restart to hold that chat, so my answer is not lost.

<img width="1120" height="620" alt="The Add dialog closes for the restart and shows again after it" src="https://github.com/user-attachments/assets/00000000-0000-0000-0000-000000000000" />

*The job's Add dialog closes for the restart, the chat comes back, and the dialog shows again.*

```mermaid
sequenceDiagram
  participant Run as Restart run
  participant Mark as Stopping marker
  participant Mod as hub's mod in the chat
  Run->>Mark: write it, with an end time
  Mod->>Mark: read it at the next alarm tick (5 s)
  Mod->>Mod: close its own dialog, pick nothing, open no new one
  Run->>Run: chat is idle, so stop it
  Run->>Mark: remove it
  Run->>Run: resume the chat
  Mod->>Mod: the job is still proposed, so the same dialog opens
```

What changes:

- For each chat it checks, the restart writes a marker, `restart/stopping/<session>.json` in hub's state folder. The marker is removed when the chat is held or exits, and it runs out by itself if the run is killed.
- While the marker is live, the mod closes its own job, alarm or relay dialog without a pick or a snooze, and opens no new one.
- A chat that still shows `waiting` 12 seconds later (`HUB_RESTART_DIALOG_GRACE`) is held, because that question is not hub's.

## To check it

1. In a coordinator chat, restart while a proposed job's Add dialog shows. It closes within about 5 seconds and the chat restarts. Within 30 seconds the dialog is back, and `schedule list` still says `"proposed": true`.
2. Restart while the model in another chat asks a question. That chat is held after about 12 seconds.

## How it was tested

The new scenarios fail on `main` and pass here.

<details><summary>The new scenarios</summary>

In `tests/test_restart.py`, each with a fake mod that watches the marker:

- The coordinator's job dialog closes for a restart, and the chat comes back.
- Turns end while the coordinator waits for its restart, and no new job dialog opens.
- The model's own question still holds a chat, and its marker goes as soon as it is held.
- A held chat's marker goes even when the listing fails, and a killed run's marker runs out by itself.

In `plugins/hub/mod/tests/hub.test.tsx`:

- A marker closes the job dialog but not the model's question beside it, and the job dialog opens again once the marker ends.
- A marker closes the relay dialog with no pick and no Later, and the alarm dialog with no button run and no snooze.
- On a Claude Code that cannot close a dialog, the job dialog stays, its answer still counts, and no new dialog opens.

</details>

In `tests/test_doors.py` 29 passed, in `tests/test_restart.py` 102 passed and in `tests/test_restart_force.py` 24 passed. The feature map, text limit and second reader tests 4 passed, and the mod tests (`claude plugin test plugins/hub`) 223 passed. The Python tests ran before the last commit was amended, and that amend changed only the test map files, `tests/feature_map.json` and `docs/tests-by-feature.md`. A container smoke run walked the GIF's flow on Claude Code 2.1.358 with a mock model.

Other Claude Code versions, iTerm tabs and background chats were not tested. Job and alarm dialogs now open through a question call. If a rule or hook refuses that call, the job is put off, and no scenario covers that case.

Score not run, because no scenario covers this rule.

