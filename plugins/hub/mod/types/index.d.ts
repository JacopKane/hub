// The part of hub's screen model that the mod reads, as the step's `screen --json` prints it.
// plugins/hub/lib/hub/screen.py builds it, and tests/test_doors.py checks the fixture in mod/tests.

// prints says the step's answer goes to the transcript, so the band does not reread after it.
export type HubButton = { label: string; args: string[]; prints?: boolean }

export type HubStripLine = {
  id: string
  kind: 'change' | 'undo' | 'offer' | 'update'
  mark: '+' | '-' | '~'
  time: string
  text: string
  reason: string
  buttons: HubButton[]
}

export type HubBandFlags = {
  runs: boolean
  notices: boolean
  tasks: boolean
  offers: boolean
  chats: boolean
  problems: boolean
  // Whether status_band.unread runs, so the top row shows the viewer's unread notes as ✉N.
  unread: boolean
  // Whether status_band.pages runs, so one row under the prompt lists the pages the chats published.
  pages: boolean
  first_digit: number
  // How many minutes a change, undo or update line stays, and how many an offer stays.
  keep_minutes: number
  offer_keep_minutes: number
  // After how many minutes on screen the rows below the top row fold away, unless the user is away. 0 keeps them.
  collapse_minutes: number
}

// The band's task rows from the chat board. Each row is one task line with its width in cells. There
// are at most four, the ones that wait on the user first, then a line with the count of the rest.
export type HubBandTasks = {
  rows: { line: string; cells: number; state: 'needs_you' | 'working' | 'queued' | 'done' }[]
  more: number
  more_line: string | null
}

// The rows below the top row as the band last noted them, and when the last new row came. While the user
// is away, each note moves since forward, so the rows stay until a few minutes after the user is back.
export type HubHeldLine = { line: string | null; since: number }

// What the mod's last session start found, as the step keeps it for the doctor.
// shown says the band drew the clash line. A record from before 0.20.7 has no shown.
export type HubCommandClash = { used: string | null; refused: Record<string, string>; folder: string; time: string; shown?: boolean }

// The band's chats zone: the other chats in full, folded to counters and one entry per chat, with
// their width in terminal cells and whether the chat asks (those come first), and the question of
// the first other chat that needs the user, with its line's width in cells.
export type HubChatsZone = {
  full: string
  full_cells: number
  folded: string
  folded_cells: number
  entries: { text: string; cells: number; asks: boolean }[]
  question: { chat: string; session: string; line: string; cells: number } | null
}

export type HubAlarmLevel = 'blocked' | 'error' | 'warning'

// A button on an alarm row. Its args are always `alarm act <id> <action>`; prints says the step's answer goes
// to the transcript (Open prints the chat's card), so the band does not reread after it.
export type HubAlarmButton = { action: string; label: string; args: string[]; prints: boolean }

// One alarm row: its text starts with the level's mark, and cells is its width as the step counts it. typed is the
// step that closes it as words after the command, such as "alarm dismiss 3f0a", or null when none does. An older
// step leaves it out.
export type HubAlarmRow = {
  id: string
  level: HubAlarmLevel
  text: string
  cells: number
  buttons: HubAlarmButton[]
  typed?: string | null
}

// The alarm block of the screen model. rows are the worst alarms (at most 3), more the "+N more" line, line the
// counts and the worst alarm in at most 40 cells for the question dialog and the status line. new holds the
// blocked and error alarms the owner was not told about yet. file and heartbeat are the paths the mod checks
// every 5 seconds. ends is when an alarm next ends or comes back after Later, in epoch seconds, or null.
// coordinator says this chat stamps the heartbeat, check_coordinator that it watches it.
export type HubAlarms = {
  rows: HubAlarmRow[]
  more: string | null
  counts: Record<HubAlarmLevel, number>
  counts_text: string
  counts_cells: number
  line: string | null
  new: { id: string; text: string }[]
  ends: number | null
  file: string
  heartbeat: string
  coordinator: boolean
  check_coordinator: boolean
}

// age is seconds since the page was published or last edited.
export type HubBoardPage = { url: string; title: string; chat: string; age: number }

