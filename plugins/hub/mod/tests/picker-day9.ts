// The full screen model the feature picker reads, as `hub screen --json --all` prints it on
// the made-up day 9 fixture, with most children left out. tests/test_picker_model.py checks
// that each row here still equals the real row of that id.
import type { HubPickerScreen } from '../types'

export const PICKER_DAY9: HubPickerScreen = /* json */ {
  "tool": "claude_code",
  "header": {
    "machine": "laptop",
    "use": "",
    "parts_on": 21,
    "parts_total": 27,
    "start_text": 1210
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
    "chats": false,
    "tasks": false,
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
  "relay": false,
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
          "kind": "agent",
          "type": "switch",
          "values": [
            "off",
            "on"
          ],
          "waits_for": [],
          "new": false,
          "children": [
            {
              "id": "tuner.model",
              "name": "model",
              "depth": 1,
              "does": "The model the setup agent runs on.",
              "value": "haiku",
              "effective": "haiku",
              "runs": true,
              "by": "default",
              "scope": "shipped",
              "relevant": true,
              "hidden_because": null,
              "cost": "",
              "next_session": false,
              "stage": null,
              "kind": "option",
              "type": "choice",
              "values": [
                "haiku",
                "sonnet",
                "opus"
              ],
              "waits_for": []
            },
            {
              "id": "tuner.setup",
              "name": "setup",
              "depth": 1,
              "does": "Runs on the first session start, and again when you ask hub to run setup.",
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
              "kind": "behavior",
              "type": "switch",
              "values": [
                "off",
                "on"
              ],
              "waits_for": []
            },
            {
              "id": "tuner.setup.instructions",
              "name": "setup.instructions",
              "depth": 2,
              "does": "The sections of the setup agent's instructions.",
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
              "kind": "group",
              "type": "switch",
              "values": [
                "off",
                "on"
              ],
              "waits_for": []
            },
            {
              "id": "tuner.setup.instructions.one_dialog",
              "name": "setup.instructions.one_dialog",
              "depth": 3,
              "does": "Puts every question in one dialog, each one skippable.",
              "value": "on",
              "effective": "on",
              "runs": true,
              "by": "default",
              "scope": "shipped",
              "relevant": true,
              "hidden_because": null,
              "cost": "per use",
              "next_session": false,
              "stage": null,
              "kind": "instruction",
              "type": "switch",
              "values": [
                "off",
                "on"
              ],
              "waits_for": []
            }
          ]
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
          "kind": "agent",
          "type": "switch",
          "values": [
            "off",
            "on"
          ],
          "waits_for": [],
          "new": false,
          "children": [
            {
              "id": "builder.model",
              "name": "model",
              "depth": 1,
              "does": "The model builder runs on.",
              "value": "opus",
              "effective": "opus",
              "runs": true,
              "by": "default",
              "scope": "shipped",
              "relevant": true,
              "hidden_because": null,
              "cost": "",
              "next_session": false,
              "stage": null,
              "kind": "option",
              "type": "choice",
              "values": [
                "haiku",
                "sonnet",
                "opus"
              ],
              "waits_for": []
            },
            {
              "id": "builder.effort",
              "name": "effort",
              "depth": 1,
              "does": "How hard builder thinks before it answers.",
              "value": "high",
              "effective": "high",
              "runs": true,
              "by": "default",
              "scope": "shipped",
              "relevant": true,
              "hidden_because": null,
              "cost": "",
              "next_session": false,
              "stage": null,
              "kind": "option",
              "type": "choice",
              "values": [
                "low",
                "medium",
                "high",
                "xhigh",
                "max"
              ],
              "waits_for": []
            },
            {
              "id": "builder.instructions",
              "name": "instructions",
              "depth": 1,
              "does": "The sections of builder's instructions.",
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
              "kind": "group",
              "type": "switch",
              "values": [
                "off",
                "on"
              ],
              "waits_for": []
            },
            {
              "id": "builder.instructions.read_first",
              "name": "instructions.read_first",
              "depth": 2,
              "does": "Reads every source that governs the work first, and names them.",
              "value": "on",
              "effective": "on",
              "runs": true,
              "by": "default",
              "scope": "shipped",
              "relevant": true,
              "hidden_because": null,
              "cost": "per use",
              "next_session": false,
              "stage": null,
              "kind": "instruction",
              "type": "switch",
              "values": [
                "off",
                "on"
              ],
              "waits_for": []
            },
            {
              "id": "builder.instructions.test_first",
              "name": "instructions.test_first",
              "depth": 2,
              "does": "Writes or runs the test before the change.",
              "value": "on",
              "effective": "on",
              "runs": true,
              "by": "default",
              "scope": "shipped",
              "relevant": true,
              "hidden_because": null,
              "cost": "per use",
              "next_session": false,
              "stage": null,
              "kind": "instruction",
              "type": "switch",
              "values": [
                "off",
                "on"
              ],
              "waits_for": []
            }
          ]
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
          "kind": "hook",
          "type": "switch",
          "values": [
            "off",
            "on"
          ],
          "waits_for": [],
          "new": false,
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
          "kind": "agent",
          "type": "switch",
          "values": [
            "off",
            "on"
          ],
          "waits_for": [],
          "new": false,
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
          "kind": "agent",
          "type": "switch",
          "values": [
            "off",
            "on"
          ],
          "waits_for": [],
          "new": false,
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
          "kind": "agent",
          "type": "switch",
          "values": [
            "off",
            "on"
          ],
          "waits_for": [],
          "new": true,
          "children": [
            {
              "id": "researcher.model",
              "name": "model",
              "depth": 1,
              "does": "The model researcher runs on.",
              "value": "sonnet",
              "effective": "sonnet",
              "runs": false,
              "by": "default",
              "scope": "shipped",
              "relevant": true,
              "hidden_because": null,
              "cost": "",
              "next_session": false,
              "stage": null,
              "kind": "option",
              "type": "choice",
              "values": [
                "haiku",
                "sonnet",
                "opus"
              ],
              "waits_for": [
                "researcher"
              ]
            },
            {
              "id": "researcher.instructions",
              "name": "instructions",
              "depth": 1,
              "does": "The sections of researcher's instructions.",
              "value": "on",
              "effective": "on",
              "runs": false,
              "by": "default",
              "scope": "shipped",
              "relevant": true,
              "hidden_because": null,
              "cost": "",
              "next_session": false,
              "stage": null,
              "kind": "group",
              "type": "switch",
              "values": [
                "off",
                "on"
              ],
              "waits_for": [
                "researcher"
              ]
            },
            {
              "id": "researcher.instructions.read_only",
              "name": "instructions.read_only",
              "depth": 2,
              "does": "Changes no file, and runs only commands that read.",
              "value": "on",
              "effective": "on",
              "runs": false,
              "by": "default",
              "scope": "shipped",
              "relevant": true,
              "hidden_because": null,
              "cost": "per use",
              "next_session": false,
              "stage": null,
              "kind": "instruction",
              "type": "switch",
              "values": [
                "off",
                "on"
              ],
              "waits_for": [
                "researcher"
              ]
            }
          ]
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
          "kind": "agent",
          "type": "switch",
          "values": [
            "off",
            "on"
          ],
          "waits_for": [],
          "new": false,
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
          "kind": "agent",
          "type": "switch",
          "values": [
            "off",
            "on"
          ],
          "waits_for": [],
          "new": false,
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
          "kind": "rule",
          "type": "switch",
          "values": [
            "off",
            "on"
          ],
          "waits_for": [],
          "new": false,
          "children": [
            {
              "id": "tier_rule.table",
              "name": "table",
              "depth": 1,
              "does": "A table of the agent tiers, with one row for each agent that runs. The agents of a workflow script follow it too.",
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
              "kind": "behavior",
              "type": "switch",
              "values": [
                "off",
                "on"
              ],
              "waits_for": []
            },
            {
              "id": "tier_rule.table.standard",
              "name": "table.standard",
              "depth": 2,
              "does": "The row for reading, research, test runs and edits that follow a plan, done by researcher and worker.",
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
              "kind": "instruction",
              "type": "switch",
              "values": [
                "off",
                "on"
              ],
              "waits_for": []
            }
          ]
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
          "kind": "agent",
          "type": "switch",
          "values": [
            "off",
            "on"
          ],
          "waits_for": [],
          "new": false,
          "children": []
        }
      ]
    },
    {
      "family": "chats",
      "parts_on": 5,
      "parts_total": 6,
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
          "kind": "hook",
          "type": "switch",
          "values": [
            "off",
            "on"
          ],
          "waits_for": [],
          "new": false,
          "children": [
            {
              "id": "chat_board.pages",
              "name": "pages",
              "depth": 1,
              "does": "Keeps the claude.ai pages (artifacts) your chats publish for two days, so the status band can list them under the prompt.",
              "value": "on",
              "effective": "on",
              "runs": true,
              "by": "default",
              "scope": "shipped",
              "relevant": true,
              "hidden_because": null,
              "cost": "none",
              "next_session": false,
              "stage": null,
              "kind": "behavior",
              "type": "switch",
              "values": [
                "off",
                "on"
              ],
              "waits_for": []
            }
          ]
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
          "kind": "hook",
          "type": "switch",
          "values": [
            "off",
            "on"
          ],
          "waits_for": [],
          "new": false,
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
          "kind": "skill",
          "type": "switch",
          "values": [
            "off",
            "on"
          ],
          "waits_for": [],
          "new": false,
          "children": [
            {
              "id": "coordinator.name",
              "name": "name",
              "depth": 1,
              "does": "The name of the coordinator chat. A chat takes it with /rename or --name.",
              "value": "HUB",
              "effective": "HUB",
              "runs": true,
              "by": "default",
              "scope": "shipped",
              "relevant": true,
              "hidden_because": null,
              "cost": "",
              "next_session": false,
              "stage": null,
              "kind": "option",
              "type": "text",
              "values": [],
              "waits_for": []
            },
            {
              "id": "coordinator.start_nudge",
              "name": "start_nudge",
              "depth": 1,
              "does": "The chat with the coordinator's name is told to load hub-coordinator until it does.",
              "value": "on",
              "effective": "on",
              "runs": true,
              "by": "default",
              "scope": "shipped",
              "relevant": true,
              "hidden_because": null,
              "cost": "per use",
              "next_session": false,
              "stage": null,
              "kind": "behavior",
              "type": "switch",
              "values": [
                "off",
                "on"
              ],
              "waits_for": []
            },
            {
              "id": "coordinator.delegate_nudge",
              "name": "delegate_nudge",
              "depth": 1,
              "does": "Adds one line that asks whether to delegate, after every few tool calls on one prompt.",
              "value": "on",
              "effective": "on",
              "runs": true,
              "by": "default",
              "scope": "shipped",
              "relevant": true,
              "hidden_because": null,
              "cost": "per use",
              "next_session": false,
              "stage": null,
              "kind": "behavior",
              "type": "switch",
              "values": [
                "off",
                "on"
              ],
              "waits_for": []
            },
            {
              "id": "coordinator.delegate_nudge.allowed",
              "name": "delegate_nudge.allowed",
              "depth": 2,
              "does": "Paths the coordinator keeps its own notes in, as globs, so work on them is not counted. {state} is hub's state folder.",
              "value": [
                "~/.claude/projects/*/memory/*",
                "{state}/*"
              ],
              "effective": [
                "~/.claude/projects/*/memory/*",
                "{state}/*"
              ],
              "runs": true,
              "by": "default",
              "scope": "shipped",
              "relevant": true,
              "hidden_because": null,
              "cost": "",
              "next_session": false,
              "stage": null,
              "kind": "option",
              "type": "list",
              "values": [],
              "waits_for": []
            },
            {
              "id": "coordinator.instructions",
              "name": "instructions",
              "depth": 1,
              "does": "The sections of the hub-coordinator skill.",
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
              "kind": "group",
              "type": "switch",
              "values": [
                "off",
                "on"
              ],
              "waits_for": []
            },
            {
              "id": "coordinator.instructions.forward",
              "name": "instructions.forward",
              "depth": 2,
              "does": "Forward the user's words to the chat that owns the topic.",
              "value": "on",
              "effective": "on",
              "runs": true,
              "by": "default",
              "scope": "shipped",
              "relevant": true,
              "hidden_because": null,
              "cost": "per use",
              "next_session": false,
              "stage": null,
              "kind": "instruction",
              "type": "switch",
              "values": [
                "off",
                "on"
              ],
              "waits_for": []
            }
          ]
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
          "kind": "hook",
          "type": "switch",
          "values": [
            "off",
            "on"
          ],
          "waits_for": [],
          "new": false,
          "children": [
            {
              "id": "permission_relay.list",
              "name": "list",
              "depth": 1,
              "does": "Records each permission prompt that waits in another chat. The record goes when the prompt is answered, its turn ends or the chat ends.",
              "value": "on",
              "effective": "on",
              "runs": true,
              "by": "default",
              "scope": "shipped",
              "relevant": true,
              "hidden_because": null,
              "cost": "none",
              "next_session": false,
              "stage": null,
              "kind": "behavior",
              "type": "switch",
              "values": [
                "off",
                "on"
              ],
              "waits_for": []
            },
            {
              "id": "permission_relay.list.preview_chars",
              "name": "list.preview_chars",
              "depth": 2,
              "does": "How many characters of the command the dialog shows. 0 shows only the chat and the tool.",
              "value": 300,
              "effective": 300,
              "runs": true,
              "by": "default",
              "scope": "shipped",
              "relevant": true,
              "hidden_because": null,
              "cost": "",
              "next_session": false,
              "stage": null,
              "kind": "option",
              "type": "number",
              "values": [],
              "waits_for": []
            }
          ]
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
          "kind": "skill",
          "type": "switch",
          "values": [
            "off",
            "on"
          ],
          "waits_for": [],
          "new": false,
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
          "kind": "hook",
          "type": "switch",
          "values": [
            "off",
            "on"
          ],
          "waits_for": [],
          "new": false,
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
          "kind": "hook",
          "type": "switch",
          "values": [
            "off",
            "on"
          ],
          "waits_for": [],
          "new": false,
          "children": []
        }
      ]
    },
    {
      "family": "gates",
      "parts_on": 1,
      "parts_total": 1,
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
          "kind": "hook",
          "type": "mode",
          "values": [
            "off",
            "warn",
            "block"
          ],
          "waits_for": [],
          "new": false,
          "children": [
            {
              "id": "demo_gate.targets",
              "name": "targets",
              "depth": 1,
              "does": "The steps it would check.",
              "value": "on",
              "effective": "warn",
              "runs": true,
              "by": "default",
              "scope": "shipped",
              "relevant": true,
              "hidden_because": null,
              "cost": "",
              "next_session": false,
              "stage": null,
              "kind": "group",
              "type": "switch",
              "values": [
                "off",
                "on",
                "warn",
                "block"
              ],
              "waits_for": []
            },
            {
              "id": "demo_gate.targets.commit",
              "name": "targets.commit",
              "depth": 2,
              "does": "Would check commit messages.",
              "value": "on",
              "effective": "warn",
              "runs": true,
              "by": "default",
              "scope": "shipped",
              "relevant": true,
              "hidden_because": null,
              "cost": "",
              "next_session": false,
              "stage": null,
              "kind": "behavior",
              "type": "switch",
              "values": [
                "off",
                "on",
                "warn",
                "block"
              ],
              "waits_for": []
            },
            {
              "id": "demo_gate.secrets",
              "name": "secrets",
              "depth": 1,
              "does": "Would stop keys and tokens.",
              "value": "on",
              "effective": "warn",
              "runs": true,
              "by": "default",
              "scope": "shipped",
              "relevant": true,
              "hidden_because": null,
              "cost": "",
              "next_session": false,
              "stage": null,
              "kind": "behavior",
              "type": "switch",
              "values": [
                "off",
                "on",
                "warn",
                "block"
              ],
              "waits_for": []
            },
            {
              "id": "demo_gate.private_words",
              "name": "private_words",
              "depth": 1,
              "does": "Would stop a word from the private words list.",
              "value": "on",
              "effective": "warn",
              "runs": false,
              "by": "default",
              "scope": "shipped",
              "relevant": true,
              "hidden_because": null,
              "cost": "",
              "next_session": false,
              "stage": null,
              "kind": "behavior",
              "type": "switch",
              "values": [
                "off",
                "on",
                "warn",
                "block"
              ],
              "waits_for": [
                "core.private_words or core.private_words_files"
              ]
            }
          ]
        }
      ]
    },
    {
      "family": "rules",
      "parts_on": 3,
      "parts_total": 4,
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
          "kind": "style",
          "type": "switch",
          "values": [
            "off",
            "on"
          ],
          "waits_for": [],
          "new": false,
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
          "kind": "skill",
          "type": "switch",
          "values": [
            "off",
            "on"
          ],
          "waits_for": [],
          "new": false,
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
          "kind": "rule",
          "type": "switch",
          "values": [
            "off",
            "on"
          ],
          "waits_for": [],
          "new": false,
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
          "kind": "rule",
          "type": "switch",
          "values": [
            "off",
            "on"
          ],
          "waits_for": [],
          "new": false,
          "children": []
        }
      ]
    },
    {
      "family": "screens",
      "parts_on": 1,
      "parts_total": 1,
      "parts": [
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
          "kind": "mod",
          "type": "switch",
          "values": [
            "off",
            "on"
          ],
          "waits_for": [],
          "new": false,
          "children": [
            {
              "id": "status_band.notices",
              "name": "notices",
              "depth": 1,
              "does": "Shows the newest changes, each with Undo.",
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
              "kind": "behavior",
              "type": "switch",
              "values": [
                "off",
                "on"
              ],
              "waits_for": []
            },
            {
              "id": "status_band.notices.keep_minutes",
              "name": "notices.keep_minutes",
              "depth": 2,
              "does": "How many minutes a change line stays, unless you act on it first. Undo still works later through \"undo that\".",
              "value": 5,
              "effective": 5,
              "runs": true,
              "by": "default",
              "scope": "shipped",
              "relevant": true,
              "hidden_because": null,
              "cost": "",
              "next_session": false,
              "stage": null,
              "kind": "option",
              "type": "number",
              "values": [],
              "waits_for": []
            },
            {
              "id": "status_band.chats",
              "name": "chats",
              "depth": 1,
              "does": "Shows your other chats with their state, and the question of a chat that needs you.",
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
              "kind": "behavior",
              "type": "switch",
              "values": [
                "off",
                "on"
              ],
              "waits_for": []
            },
            {
              "id": "status_band.pages",
              "name": "pages",
              "depth": 1,
              "does": "Shows a row under the prompt with the claude.ai pages your chats published in the last two days, newest first.",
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
              "kind": "behavior",
              "type": "switch",
              "values": [
                "off",
                "on"
              ],
              "waits_for": []
            }
          ]
        }
      ]
    }
  ],
  "hidden": 1,
  "everything": true,
  "command_clash": null,
  "tuner": {
    "pending": 0,
    "since": "",
    "side_call": true
  }
}
