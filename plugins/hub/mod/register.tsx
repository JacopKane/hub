// hub's mod for Claude Code: the band above the prompt, the /hub command, the tuner's side call and,
// in the coordinator chat, the permission relay's dialogs. All of them run hub's step as a process,
// so every door shares one Python library: the band draws `screen --json`, and each button, each
// /hub call and each relay dialog is a call to the step.
import { atom, read, update } from 'claude-code'
import type { CommandRunInput, EngineInterface, Hook, PromptOrigin, Register, Timer } from 'claude-code'

import { FEATURES_LABEL, openPicker, registerPicker } from './picker'
import { refusePick } from './picker-texts'
import type {
  HubAlarmLevel,
  HubAlarmRow,
  HubAlarms,
  HubBand,
  HubBandFlags,
  HubBandTasks,
  HubBoardPage,
  HubChatsZone,
  HubCommand,
  HubCommandClash,
  HubDueSend,
  HubHeldLine,
  HubPeriodicCheck,
  HubRelay,
  HubRelayDialog,
  HubRelayNext,
  HubScheduleSend,
  HubScheduleTake,
  HubScreen,
  HubStripLine,
  HubTunerRequest,
} from './types'

const band = atom({ plugin: 'hub', key: 'band' } as const, { screen: null, failure: null } as HubBand)
const now = atom({ plugin: 'hub', key: 'now' } as const, 0)
const command = atom({ plugin: 'hub', key: 'command' } as const, { used: null, refused: {} } as HubCommand)
const relay = atom({ plugin: 'hub', key: 'relay' } as const, { hub: false, waiting: 0 } as HubRelay)
// Whether this session's clash is new, so the band shows its line. Null until the first screen read.
const clashNew = atom({ plugin: 'hub', key: 'clashNew' } as const, null as boolean | null)
// Whether this session told the step that the band drew the clash line.
const clashDrawn = atom({ plugin: 'hub', key: 'clashDrawn' } as const, false)
// The time of the last tuner list the side call took, so each list gets one try in a session.
const tried = atom({ plugin: 'hub', key: 'tried' } as const, '')
// The rows below the top row, and since when they show. They fold away after collapse_minutes.
const held = atom({ plugin: 'hub', key: 'held' } as const, { line: null, since: 0 } as HubHeldLine)
// Whether a question dialog is open, so the band redraws with its top row alone.
const dialogShown = atom({ plugin: 'hub', key: 'dialogShown' } as const, false)

export const COMMAND = 'hub'
// The name the door takes when Claude Code gives /hub to something else, such as the
// user's own skill named hub. The doctor names the clash, and the band names it only while it is new.
const FALLBACK = 'hub-flags'
// With immediate, /hub typed while a turn runs answers at once, so a typed alarm step never waits for the turn.
const SPEC = {
  description: "Show hub's parts and flags, or change one, without a model turn",
  argumentHint: '[show | on <flag> | off <flag> | set <flag> <value> | undo [id] | doctor]',
  immediate: true,
} as const

const MINUTE = 60 * 1000
// How often the band checks the age of its lines, so an old line leaves without a turn.
const TICK = MINUTE
const READ_VERBS = new Set(['show', 'screen', 'doctor', 'offers', 'board', 'tasks', 'alarms', '-h', '--help'])
// The user types at the prompt or writes through the Remote Control bridge. Any other origin,
// such as a peer chat, a schedule or another plugin, can read a switch but not change it.
const USER_ORIGINS = new Set<PromptOrigin['kind']>(['composer', 'bridge'])

// A button either makes a change and redraws the band, or prints the step's answer in the
// transcript, which the model does not read.
type ShownButton = { key: string; label: string; hotkey?: string; args: string[]; prints?: boolean }

// A part of a row with the cells it takes.
type Zone = { text: string; width: number }

// The top row as it is drawn at one width: each part, or null (or '') where the row dropped it.
type Top = {
  label: Zone | null
  waiting: string
  zone: Zone | null
  rule: string
  unread: string | null
  alarms: string | null
  features: boolean
}

// One alarm row, with its text, the cells the step counted for it, the buttons that fit beside it, and the
// step that closes it as typed words, or null.
type AlarmLine = { key: string; text: string; textCells: number; buttons: ShownButton[]; typed: string | null }

// The notice's width is in cells, as the step counts them where the screen model sends a count.
// The alarm rows sit between the top row and the notice, and never fold.
type Shown = {
  top: Top
  alarmsColor: 'red' | 'yellow'
  alarmLines: AlarmLine[]
  moreAlarms: string | null
  text: string | null
  textCells: number
  buttons: ShownButton[]
  isClash: boolean
  tasks: HubBandTasks | null
}

type Notice = { text: string; cells: number | null; buttons: ShownButton[]; isClash?: boolean }

// The counts the top row shows before features: the viewer's unread notes as ✉N and the open alarms
// by level, such as ⊘1 ✗2 ⚠1.
type Counts = { unread: string | null; alarms: string | null }
const NO_COUNTS: Counts = { unread: null, alarms: null }

// A change may take a while to apply, but reading the screen should be quick. The band keeps
// its last state until a read ends. So a stuck step never holds up a session start or a turn.
const CHANGE_TIMEOUT = 30000
export const SCREEN_TIMEOUT = 5000

export async function runStep($: EngineInterface, args: readonly string[], stdin?: string, timeoutMs = CHANGE_TIMEOUT) {
  return $.process.run(['python3', '-I', `${$.plugin.root}/lib/hub_switch.py`, ...args], { timeoutMs, stdin })
}

// Claude Code's refusal reads '"/hub" refused: it is the user's /hub'; the band shows the reason.
function refusal(error: unknown) {
  const text = error instanceof Error ? error.message : String(error)
  const at = text.indexOf('refused: ')
  return at === -1 ? text : text.slice(at + 'refused: '.length)
}

async function registerCommand($: EngineInterface): Promise<HubCommand> {
  const refused: Record<string, string> = {}
  for (const name of [COMMAND, FALLBACK]) {
    try {
      const done = await $.command.register({ name, ...SPEC })
      return { used: done.command, refused }
    } catch (error) {
      refused[name] = refusal(error)
    }
  }
  return { used: null, refused }
}

// The clash an earlier session told the step is the same one this session found.
function sameClash(got: HubCommand, held: HubCommandClash | null) {
  if (held === null || held.used !== got.used) {
    return false
  }
  const names = Object.keys(got.refused)
  return names.length === Object.keys(held.refused).length && names.every(name => held.refused[name] === got.refused[name])
}

// The band names a clash until it has drawn its line once, and again when the clash changes. A
// question, a change, an offer or a band that is off can keep the line away, and then the next
// session shows it. After that the doctor holds it. With /hub-flags taken too hub has no command,
// so the line stays.
function isNewClash(got: HubCommand, held: HubCommandClash | null) {
  return got.used === null || !sameClash(got, held) || held?.shown !== true
}

// One write to the step's clash record at a time, so a session's report never overwrites the mark
// that the band drew the line.
let recordWrites: Promise<void> = Promise.resolve()

function writeRecord($: EngineInterface, record: HubCommand & { shown?: boolean }) {
  recordWrites = recordWrites.then(async () => {
    try {
      await runStep($, ['mod-command', '--json'], JSON.stringify(record))
    } catch {
      // The band already says what clashed; the doctor line waits for the next start.
    }
  })
  return recordWrites
}

// The step keeps the clash for the doctor. A session that gets /hub again clears it.
async function tellStep($: EngineInterface, got: HubCommand, screen: HubScreen | null) {
  const clashed = Object.keys(got.refused).length > 0
  if (!clashed && (screen === null || screen.command_clash === null)) {
    return
  }
  await writeRecord($, got)
}

// Called once the band has drawn the clash line, so later sessions with the same clash stay quiet.
async function markDrawn($: EngineInterface) {
  if (await read($, clashDrawn)) {
    return
  }
  await update($, clashDrawn, () => true)
  await writeRecord($, { ...(await read($, command)), shown: true })
}

function firstLine(text: string) {
  return text.trim().split('\n')[0] ?? ''
}

async function readScreen($: EngineInterface) {
  let next: HubBand
  try {
    // --band notes the line the band shows, so no start text repeats it. It also hides a line a chat told.
    const done = await runStep($, ['screen', '--json', '--band'], undefined, SCREEN_TIMEOUT)
    next =
      done.exitCode === 0
        ? { screen: JSON.parse(done.stdout) as HubScreen, failure: null }
        : { screen: null, failure: firstLine(done.stderr || done.stdout) || `exit code ${done.exitCode}` }
  } catch (error) {
    next = { screen: null, failure: error instanceof Error ? error.message : String(error) }
  }
  const time = await $.clock.now()
  // The first read comes before tellStep, so the screen still holds what earlier sessions found.
  // Noted before the band, so no draw shows the clash line in a session that keeps it quiet.
  const held = next.screen?.command_clash
  if (held !== undefined && (await read($, clashNew)) === null) {
    const got = await read($, command)
    await update($, clashNew, () => isNewClash(got, held))
  }
  await update($, band, () => next)
  await update($, now, () => time)
  await noteHeld($, time)
  followBoard($, next)
  followSchedule($, next)
  const waiting = next.screen?.tuner
  if (waiting !== undefined && waiting.side_call && waiting.pending > 0 && waiting.since !== (await read($, tried))) {
    await update($, tried, () => waiting.since)
    // Started apart from the read, so the band, the session start and the turn never wait for the model.
    $.clock.after(0, () => {
      void sideCall($, waiting.since)
    })
  }
}

// The tuner's model call, made here beside the chat so the chat's context stays clean. The
// model only picks among the candidates the rules found, and `tuner decide` makes only
// those changes. When the call fails or the answer is no use, the list goes back to the chat.
const MODEL_TIMEOUT = 20000
const MODEL_TOKENS = 300

async function sideCall($: EngineInterface, since: string) {
  let decided = false
  try {
    decided = await decide($)
  } catch {
    decided = false
  }
  if (!decided) {
    try {
      await runStep($, ['tuner', 'give-back', '--since', since])
    } catch {
      // The step did not run. The chat gets the list once the mod has gone two weeks without asking.
    }
  }
}

