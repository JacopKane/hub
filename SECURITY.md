# Security

## Report a problem

Please report a security problem in private, with the "Report a vulnerability" button on this repo's Security tab on GitHub. Do not open a public issue for it. Say what you saw, how to repeat it, and which hub and Claude Code versions you use.

## What hub reads, writes and sends

hub runs on your machine, in the hooks that Claude Code runs for each session and tool call. It sends no telemetry and opens no network connection of its own.

There are three exceptions. When the restart part is on, a restart of all chats upgrades Claude Code by default with `brew upgrade` or `claude update`, which downloads the new version. Pass `--no-upgrade` to skip it for one round, or turn `restart.upgrade` off to stop it for every round. The brew_update part is on by default. While Claude Code comes from Homebrew, it sets `env.CLAUDE_CODE_PACKAGE_MANAGER_AUTO_UPDATE` to 1 in `~/.claude/settings.json`, and Claude Code then runs `brew upgrade` by itself. Say "turn off brew_update" to stop that from the next launch.

The third is self_update, which is also on by default. It sets `autoUpdate` to true for hub's marketplace in `~/.claude/settings.json`, and Claude Code then downloads and installs new hub versions by itself. A new version, and any problem in it, reaches your machine before you read it. If you want to read each version first, say "turn off self_update" and update hub by hand. A chat that is already open can still install one last update, because Claude Code reads the setting only when a chat starts. hub never overrides a false you set yourself, unless you tell it to turn the part on. If the marketplace you installed hub from offers other plugins too, hub leaves it alone until you say "turn on self_update", because the setting updates all of them. When you uninstall hub, it changes its own true to false, and that false stays in the file.

- hub reads its own settings and the hook input for each tool call. At setup it also scans the machine for its name and system, tool versions, the terminal, the sign-in method and the time zone. It also notes which sync apps (iCloud Drive, Dropbox, Syncthing, Google Drive) have a folder in your home, whether git has a user name, whether the current repo has a remote, CI or compose files, and the names of your own rules, agents and MCP servers. It keeps a short hash of the account, never the email.
- hub writes its settings to `~/.config/claude-hub/` and its state to `~/.local/state/claude-hub/`, or under `XDG_CONFIG_HOME` and `XDG_STATE_HOME` when they are set. Parts you switch on add links under `~/.claude/` and keys in `~/.claude/settings.json`. hub records the old value of each key and puts it back when you uninstall.
- The key store reads and writes keys in your macOS login keychain, only when you run `store-key` or a command runs `with-key`. hub's own files hold the names and dates, never a key. When you uninstall hub, the keys stay, and hub prints the line that deletes each one.
- hub sends nothing by itself. Its start text and setup questions go into your chat, so your model provider sees them like any other chat text. At setup, the hub-setup skill reads your own CLAUDE.md and rules files and passes their contents, with the scan, to the tuner agent. The tuner uses them to find which of hub's instructions your rules already hold. Later, when the tuner picks which of hub's suggested changes to make, it gets only that list and its instructions. Both steps run as agents in Claude Code. Parts that pass messages between chats use local sockets.

## Design limits

hub's gates and guards catch mistakes in the tool calls they check. They are not a sandbox against code that a person or a program runs on purpose on the same computer.

The checks run on your machine, in the hooks that every tool call passes through. hub's switch step takes a change from the model the same as one from you, so a chat, or text injected into one, can switch off a gate, a guard or a privacy check, or change a value you pinned. The step records such a change as the model's. A repo's committed hub file still can not lower a privacy check, because anyone who clones the repo gets that file.

The key store keeps a key out of the chat, the transcript and your shell's history. It is not a lock. Any program that runs as you can read the keychain items and the environment of the command that got the key. `with-key` hides the key in what the command prints. It finds the key as it is, in base64, in the quotes and backslashes that sh, bash, zsh and git add, and without the space around it. It also finds a key whose special characters are written as `%` and two hex digits, as in a URL, or as `\u` and four, as in JSON. It still finds a key after the `echo` of sh has turned a `\n` in it into a line break. It misses such a key when fewer than 8 characters are left, or when the key also holds `\c`, `\e`, `\x` or a backslash before a digit from 1 to 7. It can not hide a key that the command cuts up, breaks over lines, quotes twice or changes, URL-encodes twice, encodes in another way such as hex or HTML, writes to a file or sends over the network. Claude Code matches a deny rule against the command as written, so a rule of yours such as one for `git push` may not match that command behind `with-key`.

Because the checks are not a sandbox, hub also keeps every change in view. Each change hub makes to its flags, whether you, the model, setup or the tuner asked for it, shows in one line with an undo.
