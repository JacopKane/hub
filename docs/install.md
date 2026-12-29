# Install, update and remove

[Back to the README](../README.md)

## Install

You need Claude Code and Python 3.11 or newer, on macOS or Linux. hub is tested with Claude Code 2.1.319 and 2.1.346. On another version its setup check adds a note, and on an older Python it shows a warning.

hub is early software for macOS and Linux, and an update can break things. The current version is in [plugin.json](../plugins/hub/.claude-plugin/plugin.json).

1. Install the plugin.

   ```
   claude plugin marketplace add JacopKane/hub
   claude plugin install hub@hub
   ```

2. Start a new chat and answer the setup questions. hub's parts show only in chats you start after the install.
3. Type `/rename HUB`.
4. Open one more chat for each topic. Two topics are enough to start.
5. Send your next request only to HUB.

## Update

hub updates itself. It turns on Claude Code's auto-update for hub's marketplace without asking, and tells you so in one line. Claude Code then installs new versions in the background during a chat, and chats you start later use them. So a new version runs on your machine before you read what changed. If you do not want that, say "turn off self_update", and hub changes only when you update it. A chat that is already open can still install one last update.

To update hub by hand, run these two commands and then start a new chat.

```
claude plugin marketplace update hub
claude plugin update hub@hub
```

## Remove

To remove hub, tell Claude "uninstall hub". hub removes its links and puts back the settings it changed. If hub's agents had taken the place of your own, yours go back too. Your hub settings file stays, so you can install hub again later. If hub had turned on auto-update for its marketplace, hub turns that off too, and auto-update stays off after you uninstall hub. After a new install, say "turn on self_update" if you want it back.