// Returns true when nothing is left to decide, because the pick landed or no candidate waits.
async function decide($: EngineInterface) {
  const asked = await runStep($, ['tuner', 'ask'])
  if (asked.exitCode !== 0) {
    return false
  }
  const request = JSON.parse(asked.stdout) as HubTunerRequest
  if (request.candidates.length === 0) {
    return true
  }
  const reply = await $.model.complete({
    model: request.model,
    system: request.system,
    prompt: request.prompt,
    maxTokens: MODEL_TOKENS,
    effort: 'low',
    timeoutMs: MODEL_TIMEOUT,
  })
  const pick = reply.isAnswered ? firstObject(reply.text) : null
  if (pick === null) {
    return false
  }
  const done = await runStep($, ['tuner', 'decide', '--answer', '-'], pick)
  if (done.exitCode !== 0) {
    return false
  }
  // The band shows the tuner's line with its undo.
  await refresh($)
  return true
}

// The first {...} in the model's reply, when it is JSON. A model may wrap it in a sentence.
function firstObject(text: string) {
  const start = text.indexOf('{')
  const end = text.lastIndexOf('}')
  if (start === -1 || end < start) {
    return null
  }
  const found = text.slice(start, end + 1)
  try {
    JSON.parse(found)
    return found
  } catch {
    return null
  }
}

// In the coordinator chat the band rereads the board every BOARD_TICK while no main turn runs, so
// the user sees other chats change while this one waits. Other chats reread after each turn.
// The step decides which chat is the coordinator, and a failed read leaves the timer as it was.
const BOARD_TICK = 2000
let boardTimer: Timer | null = null
let mainTurn = false

function followBoard($: EngineInterface, latest: HubBand) {
  if (latest.screen === null) {
    return
  }
  if (latest.screen.board?.coordinator === true) {
    boardTimer ??= $.clock.every(BOARD_TICK, () => {
      if (!mainTurn) {
        void refresh($)
      }
    })
  } else {
    boardTimer?.cancel()
    boardTimer = null
  }
}

// Only one read runs at a time. A call during a read waits for one more read, and later calls
// share that one. So the band always ends on a read that started after the newest call.
let reading: Promise<void> | null = null
let queued: Promise<void> | null = null

export function refresh($: EngineInterface): Promise<void> {
  if (reading === null) {
    reading = readScreen($).finally(() => {
      reading = null
    })
    return reading
  }
  if (queued === null) {
    queued = reading.then(() => {
      queued = null
      return refresh($)
    })
  }
  return queued
}

// The alarm watch. Every ALARM_TICK each chat checks the alarm file's time and rereads the screen when it has
// changed or an open alarm has ended. So a new alarm shows in every chat within seconds, and an ended one leaves
// every chat as fast. A tick costs one file stat, with no step run and no model call. The first tick only notes
// the time, and a missing file counts as time 0.
// Chats that wait on the coordinator also check its heartbeat file. When a heartbeat is more than
// HEARTBEAT_STALE old, they run `alarm coordinator-check` and show what it prints. They run it again every
// CHECK_AGAIN while the heartbeat stays the same, because one check can fail and an alarm ends after a day.
// The coordinator chat stamps the heartbeat every HEARTBEAT_EVERY, and runs the check at its start and
// every CHECK_AGAIN to clear a false alarm. The state lives in the module, like the band's other timers, and session.end resets it.
const ALARM_TICK = 5000
const HEARTBEAT_STALE = 90000
const CHECK_AGAIN = 10 * MINUTE
const HEARTBEAT_EVERY = 30000
const NO_WATCH = {
  fileTime: null as number | null,
  heartbeatChecked: null as number | null,
  checkedAt: 0,
  heartbeatStamped: null as number | null,
  coordinatorCleared: false,
}
let alarmTimer: Timer | null = null
let alarmWatch = NO_WATCH
let watching = false

function startAlarmWatch($: EngineInterface) {
  alarmTimer ??= $.clock.every(ALARM_TICK, () => {
    void watchAlarms($)
  })
}

function stopAlarmWatch() {
  alarmTimer?.cancel()
  alarmTimer = null
  alarmWatch = NO_WATCH
}

// The file's modified time, or null when it cannot be read, such as when it is missing.
async function modifiedAt($: EngineInterface, path: string) {
  try {
    return (await $.fs.stat(path)).mtimeMs
  } catch {
    return null
  }
}

const fileChanged = (seen: number | null, time: number) => seen !== null && seen !== time

const alarmEnded = (ends: number | null, time: number) => ends !== null && time >= ends * 1000

const checkDue = (beat: number | null, time: number) =>
  beat !== null &&
  time - beat > HEARTBEAT_STALE &&
  (beat !== alarmWatch.heartbeatChecked || time - alarmWatch.checkedAt >= CHECK_AGAIN)

const stampDue = (stamped: number | null, time: number) => stamped === null || time - stamped >= HEARTBEAT_EVERY

async function watchAlarms($: EngineInterface) {
  if (watching) {
    return
  }
  watching = true
  try {
    await followStopping($)
    await followAlarmFile($)
    await followCoordinator($)
    await offerAlarm($)
  } finally {
    watching = false
  }
}

// A restart writes <restart_stopping>/<session>.json just before it checks this chat, with an end time in epoch
// seconds. While that time is ahead, hub's own dialogs stay closed, so the chat can turn idle and stop. A missing,
// refused or broken file, or a screen with no folder, counts as no mark. The session id drops the same characters
// the restart drops from file names.
async function stoppingSoon($: EngineInterface) {
  const folder = (await read($, band)).screen?.restart_stopping
  if (folder === null || folder === undefined) {
    return false
  }
  try {
    const session = (await $.session.id()).replace(/[^A-Za-z0-9_-]/g, '')
    const mark = JSON.parse(await $.fs.read(`${folder}/${session}.json`)) as { until?: unknown }
    return typeof mark.until === 'number' && (await $.clock.now()) < mark.until * 1000
  } catch {
    return false
  }
}

// Closes hub's own open dialog once the restart marked this chat. The mark is read only while one is open, since
// each dialog reads it again just before it opens.
async function followStopping($: EngineInterface) {
  if (ownDialog !== null && (await stoppingSoon($))) {
    ownDialog?.closing.abort()
  }
}

async function followAlarmFile($: EngineInterface) {
  const alarms = (await read($, band)).screen?.alarms
  if (alarms === undefined) {
    return
  }
  const time = (await modifiedAt($, alarms.file)) ?? 0
  const seen = alarmWatch.fileTime
  alarmWatch = { ...alarmWatch, fileTime: time }
  if (fileChanged(seen, time) || alarmEnded(alarms.ends, await $.clock.now())) {
    await refresh($)
  }
}

// Reads the screen again after followAlarmFile, so a fresh read decides who checks the heartbeat.
async function followCoordinator($: EngineInterface) {
  const alarms = (await read($, band)).screen?.alarms
  if (alarms === undefined) {
    return
  }
  const time = await $.clock.now()
  if (alarms.coordinator) {
    await keepCoordinatorAlive($, alarms.heartbeat, time)
    return
  }
  if (!alarms.check_coordinator) {
    return
  }
  const beat = await modifiedAt($, alarms.heartbeat)
  if (checkDue(beat, time)) {
    alarmWatch = { ...alarmWatch, heartbeatChecked: beat, checkedAt: time }
    await checkCoordinator($)
  }
}

async function keepCoordinatorAlive($: EngineInterface, heartbeat: string, time: number) {
  if (stampDue(alarmWatch.heartbeatStamped, time)) {
    alarmWatch = { ...alarmWatch, heartbeatStamped: time }
    try {
      await $.fs.write(heartbeat, `${new Date(time).toISOString()}\n`)
    } catch {
      // The next due stamp tries again. Until then other chats see the older heartbeat.
    }
  }
  if (!alarmWatch.coordinatorCleared || time - alarmWatch.checkedAt >= CHECK_AGAIN) {
    alarmWatch = { ...alarmWatch, coordinatorCleared: true, checkedAt: time }
    await checkCoordinator($)
  }
}

// The step raises or clears the coordinator-down alarm, and prints its text only when it raised it anew.
async function checkCoordinator($: EngineInterface) {
  try {
    const done = await runStep($, ['alarm', 'coordinator-check'])
    const text = done.exitCode === 0 ? done.stdout.trim() : ''
    if (text !== '') {
      $.ui.toast(text)
    }
  } catch {
    // The step did not run. The next check, after CHECK_AGAIN, tries again.
  }
}

async function tick($: EngineInterface) {
  const time = await $.clock.now()
  await update($, now, () => time)
  await noteHeld($, time)
  // A failed read leaves no alarm block to watch, so an idle chat would keep the failure until its next turn.
  if ((await read($, band)).failure !== null) {
    await refresh($)
  }
}

// A row that was not there at the last note, such as a new or changed task, question or change line.
// A row that only goes away, like a change line that runs out, does not count as new.
function hasNewRow(last: string | null, line: string | null) {
  const before = new Set(last === null ? [] : last.split('\n'))
  return line !== null && line.split('\n').some(row => !before.has(row))
}

// A new row starts the time on screen again. While the user is away, the time moves with the clock,
// so the rows are still there when the user comes back.
function nextHeld(last: HubHeldLine, line: string | null, away: boolean, time: number): HubHeldLine {
  if (hasNewRow(last.line, line) || away) {
    return { line, since: time }
  }
  return line === last.line ? last : { line, since: last.since }
}

function bandTasks(screen: HubScreen) {
  return screen.band.tasks ? screen.board?.tasks ?? null : null
}

// The rows below the top row as one text, one line per row.
function rowsText(line: Notice | null, tasks: HubBandTasks | null) {
  const texts = [line?.text ?? null, ...(tasks?.rows ?? []).map(row => row.line), tasks?.more_line ?? null]
  const shownTexts = texts.filter((text): text is string => text !== null)
  return shownTexts.length === 0 ? null : shownTexts.join('\n')
}

async function noteHeld($: EngineInterface, time: number) {
  const { screen } = await read($, band)
  if (screen === null) {
    return
  }
  const line = notice(screen, time, await read($, command), (await read($, clashNew)) === true)
  const text = rowsText(line, bandTasks(screen))
  await update($, held, last => nextHeld(last, text, screen.away !== null, time))
}

// The rows below the top row fold away after collapse_minutes on screen, unless the user is away. 0 keeps them.
function folded(last: HubHeldLine, line: string, time: number, screen: HubScreen) {
  const minutes = screen.band.collapse_minutes
  return minutes > 0 && screen.away === null && !hasNewRow(last.line, line) && time - last.since >= minutes * MINUTE
}

// Splits the words after /hub as a shell would for plain quotes: "two words" stays one.
function words(text: string) {
  const found: string[] = []
  const pattern = /"([^"]*)"|'([^']*)'|(\S+)/g
  for (const match of text.matchAll(pattern)) {
    found.push(match[1] ?? match[2] ?? match[3] ?? '')
  }
  return found
}

