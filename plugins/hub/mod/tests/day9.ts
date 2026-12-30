// The day 9 screen model, as `hub screen --json` prints it on the made-up fixture in
// tests/fixtures/day9. tests/test_doors.py checks that it still is, with the machine name,
// the times and the doors folder left out. The times are minutes before DAY9_NOW, as in that fixture.
// The start text counts each use of the step as {{step}}, since the step's path differs on each machine.
import type { HubScreen } from '../types'

export const DAY9_NOW = Date.parse('2026-11-09T12:00:00Z')

export const MINUTE = 60 * 1000

export const HOUR = 60 * MINUTE

export const DAY9: HubScreen = /* json */ {
  "tool": "claude_code",
  "header": {
    "machine": "laptop",
    "use": "",
    "parts_on": 39,
    "parts_total": 41,
    "start_text": 16193
  },
  "strip": [
    {
      "id": "offer:researcher",
      "kind": "offer",
      "mark": "+",
      "time": "2026-11-09T11:58:00Z",
      "text": "hub offers researcher, a reading agent for docs and pages, which reports what it read",
      "reason": "you started 6 long reading jobs this week",
      "buttons": [
        {
          "label": "Turn on",
          "args": [
            "on",
            "researcher"
          ]
        },
        {
          "label": "No",
          "args": [
            "no",
            "researcher"
          ]
        }
      ]
    },
    {
      "id": "d9dash000001",
      "kind": "change",
      "mark": "-",
      "time": "2026-11-09T11:57:00Z",
      "text": "tuner turned demo_gate.dashes off",
      "reason": "you went ahead after 4 of 5 dash warnings this week",
      "buttons": [
        {
          "label": "Undo",
          "args": [
            "undo",
            "d9dash000001"
          ]
        }
      ]
    }
  ],
  "band": {
    "runs": true,
    "notices": true,
    "offers": true,
    "chats": true,
    "tasks": true,
    "problems": true,
    "unread": true,
    "pages": true,
    "first_digit": 1,
    "keep_minutes": 5,
    "offer_keep_minutes": 1440,
    "collapse_minutes": 3
  },
  "away": null,
  "board": {
    "chats": null,
    "tasks": null,
    "failed": 0,
    "unread": 0,
    "coordinator": false,
    "pages": []
  },
  "schedule": {
    "coordinator": false
  },
  "periodic": {
    "coordinator": false
  },
  "alarms": {
    "rows": [],
    "more": null,
    "counts": {
      "blocked": 0,
      "error": 0,
      "warning": 0
    },
    "counts_text": "",
    "counts_cells": 0,
    "line": null,
    "new": [],
    "ends": null,
    "file": "/state/alarms/alarms.json",
    "heartbeat": "/state/alarms/heartbeat",
    "coordinator": false,
    "check_coordinator": false
  },
  "relay": true,
  "restart_stopping": "/state/restart/stopping",
  "phone_name": null,
  "chat_color": null,
  "families": [
    {
      "family": "setup",
      "parts_on": 1,
      "parts_total": 1,
      "parts": [
        {
          "id": "tuner",
          "name": "tuner",
          "depth": 0,
          "does": "Sets hub up on the first run. After that it keeps the set small, turning off what you go past.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "listing",
          "next_session": true,
          "stage": null,
          "children": []
        }
      ]
    },
    {
      "family": "tiers",
      "parts_on": 8,
      "parts_total": 9,
      "parts": [
        {
          "id": "builder",
          "name": "builder",
          "depth": 0,
          "does": "An agent for work that needs judgement, such as building, debugging, review and text people read.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "user",
          "scope": "user",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": true,
          "stage": null,
          "children": []
        },
        {
          "id": "context_budget",
          "name": "context_budget",
          "depth": 0,
          "does": "Tells a chat or an agent when its context gets big, because every step reads all of it again. It also tells the main chat when the project's ledger or memory grows past its limits, or when the chat keeps auto-compacting. It never stops a call or a compaction.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": false,
          "stage": null,
          "children": []
        },
        {
          "id": "critic",
          "name": "critic",
          "depth": 0,
          "does": "A read-only agent for reviews where a miss is expensive, such as security, data loss and a review that decides a merge.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": true,
          "stage": null,
          "children": []
        },
        {
          "id": "planner",
          "name": "planner",
          "depth": 0,
          "does": "An agent for plans, task splits and specs that code will follow. It writes only the plan file.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": true,
          "stage": null,
          "children": []
        },
        {
          "id": "researcher",
          "name": "researcher",
          "depth": 0,
          "does": "A read-only agent for reading and summing up docs, pages and code, with the source of each finding.",
          "value": "off",
          "effective": "off",
          "runs": false,
          "by": "offer",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": true,
          "stage": null,
          "children": []
        },
        {
          "id": "reviewer",
          "name": "reviewer",
          "depth": 0,
          "does": "A read-only agent for code review, readiness checks and review of text people read.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": true,
          "stage": null,
          "children": []
        },
        {
          "id": "scout",
          "name": "scout",
          "depth": 0,
          "does": "A small, cheap agent for one mechanical job that ends in a report.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": true,
          "stage": null,
          "children": []
        },
        {
          "id": "tier_rule",
          "name": "tier_rule",
          "depth": 0,
          "does": "Start text that tells the main chat which agent tier fits a job.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "user",
          "scope": "user",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": false,
          "stage": null,
          "children": []
        },
        {
          "id": "worker",
          "name": "worker",
          "depth": 0,
          "does": "An agent that carries out an exact plan, such as running tests, edits a plan spells out and rebases without conflicts.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": true,
          "stage": null,
          "children": []
        }
      ]
    },
    {
      "family": "chats",
      "parts_on": 9,
      "parts_total": 9,
      "parts": [
        {
          "id": "chat_board",
          "name": "chat_board",
          "depth": 0,
          "does": "Shows every Claude Code chat as busy, idle, offline or needs you, with its current task and its tasks.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": false,
          "stage": null,
          "children": []
        },
        {
          "id": "chat_names",
          "name": "chat_names",
          "depth": 0,
          "does": "Messages sent by a chat's name reach the live chat of that name, never a dead row.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": false,
          "stage": null,
          "children": []
        },
        {
          "id": "coordinator",
          "name": "coordinator",
          "depth": 0,
          "does": "One chat the user talks to, which forwards work to the chat that owns it and relays questions back.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": true,
          "stage": null,
          "children": []
        },
        {
          "id": "drive_wait",
          "name": "drive_wait",
          "depth": 0,
          "does": "Lets a chat whose work stopped for a missing drive wait for it. hub's periodic check sees the drive mount and hands the work back to that chat, or to the coordinator when the chat has closed.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": false,
          "stage": null,
          "children": []
        },
        {
          "id": "mail",
          "name": "mail",
          "depth": 0,
          "does": "Lets chats, scripts and the coordinator leave notes for a chat or for you. A running chat gets a notice, and a closed chat sees its notes when it starts.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": false,
          "stage": null,
          "children": []
        },
        {
          "id": "permission_relay",
          "name": "permission_relay",
          "depth": 0,
          "does": "Shows the coordinator the permission prompts and auto mode blocks that wait in other chats, with a button that opens that chat's tab. It approves nothing.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": false,
          "stage": null,
          "children": []
        },
        {
          "id": "private_chat",
          "name": "private_chat",
          "depth": 0,
          "does": "Links the private-chat program in hub's state folder. It starts a Claude Code chat that saves no transcript or prompt history, that hub keeps nothing of, and whose files hub deletes when it ends.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": false,
          "stage": null,
          "children": []
        },
        {
          "id": "restart",
          "name": "restart",
          "depth": 0,
          "does": "Restarts the running chats, each in its own terminal under its own name, and the calling chat last.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": true,
          "stage": null,
          "children": []
        },
        {
          "id": "task_list",
          "name": "task_list",
          "depth": 0,
          "does": "Lists each chat's agents, background jobs, questions, waits on other chats and timers, with their state and cost so far.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": false,
          "stage": null,
          "children": []
        }
      ]
    },
    {
      "family": "questions",
      "parts_on": 2,
      "parts_total": 2,
      "parts": [
        {
          "id": "away_guard",
          "name": "away_guard",
          "depth": 0,
          "does": "Tells a chat when the user is away, so it keeps working while a question waits. It never holds a question.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": false,
          "stage": null,
          "children": []
        },
        {
          "id": "knowledge_only",
          "name": "knowledge_only",
          "depth": 0,
          "does": "Reminds the chat to explain shared material, such as a link, a paste or an image, and to change nothing.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": false,
          "stage": null,
          "children": []
        }
      ]
    },
    {
      "family": "gates",
      "parts_on": 3,
      "parts_total": 3,
      "parts": [
        {
          "id": "demo_gate",
          "name": "demo_gate",
          "depth": 0,
          "does": "A made-up guard for the tests, with a mode, children, options and signals. It has no handler, so it checks nothing.",
          "value": "warn",
          "effective": "warn",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": false,
          "stage": null,
          "children": [
            {
              "id": "demo_gate.dashes",
              "name": "dashes",
              "depth": 1,
              "does": "Would stop an em dash.",
              "value": "off",
              "effective": "off",
              "runs": false,
              "by": "tuner",
              "scope": "user",
              "relevant": true,
              "hidden_because": null,
              "cost": "",
              "next_session": false,
              "stage": null
            }
          ]
        },
        {
          "id": "setup_guard",
          "name": "setup_guard",
          "depth": 0,
          "does": "For hub maintainers. Keeps a new hook, script, agent, command or shared skill out of the personal Claude config repo, so it lands in the hub plugin and every hub user gets it. Without hub_repo it does nothing.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": false,
          "stage": null,
          "children": []
        },
        {
          "id": "state_files",
          "name": "state_files",
          "depth": 0,
          "does": "Refuses a new notes, findings, progress or other working-state file in a project's Claude folder, and points the chat to the ledger or memory instead.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": false,
          "stage": null,
          "children": []
        }
      ]
    },
    {
      "family": "rules",
      "parts_on": 7,
      "parts_total": 8,
      "parts": [
        {
          "id": "hub_style",
          "name": "hub_style",
          "depth": 0,
          "does": "An output style with a status block around each step, short plain replies, linked references and big jobs handed to agents.",
          "value": "off",
          "effective": "off",
          "runs": false,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": false,
          "stage": null,
          "children": []
        },
        {
          "id": "humanize",
          "name": "humanize",
          "depth": 0,
          "does": "Hands writing work to the user's own writing skill, or says in one line how to add one.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": true,
          "stage": null,
          "children": []
        },
        {
          "id": "main_chat_file",
          "name": "main_chat_file",
          "depth": 0,
          "does": "Adds a file of your own to the start text of each main chat, after hub's own start text. Agents never get it.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "start text",
          "next_session": true,
          "stage": null,
          "children": []
        },
        {
          "id": "own_repos",
          "name": "own_repos",
          "depth": 0,
          "does": "In the repos you name, a chat may push its own branches and open, mark ready and merge its own PRs without asking. No settings file inside a repo can turn it on or name a repo. A push to the default branch, a release and comments on other people's work still wait for your order.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": false,
          "stage": null,
          "children": []
        },
        {
          "id": "path_rules",
          "name": "path_rules",
          "depth": 0,
          "does": "Gives the rules for UI, tests or docs the first time a chat reads or changes a matching file, so they cost nothing until then.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": false,
          "stage": null,
          "children": []
        },
        {
          "id": "pr",
          "name": "pr",
          "depth": 0,
          "does": "Opens and updates pull requests the way each repo's guide asks. Steps that notify people wait for the user's order.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": true,
          "stage": null,
          "children": []
        },
        {
          "id": "pr_gif",
          "name": "pr_gif",
          "depth": 0,
          "does": "A skill for a GIF or an image in a PR body or comment. It records the real product, checks each frame for private data, uploads the file as a GitHub attachment and embeds it with a caption.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": true,
          "stage": null,
          "children": []
        },
        {
          "id": "working_rules",
          "name": "working_rules",
          "depth": 0,
          "does": "Start text with working rules for shared links, questions, reading first, writing, published text, delivery and judgement.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": false,
          "stage": null,
          "children": []
        }
      ]
    },
    {
      "family": "learning",
      "parts_on": 1,
      "parts_total": 1,
      "parts": [
        {
          "id": "learn",
          "name": "learn",
          "depth": 0,
          "does": "A skill that turns a correction into one lasting rule in your own Claude folder. It asks first when that folder has a git remote.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": true,
          "stage": null,
          "children": []
        }
      ]
    },
    {
      "family": "screens",
      "parts_on": 2,
      "parts_total": 2,
      "parts": [
        {
          "id": "chat_colors",
          "name": "chat_colors",
          "depth": 0,
          "does": "Gives each running chat in a terminal its own prompt bar color, so you can tell your tabs apart. Up to eight chats get different colors, and a ninth shares the color that the fewest chats wear. It runs /color once per chat, only while the chat is idle and its prompt box is empty. A color you picked or reset stays. A resumed chat keeps its color too, unless hub gave it that color and another running chat has it now. Then hub gives it a free one. Turning it off keeps the colors the chats already have.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": false,
          "stage": null,
          "children": []
        },
        {
          "id": "status_band",
          "name": "status_band",
          "depth": 0,
          "does": "Rows above the prompt, and one row under it. The top row shows your other chats and the features button. Below it come a question from another chat or the newest change or offer with its buttons, then every chat's rows, with the rows that wait on you first. Later rows never show here. Done rows stay for a day. These rows fold away after a few minutes, unless you are away. The row under the prompt lists the pages your chats published in the last two days, newest first.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": false,
          "stage": null,
          "children": []
        }
      ]
    },
    {
      "family": "tools",
      "parts_on": 5,
      "parts_total": 5,
      "parts": [
        {
          "id": "brew_update",
          "name": "brew_update",
          "depth": 0,
          "does": "Lets Claude Code upgrade a Homebrew install by itself, as it already does for a native install. While claude comes from Homebrew, it sets env.CLAUDE_CODE_PACKAGE_MANAGER_AUTO_UPDATE to 1 in your Claude Code settings, and Claude Code then runs brew upgrade on its own. It stays off while DISABLE_AUTOUPDATER or DISABLE_UPDATES is set. If your shell exports the key with another value before hub first writes it, the part turns off and keeps your value. After hub has written the key, an export changes nothing, because the value in your settings wins. Turning the part off puts back what the key held before, from the next launch.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": false,
          "stage": null,
          "children": []
        },
        {
          "servers": [
            "computer"
          ],
          "id": "computer_control",
          "name": "computer_control",
          "depth": 0,
          "does": "Lets a chat use Mac apps with the computer tools, which run a bounded cua-driver with telemetry off. Every app in the Mac's app folders works except the ones the user blocks. No app is blocked at the start. No step is blocked until the user turns a block on, such as send buttons or their own words. Without cua-driver it adds no tools.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": true,
          "stage": null,
          "children": []
        },
        {
          "id": "key_store",
          "name": "key_store",
          "depth": 0,
          "does": "Keeps the user's keys in the keychain on macOS or the keyring on Linux, and gives one to a command, so a chat sees only its name.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": true,
          "stage": null,
          "children": []
        },
        {
          "id": "remote_control",
          "name": "remote_control",
          "depth": 0,
          "does": "Starts every new Claude Code chat with Remote Control on, so you can follow and steer it from claude.ai or the Claude app. It sets remoteControlAtStartup to true in your Claude Code settings, and attribution.sessionUrl to false, so your commits and pull requests get no claude.ai chat link. Setup turns it on, and you can pick Off there. It stays off while DO_NOT_TRACK or DISABLE_TELEMETRY is set. After setup, an update keeps a false you set yourself. Turning the part off puts back what both keys held before.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": false,
          "stage": null,
          "children": []
        },
        {
          "id": "self_update",
          "name": "self_update",
          "depth": 0,
          "does": "Keeps hub up to date through Claude Code. It sets autoUpdate to true for hub's marketplace in your Claude Code settings, and Claude Code then updates hub in the background while you work. A new version reaches you before you read what changed, and chats you start later use it. If you set autoUpdate to false yourself, the part turns off and your value stays. DISABLE_AUTOUPDATER, DISABLE_UPDATES or CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC turns it off too, unless FORCE_AUTOUPDATE_PLUGINS is set or you turned the part on yourself. If the marketplace you installed hub from offers other plugins too, hub leaves it alone until you say \"turn on self_update\". Those plugins then update by themselves too. Turning the part off sets autoUpdate to false when hub has a record that it turned it on. Any other true stays, and hub then says how to turn it off. A hub that runs from a local folder is left alone.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": false,
          "stage": null,
          "children": []
        }
      ]
    },
    {
      "family": "notify",
      "parts_on": 1,
      "parts_total": 1,
      "parts": [
        {
          "id": "sweep",
          "name": "sweep",
          "depth": 0,
          "does": "Tells you each new reply that a schedule job of yours saw, once, and names each folder it could not prove it read. It works only while the coordinator chat runs.",
          "value": "on",
          "effective": "on",
          "runs": true,
          "by": "default",
          "scope": "shipped",
          "relevant": true,
          "hidden_because": null,
          "cost": "",
          "next_session": false,
          "stage": null,
          "children": []
        }
      ]
    }
  ],
  "hidden": 0,
  "everything": false,
  "command_clash": null,
  "tuner": {
    "pending": 0,
    "since": "",
    "side_call": true
  }
}