export type HubScreen = {
  tool: string
  header: { machine: string; use: string; parts_on: number; parts_total: number; start_text: number }
  strip: HubStripLine[]
  band: HubBandFlags
  // Since when away_guard counts the user away, in seconds. Null when away_guard does not run or the user is here.
  away: number | null
  // unread is the viewer's count of unread notes from hub mail: its own, and the user's in the coordinator chat.
  // pages lists the claude.ai pages the chats published in the last two days, newest first. Null when
  // status_band.pages or chat_board.pages does not run. Each url already matches the page address check in the step.
  board: {
    chats: HubChatsZone | null
    tasks: HubBandTasks | null
    failed: number
    unread: number
    coordinator: boolean
    pages: HubBoardPage[] | null
  }
  hidden: number
  command_clash: HubCommandClash | null
  // True only in the coordinator chat while coordinator.schedule runs, so the mod takes the schedule's due jobs.
  schedule: { coordinator: boolean }
  // True only in the coordinator chat while coordinator.upkeep runs, so the mod runs the periodic check.
  periodic: { coordinator: boolean }
  // hub's alarms as every chat draws them, also with the band off. Built by alarm_zone in screen.py.
  alarms: HubAlarms
  // Whether permission_relay runs for this tool, so the mod asks `relay next`.
  relay: boolean
  // The folder where a restart marks each chat it is about to stop, so the mod closes hub's own dialogs there.
  // Null when the restart part does not run.
  restart_stopping: string | null
  // The name the user gave this chat, its session, and a key for its Remote Control connection. Null while
  // the chat is not connected, its conversation does not hold the name, or remote_control.phone_names does not run.
  phone_name: { session: string; name: string; connection: string } | null
  // The prompt bar color hub claimed for this chat, and its session. Null once the conversation holds a color,
  // while hub still reads its history, or when chat_colors does not run.
  chat_color: { session: string; color: string } | null
  // How many tuner candidates wait, since when, and whether the mod's side call decides them.
  tuner: { pending: number; since: string; side_call: boolean }
}

// A flag's value as the screen model prints it, such as a mode word, a number, a text or a list.
export type HubValue = string | number | boolean | string[]

// One flag's row in the screen model's families.
export type HubRow = {
  id: string
  name: string
  depth: number
  does: string
  value: HubValue
  effective: HubValue
  runs: boolean
  by: string
  scope: string
  relevant: boolean
  hidden_because: string | null
  cost: string
  next_session: boolean
  stage: string | null
}

// The fields `screen --json --all` adds to a row for the picker. They give its kind, its flag type,
// the values it takes, and what keeps it from running while it is on.
export type HubPickerRow = HubRow & { kind: string; type: string; values: string[]; waits_for: string[] }

// A part row, with whether hub offers it and has no answer yet.
export type HubPickerPart = HubPickerRow & { new: boolean; children: HubPickerRow[] }

export type HubFamily = { family: string; label?: string; parts_on: number; parts_total: number; parts: HubPickerPart[] }

export type HubPickerScreen = HubScreen & { families: HubFamily[]; everything: boolean }

// The picker pane's state. It holds the model it last read or why that read failed, the open
// families, the unfolded parts and instruction groups, the focused element, and the strip lines
// this visit made (newest last) for its undo, each with the row it changed.
export type HubPicker = {
  screen: HubPickerScreen | null
  failure: string | null
  families: string[]
  parts: string[]
  instructions: string[]
  focused: string | null
  // The first line the list draws, by its key, or null for the top. Only the ▲ and ▼ rows and an
  // undo that lands outside the drawn rows move it.
  top: string | null
  undo: { change: string; row: string }[]
}

// What `tuner ask` prints: the request the mod sends to the model, and the candidates in it.
export type HubTunerRequest = {
  model: string
  system: string
  prompt: string
  candidates: { flag: string; value: string; reason: string }[]
}

export type HubBand = { screen: HubScreen | null; failure: string | null }

// The name this session's slash command got (null when Claude Code refused every name),
// and each name it refused, with the reason.
export type HubCommand = { used: string | null; refused: Record<string, string> }

// One prompt that waits in another chat, as `relay next --json` prints it. count is how many times its
// record was blocked (1 for a prompt). After a skip's 30 minutes, the mod sends it back with the skip.
export type HubRelayDialog = { id: string; text: string; buttons: string[]; count?: number }

// waiting_ids names every prompt that still waits, so the mod can close the dialog of one that no longer does.
export type HubRelayNext =
  | { hub: false }
  | { hub: true; waiting: number; waiting_ids: string[]; dialog: HubRelayDialog | null }

// What `schedule take --json` hands the coordinator's mod: each due job with the session of its chat,
// which can be the coordinator's own, its fire and attempt for `schedule sent`, and the oldest proposed job's
// add dialog, whose answer goes to `schedule pick`.
export type HubScheduleSend = { fire: string; attempt: number; session: string; text: string }

export type HubScheduleTake = { coordinator: boolean; sends: HubScheduleSend[]; dialog: HubRelayDialog | null }

// One message of due work for another chat, with its id and attempt for `check sent`.
export type HubDueSend = { id: string; attempt: number; session: string; text: string }

// What `check --session <id> --json` hands the coordinator's mod. It holds the prompt to submit in that chat, or
// null, and the due work to send.
export type HubPeriodicCheck = { coordinator: boolean; prompt: string | null; sends: HubDueSend[] }

// Whether this chat is the coordinator that holds the relay, and how many prompts wait.
export type HubRelay = { hub: boolean; waiting: number }

declare module 'claude-code' {
  interface PluginState {
    hub: { band: HubBand; now: number; command: HubCommand; clashNew: boolean | null; clashDrawn: boolean; relay: HubRelay; tried: string; picker: HubPicker; held: HubHeldLine; dialogShown: boolean }
  }
}