// A change line stays keep_minutes. An offer stays longer, since only the band and /hub take it.
// While the user is away, a line from after they left stays too.
function fresh(line: HubStripLine, time: number, flags: HubBandFlags, away: number | null) {
  const keep = line.kind === 'offer' ? flags.offer_keep_minutes : flags.keep_minutes
  const oldest = away === null ? time - keep * MINUTE : Math.min(time - keep * MINUTE, away * 1000)
  return time === 0 || Date.parse(line.time) >= oldest
}

// The band has two rows. The top row is "1 hub ── 2 prompts wait  chats ──── ✉1 ✗2 [ features ]",
// and the event row below it is "notice  [ undo ]". Only the coordinator chat shows the count of
// prompts that wait in other chats. The notice is, in the order surfaces.md gives, the question of
// a chat that needs the user, the newest change with a button, or an offer. With no notice, or once
// it folded away, the event row is not drawn, and the top row still shows.
function clashText(got: HubCommand) {
  const taken = `✗ /${COMMAND} is taken (${got.refused[COMMAND]})`
  return got.used !== null ? `${taken}, so hub uses /${got.used}` : `${taken}, and so is /${FALLBACK}. Rename the other /${COMMAND}, then use /${COMMAND} in Claude Code`
}

const MOST_ALARMS = 99
const MOST_UNREAD = 99
// The dim mark after the label, the gap between parts of one row, and the dim rule that fills the
// top row, which keeps at least this many dashes.
const LEAD = ' ── '
const GAP = '  '
const LEAST_RULE = 3
// The event's text stays beside its buttons while it has at least this many cells there.
const LEAST_BESIDE = 40

// A guess at the cells a terminal draws, only for text the screen model sends no count for, such
// as a change line or a button label. It counts the East Asian wide and full width blocks and two
// emoji blocks as two cells, and every mark as none. hub's Python counts by each letter's East
// Asian width, which also makes emoji such as ✅ ❌ ⚡ 🚀 two cells and U+FE0F one, so the two can
// differ. The mod takes the step's count wherever the screen model has one.
const WIDE = /[\u{1100}-\u{115F}\u{2E80}-\u{303E}\u{3041}-\u{33FF}\u{3400}-\u{4DBF}\u{4E00}-\u{9FFF}\u{A000}-\u{A4CF}\u{AC00}-\u{D7A3}\u{F900}-\u{FAFF}\u{FE30}-\u{FE4F}\u{FF00}-\u{FF60}\u{FFE0}-\u{FFE6}\u{1F300}-\u{1F64F}\u{1F900}-\u{1F9FF}\u{20000}-\u{3FFFD}]/u
const MARK = /\p{M}/u

function characterCells(character: string) {
  if (MARK.test(character)) {
    return 0
  }
  return WIDE.test(character) ? 2 : 1
}

function cellWidth(text: string) {
  return [...text].reduce((total, character) => total + characterCells(character), 0)
}

// A terminal draws a button as "[ label ]".
function buttonCells(label: string) {
  return cellWidth(label) + 4
}

const FEATURES_CELLS = buttonCells(FEATURES_LABEL)

// A count such as ✉2 or ✗2 with the space after it, or nothing.
function countCells(count: string | null) {
  return count === null ? 0 : cellWidth(count) + 1
}

// The cells the top row takes whatever the chats are: the label, the rule's two spaces, the
// unread notes and alarm counts with their spaces, and the features button.
function fixedCells(label: string, counts: Counts) {
  return cellWidth(label) + 2 + countCells(counts.unread) + countCells(counts.alarms) + buttonCells(FEATURES_LABEL)
}

// The waiting count with the gap after it, when chats follow it.
function waitingCells(waiting: string, withChats: boolean) {
  if (waiting === '') {
    return 0
  }
  return cellWidth(waiting) + (withChats ? GAP.length : 0)
}

