---
name: hub-setup
description: Sets hub up on this machine, or sets it up again. It looks at the machine first, asks a few questions in one dialog, says what is on, and helps turn off what the user does not want. Use it when hub's start text says to run hub setup, or when the user asks to set hub up.
allowed-tools: Bash(python3 -I ${CLAUDE_PLUGIN_ROOT}/lib/hub_switch.py setup *), Bash(python3 -I ${CLAUDE_PLUGIN_ROOT}/lib/hub_switch.py show --all), Bash(python3 -I ${CLAUDE_PLUGIN_ROOT}/lib/hub_switch.py profile)
---

Look first and ask little. Almost every part starts on, so setup explains what is on and helps the user turn off what they do not want.

1. Look. The scan is in hub's start text. If this machine was set up before, there is none, so run `python3 -I ${CLAUDE_PLUGIN_ROOT}/lib/hub_switch.py profile` instead. Then run `python3 -I ${CLAUDE_PLUGIN_ROOT}/lib/hub_switch.py show --all` for hub's parts and instruction ids, and read the files the scan lists under "Your own rules".
2. Start the tuner agent with the scan, those rules and the output of show. It answers with one JSON object.
3. Save the answer to a file and run `python3 -I ${CLAUDE_PLUGIN_ROOT}/lib/hub_switch.py setup --answer <file>`. hub drops what it does not know and prints the questions. In Claude Code, the last one is hub's own, about Remote Control. Show each option as hub printed it, in the same order.
4. Ask only those questions. Ask them all in one AskUserQuestion dialog. If there are none, go on.
5. Run `python3 -I ${CLAUDE_PLUGIN_ROOT}/lib/hub_switch.py setup --reply '<json>'` with the answers, with any single quote inside written as '\''. Key each answer by the id that step 3 printed for its question, such as {"3f9a1c2e": "work"}. Leave out each question the user skipped. When the user typed their own answer to the question about what they work in, pass their words. If those words say they would rather not tell, leave the question out.
6. Show the summary exactly as hub printed it. It already says what is on and what each part does. Add one line of your own at most, such as that any part can be turned off in plain words. If the user names a part they do not want, turn it off with hub's switch skill. Then go back to the user's task.

Never ask what the scan already shows, such as the tools, the repo or the sign-in. A part that starts off has its reason, so turn it on only when the user says yes to it. If hub stops with an error, show its output and end setup there.
