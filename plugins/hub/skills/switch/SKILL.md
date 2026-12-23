---
name: switch
description: Turns hub's parts on or off, lists them, undoes a change or uninstalls hub, when the user asks in plain words, such as "turn off texts first", "switch on the researcher agent", "what does hub have on?", "undo that" or "uninstall hub".
allowed-tools: Bash(python3 -I ${CLAUDE_PLUGIN_ROOT}/lib/hub_switch.py *)
---

The user changes hub by asking in plain words. Run hub's step once for each request:

```
python3 -I ${CLAUDE_PLUGIN_ROOT}/lib/hub_switch.py <words>
```

- To see the parts and their flags, use `show`. Use it first when you are not sure which flag the user means.
- To turn a part or a flag on or off, use `on <flag>` or `off <flag>`, such as `off pr.instructions.texts_first` for "turn off texts first" or `off status_band.pages` for "turn off the pages row".
- When the user turns something off because it misbehaves, add the bug in a few words: `off <flag> --because-of-bug '<what went wrong>'`, with any single quote in it written as '\''. After an update hub reminds the user once that it is still off. If the bug is not clear, do not ask, and use a plain `off`.
- To give a flag a value, use `set <flag> <value>`.
- For "keep X" or "keep X as it is", use `pin <flag>`. hub then stops offering to change it.
- When the user says what they work in, so that questions fit them, use `profile set user_background '<field and experience>'`, quoted the same way. An empty text takes it out. `undo` does not cover this, so to take it back, set the old value hub printed.
- For "undo that", use `undo`. To undo an older change, find its id with `history` and use `undo <id>`.
- For "what did hub change?", use `history`. It lists the last 20 changes, newest first, with their ids.
- To check the setup, use `doctor`.
- For "uninstall hub", use `uninstall`. It removes hub's links, puts back the settings hub changed and the agents of the user's that hub held, and keeps the user's own files. When it names a held file that could not go back, tell the user both places. Run it only when the user asks for it.

Reply with the line hub printed, in a code block, and nothing more. It says what changed and how to undo it.

If hub refuses a change, show its answer. It says why and what to do instead.