// A claude.ai page address, as `board page` takes it. The step checks it again in full.
const PAGE_ADDRESS = /https:\/\/(?:www\.)?claude\.ai\/(?:code\/)?artifact\/[A-Za-z0-9_-]+/
// The same address, as the whole of a value.
const PAGE_ADDRESS_ONLY = new RegExp(`^${PAGE_ADDRESS.source}$`)
// A page slug, as the claude-artifacts tools name a page, and the first one their answer names.
const PAGE_SLUG = /^[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$/
const SLUG_IN_ANSWER = /"slug"\s*:\s*"([0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})"/
const PAGE_MCP = 'mcp__claude-artifacts__'
// Written out in full, so the tool filter has the tool names' own type and plugin validate can read it.
const PAGE_TOOLS = [
  'Artifact',
  'mcp__claude-artifacts__publish_version',
  'mcp__claude-artifacts__publish_files',
  'mcp__claude-artifacts__edit_version',
  'mcp__claude-artifacts__delete_artifact',
] as const
const PAGE_STEP_TIMEOUT = 10000
// hub notes a pages row with no room at most this often.
const NO_ROOM_EVERY = 10 * 60 * 1000
const PAGES_LABEL = 'pages'

type PageInput = { tool: string; action?: string; asset?: boolean; path?: string; url?: string; title?: string; slug?: string }
type PageResult = { url?: unknown; title?: unknown; artifact_delete?: { url?: unknown } }

const asText = (value: unknown) => (typeof value === 'string' ? value : '')

const pageStep = (verb: 'add' | 'drop', url: string, title = '') =>
  url === '' ? null : ['board', 'page', verb, url, ...(title === '' ? [] : [title])]

// The Artifact tool: a page publish adds, a page delete drops, and every other action changes nothing.
function artifactStep(input: PageInput, result: PageResult) {
  const action = input.action ?? 'publish'
  if (action === 'publish' && input.asset !== true) {
    return pageStep('add', asText(result.url), asText(result.title) || asText(input.title))
  }
  if (action === 'delete' && input.path === undefined) {
    return pageStep('drop', asText(result.artifact_delete?.url) || asText(input.url))
  }
  return null
}

// The claude-artifacts tools: the page is the first address in what the tool answered, and its slug is the one the
// call named, else the first in the answer. A delete that names no address drops the page by the address or the
// slug the call gave.
function mcpPageStep(input: PageInput, text: string) {
  const named = text.match(PAGE_ADDRESS)?.[0] ?? ''
  const given = asText(input.slug)
  const slug = PAGE_SLUG.test(given) ? given : text.match(SLUG_IN_ANSWER)?.[1] ?? ''
  if (input.tool === `${PAGE_MCP}delete_artifact`) {
    if (named !== '') {
      return pageStep('drop', named)
    }
    if (PAGE_ADDRESS_ONLY.test(given)) {
      return pageStep('drop', given)
    }
    return PAGE_SLUG.test(given) ? ['board', 'page', 'drop', '--slug', given] : null
  }
  if (named === '' || slug === '') {
    return pageStep('add', named, asText(input.title))
  }
  const title = asText(input.title)
  return ['board', 'page', 'add', named, '--slug', slug, ...(title === '' ? [] : [title])]
}

// A terminal that draws links shows a page as its title. Any other terminal draws the title with its address after
// it, so there a page counts both.
const pageCells = (page: HubBoardPage, links: boolean) =>
  links ? cellWidth(page.title) : cellWidth(page.title) + 1 + cellWidth(page.url)

// The newest pages that fit after the label, then "+N" for the rest.
function pagesThatFit(pages: HubBoardPage[], columns: number, links: boolean) {
  const width = (count: number) => {
    const more = count < pages.length ? GAP.length + cellWidth(`+${pages.length - count}`) : 0
    return pages
      .slice(0, count)
      .reduce((total, page) => total + GAP.length + pageCells(page, links), cellWidth(PAGES_LABEL)) + more
  }
  const count = [...pages.keys()].map(index => pages.length - index).find(tried => width(tried) <= columns) ?? 0
  return { shown: pages.slice(0, count), more: count < pages.length ? `+${pages.length - count}` : null }
}

// The first names, as many as fit, then "+N" for the rest. Every chat that asks keeps its name
// (the step sends those first), so +N only ever hides chats that do not ask. Null when not even
// those names fit.
function namesThatFit(entries: HubChatsZone['entries'], room: number): Zone | null {
  const lastAsking = entries.reduce((last, entry, index) => (entry.asks ? index : last), -1)
  const tries = entries.slice(0, -1).map((_, index) => {
    const kept = entries.slice(0, index + 1)
    const more = `+${entries.length - kept.length}`
    const keptCells = kept.reduce((total, entry) => total + entry.cells + GAP.length, 0)
    return { text: [...kept.map(entry => entry.text), more].join(GAP), width: keptCells + cellWidth(more), last: index }
  })
  const fitting = tries.filter(attempt => attempt.last >= lastAsking && attempt.width <= room).at(-1)
  return fitting === undefined ? null : { text: fitting.text, width: fitting.width }
}

// Use the full zone when it fits the room the top row leaves. Otherwise the names that fit and
// +N, and otherwise the folded counters, which keep every chat that asks, cut to the room.
function zone(chats: HubChatsZone, room: number): Zone {
  if (chats.full_cells <= room) {
    return { text: chats.full, width: chats.full_cells }
  }
  return namesThatFit(chats.entries, room) ?? { text: chats.folded, width: Math.max(0, Math.min(chats.folded_cells, room)) }
}

// The room for the chats: the row less its fixed parts, the lead, the waiting count and the least rule.
function chatsRoom(columns: number, label: string, waiting: string, counts: Counts) {
  return columns - fixedCells(label, counts) - LEAD.length - waitingCells(waiting, true) - LEAST_RULE
}

// The cells the top row's parts take, all but the rule.
function partsCells(parts: Omit<Top, 'rule'>) {
  const lead = parts.waiting !== '' || parts.zone !== null ? LEAD.length : 0
  const features = parts.features ? FEATURES_CELLS : 0
  return (parts.label?.width ?? 0) + lead + waitingCells(parts.waiting, parts.zone !== null) + (parts.zone?.width ?? 0) +
    countCells(parts.unread) + countCells(parts.alarms) + features
}

// The dim rule fills the cells the parts leave, with a space at each end, or only spaces when
// fewer than 3 cells are left.
function ruleText(cells: number) {
  return cells >= 3 ? ` ${'─'.repeat(cells - 2)} ` : ' '.repeat(Math.max(0, cells))
}

// The top row at a width. The full row keeps a rule of at least 3 dashes, and its chats fold or
// are cut to the room it leaves. When even that does not fit, parts go in the order of loss: the
// chats, then the rule down to one space, the alarm counts, the unread notes count, the
// waiting count, the label, and last the features button. A chat that asks still shows in the
// event row's question.
function topRow(columns: number, label: string, waiting: string, counts: Counts, chats: HubChatsZone | null): Top {
  const room = chatsRoom(columns, label, waiting, counts)
  const labelZone = { text: label, width: cellWidth(label) }
  const full = { label: labelZone, waiting, zone: chats !== null && room >= 1 ? zone(chats, room) : null, ...counts, features: true }
  const bare = { ...full, zone: null }
  const noAlarms = { ...bare, alarms: null }
  const noCounts = { ...noAlarms, unread: null }
  const tries = [
    { parts: full, leastRule: LEAST_RULE + 2 },
    { parts: bare, leastRule: 1 },
    { parts: noAlarms, leastRule: 1 },
    { parts: noCounts, leastRule: 1 },
    { parts: { ...noCounts, waiting: '' }, leastRule: 1 },
    { parts: { ...noCounts, waiting: '', label: null }, leastRule: 0 },
  ]
  const fitting = tries.find(attempt => partsCells(attempt.parts) + attempt.leastRule <= columns)?.parts ?? {
    label: { text: label, width: Math.max(0, columns) },
    waiting: '',
    zone: null,
    unread: null,
    alarms: null,
    features: false,
  }
  return { ...fitting, rule: ruleText(columns - partsCells(fitting)) }
}

// The step's counts_text, such as ⊘1 ✗2 ⚠1, with each count cut at 99+ so the top row keeps its room.
const ALARM_MARKS: [HubAlarmLevel, string][] = [['blocked', '⊘'], ['error', '✗'], ['warning', '⚠']]

function alarmCountsText(counts: HubAlarms['counts']) {
  const capped = (count: number) => (count > MOST_ALARMS ? `${MOST_ALARMS}+` : String(count))
  const shownCounts = ALARM_MARKS.filter(([level]) => counts[level] > 0).map(([level, mark]) => `${mark}${capped(counts[level])}`)
  return shownCounts.length === 0 ? null : shownCounts.join(' ')
}

// Red while something is blocked or broken, yellow while only warnings are open.
function alarmsColor(counts: HubAlarms['counts']) {
  return counts.blocked + counts.error > 0 ? 'red' : 'yellow'
}

// An alarm row keeps its buttons only when they leave this many cells for its text.
const LEAST_ALARM_TEXT = 10

// On the terminal each alarm row's buttons take a letter after ctrl+x, row by row in the order of the buttons. The
// step shows 3 rows of 3 buttons at most. No chord Claude Code binds after ctrl+x ends in one of these letters, so
// the key never reaches the prompt. A bare digit is left to the event row, since an empty prompt would hand one
// to a button before the user's words, such as "2 bugs", reach the prompt.
const ALARM_LEAD = 'ctrl+x'
const ALARM_LETTERS = [['g', 'l', 'n'], ['p', 'q', 't'], ['u', 'v', 'w']]
export const ALARM_CHORDS = ALARM_LETTERS.flat().map(letter => `${ALARM_LEAD} ${letter}`)

// The button each chord presses, as the terminal last drew the alarm rows.
const chordButtons = new Map<string, ShownButton>()

// The cells an alarm row's buttons take: "[ open ][ dismiss ]", or on the terminal "ctrl+x g: open  l: dismiss".
function alarmButtonsCells(labels: string[], keyed: boolean) {
  if (!keyed) {
    return labels.reduce((total, label) => total + buttonCells(label), 0)
  }
  const keys = labels.reduce((total, label) => total + cellWidth(label) + 3, 0)
  return labels.length === 0 ? 0 : ALARM_LEAD.length + 1 + keys + GAP.length * (labels.length - 1)
}

// The buttons of one alarm row, labels lowercased as on a change row, with their letters on the terminal.
function alarmButtons(row: HubAlarmRow, columns: number, letters: string[] | null): ShownButton[] {
  const labels = row.buttons.map(button => button.label.toLowerCase())
  if (row.buttons.length > 0 && columns - alarmButtonsCells(labels, letters !== null) - GAP.length < LEAST_ALARM_TEXT) {
    return []
  }
  return row.buttons.map((button, place) => ({
    key: `${row.id}:${button.action}`,
    label: button.label.toLowerCase(),
    hotkey: letters?.[place],
    args: button.args,
    prints: button.prints,
  }))
}

export function alarmLines(alarms: HubAlarms, columns: number, keyed: boolean): AlarmLine[] {
  return alarms.rows.map((row, place) => ({
    key: `alarm:${row.id}`,
    text: row.text,
    textCells: row.cells,
    buttons: alarmButtons(row, columns, keyed ? ALARM_LETTERS[place] ?? [] : null),
    typed: row.typed ?? null,
  }))
}

// The words to type that an alarm row shows after its buttons on the terminal, such as
// "type /hub alarm dismiss 3f0a", or null. They are the fallback when a key does not work. Every other surface
// takes a tap.
function typedHint(alarm: AlarmLine, keyed: boolean, used: string | null) {
  return !keyed || alarm.typed === null || used === null ? null : `type /${used} ${alarm.typed}`
}

// Notes the chords of the alarm rows the terminal draws now, so only those press a button.
export function noteAlarmChords(lines: AlarmLine[]) {
  chordButtons.clear()
  for (const button of lines.flatMap(line => line.buttons)) {
    if (button.hotkey !== undefined) {
      chordButtons.set(`${ALARM_LEAD} ${button.hotkey}`, button)
    }
  }
}

// A chord the terminal drew on an alarm row presses that button, after the hook has answered, and the prompt
// never gets the key. Any other key goes on.
export const pressAlarmKey: Hook<'ui.key'> = ($, e, next) => {
  const button = chordButtons.get(e.key)
  if (button === undefined) {
    return next(e)
  }
  $.clock.after(0, () => {
    void press($, button)
  })
  return {}
}

function unreadText(count: number) {
  return count > MOST_UNREAD ? `✉${MOST_UNREAD}+` : `✉${count}`
}

// Only the question's line comes with its cells from the step; the mod counts the other notices.
function notice(screen: HubScreen, time: number, got: HubCommand, clashShows: boolean): Notice | null {
  const flags = screen.band
  const digit = flags.first_digit
  const question = flags.chats ? screen.board?.chats?.question ?? null : null
  if (question !== null) {
    return {
      text: question.line,
      cells: question.cells,
      buttons: [
        { key: `open:${question.session}`, label: 'open', hotkey: String(digit + 1), args: ['board', 'show', question.session], prints: true },
      ],
    }
  }
  const lines = screen.strip.filter(line => line.buttons.length > 0 && fresh(line, time, flags, screen.away))
  const change =
    (flags.notices && lines.find(line => line.kind === 'change' || line.kind === 'update')) ||
    (flags.offers && lines.find(line => line.kind === 'offer')) ||
    undefined
  if (change !== undefined) {
    const reason = change.reason ? ` · ${change.reason}` : ''
    return {
      text: `${change.mark} ${change.text}${reason}`,
      cells: null,
      buttons: change.buttons.slice(0, 2).map((button, place) => {
        const name = button.label.toLowerCase()
        return { key: `${change.id}:${name}`, label: name, hotkey: String(digit + 1 + place), args: button.args, prints: button.prints }
      }),
    }
  }
  if (clashShows && got.refused[COMMAND] !== undefined) {
    return { text: clashText(got), cells: null, buttons: [], isClash: true }
  }
  return null
}

// The coordinator's count of prompts that wait in other chats, beside the band's label.
function waitingText(waiting: HubRelay) {
  if (!waiting.hub || waiting.waiting === 0) {
    return ''
  }
  return waiting.waiting === 1 ? '1 prompt waits' : `${waiting.waiting} prompts wait`
}

function shown(
  state: HubBand,
  time: number,
  got: HubCommand,
  clashShows: boolean,
  columns: number,
  waiting: HubRelay,
  last: HubHeldLine,
  isDialogOpen: boolean,
  keyed: boolean,
): Shown | null {
  const { screen, failure } = state
  if (failure !== null) {
    const text = `✗ hub did not answer: ${failure}`
    return {
      top: topRow(columns, '1 hub', '', NO_COUNTS, null),
      alarmsColor: 'red',
      alarmLines: [],
      moreAlarms: null,
      text,
      textCells: cellWidth(text),
      buttons: [],
      isClash: false,
      tasks: null,
    }
  }
  if (screen === null || !screen.band.runs) {
    return null
  }
  const flags = screen.band
  const chats = flags.chats ? screen.board?.chats ?? null : null
  const unread = flags.unread ? screen.board?.unread ?? 0 : 0
  const found = notice(screen, time, got, clashShows)
  const foundTasks = bandTasks(screen)
  const text = rowsText(found, foundTasks)
  const isFolded = text !== null && folded(last, text, time, screen)
  // A question dialog gets the room under the band, so only the top row stays while it is open.
  const line = isFolded || isDialogOpen ? null : found
  const tasks = isFolded || isDialogOpen ? null : foundTasks
  const alarms = isDialogOpen ? [] : alarmLines(screen.alarms, columns, keyed)
  const prompts = waitingText(waiting)
  const label = `${flags.first_digit} hub`
  const counts = { unread: unread > 0 ? unreadText(unread) : null, alarms: alarmCountsText(screen.alarms.counts) }
  return {
    top: topRow(columns, label, prompts, counts, chats),
    alarmsColor: alarmsColor(screen.alarms.counts),
    alarmLines: alarms,
    moreAlarms: isDialogOpen ? null : screen.alarms.more,
    text: line?.text ?? null,
    textCells: line === null ? 0 : line.cells ?? cellWidth(line.text),
    buttons: line?.buttons ?? [],
    isClash: line?.isClash === true,
    tasks,
  }
}

// The short alarm line for the status line while the band is off, collapsed or under a survey.
// Undefined clears it.
function statusLine(state: HubBand, isBandHidden: boolean) {
  const screen = state.screen
  if (screen === null || !(isBandHidden || !screen.band.runs)) {
    return undefined
  }
  return screen.alarms.line ?? undefined
}

// The last line sent to the status line, so a redraw sends only a change.
let statusSent: string | undefined = undefined

function showStatus($: EngineInterface, line: string | undefined) {
  if (line === statusSent) {
    return
  }
  statusSent = line
  $.clock.after(0, () => {
    try {
      $.ui.status(line)
    } catch {
      // This surface has no status line. The band shows the alarms once it draws.
    }
  })
}

async function press($: EngineInterface, button: ShownButton) {
  const done = await runStep($, button.args)
  if (done.exitCode !== 0) {
    $.ui.toast(firstLine(done.stderr || done.stdout))
  } else if (button.prints) {
    $.ui.log(done.stdout.trimEnd())
  }
  if (!button.prints) {
    await refresh($)
  }
}

function origin(from: PromptOrigin | undefined) {
  if (from === undefined) {
    return 'a place Claude Code did not name'
  }
  if (from.kind === 'plugin') {
    return `plugin ${from.name}${from.asUser ? ' as the user' : ''}`
  }
  return from.kind
}

async function startRead($: EngineInterface, got: HubCommand) {
  await refresh($)
  // A first read that failed can not tell an old clash from a new one, so the line shows.
  await update($, clashNew, isNew => isNew ?? true)
  await tellStep($, got, (await read($, band)).screen)
  await keepPhoneName($)
  await keepChatColor($)
  await askRelay($)
}

// Phone names: /rename with the chat's own name, once per Remote Control connection, so the phone
// shows that name. Each call follows a screen read that just ended, so a rename by the user wins.
// A connection can come after the start, so an interactive start adds these late reads.
const LATE_READS = [5000, 60000]
// Claude Code's two errors for a stopped session. After one of them, a later read makes the call again.
const STOP_ERRORS = ['the session was stopped and nobody has sent input since', 'was removed from the queue before it ran']
let namedConnection = ''

// A failed check sends nothing and never throws, so the relay after it still runs.
async function keepPhoneName($: EngineInterface) {
  try {
    await sendPhoneName($)
  } catch {
    // The session id or the prompt box could not be read. The next main turn end tries again.
  }
}

async function sendPhoneName($: EngineInterface) {
  const phone = (await read($, band)).screen?.phone_name ?? null
  if (phone === null || (await $.session.id()) !== phone.session || !(await idle($))) {
    return
  }
  if (phone.connection === namedConnection) {
    return
  }
  // Kept before the call, so a read that ends meanwhile sends no second one.
  namedConnection = phone.connection
  // Not awaited. The call can wait for a turn to end, and the relay goes on meanwhile.
  void $.command.run({ command: 'rename', args: phone.name }).catch((error: unknown) => {
    namedConnection = keptAfterFailure(namedConnection, phone.connection, String(error))
  })
}

// The connection that counts as named after a /rename on `failed` did not run.
export function keptAfterFailure(named: string, failed: string, error: string) {
  return named === failed && STOP_ERRORS.some(text => error.includes(text)) ? '' : named
}

// Chat colors: /color with the color the step claimed for this chat, once per conversation. The step offers none
// to a conversation whose history holds a color. A new conversation may have no history yet, so a /color the
// user runs counts here at once. A chat that nobody types in gets none.
let typedChat = false
let coloredSession = ''
// The /color calls whose conversation is not noted yet.
let colorsStarting = 0

async function keepChatColor($: EngineInterface) {
  try {
    await sendChatColor($)
  } catch {
    // The session id or the prompt box could not be read. The next main turn end tries again.
  }
}

async function sendChatColor($: EngineInterface) {
  const wanted = (await read($, band)).screen?.chat_color ?? null
  if (wanted === null || !typedChat || (await $.session.id()) !== wanted.session || !(await idle($))) {
    return
  }
  // Checked after the prompt box, since the user can press Enter on /color while it is read.
  if (colorsStarting > 0 || wanted.session === coloredSession) {
    return
  }
  coloredSession = wanted.session
  // The read after it tells the step that hub's color is in place, so a color the user picks next counts as theirs.
  void $.command.run({ command: 'color', args: wanted.color }).then(() => refresh($)).catch((error: unknown) => {
    coloredSession = keptAfterFailure(coloredSession, wanted.session, String(error))
  })
}

// The permission relay runs in the coordinator chat only. The step keeps the prompts that wait in
// other chats and answers none of them. The mod asks it at a session start, at a main turn end,
// and every RELAY_TICK while the step says this chat is the coordinator. It opens one dialog at a
// time, only while the chat is idle. The buttons only open that chat's tab or put the prompt off.
const RELAY_TICK = 2000
// Each prompt the user dismissed or answered with typed text, with the count its dialog showed. It is skipped
// for SKIP_TIME (30 minutes, the same as Later). After that it is skipped until a newer block raises its count,
// or until /hub relay.
const SKIP_TIME = 30 * MINUTE
const skipped = new Map<string, { count: number; until: number }>()

async function putOff($: EngineInterface, dialog: HubRelayDialog) {
  let until = Infinity
  try {
    until = (await $.clock.now()) + SKIP_TIME
  } catch {
    // The clock can not be read, so the prompt is skipped until /hub relay, with no time limit.
  }
  skipped.set(dialog.id, { count: dialog.count ?? 1, until })
}
let relayTimer: Timer | null = null
let asking = false
let dialogOpen = false
// hub's own open dialog, so hub can close it and no other: who opened it (the relay, a proposed job or an alarm),
// the prompt, job or alarm it stands for, the question it asks, and what closes it.
type OwnDialog = { kind: 'relay' | 'job' | 'alarm'; id: string; text: string; closing: AbortController }
let ownDialog: OwnDialog | null = null
let questionsOpen = 0

// Tells the band whether a dialog is open, after each change of the two counts above. A dialog can close
// after the mod unloaded. Then there is no state and no band, so a failed write is dropped.
function noteDialogs($: EngineInterface) {
  return update($, dialogShown, () => dialogOpen || questionsOpen > 0).catch(() => {})
}
// Claude Code's commands that can open another conversation. /continue is /resume, and /new and /reset
// are /clear. Claude Code queues a call made meanwhile and runs it in the conversation that comes after.
// /btw opens no other conversation. It stays here because names and the relay should wait while its side
// panel is open. /teleport resumes a cloud session in this one.
const SWAP_COMMANDS = ['resume', 'clear', 'branch', 'btw', 'teleport']
// The commands that give the tab a new conversation.
const NEW_CONVERSATION_COMMANDS = ['clear', 'branch']
let swapsOpen = 0
// When this session last noted that the pages row had no room, from the clock.
let noRoomNoted = -Infinity
// tmux's answer on whether the terminal under it draws links, asked once in a session.
let tmuxLinks: Promise<boolean> | null = null

// The terminals known to draw links. Any other, or one hub is unsure of, counts as one that does not.
const LINK_PROGRAMS = ['iTerm.app', 'WezTerm', 'vscode']
const LINK_TERMS = ['xterm-kitty']
const TMUX_FEATURES = '#{client_termfeatures}'
const TMUX_TIMEOUT = 2000

// One variable, read so that a refused or missing one counts as unset.
async function envValue(readVariable: () => unknown) {
  try {
    return asText(await readVariable())
  } catch {
    return ''
  }
}

// tmux draws links only when it knows the terminal under it does, which its feature list says.
async function askTmux($: EngineInterface) {
  try {
    const ran = await $.process.run(['tmux', 'display-message', '-p', TMUX_FEATURES], { timeoutMs: TMUX_TIMEOUT })
    return ran.exitCode === 0 && ran.stdout.trim().split(',').includes('hyperlinks')
  } catch {
    return false
  }
}

async function terminalDrawsLinks($: EngineInterface) {
  if ((await envValue(() => $.env.get('TMUX'))) !== '') {
    tmuxLinks = tmuxLinks ?? askTmux($)
    return tmuxLinks
  }
  const program = await envValue(() => $.env.get('TERM_PROGRAM'))
  const term = await envValue(() => $.env.get('TERM'))
  return LINK_PROGRAMS.includes(program) || LINK_TERMS.includes(term)
}

// Asks the step what waits, when the last screen read says the relay runs here.
async function askRelay($: EngineInterface) {
  const screen = (await read($, band)).screen
  // A failed screen read says nothing about an open dialog, so the relay goes on following it.
  if (screen === null ? ownDialog?.kind !== 'relay' : !screen.relay) {
    stopRelay($)
    return
  }
  await pollRelay($)
}

function stopRelay($: EngineInterface) {
  if (ownDialog?.kind === 'relay') {
    ownDialog.closing.abort()
  }
  relayTimer?.cancel()
  relayTimer = null
  void update($, relay, () => ({ hub: false, waiting: 0 }))
}

async function pollRelay($: EngineInterface) {
  if (asking) {
    return
  }
  asking = true
  try {
    let session: string
    try {
      session = await $.session.id()
    } catch {
      stopRelay($)
      return
    }
    const answer = await relayNext($, session)
    if (answer === null && ownDialog?.kind === 'relay') {
      // A failed read does not say that the prompt stopped waiting, so its dialog stays and the next tick reads again.
      return
    }
    if (answer === null || !answer.hub) {
      stopRelay($)
      return
    }
    if (ownDialog?.kind === 'relay' && !answer.waiting_ids.includes(ownDialog.id)) {
      ownDialog.closing.abort()
    }
    await update($, relay, () => ({ hub: true, waiting: answer.waiting }))
    relayTimer ??= $.clock.every(RELAY_TICK, () => {
      void pollRelay($)
    })
    if (answer.dialog !== null) {
      await offer($, session, answer.dialog)
    }
  } finally {
    asking = false
  }
}

// A relay that fails or prints something else counts as "not the coordinator", so a chat
// where the part is off or broken shows nothing and runs no timer. A failed read is null.
async function relayNext($: EngineInterface, session: string): Promise<HubRelayNext | null> {
  try {
    const time = await $.clock.now()
    const skips = [...skipped].flatMap(([id, mark]) => ['--skip', time < mark.until ? id : `${id}@${mark.count}`])
    const args = ['relay', 'next', '--session', session, '--json', ...skips]
    const done = await runStep($, args, undefined, SCREEN_TIMEOUT)
    if (done.exitCode !== 0) {
      return null
    }
    const answer = JSON.parse(done.stdout) as HubRelayNext
    return answer.hub === true ? answer : { hub: false }
  } catch {
    return null
  }
}

async function idle($: EngineInterface) {
  // The open commands come last, since the user can press Enter on one while the prompt box is read.
  return !mainTurn && questionsOpen === 0 && !dialogOpen && (await $.prompt.read()).text === '' && swapsOpen === 0
}

// Opens the dialog $.ui.ask opens, but as a call that `closing` can end, since $.ui.ask has no way to close its
// dialog. Answers the label or the typed text, or null when the user dismissed it or `closing` closed it.
// An older Claude Code has no $.agent.call, so there the dialog stays until the user answers it.
async function askUntil($: EngineInterface, dialog: AskedDialog, closing: AbortSignal): Promise<string | null> {
  const options = dialog.buttons.map(label => ({ label, description: '' }))
  const question = { question: dialog.text, header: 'Plugin', multiSelect: false, options }
  let ran
  try {
    ran = await $.agent.call({ tool: 'AskUserQuestion', input: { questions: [question] } }, { signal: closing })
  } catch {
    // A dismissed, refused or closed dialog answers with a deny, so an error means that none opened.
    return closing.aborted ? null : $.ui.ask(dialog.text, dialog.buttons)
  }
  const result = ran.result as { answers?: Record<string, string> } | undefined
  return result?.answers?.[dialog.text] ?? null
}

type AskedDialog = { text: string; buttons: string[] }

// Opens one of hub's own dialogs and sets ownDialog before the call starts, so the AskUserQuestion hook can tell it
// apart. Answers the label, and whether hub closed the dialog itself, such as for a restart. Nobody answered a
// dialog that hub closed, so its caller picks nothing and puts nothing off.
async function askOwn($: EngineInterface, kind: OwnDialog['kind'], id: string, dialog: AskedDialog) {
  const closing = new AbortController()
  ownDialog = { kind, id, text: dialog.text, closing }
  try {
    const label = await askUntil($, dialog, closing.signal).catch(() => null)
    return { label, closed: label === null && closing.signal.aborted }
  } finally {
    if (ownDialog?.closing === closing) {
      ownDialog = null
    }
  }
}

async function offer($: EngineInterface, session: string, dialog: HubRelayDialog) {
  if (!(await idle($))) {
    return
  }
  if (dialog.buttons.length < 2) {
    // Claude Code pads a dialog with fewer than two labels with Yes and No, so a prompt with
    // only Later gets no dialog. It is passed over, so the next prompt can show.
    await putOff($, dialog)
    return
  }
  // A restart may have marked this chat since the idle check, and another dialog may have opened meanwhile.
  if ((await stoppingSoon($)) || dialogOpen) {
    return
  }
  skipped.delete(dialog.id)
  // The dialog counts as open until its pick has run, so a tick in between can not show the
  // same prompt again.
  dialogOpen = true
  void noteDialogs($)
  void (async () => {
    try {
      const { label, closed } = await askOwn($, 'relay', dialog.id, dialog)
      if (closed) {
        // Closed by itself or for a restart. The user answered nothing, so nothing is picked or put off.
        return
      }
      if (label === null || !dialog.buttons.includes(label)) {
        await putOff($, dialog)
        return
      }
      const done = await runStep($, ['relay', 'pick', dialog.id, label, '--session', session])
      if (done.exitCode !== 0) {
        $.ui.toast(firstLine(done.stderr || done.stdout))
      }
    } catch {
      // The step did not run, so nothing was picked. The next tick shows the prompt again.
    } finally {
      dialogOpen = false
      void noteDialogs($)
    }
  })()
}

// The coordinator's schedule. In the coordinator chat the mod takes the due jobs from the step every
// SCHEDULE_TICK, also during a main turn, so no job for another chat waits for this one to go idle. It sends
// each job to its chat and saves whether it went out. A job for the coordinator's own chat is submitted there as
// a prompt, which Claude Code holds until the chat is idle. A failed send is saved as refused with its reason,
// so the step hands the job out again. The add dialog waits until the chat is idle. Its answer runs
// `schedule pick` from here, outside any tool call, because the step takes a pick from nowhere else.
//
// The periodic check shares this timer. Every PERIODIC_TICKS ticks, idle or busy, the mod runs
// `check --session <id> --json`, which uses no model. It sends the due work the check hands out and submits the
// prompt it prints. Two marks on the screen say which of the two jobs run, and the timer runs while either one does.
const SCHEDULE_TICK = 30000
const PERIODIC_TICKS = 10 // five minutes
let scheduleTimer: Timer | null = null
let scheduleOn = false
let periodicOn = false
let ticks = 0
let taking = false
let checking = false
// A periodic prompt that has not entered the chat yet. Until it does, each check runs busy.
let periodicWaiting = false
// Proposed jobs whose dialog the user closed without a pick. They stay away until the next main turn ends.
const jobsPutOff = new Set<string>()

function followSchedule($: EngineInterface, latest: HubBand) {
  if (latest.screen === null) {
    return
  }
  scheduleOn = latest.screen.schedule?.coordinator === true
  periodicOn = latest.screen.periodic?.coordinator === true
  if (scheduleOn || periodicOn) {
    scheduleTimer ??= $.clock.every(SCHEDULE_TICK, () => {
      scheduleTick($)
    })
  } else {
    stopSchedule()
  }
}

function scheduleTick($: EngineInterface) {
  ticks += 1
  if (scheduleOn) {
    void takeSchedule($)
  }
  if (periodicOn && ticks % PERIODIC_TICKS === 0) {
    void checkPeriodic($)
  }
}

function stopSchedule() {
  scheduleTimer?.cancel()
  scheduleTimer = null
  ticks = 0
}

function stopWhenBothOff() {
  if (!scheduleOn && !periodicOn) {
    stopSchedule()
  }
}

// Runs idle or busy, so due work never waits for an idle moment that may not come. While the chat is not idle, or
// an earlier periodic prompt still waits to enter, the check runs with --busy and prints no prompt. With text in the
// prompt box it also runs with --typed, so no run of the check stops this chat while the user types.
// The prompt goes through submitted(), never asUser, so the coordinator reads it as hub's and not as the user's.
async function checkPeriodic($: EngineInterface) {
  if (checking) {
    return
  }
  checking = true
  try {
    const busy = periodicWaiting || !(await idle($))
    const typed = busy && (await $.prompt.read()).text !== ''
    const answer = await periodicCheck($, await $.session.id(), busy, typed)
    if (answer === null) {
      return
    }
    if (!answer.coordinator) {
      periodicOn = false
      stopWhenBothOff()
      return
    }
    // One at a time, so each report is saved before the next message goes out.
    for (const send of answer.sends) {
      await saveDueSent($, send, await sendJob($, send))
    }
    // The user may have started typing while the check ran. Then nothing is submitted, and the user's own prompt
    // takes the sweep the check left due.
    if (!busy && answer.prompt !== null && (await idle($))) {
      periodicWaiting = true
      void submitted($, answer.prompt).finally(() => {
        periodicWaiting = false
      })
    }
  } catch {
    // The session id or the prompt box could not be read. The next check tries again.
  } finally {
    checking = false
  }
}

// A check that fails or prints something unexpected submits nothing, and the next one runs as usual.
async function periodicCheck(
  $: EngineInterface,
  session: string,
  busy: boolean,
  typed: boolean,
): Promise<HubPeriodicCheck | null> {
  try {
    const flags = [...(busy ? ['--busy'] : []), ...(typed ? ['--typed'] : [])]
    const done = await runStep($, ['check', '--session', session, '--json', ...flags])
    return done.exitCode === 0 ? (JSON.parse(done.stdout) as HubPeriodicCheck) : null
  } catch {
    return null
  }
}

async function takeSchedule($: EngineInterface) {
  if (taking) {
    return
  }
  taking = true
  try {
    const session = await $.session.id()
    const answer = await scheduleTake($, session)
    if (answer === null) {
      return
    }
    if (!answer.coordinator) {
      scheduleOn = false
      stopWhenBothOff()
      return
    }
    // One at a time, so each send is saved before the next goes out.
    for (const send of answer.sends) {
      if (send.session === session) {
        await submitJob($, send)
      } else {
        await saveSent($, send, await sendJob($, send))
      }
    }
    if (answer.dialog !== null && !jobsPutOff.has(answer.dialog.id)) {
      await offerJob($, answer.dialog)
    }
  } catch {
    // The session id or a step could not be read. The next tick takes again, and the step's lease hands
    // out again any job whose result was not saved.
  } finally {
    taking = false
  }
}

// A take that fails or prints something else hands out nothing. The timer keeps going, and the next
// screen read stops it when the mark is gone.
async function scheduleTake($: EngineInterface, session: string): Promise<HubScheduleTake | null> {
  try {
    const done = await runStep($, ['schedule', 'take', '--session', session, '--json'])
    return done.exitCode === 0 ? (JSON.parse(done.stdout) as HubScheduleTake) : null
  } catch {
    return null
  }
}

// Why a send did not go out. null means it went out, and '' that it was refused with no reason given.
type Refused = string | null

async function sendJob($: EngineInterface, send: { session: string; text: string }): Promise<Refused> {
  try {
    const sent = await $.session.send({ to: { sessionId: send.session }, text: send.text })
    return sent.isDelivered ? null : sent.reason
  } catch (error) {
    return refusal(error)
  }
}

// A job for the coordinator's own chat, which Claude Code refuses as a session.send. The submitted prompt
// enters only once the chat is idle, so the job is saved as delivered while it waits, as a send to another
// chat is. One that is dropped later is saved as refused, always after the delivered save.
export async function submitJob($: EngineInterface, send: HubScheduleSend) {
  const entering = submitted($, send.text)
  const saved = saveSent($, send, null)
  void (async () => {
    try {
      const refused = await entering
      if (refused !== null) {
        await saved.catch(() => {})
        await saveSent($, send, refused)
      }
    } catch {
      // The refusal could not be saved. The run stays delivered, and the alarm for a job that never started names it.
    }
  })()
  await saved
}

// Never asUser, so the model reads the job as hub's and not as the user's own words. On a Claude Code without
// this call it throws, which counts as refused. Claude Code does not load a mod that looks for the call first.
async function submitted($: EngineInterface, text: string): Promise<Refused> {
  try {
    return (await $.prompt.submit({ text })).drop ?? null
  } catch (error) {
    return refusal(error)
  }
}

// A control character, such as a NUL, can stop the step from starting, so the reason goes without them.
async function saveSent($: EngineInterface, send: HubScheduleSend, refused: Refused) {
  const reason = (refused ?? '').slice(0, 500).replace(/\p{C}/gu, ' ').trim()
  const result = refused === null ? ['delivered'] : ['refused', ...(reason === '' ? [] : [`--reason=${reason}`])]
  await runStep($, ['schedule', 'sent', send.fire, String(send.attempt), ...result])
}

// `check sent` takes no reason, so a refused send is saved only as refused. The check hands it out again.
async function saveDueSent($: EngineInterface, send: HubDueSend, refused: Refused) {
  await runStep($, ['check', 'sent', send.id, String(send.attempt), refused === null ? 'delivered' : 'refused'])
}

async function offerJob($: EngineInterface, dialog: HubRelayDialog) {
  if (!(await idle($))) {
    return
  }
  // A restart may have marked this chat since the idle check, and another dialog may have opened meanwhile.
  if ((await stoppingSoon($)) || dialogOpen) {
    return
  }
  // Shared with the relay, so only one dialog shows at a time. It counts as open until its pick has run.
  dialogOpen = true
  void noteDialogs($)
  void (async () => {
    try {
      const { label, closed } = await askOwn($, 'job', dialog.id, dialog)
      if (closed) {
        // Closed for a restart. The job stays proposed, so the chat that comes back shows it again.
        return
      }
      if (label === null || !dialog.buttons.includes(label)) {
        jobsPutOff.add(dialog.id)
        return
      }
      const done = await runStep($, ['schedule', 'pick', dialog.id, label])
      if (done.exitCode !== 0) {
        $.ui.toast(firstLine(done.stderr || done.stdout))
      }
    } catch {
      // The step did not run, so nothing was picked. The next take shows the dialog again.
    } finally {
      dialogOpen = false
      void noteDialogs($)
    }
  })()
}

// Alarm dialog for the coordinator chat. While the chat is idle, the alarm watch asks about the first blocked
// alarm that is not put off. A pick runs that button's step, as a press on the band would. Picked or closed,
// the alarm is put off until the next main turn ends, like a proposed job.
const alarmsPutOff = new Set<string>()

const firstBlockedAlarm = (alarms: HubAlarms, putOff: ReadonlySet<string>) =>
  alarms.rows.find(row => row.level === 'blocked' && !putOff.has(row.id)) ?? null

const alarmButtonPicked = (row: HubAlarmRow, label: string | null) =>
  row.buttons.find(button => button.label === label) ?? null

async function offerAlarm($: EngineInterface) {
  const alarms = (await read($, band)).screen?.alarms
  if (alarms === undefined || !alarms.coordinator) {
    return
  }
  const row = firstBlockedAlarm(alarms, alarmsPutOff)
  if (row === null || !(await idle($))) {
    return
  }
  // Another dialog can open while the idle check waits on the prompt, and a restart may have marked this chat.
  if ((await stoppingSoon($)) || dialogOpen) {
    return
  }
  if (row.buttons.length < 2) {
    // Claude Code pads a dialog with fewer than two labels with Yes and No, so the alarm stays on the band only.
    alarmsPutOff.add(row.id)
    return
  }
  // Shared with the relay and the schedule, so only one dialog shows at a time.
  dialogOpen = true
  void noteDialogs($)
  void (async () => {
    try {
      const asked = { text: row.text, buttons: row.buttons.map(button => button.label) }
      const { label, closed } = await askOwn($, 'alarm', row.id, asked)
      if (closed) {
        // Closed for a restart. Nobody answered, so the alarm is not put off and asks again once the mark ends.
        return
      }
      // Put off whether picked or not. Otherwise an alarm the step keeps open, or a failing step, would reopen
      // the dialog every tick. Its row stays on the band.
      alarmsPutOff.add(row.id)
      const button = alarmButtonPicked(row, label)
      if (button !== null) {
        await press($, { key: `${row.id}:${button.action}`, label: button.label, args: button.args, prints: button.prints })
      }
    } catch {
      // The step did not run. The row's buttons on the band still work.
    } finally {
      dialogOpen = false
      void noteDialogs($)
    }
  })()
}

// /hub relay shows again what the user put off, with Later or in this session, and lifts every Keep it
// blocked hold. It answers with only a count, because Claude Code may show the command's text to the model.
async function relayAgain($: EngineInterface, typed: string): Promise<{ text: string }> {
  const { screen } = await read($, band)
  if (screen !== null && !screen.relay) {
    return { text: `The permission relay is off. Switch it on with /${typed} on permission_relay.` }
  }
  skipped.clear()
  const done = await runStep($, ['relay', 'again', '--session', await $.session.id()])
  if (done.exitCode !== 0) {
    return { text: firstLine(done.stderr || done.stdout) }
  }
  const count = Number.parseInt(done.stdout.trim(), 10)
  $.clock.after(0, () => {
    void pollRelay($)
  })
  if (count === 0) {
    return { text: 'No prompts wait in other chats.' }
  }
  const waits = count === 1 ? '1 prompt waits' : `${count} prompts wait`
  return { text: `${waits} in other chats. The prompts you put off show again, and Keep it blocked no longer hides any tool.` }
}

// Runs the words after a command through hub's step and answers with what it printed. A change
// runs only when the user typed the command or sent it through the bridge, and so does `pick`,
// which opens the picker pane.
async function run($: EngineInterface, e: CommandRunInput, typed: string): Promise<{ text?: string }> {
  const args = words(e.args)
  const asked = args.length > 0 ? args : ['show']
  if (asked[0] === 'pick') {
    if (!fromUser(e.origin)) {
      return { text: refusePick(typed) }
    }
    await openPicker($)
    return {}
  }
  const changing = changes(asked)
  if (changing && !fromUser(e.origin)) {
    return {
      text: `Nothing changed. Only the user can change a switch, by typing /${typed} at the prompt. This request came from ${origin(e.origin)}.`,
    }
  }
  if (asked[0] === 'relay') {
    return relayAgain($, typed)
  }
  let text: string
  try {
    const done = await runStep($, asked)
    text = (done.exitCode === 0 ? done.stdout : done.stderr || done.stdout).trimEnd()
  } catch (error) {
    text = `hub did not run: ${error instanceof Error ? error.message : String(error)}`
  }
  // The doctor changes no flag, but the band shows its count of failed checks.
  if (changing || asked[0] === 'doctor') {
    await refresh($)
  }
  return { text }
}

// `board task` writes a chat's task list and `board page` the pages row, so each is a change. Every other board
// view is a read. Options can come before `task`, as in `board --json task add x`, so any word "task" counts.
// `board page` runs only when page is the first word after board.
function changes(asked: string[]) {
  const verb = asked[0] ?? 'show'
  return !READ_VERBS.has(verb) || (verb === 'board' && (asked.includes('task') || asked[1] === 'page'))
}

function fromUser(from: PromptOrigin | undefined) {
  return from !== undefined && USER_ORIGINS.has(from.kind)
}

// /hub, or /hub-flags when /hub is taken, answered here without a model turn.
const answer: Hook<'command.run'> = async ($, e, next) => {
  if ((await read($, command)).used !== e.command) {
    // Not hub's: the user's own /hub, which Claude Code runs as it would without hub.
    return next(e)
  }
  return run($, e, e.command)
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    typedChat = e.isInteractive
    tmuxLinks = null
    chordButtons.clear()
    const got = await registerCommand($)
    await update($, command, () => got)
    $.clock.after(0, () => {
      void startRead($, got)
    })
    for (const wait of e.isInteractive ? LATE_READS : []) {
      $.clock.after(wait, () => {
        void refresh($).then(async () => {
          await keepPhoneName($)
          await keepChatColor($)
        })
      })
    }
    $.clock.every(TICK, () => {
      void tick($)
    })
    startAlarmWatch($)
    return next(e)
  })

  on('session.end', async ($, e, next) => {
    if (e.reason === 'clear' || e.reason === 'resume') {
      // The process goes on with another conversation, and no session.start comes for it. So the timers stay.
      // No file has the time -1, so the next tick reads the screen for that conversation.
      alarmWatch = { ...NO_WATCH, fileTime: -1 }
      return next(e)
    }
    stopSchedule()
    stopAlarmWatch()
    return next(e)
  })

  on('turn.start', async ($, e, next) => {
    if (e.agentId === undefined) {
      mainTurn = true
    }
    return next(e)
  })

  on('turn.complete', async ($, e, next) => {
    const result = await next(e)
    const main = e.agentId === undefined
    if (main) {
      mainTurn = false
      jobsPutOff.clear()
      alarmsPutOff.clear()
    }
    $.clock.after(0, () => {
      void refresh($).then(async () => {
        if (main) {
          await keepPhoneName($)
          await keepChatColor($)
          await askRelay($)
        }
      })
    })
    return result
  })

  // A question the model or another plugin asks keeps the relay's dialog away until it is answered.
  on('tool.call', { tool: 'AskUserQuestion' }, async ($, e, next) => {
    // hub's own dialog counts in dialogOpen. Claude Code does not say that this call settles once hub closed that
    // dialog, so counted here it could keep every later dialog away.
    if (ownDialog !== null && e.questions[0]?.question === ownDialog.text) {
      return next(e)
    }
    questionsOpen += 1
    await noteDialogs($)
    try {
      return await next(e)
    } finally {
      questionsOpen -= 1
      await noteDialogs($)
    }
  })

  // A page the chat publishes, edits or deletes goes to the board after the tool answered. The step runs later, so
  // it never changes or holds up the result, and its refusal (a part off, a bad address) is dropped.
  on('tool.call', { tool: PAGE_TOOLS }, async ($, e, next) => {
    const done = await next(e)
    if (done.deny !== undefined || done.isError === true) {
      return done
    }
    const input = e as unknown as PageInput
    const args =
      input.tool === 'Artifact'
        ? artifactStep(input, (done.result ?? {}) as PageResult)
        : mcpPageStep(input, asText(done.text))
    if (args !== null) {
      $.clock.after(0, () => {
        void runStep($, args, undefined, PAGE_STEP_TIMEOUT)
          .then(ran => (ran.exitCode === 0 ? refresh($) : undefined))
          .catch(() => undefined)
      })
    }
    return done
  })

  // The pages row under the status line. With no row to spare it stays away, and hub notes that for the doctor.
  on('ui.render', { component: 'StatusLine' }, async ($, e, next) => {
    const { text, maxRows, columns } = e.props
    const screen = (await read($, band)).screen
    const pages = screen?.band.pages === true ? screen.board?.pages ?? null : null
    if (typeof maxRows !== 'number' || typeof columns !== 'number' || pages === null || pages.length === 0) {
      return next(e)
    }
    const ownerRows = text ? text.split('\n').length : 0
    if (ownerRows + 1 > maxRows) {
      const time = await $.clock.now()
      if (time - noRoomNoted >= NO_ROOM_EVERY) {
        noRoomNoted = time
        $.clock.after(0, () => {
          void runStep($, ['board', 'page', 'no-room'], undefined, PAGE_STEP_TIMEOUT).catch(() => undefined)
        })
      }
      return next(e)
    }
    const { Box, Text, Link } = $.ui.resolve(e)
    const links = Link !== undefined && (await terminalDrawsLinks($))
    const { shown, more } = pagesThatFit(pages, columns, links)
    // The title is Link's text, so a hook that withholds Link still leaves the title drawn.
    const titles = shown.flatMap((page, place) => [
      <Text key={`page:gap:${place}`}>{GAP}</Text>,
      Link === undefined ? (
        <Text key={`page:${place}`}>{`${page.title} ${page.url}`}</Text>
      ) : (
        <Link key={`page:${place}`} href={page.url}>
          {page.title}
        </Link>
      ),
    ])
    return (
      <Box flexDirection="column" width={columns}>
        {await next(e)}
        <Box key="pages" flexDirection="row" width={columns} height={1} overflow="hidden">
          <Text key="pages:label" dimColor>
            {PAGES_LABEL}
          </Text>
          {titles}
          {more !== null && (
            <Text key="pages:more" dimColor>
              {`${GAP}${more}`}
            </Text>
          )}
        </Box>
      </Box>
    )
  })

  // Open from Enter until the command ends, for /resume with a pick or with Esc.
  on('command.run', { command: SWAP_COMMANDS }, async ($, e, next) => {
    swapsOpen += 1
    // An abandoned dispatch may never settle, so its abort closes the count too, once.
    let open = true
    const close = () => {
      if (open) {
        open = false
        swapsOpen -= 1
      }
    }
    next.signal.addEventListener('abort', close, { once: true })
    try {
      return await next(e)
    } finally {
      close()
      // The new conversation has no color of its own yet, so the tab's color goes out now and not only after a turn.
      if (NEW_CONVERSATION_COMMANDS.includes(e.command)) {
        $.clock.after(0, () => {
          void refresh($).then(() => keepChatColor($))
        })
      }
    }
  })

  on('command.run', { command: 'color' }, async ($, e, next) => {
    // Counted before the first wait, so a color that hub is about to send sees it.
    colorsStarting += 1
    try {
      coloredSession = await $.session.id()
    } catch {
      // The command runs all the same. Once the history holds its row, the step offers no color.
    } finally {
      colorsStarting -= 1
    }
    return next(e)
  })

  registerPicker(on)

  on('command.run', { command: COMMAND }, answer)
  on('command.run', { command: FALLBACK }, answer)

  // A question dialog shows the short alarm line above its questions, as the band keeps only its top row.
  on('ui.render', { component: 'AskUserQuestion' }, async ($, e, next) => {
    const alarmLine = (await read($, band)).screen?.alarms.line ?? null
    if (alarmLine === null) {
      return next(e)
    }
    const { Box, Text } = $.ui.resolve(e)
    return (
      <Box flexDirection="column">
        <Text key="alarms" wrap="truncate-end">
          {alarmLine}
        </Text>
        {await next(e)}
      </Box>
    )
  })

  on('ui.key', { key: ALARM_CHORDS }, pressAlarmKey)
  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    // Only the terminal raises ui.key, so a phone drawing the same band keeps the terminal's chords.
    const keyed = e.surface === 'terminal'
    if (keyed) {
      chordButtons.clear()
    }
    const state = await read($, band)
    showStatus($, statusLine(state, e.props.isCollapsed || e.props.hasSurvey))
    if (e.props.hasSurvey) {
      return next(e)
    }
    const line = shown(
      state,
      await read($, now),
      await read($, command),
      (await read($, clashNew)) === true,
      e.props.bodyColumns,
      await read($, relay),
      await read($, held),
      await read($, dialogShown),
      keyed,
    )
    if (line === null) {
      return next(e)
    }
    if (keyed) {
      noteAlarmChords(line.alarmLines)
    }
    if (line.isClash) {
      $.clock.after(0, () => {
        void markDrawn($)
      })
    }
    const { Box, Button, Text } = $.ui.resolve(e)
    const columns = e.props.bodyColumns
    const parts = line.top
    const hasLead = parts.waiting !== '' || parts.zone !== null
    const buttons = line.buttons.map(button => (
      <Button key={button.key} label={button.label} hotkey={button.hotkey} onPress={() => press($, button)} />
    ))
    // The label is cut only when the band is narrower than the features button.
    const label =
      parts.label === null ? null : parts.label.width < cellWidth(parts.label.text) ? (
        <Box key="label" width={parts.label.width} flexShrink={0}>
          <Text bold wrap="truncate-end">
            {parts.label.text}
          </Text>
        </Box>
      ) : (
        <Text bold>{parts.label.text}</Text>
      )

    const top = (
      <Box key="top" flexDirection="row" width={columns}>
        {label}
        {hasLead && <Text dimColor>{LEAD}</Text>}
        {parts.waiting !== '' && (
          <Text key="waiting" wrap="truncate-end">
            {parts.waiting}
          </Text>
        )}
        {parts.waiting !== '' && parts.zone !== null && <Text dimColor>{GAP}</Text>}
        {parts.zone !== null && (
          <Box key="chats" width={parts.zone.width} flexShrink={0}>
            <Text wrap="truncate-end">{parts.zone.text}</Text>
          </Box>
        )}
        {parts.rule !== '' && (
          <Box key="rule" flexGrow={1}>
            <Text dimColor>{parts.rule}</Text>
          </Box>
        )}
        {parts.unread !== null && (
          <Text key="unread" wrap="truncate-end">
            {parts.unread}
          </Text>
        )}
        {parts.unread !== null && <Text dimColor> </Text>}
        {parts.alarms !== null && (
          <Text key="alarms" color={line.alarmsColor}>
            {parts.alarms}
          </Text>
        )}
        {parts.alarms !== null && <Text dimColor> </Text>}
        {parts.features && <Button key="features" label={FEATURES_LABEL} hotkey="f" onPress={() => openPicker($)} />}
      </Box>
    )
    // One todo row per task, cut at the band's width, then a row with the count of the rest.
    const taskRows = line.tasks === null ? [] : [
      ...line.tasks.rows.map((row, place) => (
        <Box key={`task:${place}`} width={columns}>
          <Text wrap="truncate-end" color={row.state === 'needs_you' ? 'yellow' : undefined} dimColor={row.state === 'done'}>
            {row.line}
          </Text>
        </Box>
      )),
      ...(line.tasks.more_line === null ? [] : [
        <Box key="task:more" width={columns}>
          <Text dimColor wrap="truncate-end">
            {line.tasks.more_line}
          </Text>
        </Box>,
      ]),
    ]
    // One row per alarm, its text cut beside its buttons, then on the terminal the words to type where they leave
    // the text room, then the dim "+N more" row. They never fold. The terminal draws the buttons as their ctrl+x
    // letters, which a chord presses from the prompt.
    const used = (await read($, command)).used
    const alarmRows = [
      ...line.alarmLines.map(alarm => {
        const buttonsCells = alarmButtonsCells(alarm.buttons.map(button => button.label), keyed)
        const besideButtons = alarm.buttons.length > 0 ? columns - buttonsCells - GAP.length : columns
        const hint = typedHint(alarm, keyed, used)
        const hintCells = hint === null ? 0 : GAP.length + cellWidth(hint)
        const shownHint = hint !== null && besideButtons - hintCells >= LEAST_ALARM_TEXT ? hint : null
        const room = besideButtons - (shownHint === null ? 0 : hintCells)
        return (
          <Box key={alarm.key} flexDirection="row" width={columns}>
            <Box key="text" width={Math.max(0, Math.min(alarm.textCells, room))} flexShrink={0}>
              <Text wrap="truncate-end" maxLines={1}>
                {alarm.text}
              </Text>
            </Box>
            {alarm.buttons.length > 0 && <Text dimColor>{GAP}</Text>}
            {keyed && alarm.buttons.length > 0 && <Text dimColor>{ALARM_LEAD}</Text>}
            {keyed && alarm.buttons.length > 0 && <Text> </Text>}
            {alarm.buttons.flatMap((button, place) => {
              if (!keyed) {
                return [<Button key={button.key} label={button.label} onPress={() => press($, button)} />]
              }
              const pressable = (
                <Button key={button.key} plain label={button.label} hotkey={button.hotkey} onPress={() => press($, button)} />
              )
              return place === 0 ? [pressable] : [<Text key={`gap:${place}`}>{GAP}</Text>, pressable]
            })}
            {shownHint !== null && <Text dimColor>{GAP}</Text>}
            {shownHint !== null && (
              <Text key="typed" dimColor wrap="truncate-end">
                {shownHint}
              </Text>
            )}
          </Box>
        )
      }),
      ...(line.moreAlarms === null ? [] : [
        <Box key="alarm:more" width={columns}>
          <Text dimColor wrap="truncate-end">
            {line.moreAlarms}
          </Text>
        </Box>,
      ]),
    ]
    if (line.text === null) {
      return (
        <Box flexDirection="column" width={columns}>
          {top}
          {alarmRows}
          {taskRows}
        </Box>
      )
    }

    // The event row keeps the text beside its buttons when it fits there or 40 cells are left
    // there. Otherwise the text wraps over the whole width with the buttons below it, 3 lines at
    // most in all.
    const buttonsCells = line.buttons.reduce((total, button) => total + buttonCells(button.label), 0)
    const beside = buttons.length > 0 ? columns - buttonsCells - GAP.length : columns
    const textCells = line.textCells
    const event =
      textCells <= beside || beside >= LEAST_BESIDE ? (
        <Box key="event" flexDirection="row" width={columns}>
          <Box key="notice" width={Math.min(textCells, beside)} flexShrink={0}>
            <Text wrap="truncate-end" maxLines={1}>
              {line.text}
            </Text>
          </Box>
          {buttons.length > 0 && <Text dimColor>{GAP}</Text>}
          {buttons}
        </Box>
      ) : buttons.length > 0 ? (
        <Box key="event" flexDirection="column" width={columns}>
          <Box key="notice" width={columns}>
            <Text wrap="wrap" maxLines={2}>
              {line.text}
            </Text>
          </Box>
          <Box key="buttons" flexDirection="row">
            {buttons}
          </Box>
        </Box>
      ) : (
        <Box key="event" flexDirection="column" width={columns}>
          <Box key="notice" width={columns}>
            <Text wrap="wrap" maxLines={3}>
              {line.text}
            </Text>
          </Box>
        </Box>
      )

    return (
      <Box flexDirection="column" width={columns}>
        {top}
        {alarmRows}
        {event}
        {taskRows}
      </Box>
    )
  })
}
