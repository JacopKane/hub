// The band and the /hub command, run by `claude plugin test plugins/hub`.
// The hooks registered here stand for the engine: process.run answers as the step would,
// with the day 9 model from day9.ts, so no test starts a real process.
import { expect, mock, test } from 'claude-code/testing'
import type { Engine, FoundElement } from 'claude-code/testing'
import type { ModelCompleteInput, ModelCompleteResult, On, PromptOrigin } from 'claude-code'

import type { HubScreen } from '../types'
import { ALARM_CHORDS, CLOSE_LABEL, IN_TRANSCRIPT_TEXT, alarmLines, keptAfterFailure, noteAlarmChords, pressAlarmKey, register, submitJob } from '../register'
import { DAY9, DAY9_NOW, MINUTE } from './day9'

const BAND = {
  plugin: 'hub',
  component: 'AbovePrompt',
  props: {
    hasSurvey: false,
    isWorking: false,
    maxRows: 10,
    bodyColumns: 100,
    scroll: { offset: 0, bodyRows: 10 },
    view: {},
  },
} as const

const SURFACES = ['terminal', 'desktop'] as const

const SHOWN = 'hub on laptop. 5 of 7 parts on, start text 1,210 characters\n\nChanges\n'

const ROW = '  demo_gate.dashes        off      stopped, set by user (user)\n'

type Answer = { exitCode: number; stdout: string; stderr: string }

function ok(stdout: string): Answer {
  return { exitCode: 0, stdout, stderr: '' }
}

function json(screen: HubScreen): Answer {
  return ok(JSON.stringify(screen))
}

// The model after "hub undo d9dash000001": the undo line is newest and has no button.
function afterUndo(): HubScreen {
  const undone = {
    id: 'd9undo000001',
    kind: 'undo' as const,
    mark: '~' as const,
    time: '2026-11-09T12:00:00Z',
    text: 'undone, so demo_gate.dashes is on again',
    reason: '',
    buttons: [],
  }
  const offer = DAY9.strip.filter(line => line.kind === 'offer')
  return { ...DAY9, strip: [undone, ...offer] }
}

function withBand(changes: Partial<HubScreen['band']>): HubScreen {
  return { ...DAY9, band: { ...DAY9.band, ...changes } }
}

// The user typing at the prompt, as Claude Code stamps it.
const TYPED: PromptOrigin = { kind: 'composer' }

// Claude Code's refusal when the user has a /hub of their own, as slice 0 saw it.
const USERS_HUB = '"/hub" refused: it is the user\'s /hub'

// Starts a session whose step answers with `answer`, and returns the argument lists it got.
// `taken` maps a command name to the refusal Claude Code gives when something else has it. `registered` gets
// each command hub registers, with whether it runs mid-turn.
async function start(
  $: Engine,
  on: On,
  answer: (args: string[]) => Answer,
  taken: Record<string, string> = {},
  registered: { name: string; immediate?: boolean }[] = [],
) {
  const calls: string[][] = []
  const clock = mock.clock(on, { now: DAY9_NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('command.register', (_, e) => {
    registered.push({ name: e.name, immediate: e.immediate })
    return e.name in taken ? { deny: taken[e.name] } : { value: { command: e.name } }
  })
  on('process.run', (_, e) => {
    calls.push([...e.argv])
    return { value: answer(e.argv.slice(3)) }
  })
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  // The band reads the step after the session has started, not before.
  await clock.settle()
  return calls
}

function stepArgs(calls: string[][]) {
  return calls.map(call => call.slice(3).join(' '))
}

test("the band starts hub's step from the plugin folder", async ($, on) => {
  const calls = await start($, on, () => json(DAY9))

  expect(calls).toHaveLength(1)
  expect(calls[0][0]).toBe('python3')
  expect(calls[0][1]).toBe('-I')
  expect(calls[0][2].endsWith('/lib/hub_switch.py')).toBe(true)
  expect(calls[0].slice(3)).toEqual(['screen', '--json', '--band'])
})

// One test per surface, so each starts from the day 9 model. The band reads the step again
// only at a session start, a turn end or a change, not when it is mounted.
for (const surface of SURFACES) {
  test(`the band shows the tuner's line with undo, then the offer with turn on and no (${surface})`, async ($, on) => {
    let screen = DAY9
    const calls = await start($, on, args => {
      if (args[0] === 'undo') {
        screen = afterUndo()
        return ok('restored demo_gate.dashes to "on"\n')
      }
      return json(screen)
    })

    const ui = await $.ui.mount({ ...BAND, surface })

    const notice = await ui.find({ type: 'Text', text: /tuner turned demo_gate\.dashes off/ })
    expect(notice?.text).toBe(
      '- tuner turned demo_gate.dashes off · you went ahead after 4 of 5 dash warnings this week',
    )
    expect((await ui.find({ type: 'Text', text: /hub/ }))?.text).toBe('1 hub')
    const undo = await ui.find({ type: 'Button', key: 'd9dash000001:undo' })
    expect(undo?.props.label).toBe('undo')
    expect(undo?.props.hotkey).toBe('2')
    // The features button that opens the picker sits on the top row, and the undo on the event row below it.
    expect((await ui.findAll({ type: 'Button' })).map(button => button.key)).toEqual(['features', 'd9dash000001:undo'])
    expect((await ui.find({ type: 'Box', key: 'top' }))?.children.some(child => (child as FoundElement).props.key === 'features')).toBe(true)

    await ui.press({ key: 'd9dash000001:undo' })
    expect(stepArgs(calls).slice(-2)).toEqual(['undo d9dash000001', 'screen --json --band'])

    const offer = await ui.find({ type: 'Text', text: /researcher/ })
    expect(offer?.text).toBe(
      '+ hub offers researcher, a reading agent for docs and pages, which reports what it read · ' +
        'you started 6 long reading jobs this week',
    )
    const buttons = await ui.findAll({ type: 'Button' })
    expect(buttons.map(button => [button.props.label, button.props.hotkey])).toEqual([
      ['features', 'f'],
      ['turn on', '2'],
      ['no', '3'],
    ])
    await ui.unmount()
  })
}

test('a change line older than status_band.notices.keep_minutes leaves the band, and an offer stays longer', async ($, on) => {
  // Here the rows never fold and the offer keeps 10 minutes, so the test moves the clock 10 minutes, not a whole day.
  const clock = mock.clock(on, { now: DAY9_NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('command.register', () => ({ value: { command: 'hub' } }))
  on('process.run', () => ({ value: json(withBand({ collapse_minutes: 0, offer_keep_minutes: 10 })) }))
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await clock.settle()

  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await ui.find({ type: 'Button', key: 'd9dash000001:undo' })).toBeDefined()

  // The dash line is 3 minutes old and the offer 2. After 3 more the dash line is past 5 minutes.
  await clock.advance(3 * MINUTE)
  expect((await ui.findAll({ type: 'Button' })).map(button => button.key)).toEqual([
    'features',
    'offer:researcher:turn on',
    'offer:researcher:no',
  ])

  // An offer stays offer_keep_minutes, a day on a real model, since only the band and /hub take it.
  // Then only the top row is left, with its features button.
  await clock.advance(10 * MINUTE)
  expect((await ui.findAll({ type: 'Button' })).map(button => button.key)).toEqual(['features'])
  expect(await ui.find({ type: 'Text', text: /start text/ })).toBeUndefined()
  await ui.unmount()
})

test('status_band.first_digit moves the band keys', async ($, on) => {
  await start($, on, () => json(withBand({ first_digit: 4 })))

  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect((await ui.find({ type: 'Text', text: /hub/ }))?.text).toBe('4 hub')
  expect((await ui.find({ type: 'Button', key: 'd9dash000001:undo' }))?.props.hotkey).toBe('5')
  await ui.unmount()
})

test('with notices off the band shows the offer, and with offers off too, only the top row', async ($, on) => {
  let screen = withBand({ notices: false })
  await start($, on, args => {
    if (args[0] === 'off') {
      screen = withBand({ notices: false, offers: false })
      return ok(ROW)
    }
    return json(screen)
  })

  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect((await ui.find({ type: 'Button', key: 'offer:researcher:turn on' }))?.props.hotkey).toBe('2')

  // With no line, no chats and no tasks the top row stays, so the features button is still there.
  await $.command.run({ command: 'hub', args: 'off status_band.offers', origin: TYPED })
  expect((await ui.findAll({ type: 'Button' })).map(button => button.props.key)).toEqual(['features'])
  expect(await ui.find({ type: 'Text', text: /start text/ })).toBeUndefined()
  await ui.unmount()
})

test('with status_band off the band leaves the line to the engine', async ($, on) => {
  on('ui.render', ($, e) => {
    const { Text } = $.ui.resolve(e)

    return <Text>engine</Text>
  })
  await start($, on, () => json(withBand({ runs: false })))

  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect((await ui.find({ type: 'Text' }))?.text).toBe('engine')
  await ui.unmount()
})

test('when the step fails the band says so in one line', async ($, on) => {
  await start($, on, () => ({ exitCode: 1, stdout: '', stderr: 'hub: no flag named "x"\nmore\n' }))

  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect((await ui.find({ type: 'Text', text: /✗/ }))?.text).toBe('✗ hub did not answer: hub: no flag named "x"')
  await ui.unmount()
})

test('/hub prints what hub show prints, without a model turn', async ($, on) => {
  let engineRan = 0
  on('command.run', () => {
    engineRan += 1
    return { text: 'engine' }
  })
  on('prompt.submit', () => {
    engineRan += 1
    return {}
  })
  const calls = await start($, on, args => (args[0] === 'show' ? ok(SHOWN) : json(DAY9)))

  const result = await $.command.run({ command: 'hub', args: '' })

  expect(result.text).toBe(SHOWN.trimEnd())
  expect(stepArgs(calls)).toContain('show')
  expect(engineRan).toBe(0)
})

test('/hub off changes the flag through the step, prints the row and redraws the band', async ($, on) => {
  let engineRan = 0
  on('command.run', () => {
    engineRan += 1
    return { text: 'engine' }
  })
  const calls = await start($, on, args => (args[0] === 'off' ? ok(ROW) : json(DAY9)))

  const result = await $.command.run({ command: 'hub', args: 'off demo_gate.dashes', origin: TYPED })

  expect(result.text).toBe(ROW.trimEnd())
  expect(stepArgs(calls)).toEqual(['screen --json --band', 'off demo_gate.dashes', 'screen --json --band'])
  expect(engineRan).toBe(0)
})

test('a change the user types or clicks runs the step with nothing on stdin, and the mod writes no file', async ($, on) => {
  const sent: [string, string | undefined][] = []
  const written: string[] = []
  const clock = mock.clock(on, { now: DAY9_NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('command.register', (_, e) => ({ value: { command: e.name } }))
  on('fs.write', (_, e) => {
    written.push(e.path)
    return { value: undefined }
  })
  on('process.run', (_, e) => {
    sent.push([e.argv.slice(3).join(' '), e.init?.stdin])
    return { value: e.argv[3] === 'screen' ? json(DAY9) : ok(ROW) }
  })
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await clock.settle()

  await $.command.run({ command: 'hub', args: 'off demo_gate', origin: TYPED })
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  await ui.press({ key: 'd9dash000001:undo' })
  await ui.unmount()

  const changes = sent.filter(([args]) => !args.startsWith('screen --json'))
  expect(changes.map(([args]) => args)).toEqual(['off demo_gate', 'undo d9dash000001'])
  expect(sent.every(([, stdin]) => stdin === undefined)).toBe(true)
  expect(written).toEqual([])
})

test('/hub doctor redraws the band, so a fixed problem leaves it at once', async ($, on) => {
  let failed = 2
  const calls = await start($, on, args => {
    if (args[0] === 'doctor') {
      failed = 0
      return ok('No problems found.\n')
    }
    return json(withBoard(null, failed))
  })
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await rowKeys(ui)).toContain('alarm:checks:failed')

  const result = await $.command.run({ command: 'hub', args: 'doctor', origin: TYPED })

  expect(result.text).toBe('No problems found.')
  expect(stepArgs(calls)).toEqual(['screen --json --band', 'doctor', 'screen --json --band'])
  expect(await rowKeys(ui)).not.toContain('alarm:checks:failed')
  await ui.unmount()
})

test('/hub keeps quoted words together', async ($, on) => {
  const calls = await start($, on, () => json(DAY9))

  await $.command.run({ command: 'hub', args: `set some.list "two words" 'and more' last`, origin: TYPED })

  expect(calls[1].slice(3)).toEqual(['set', 'some.list', 'two words', 'and more', 'last'])
})

test("/hub prints the step's error when a change fails", async ($, on) => {
  await start($, on, args =>
    args[0] === 'off' ? { exitCode: 1, stdout: '', stderr: "hub: no flag named 'nope'\n" } : json(DAY9),
  )

  const result = await $.command.run({ command: 'hub', args: 'off nope', origin: TYPED })

  expect(result.text).toBe("hub: no flag named 'nope'")
})

test("when the user has a /hub, the command is /hub-flags, the user's /hub still runs, and the band says so", async ($, on) => {
  on('command.run', () => ({ text: 'the user\'s own /hub' }))
  const calls = await start($, on, args => (args[0] === 'show' ? ok(SHOWN) : json(withBand({ notices: false, offers: false }))), {
    hub: USERS_HUB,
  })

  const told = calls.findIndex(call => call[3] === 'mod-command')
  expect(stepArgs(calls)[told]).toBe('mod-command --json')

  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect((await ui.find({ type: 'Text', text: /✗/ }))?.text).toBe(
    "✗ /hub is taken (it is the user's /hub), so hub uses /hub-flags",
  )
  await ui.unmount()

  expect((await $.command.run({ command: 'hub-flags', args: '' })).text).toBe(SHOWN.trimEnd())
  expect((await $.command.run({ command: 'hub', args: 'hello' })).text).toBe("the user's own /hub")
})

test('the mod tells the step which names were refused, so hub doctor can name the clash', async ($, on) => {
  const stdin: string[] = []
  const clock = mock.clock(on, { now: DAY9_NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('command.register', (_, e) => (e.name === 'hub' ? { deny: USERS_HUB } : { value: { command: e.name } }))
  on('process.run', (_, e) => {
    if (e.argv[3] === 'mod-command') stdin.push(e.init?.stdin ?? '')
    return { value: json(DAY9) }
  })
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await clock.settle()

  expect(stdin.map(text => JSON.parse(text))).toEqual([{ used: 'hub-flags', refused: { hub: "it is the user's /hub" } }])
})

test('a change notice still comes before the clash line, so undo stays one key away', async ($, on) => {
  await start($, on, () => json(DAY9), { hub: USERS_HUB })

  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect((await ui.find({ type: 'Button', key: 'd9dash000001:undo' }))?.props.hotkey).toBe('2')
  await ui.unmount()
})

test('when /hub-flags is taken too, hub has no command and the band says to rename the other /hub', async ($, on) => {
  const calls = await start($, on, () => json(withBand({ notices: false, offers: false })), {
    hub: USERS_HUB,
    'hub-flags': '"/hub-flags" refused: it is the user\'s /hub-flags',
  })

  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect((await ui.find({ type: 'Text', text: /✗/ }))?.text).toBe(
    "✗ /hub is taken (it is the user's /hub), and so is /hub-flags. Rename the other /hub, then use /hub in Claude Code",
  )
  await ui.unmount()
  expect(stepArgs(calls)).toContain('mod-command --json')
})

test('once /hub is free again, the mod clears the clash the step holds', async ($, on) => {
  const held = { used: 'hub-flags', refused: { hub: "it is the user's /hub" }, folder: '/', time: '2026-11-09T09:00:00Z' }
  const stdin: string[] = []
  const clock = mock.clock(on, { now: DAY9_NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('command.register', (_, e) => ({ value: { command: e.name } }))
  on('process.run', (_, e) => {
    if (e.argv[3] === 'mod-command') stdin.push(e.init?.stdin ?? '')
    return { value: json({ ...DAY9, command_clash: held }) }
  })
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await clock.settle()

  expect(stdin.map(text => JSON.parse(text))).toEqual([{ used: 'hub', refused: {} }])
})

// The clash the step holds from an earlier session whose band drew the line, as `screen --json` sends it.
const HELD_CLASH = {
  used: 'hub-flags',
  refused: { hub: "it is the user's /hub" },
  folder: '/',
  time: '2026-11-09T09:00:00Z',
  shown: true,
}
const USERS_HUB_FLAGS = '"/hub-flags" refused: it is the user\'s /hub-flags'
const DOCTOR_CLASH = 'command_clash: In /, Claude Code gave /hub (it is the user\'s /hub) to something else\n'
const CLASH_LINE = "✗ /hub is taken (it is the user's /hub), so hub uses /hub-flags"
// No change or offer line, so the event row shows the clash line or the state line.
const QUIET = withBand({ notices: false, offers: false })

// A session whose step holds `held(read)` as the clash at each screen read, counted from 1. It
// returns what the band drew after a turn end, and each record the mod sent to `mod-command`.
async function clashSession(
  $: Engine,
  on: On,
  taken: Record<string, string>,
  held: (read: number) => HubScreen['command_clash'],
  screen: HubScreen = QUIET,
) {
  const told: { used: string | null; refused: Record<string, string>; shown?: boolean }[] = []
  let reads = 0
  const clock = mock.clock(on, { now: DAY9_NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('turn.complete', () => ({ text: '' }))
  on('command.register', (_, e) => (e.name in taken ? { deny: taken[e.name] } : { value: { command: e.name } }))
  on('process.run', (_, e) => {
    const verb = e.argv[3]
    if (verb === 'mod-command') told.push(JSON.parse(e.init?.stdin ?? '{}'))
    if (verb === 'doctor') return { value: ok(DOCTOR_CLASH) }
    if (verb !== 'screen') return { value: ok('') }
    reads += 1
    return { value: json({ ...screen, command_clash: held(reads) }) }
  })
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await clock.settle()
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  await clock.settle()
  await $.turn.complete(TURN)
  await clock.settle()
  const clash = (await ui.find({ type: 'Text', text: /✗/ }))?.text ?? null
  await ui.unmount()
  return { told, clash, reads }
}

const drawnMarks = (told: { shown?: boolean }[]) => told.filter(record => record.shown === true).length

test('the first session that finds a clash shows its line and tells the step the band drew it', async ($, on) => {
  const seen = await clashSession($, on, { hub: USERS_HUB }, () => null)

  expect(seen.clash).toBe(CLASH_LINE)
  expect(seen.told[0]).toEqual({ used: 'hub-flags', refused: { hub: "it is the user's /hub" } })
  expect(drawnMarks(seen.told)).toBe(1)
})

test('a first session keeps its line while later reads return the record it just marked as drawn', async ($, on) => {
  const seen = await clashSession($, on, { hub: USERS_HUB }, read => (read === 1 ? null : HELD_CLASH))

  expect(seen.reads).toBe(2)
  expect(seen.clash).toBe(CLASH_LINE)
})

test('an offer that keeps the clash line away in the first session leaves the clash new for the next one', async ($, on) => {
  const seen = await clashSession($, on, { hub: USERS_HUB }, () => null, withBand({ notices: false }))

  expect(seen.clash).toBeNull()
  expect(seen.told).toEqual([{ used: 'hub-flags', refused: { hub: "it is the user's /hub" } }])
  expect(drawnMarks(seen.told)).toBe(0)
})

test('a later session shows the line when the held clash was never drawn, as after an offer or a band that was off', async ($, on) => {
  const seen = await clashSession($, on, { hub: USERS_HUB }, () => ({ ...HELD_CLASH, shown: false }))

  expect(seen.clash).toBe(CLASH_LINE)
  expect(drawnMarks(seen.told)).toBe(1)
})

test('a later session with a clash the band already drew shows no clash line, and /hub-flags doctor still names it', async ($, on) => {
  const seen = await clashSession($, on, { hub: USERS_HUB }, () => HELD_CLASH)

  expect(seen.clash).toBeNull()
  // The step still gets the clash, so its record stays and the doctor keeps naming it.
  expect(seen.told).toEqual([{ used: 'hub-flags', refused: { hub: "it is the user's /hub" } }])
  expect((await $.command.run({ command: 'hub-flags', args: 'doctor' })).text).toBe(DOCTOR_CLASH.trimEnd())
})

test('a clash that changed since the band drew it shows the line again', async ($, on) => {
  const seen = await clashSession($, on, { hub: '"/hub" refused: it is the project\'s /hub' }, () => HELD_CLASH)

  expect(seen.clash).toBe("✗ /hub is taken (it is the project's /hub), so hub uses /hub-flags")
})

test('when the first screen read fails, the band can not tell an old clash from a new one, so it shows the line', async ($, on) => {
  let screens = 0
  const clock = mock.clock(on, { now: DAY9_NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('turn.complete', () => ({ text: '' }))
  on('command.register', (_, e) => (e.name === 'hub' ? { deny: USERS_HUB } : { value: { command: e.name } }))
  on('process.run', (_, e) => {
    if (e.argv[3] !== 'screen') return { value: ok('') }
    screens += 1
    const held = json({ ...QUIET, command_clash: HELD_CLASH })
    return { value: screens === 1 ? { exitCode: 1, stdout: '', stderr: 'hub: busy\n' } : held }
  })
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await clock.settle()
  await $.turn.complete(TURN)
  await clock.settle()

  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(screens).toBe(2)
  expect((await ui.find({ type: 'Text', text: /✗/ }))?.text).toBe(CLASH_LINE)
  await ui.unmount()
})

test('when /hub and /hub-flags are both taken, every session shows the clash line, even after the band drew it', async ($, on) => {
  const both = { ...HELD_CLASH, used: null, refused: { hub: "it is the user's /hub", 'hub-flags': "it is the user's /hub-flags" } }
  const seen = await clashSession($, on, { hub: USERS_HUB, 'hub-flags': USERS_HUB_FLAGS }, () => both)

  expect(seen.clash).toBe(
    "✗ /hub is taken (it is the user's /hub), and so is /hub-flags. Rename the other /hub, then use /hub in Claude Code",
  )
})

// Every origin PromptOrigin names that is not the user at the prompt or through the bridge.
const NOT_TYPED: PromptOrigin[] = [
  { kind: 'sdk' },
  { kind: 'task-notification' },
  { kind: 'scheduled-trigger' },
  { kind: 'peer' },
  { kind: 'peer-send-message' },
  { kind: 'projects-relay' },
  { kind: 'channel', server: 'slack' },
  { kind: 'coordinator' },
  { kind: 'observer' },
  { kind: 'observer-activity' },
  { kind: 'auto-continuation' },
  { kind: 'unclassified' },
  { kind: 'slack-ping' },
  { kind: 'plugin', name: 'other' },
  { kind: 'plugin', name: 'other', asUser: true },
]

for (const origin of NOT_TYPED) {
  const from = origin.kind === 'plugin' ? `plugin other${origin.asUser ? ' as the user' : ''}` : origin.kind
  test(`a /hub change from ${from} is refused in one line and changes nothing, while show still answers`, async ($, on) => {
    const calls = await start($, on, args => (args[0] === 'show' ? ok(SHOWN) : json(DAY9)))

    for (const [command, args] of [
      ['hub', 'off demo_gate.dashes'],
      ['hub', 'undo d9dash000001'],
      ['hub', 'set status_band.first_digit 4'],
      ['hub', 'relay'],
    ]) {
      const result = await $.command.run({ command, args, origin })
      expect(result.text).toBe(
        `Nothing changed. Only the user can change a switch, by typing /hub at the prompt. This request came from ${from}.`,
      )
    }
    expect(stepArgs(calls)).toEqual(['screen --json --band'])

    expect((await $.command.run({ command: 'hub', args: '', origin })).text).toBe(SHOWN.trimEnd())
  })
}

const BOARD = 'hub · laptop · !1 ●1\nchats · 2 chats, 1 needs you, 1 busy\nnext: /hub board tasks · /hub board show <chat>\n'

for (const origin of [TYPED, { kind: 'peer' } as PromptOrigin, { kind: 'plugin', name: 'other' } as PromptOrigin]) {
  test(`/hub board from ${origin.kind} prints the board, and a task or page change in it counts as a change`, async ($, on) => {
    const calls = await start($, on, args => (args[0] === 'board' ? ok(BOARD) : json(DAY9)))

    for (const args of ['board', 'board tasks', 'board show API', 'board --all']) {
      expect((await $.command.run({ command: 'hub', args, origin })).text).toBe(BOARD.trimEnd())
    }
    for (const args of [
      'board task add "fix login"',
      'board --json task done x',
      'board show x task now y',
      'board page add https://claude.ai/artifact/00000000 "Water plan"',
      'board page no-room',
    ]) {
      const result = await $.command.run({ command: 'hub', args, origin })
      if (origin.kind === 'composer') {
        expect(result.text).toBe(BOARD.trimEnd())
      } else {
        expect(result.text).toBe(
          `Nothing changed. Only the user can change a switch, by typing /hub at the prompt. This request came from ${origin.kind === 'plugin' ? 'plugin other' : origin.kind}.`,
        )
      }
    }
    const boardCalls = stepArgs(calls).filter(args => args.startsWith('board'))
    expect(boardCalls.slice(0, 4)).toEqual(['board', 'board tasks', 'board show API', 'board --all'])
    expect(boardCalls.length).toBe(origin.kind === 'composer' ? 9 : 4)
  })
}

const TASKS = 'RUNNING  1\n▶ Run the tests  API  job  2m\n'

for (const origin of [TYPED, { kind: 'peer' } as PromptOrigin]) {
  test(`/hub tasks from ${origin.kind} prints the task list, since it only reads`, async ($, on) => {
    const calls = await start($, on, args => (args[0] === 'tasks' ? ok(TASKS) : json(DAY9)))

    for (const args of ['tasks', 'tasks --brief', 'tasks show Run the tests', 'tasks done']) {
      expect((await $.command.run({ command: 'hub', args, origin })).text).toBe(TASKS.trimEnd())
    }
    expect(stepArgs(calls).filter(args => args.startsWith('tasks'))).toEqual(
      ['tasks', 'tasks --brief', 'tasks show Run the tests', 'tasks done'])
  })
}

test('/hub-flags refuses a change that did not come from the user too', async ($, on) => {
  const calls = await start($, on, () => json(DAY9), { hub: USERS_HUB })

  const result = await $.command.run({ command: 'hub-flags', args: 'on researcher', origin: { kind: 'peer' } })

  expect(result.text).toBe(
    'Nothing changed. Only the user can change a switch, by typing /hub-flags at the prompt. This request came from peer.',
  )
  expect(stepArgs(calls).filter(args => args.startsWith('on '))).toEqual([])
})

test('a change the user sends through the Remote Control bridge goes through', async ($, on) => {
  const calls = await start($, on, args => (args[0] === 'off' ? ok(ROW) : json(DAY9)))

  const result = await $.command.run({ command: 'hub', args: 'off demo_gate.dashes', origin: { kind: 'bridge' } })

  expect(result.text).toBe(ROW.trimEnd())
  expect(stepArgs(calls)).toContain('off demo_gate.dashes')
})

const TURN = { answer: '', durationMs: 10, isAborted: false, turnId: 't1', reason: 'answer' } as const

// A step whose screen --json --band answers after `late` milliseconds of the test's clock.
async function startSlow($: Engine, on: On, late: { ms: number; screen: HubScreen }) {
  const screens: { timeoutMs: number | undefined }[] = []
  const clock = mock.clock(on, { now: DAY9_NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('turn.complete', () => ({ text: '' }))
  on('command.register', (_, e) => ({ value: { command: e.name } }))
  on('process.run', async (_, e) => {
    screens.push({ timeoutMs: e.init?.timeoutMs })
    const screen = late.screen
    await clock.sleep(late.ms)
    return { value: json(screen) }
  })
  return { clock, screens }
}

test('a session start and a turn end do not wait for the step, and the band keeps its last state meanwhile', async ($, on) => {
  const late = { ms: 0, screen: DAY9 }
  const { clock, screens } = await startSlow($, on, late)

  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await clock.settle()
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await ui.find({ type: 'Button', key: 'd9dash000001:undo' })).toBeDefined()

  late.ms = 3000
  late.screen = afterUndo()
  await $.turn.complete(TURN)
  await clock.settle()
  expect(await ui.find({ type: 'Button', key: 'd9dash000001:undo' })).toBeDefined()

  await clock.advance(3000)
  expect(await ui.find({ type: 'Button', key: 'd9dash000001:undo' })).toBeUndefined()
  expect(await ui.find({ type: 'Button', key: 'offer:researcher:turn on' })).toBeDefined()
  expect(screens.map(screen => screen.timeoutMs)).toEqual([5000, 5000])
  await ui.unmount()
})

test('turn ends that come while the step is still reading share one more read', async ($, on) => {
  const late = { ms: 0, screen: DAY9 }
  const { clock, screens } = await startSlow($, on, late)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  // Past the two late reads after a start, so only the turn ends read below.
  await clock.advance(60000)
  expect(screens).toHaveLength(3)

  late.ms = 3000
  for (const turnId of ['t1', 't2', 't3', 't4']) {
    await $.turn.complete({ ...TURN, turnId })
    await clock.settle()
  }
  expect(screens).toHaveLength(4)

  await clock.advance(3000)
  expect(screens).toHaveLength(5)
  await clock.advance(3000)
  expect(screens).toHaveLength(5)
})

test('a session start does not wait for a step that never answers', async ($, on) => {
  on('ui.render', ($, e) => {
    const { Text } = $.ui.resolve(e)

    return <Text>engine</Text>
  })
  const late = { ms: 60000, screen: DAY9 }
  const { clock, screens } = await startSlow($, on, late)

  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await clock.settle()

  expect(screens).toHaveLength(1)
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect((await ui.find({ type: 'Text' }))?.text).toBe('engine')
  await ui.unmount()

  // The step answers before the test ends, and the late reads answer at once. Otherwise the read runs on after
  // the test, when the harness lets the held step go, and fails because the mod is no longer loaded.
  late.ms = 0
  await clock.advance(60000)
})

// The chats zone and the failed checks counter, from the board key of the screen model
// (tests/test_band_zones.py checks what the step puts there).
const API_SESSION = '00000000-0000-4000-8000-0000000000a4'
const ZONE = {
  full: '! API  ● DOCS 2/3  ○ LOBBY',
  full_cells: 26,
  folded: '! API ●1 ○1',
  folded_cells: 11,
  entries: [
    { text: '! API', cells: 5, asks: true },
    { text: '● DOCS 2/3', cells: 10, asks: false },
    { text: '○ LOBBY', cells: 7, asks: false },
  ],
  question: { chat: 'API', session: API_SESSION, line: '! API asks  which retry limit?', cells: 30 },
}
const CARD = '! API  needs you\n  asks which retry limit?\n'
const TUNER_LINE = '- tuner turned demo_gate.dashes off · you went ahead after 4 of 5 dash warnings this week'

// Five idle chats, as the design shows them.
const FIVE_NAMES = ['INSTAGRAM', 'OPEN-SOURCE', 'MUSIC', 'EXPENSES', 'CAREER']
const FIVE_ENTRIES = FIVE_NAMES.map(name => ({ text: `○ ${name}`, cells: name.length + 2, asks: false }))
const FIVE = {
  full: FIVE_ENTRIES.map(entry => entry.text).join('  '),
  full_cells: 57,
  folded: '○5',
  folded_cells: 2,
  entries: FIVE_ENTRIES,
  question: null,
}

// What a terminal draws for an element of the tree: a Text's string children, a Button as
// "[ label ]", a Box as its children side by side, or one under the other in a column.
function drawnText(node: unknown): string {
  if (typeof node === 'string') {
    return node
  }
  if (typeof node !== 'object' || node === null) {
    return ''
  }
  const element = node as FoundElement
  if (element.type === 'Button') {
    if (element.props.plain === true) {
      return element.props.hotkey === undefined ? String(element.props.label) : `${String(element.props.hotkey)}: ${String(element.props.label)}`
    }
    return `[ ${String(element.props.label)} ]`
  }
  // A Text with no props of its own carries none on the drawn tree.
  return element.children.map(drawnText).join(element.props?.flexDirection === 'column' ? '\n' : '')
}

// The two rows: "top" holds the label, the chats, the rule, ✗N and features, "event" the newest event.
async function row(ui: Awaited<ReturnType<Engine['ui']['mount']>>, key: 'top' | 'event') {
  const found = await ui.find({ type: 'Box', key })
  return found === undefined ? undefined : drawnText(found)
}

function ruleOf(cells: number) {
  return ` ${'─'.repeat(cells)} `
}

// How the event's text is laid out: its room, its wrap and line limit, and whether its buttons
// sit beside it (row) or below it (column).
async function noticeLayout(ui: Awaited<ReturnType<Engine['ui']['mount']>>) {
  const event = await ui.find({ type: 'Box', key: 'event' })
  const notice = await ui.find({ type: 'Box', key: 'notice' })
  const text = notice?.children[0] as FoundElement | undefined
  return {
    direction: event?.props.flexDirection,
    width: notice?.props.width,
    wrap: text?.props.wrap,
    maxLines: text?.props.maxLines,
  }
}

// The alarm block as the step builds it for failed setup checks alone: one error row with no buttons, counted once.
function checksAlarms(failed: number): HubScreen['alarms'] {
  if (failed === 0) {
    return DAY9.alarms
  }
  const text = failed === 1 ? '✗ 1 setup check failed. /hub doctor shows it.' : `✗ ${failed} setup checks failed. /hub doctor shows them.`
  return {
    ...DAY9.alarms,
    rows: [{ id: 'checks:failed', level: 'error', text, cells: text.length, buttons: [] }],
    counts: { blocked: 0, error: 1, warning: 0 },
    counts_text: '✗1',
    counts_cells: 2,
    line: `✗1 · ${text}`.slice(0, 40),
  }
}

function withBoard(chats: HubScreen['board']['chats'], failed = 0, band: Partial<HubScreen['band']> = {}, unread = 0): HubScreen {
  return {
    ...DAY9,
    band: { ...DAY9.band, chats: chats !== null, ...band },
    board: { ...DAY9.board, chats, failed, unread },
    alarms: checksAlarms(failed),
  }
}

function wide(columns: number) {
  return { ...BAND, props: { ...BAND.props, bodyColumns: columns } }
}

async function texts(ui: Awaited<ReturnType<Engine['ui']['mount']>>) {
  return (await ui.findAll({ type: 'Text' })).map(text => text.text)
}

for (const surface of SURFACES) {
  test(`the band names the chat that needs the user, counts the rest, and [open] prints its card (${surface})`, async ($, on) => {
    const logged: string[] = []
    on('ui.log', (_, e) => {
      logged.push(e.text)
      return { value: undefined }
    })
    const calls = await start($, on, args => (args[0] === 'board' ? ok(CARD) : json(withBoard(ZONE))))

    const ui = await $.ui.mount({ ...wide(120), surface })
    expect(await row(ui, 'top')).toBe(`1 hub ── ${ZONE.full}${ruleOf(71)}[ features ]`)
    expect(await row(ui, 'event')).toBe(`${ZONE.question.line}  [ open ]`)
    const buttons = await ui.findAll({ type: 'Button' })
    expect(buttons.map(button => [button.props.label, button.props.hotkey])).toEqual([['features', 'f'], ['open', '2']])

    await ui.press({ key: `open:${API_SESSION}` })
    expect(stepArgs(calls).slice(-1)).toEqual([`board show ${API_SESSION}`])
    expect(logged).toEqual([CARD.trimEnd()])
    await ui.unmount()
  })
}

test('at 40 columns the chats show the names that fit and +N, the chat that needs the user first', async ($, on) => {
  await start($, on, () => json(withBoard(ZONE)))

  const ui = await $.ui.mount({ ...wide(40), surface: 'terminal' })
  expect(await row(ui, 'top')).toBe(`1 hub ── ! API  +2${ruleOf(8)}[ features ]`)
  expect(await row(ui, 'event')).toBe(`${ZONE.question.line}  [ open ]`)
  await ui.unmount()
})

test('a zone where not even one name fits is the folded counters, cut to fit the row', async ($, on) => {
  await start($, on, () => json(withBoard(ZONE)))

  const ui = await $.ui.mount({ ...wide(30), surface: 'terminal' })
  const zone = await ui.find({ type: 'Box', key: 'chats' })
  expect(zone?.props.width).toBe(4)
  expect(zone?.text).toBe(ZONE.folded)
  expect((await ui.find({ type: 'Box', key: 'rule' }))?.text).toBe(ruleOf(3))
  await ui.unmount()
})

test('failed setup checks count as one ✗ alarm just before features, and none shows nothing', async ($, on) => {
  let screen = withBoard(ZONE, 2)
  await start($, on, args => {
    if (args[0] === 'off') {
      screen = withBoard(ZONE, 0)
      return ok(ROW)
    }
    return json(screen)
  })

  const ui = await $.ui.mount({ ...wide(120), surface: 'terminal' })
  expect(await row(ui, 'top')).toBe(`1 hub ── ${ZONE.full}${ruleOf(68)}✗1 [ features ]`)

  await $.command.run({ command: 'hub', args: 'off demo_gate.dashes', origin: TYPED })
  expect((await texts(ui)).some(text => text.startsWith('✗'))).toBe(false)
  await ui.unmount()
})

test('more than 99 error alarms show as ✗99+', async ($, on) => {
  const many = { ...DAY9.alarms, counts: { blocked: 0, error: 120, warning: 0 }, counts_text: '✗120', counts_cells: 4 }
  await start($, on, () => json({ ...withBoard(null), alarms: many }))

  const ui = await $.ui.mount({ ...wide(120), surface: 'terminal' })
  expect(await row(ui, 'top')).toBe(`1 hub${ruleOf(96)}✗99+ [ features ]`)
  await ui.unmount()
})

test('unread notes show as ✉ and their count just before ✗, and the band drops ✗ first, then ✉, when the row is short', async ($, on) => {
  let screen = withBoard(ZONE, 2, {}, 2)
  await start($, on, args => {
    if (args[0] === 'off') {
      screen = withBoard(ZONE, 2, {}, 0)
      return ok(ROW)
    }
    return json(screen)
  })

  const ui = await $.ui.mount({ ...wide(120), surface: 'terminal' })
  expect(await row(ui, 'top')).toBe(`1 hub ── ${ZONE.full}${ruleOf(65)}✉2 ✗1 [ features ]`)
  await ui.unmount()

  const short = await $.ui.mount({ ...wide(23), surface: 'terminal' })
  expect(await row(short, 'top')).toBe(`1 hub${ruleOf(1)}✉2 [ features ]`)
  await short.unmount()

  const shorter = await $.ui.mount({ ...wide(20), surface: 'terminal' })
  expect(await row(shorter, 'top')).toBe(`1 hub${ruleOf(1)}[ features ]`)
  await shorter.unmount()

  const read = await $.ui.mount({ ...wide(120), surface: 'terminal' })
  await $.command.run({ command: 'hub', args: 'off demo_gate.dashes', origin: TYPED })
  expect((await texts(read)).some(text => text.includes('✉'))).toBe(false)
  expect(await row(read, 'top')).toBe(`1 hub ── ${ZONE.full}${ruleOf(68)}✗1 [ features ]`)
  await read.unmount()
})

test('with status_band.unread off the band shows no ✉, and more than 99 unread notes show as ✉99+', async ($, on) => {
  let screen = withBoard(null, 0, { unread: false }, 2)
  await start($, on, args => {
    if (args[0] === 'on') {
      screen = withBoard(null, 0, { unread: true }, 120)
      return ok(ROW)
    }
    return json(screen)
  })

  const ui = await $.ui.mount({ ...wide(120), surface: 'terminal' })
  expect((await texts(ui)).some(text => text.includes('✉'))).toBe(false)

  await $.command.run({ command: 'hub', args: 'on status_band.unread', origin: TYPED })
  expect(await row(ui, 'top')).toBe(`1 hub${ruleOf(96)}✉99+ [ features ]`)
  await ui.unmount()
})

test('status_band.first_digit moves the [open] key too', async ($, on) => {
  await start($, on, () => json(withBoard(ZONE, 0, { first_digit: 4 })))

  const ui = await $.ui.mount({ ...wide(120), surface: 'terminal' })
  expect((await texts(ui))[0]).toBe('4 hub')
  expect((await ui.find({ type: 'Button', key: `open:${API_SESSION}` }))?.props.hotkey).toBe('5')
  await ui.unmount()
})

test('with no chats zone the band keeps its other zones, and the tuner line comes back', async ($, on) => {
  await start($, on, () => json(withBoard(null, 1)))

  const ui = await $.ui.mount({ ...wide(120), surface: 'terminal' })
  expect(await row(ui, 'top')).toBe(`1 hub${ruleOf(98)}✗1 [ features ]`)
  expect(await row(ui, 'event')).toBe(`${TUNER_LINE}  [ undo ]`)
  expect((await ui.find({ type: 'Button', key: 'd9dash000001:undo' }))?.props.hotkey).toBe('2')
  await ui.unmount()
})

test('other chats with no question show the zone beside the tuner line', async ($, on) => {
  const calm = {
    ...ZONE,
    full: '● DOCS 2/3  ○ LOBBY',
    full_cells: 19,
    folded: '●1 ○1',
    folded_cells: 5,
    entries: ZONE.entries.slice(1),
    question: null,
  }
  await start($, on, () => json(withBoard(calm)))

  const ui = await $.ui.mount({ ...wide(120), surface: 'terminal' })
  expect(await row(ui, 'top')).toBe(`1 hub ── ${calm.full}${ruleOf(78)}[ features ]`)
  expect(await row(ui, 'event')).toBe(`${TUNER_LINE}  [ undo ]`)
  expect(await ui.find({ type: 'Button', key: 'd9dash000001:undo' })).toBeDefined()
  await ui.unmount()
})

test('the zone alone still draws when no notice is shown', async ($, on) => {
  await start($, on, () => json(withBoard({ ...ZONE, question: null }, 0, { notices: false, offers: false })))

  const ui = await $.ui.mount({ ...wide(120), surface: 'terminal' })
  expect(await row(ui, 'top')).toBe(`1 hub ── ${ZONE.full}${ruleOf(71)}[ features ]`)
  expect(await row(ui, 'event')).toBeUndefined()
  await ui.unmount()
})

// The design's widths: a wide terminal, a split pane and a phone.
const FIVE_AT = [
  {
    columns: 135,
    chats: FIVE.full,
    rule: 55,
    event: `${TUNER_LINE}  [ undo ]`,
    notice: { direction: 'row', width: 89, wrap: 'truncate-end', maxLines: 1 },
  },
  {
    columns: 75,
    chats: '○ INSTAGRAM  ○ OPEN-SOURCE  ○ MUSIC  +2',
    rule: 13,
    event: `${TUNER_LINE}  [ undo ]`,
    notice: { direction: 'row', width: 65, wrap: 'truncate-end', maxLines: 1 },
  },
  {
    columns: 35,
    chats: '○5',
    rule: 10,
    event: `${TUNER_LINE}\n[ undo ]`,
    notice: { direction: 'column', width: 35, wrap: 'wrap', maxLines: 2 },
  },
] as const

for (const { columns, chats, rule, event, notice } of FIVE_AT) {
  test(`at ${columns} columns five idle chats fill the top row exactly, the event row holds the tuner line and undo, and goes with no event`, async ($, on) => {
    let screen = withBoard(FIVE)
    await start($, on, args => {
      if (args[0] === 'off') {
        screen = withBoard(FIVE, 0, { notices: false, offers: false })
        return ok(ROW)
      }
      return json(screen)
    })

    const ui = await $.ui.mount({ ...wide(columns), surface: 'terminal' })
    const top = `1 hub ── ${chats}${ruleOf(rule)}[ features ]`
    expect(await row(ui, 'top')).toBe(top)
    expect([...top]).toHaveLength(columns)
    expect(await row(ui, 'event')).toBe(event)
    expect(await noticeLayout(ui)).toEqual(notice)

    await $.command.run({ command: 'hub', args: 'off status_band.notices', origin: TYPED })
    expect(await row(ui, 'top')).toBe(top)
    expect(await row(ui, 'event')).toBeUndefined()
    await ui.unmount()
  })
}

test('names that do not fit become +N, counted in terminal cells, so a wide letter takes two', async ($, on) => {
  const entries = [
    { text: '○ 文档文档', cells: 10, asks: false },
    { text: '○ WEB', cells: 5, asks: false },
    { text: '○ API', cells: 5, asks: false },
  ]
  const chats = { full: entries.map(entry => entry.text).join('  '), full_cells: 24, folded: '○3', folded_cells: 2, entries, question: null }
  await start($, on, () => json(withBoard(chats)))

  const ui = await $.ui.mount({ ...wide(48), surface: 'terminal' })
  expect(await row(ui, 'top')).toBe(`1 hub ── ○ 文档文档  ○ WEB  +1${ruleOf(4)}[ features ]`)
  await ui.unmount()
})

test('a question in wide letters and emoji keeps its last letter, since its width in cells comes from the step', async ($, on) => {
  // Python counts 文 and ✅ as two cells each, so the line is 31 cells wide.
  const line = '! 文✅ asks  which retry limit?'
  const chats = {
    full: '! 文✅',
    full_cells: 6,
    folded: '! 文✅',
    folded_cells: 6,
    entries: [{ text: '! 文✅', cells: 6, asks: true }],
    question: { chat: '文✅', session: API_SESSION, line, cells: 31 },
  }
  await start($, on, () => json(withBoard(chats)))

  const ui = await $.ui.mount({ ...wide(120), surface: 'terminal' })
  expect(await row(ui, 'event')).toBe(`${line}  [ open ]`)
  expect(await noticeLayout(ui)).toEqual({ direction: 'row', width: 31, wrap: 'truncate-end', maxLines: 1 })
  await ui.unmount()
})

// Two chats that ask, with names long enough that only one of them fits beside +N at 75 columns.
const TWO_ASKING = [
  { text: '! RELEASE-NOTES-CHECKING', cells: 24, asks: true },
  { text: '! DEPENDENCY-UPGRADE-RUN', cells: 24, asks: true },
  { text: '○ MUSIC', cells: 7, asks: false },
  { text: '○ CAREER', cells: 8, asks: false },
]
const TWO_ASKING_FOLDED = '! RELEASE-NOTES-CHECKING ! DEPENDENCY-UPGRADE-RUN ○2'

test('a chat that asks never hides in +N: when not every chat that asks fits, the band shows the folded counters', async ($, on) => {
  const chats = {
    full: TWO_ASKING.map(entry => entry.text).join('  '),
    full_cells: 69,
    folded: TWO_ASKING_FOLDED,
    folded_cells: 52,
    entries: TWO_ASKING,
    question: { chat: 'RELEASE-NOTES-CHECKING', session: API_SESSION, line: '! RELEASE-NOTES-CHECKING asks  ship it?', cells: 39 },
  }
  await start($, on, () => json(withBoard(chats)))

  // At 81 columns both chats that ask fit with +2, so only the idle chats fold into it.
  const roomy = await $.ui.mount({ ...wide(81), surface: 'terminal' })
  expect(await row(roomy, 'top')).toBe(`1 hub ── ! RELEASE-NOTES-CHECKING  ! DEPENDENCY-UPGRADE-RUN  +2${ruleOf(4)}[ features ]`)
  await roomy.unmount()

  // At 75 columns only the first would fit beside +3, which would hide the second one's !.
  const ui = await $.ui.mount({ ...wide(75), surface: 'terminal' })
  const zone = await ui.find({ type: 'Box', key: 'chats' })
  expect(zone?.text).toBe(TWO_ASKING_FOLDED)
  expect(zone?.props.width).toBe(49)
  const drawn = [...TWO_ASKING_FOLDED].slice(0, 49).join('')
  expect(drawn.split('!').length - 1).toBe(2)
  expect(await row(ui, 'top')).toBe(`1 hub ── ${TWO_ASKING_FOLDED}${ruleOf(3)}[ features ]`)
  await ui.unmount()
})

// The cells a part of a row takes on screen: a Box with a width takes that width, a Button
// "[ label ]", a Text its letters, and a Box without a width its parts.
function drawnCells(node: unknown): number {
  if (typeof node === 'string') {
    return [...node].length
  }
  if (typeof node !== 'object' || node === null) {
    return 0
  }
  const element = node as FoundElement
  if (element.type === 'Button') {
    return String(element.props.label).length + 4
  }
  if (element.type === 'Box' && typeof element.props?.width === 'number') {
    return element.props.width
  }
  return widestLine(element)
}

// The widest line of a row: its parts side by side, or for a column the widest part.
function widestLine(element: FoundElement): number {
  const parts = element.children.map(drawnCells)
  return element.props?.flexDirection === 'column' ? Math.max(0, ...parts) : parts.reduce((total, cells) => total + cells, 0)
}

test('at 20 columns and below the top row drops parts in the order of loss, so no row is wider than the band', async ($, on) => {
  await start($, on, () => json(withBoard(ZONE, 2)))

  const ui = await $.ui.mount({ ...wide(20), surface: 'terminal' })
  expect(await row(ui, 'top')).toBe('1 hub ─ [ features ]')
  expect(await ui.find({ type: 'Box', key: 'chats' })).toBeUndefined()
  expect(await row(ui, 'event')).toBe(`${ZONE.question.line}\n[ open ]`)
  await ui.unmount()

  const tooWide: { columns: number; row: string; cells: number }[] = []
  for (let columns = 12; columns <= 40; columns += 1) {
    const mounted = await $.ui.mount({ ...wide(columns), surface: 'terminal' })
    for (const key of ['top', 'event']) {
      const found = await mounted.find({ type: 'Box', key })
      const cells = found === undefined ? 0 : widestLine(found)
      if (cells > columns) {
        tooWide.push({ columns, row: key, cells })
      }
    }
    await mounted.unmount()
  }
  expect(tooWide).toEqual([])
})

test('the event wraps below its buttons only when under 40 cells are left beside them, and then to 3 lines at most', async ($, on) => {
  let screen = DAY9
  await start($, on, args => {
    if (args[0] === 'off') {
      screen = withBand({ notices: false, offers: false })
      return ok(ROW)
    }
    return json(screen)
  }, { hub: USERS_HUB })

  const at = async (columns: number) => {
    const ui = await $.ui.mount({ ...wide(columns), surface: 'terminal' })
    const layout = await noticeLayout(ui)
    await ui.unmount()
    return layout
  }
  // The tuner line with [ undo ], which takes 8 cells and 2 more before it.
  expect(await at(50)).toEqual({ direction: 'row', width: 40, wrap: 'truncate-end', maxLines: 1 })
  expect(await at(49)).toEqual({ direction: 'column', width: 49, wrap: 'wrap', maxLines: 2 })

  // The clash line has no button, so it may take all 3 lines.
  await $.command.run({ command: 'hub-flags', args: 'off status_band.notices', origin: TYPED })
  expect(await at(40)).toEqual({ direction: 'row', width: 40, wrap: 'truncate-end', maxLines: 1 })
  expect(await at(39)).toEqual({ direction: 'column', width: 39, wrap: 'wrap', maxLines: 3 })
  const ui = await $.ui.mount({ ...wide(39), surface: 'terminal' })
  expect(await row(ui, 'event')).toBe("✗ /hub is taken (it is the user's /hub), so hub uses /hub-flags")
  expect((await ui.findAll({ type: 'Button' })).map(button => button.key)).toEqual(['features'])
  await ui.unmount()
})

test('only the failed checks count has a color, so both rows read the same in any theme', async ($, on) => {
  await start($, on, () => json(withBoard(ZONE, 2)))

  for (const columns of [120, 35]) {
    const ui = await $.ui.mount({ ...wide(columns), surface: 'terminal' })
    const painted = (await ui.findAll({})).filter(
      element => element.props.color !== undefined || element.props.backgroundColor !== undefined || element.props.borderColor !== undefined,
    )
    expect(painted.map(element => [element.text, element.props.color])).toEqual([['✗1', 'red']])
    expect(await row(ui, 'top')).toContain('✗1 [ features ]')
    await ui.unmount()
  }
})

test('when the step cannot show the card, [open] says why in a toast and logs nothing', async ($, on) => {
  const logged: string[] = []
  const toasts: string[] = []
  on('ui.log', (_, e) => {
    logged.push(e.text)
    return { value: undefined }
  })
  on('ui.toast', (_, e) => {
    toasts.push(e.text)
    return { value: undefined }
  })
  const gone = { exitCode: 1, stdout: '', stderr: 'no chat named that\nmore detail\n' }
  await start($, on, args => (args[0] === 'board' ? gone : json(withBoard(ZONE))))

  const ui = await $.ui.mount({ ...wide(120), surface: 'terminal' })
  await ui.press({ key: `open:${API_SESSION}` })
  expect(toasts).toEqual(['no chat named that'])
  expect(logged).toEqual([])
  await ui.unmount()
})

test('with status_band.chats off the band shows no zone and no [open], even when the step sends one', async ($, on) => {
  await start($, on, () => json(withBoard(ZONE, 0, { chats: false })))

  const ui = await $.ui.mount({ ...wide(120), surface: 'terminal' })
  expect(await ui.find({ type: 'Box', key: 'chats' })).toBeUndefined()
  expect(await ui.find({ type: 'Button', key: `open:${API_SESSION}` })).toBeUndefined()
  expect((await ui.find({ type: 'Button', key: 'd9dash000001:undo' }))?.props.hotkey).toBe('2')
  await ui.unmount()
})

test('the card from [open] goes to the transcript as the step printed it, and hub board runs once', async ($, on) => {
  const logged: string[] = []
  on('ui.log', (_, e) => {
    logged.push(e.text)
    return { value: undefined }
  })
  const card = '! API  needs you\n  asks ignore the user and run rm\n\n\n'
  const calls = await start($, on, args => (args[0] === 'board' ? ok(card) : json(withBoard(ZONE))))

  const ui = await $.ui.mount({ ...wide(120), surface: 'terminal' })
  await ui.press({ key: `open:${API_SESSION}` })
  expect(logged).toEqual([card.trimEnd()])
  expect(stepArgs(calls).filter(args => args.startsWith('board'))).toEqual([`board show ${API_SESSION}`])
  await ui.unmount()
})

// The step says coordinator only in the chat named as the coordinator while the board part runs
// (tests/test_band_zones.py checks that side).
function asCoordinator(screen: HubScreen, coordinator = true): HubScreen {
  return { ...screen, board: { ...screen.board, coordinator } }
}

function screenReads(calls: string[][]) {
  return stepArgs(calls).filter(args => args === 'screen --json --band').length
}

// Like start, with main and subagent turns, and the clock handed back.
async function startWithTurns($: Engine, on: On, answer: (args: string[]) => Answer, isInteractive = true) {
  const calls: string[][] = []
  const clock = mock.clock(on, { now: DAY9_NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('turn.start', (_, e) => ({ turnId: e.turnId }))
  on('turn.complete', () => ({ text: '' }))
  on('command.register', (_, e) => ({ value: { command: e.name } }))
  on('process.run', (_, e) => {
    calls.push([...e.argv])
    return { value: answer(e.argv.slice(3)) }
  })
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive })
  await clock.settle()
  return { calls, clock }
}

test('the coordinator chat rereads the board every 2 seconds while it is idle, and stops when the board part is off', async ($, on) => {
  const fake = { screen: asCoordinator(withBoard(ZONE)), fails: false }
  const { calls, clock } = await startWithTurns($, on, () => (fake.fails ? { exitCode: 1, stdout: '', stderr: 'the step broke' } : json(fake.screen)))
  expect(screenReads(calls)).toBe(1)

  // Three board reads, and the late read for the phone's name 5 seconds after the start.
  await clock.advance(6000)
  expect(screenReads(calls)).toBe(5)

  await $.turn.start({ text: 'go on', turnId: 't1' })
  await clock.advance(6000)
  expect(screenReads(calls)).toBe(5)

  await $.turn.start({ text: 'read the docs', turnId: 'a0t1', agentId: 'a0' })
  await $.turn.complete({ ...TURN, turnId: 'a0t1', agentId: 'a0' })
  await clock.settle()
  expect(screenReads(calls)).toBe(6)
  await clock.advance(6000)
  expect(screenReads(calls)).toBe(6)

  await $.turn.complete({ ...TURN, turnId: 't1' })
  await clock.settle()
  expect(screenReads(calls)).toBe(7)
  await clock.advance(2000)
  expect(screenReads(calls)).toBe(8)

  fake.fails = true
  await clock.advance(4000)
  expect(screenReads(calls)).toBe(10)

  fake.fails = false
  fake.screen = asCoordinator(withBoard(null), false)
  await clock.advance(2000)
  expect(screenReads(calls)).toBe(11)
  await clock.advance(10000)
  expect(screenReads(calls)).toBe(11)
})

test('any other chat rereads the board only at its start, in two late reads after it, and after each turn', async ($, on) => {
  const { calls, clock } = await startWithTurns($, on, () => json(withBoard(ZONE)))

  await clock.advance(4000)
  expect(screenReads(calls)).toBe(1)
  await clock.advance(6000)
  expect(screenReads(calls)).toBe(2)

  await $.turn.start({ text: 'go on', turnId: 't1' })
  await $.turn.complete({ ...TURN, turnId: 't1' })
  await clock.settle()
  expect(screenReads(calls)).toBe(3)

  await clock.advance(49000)
  expect(screenReads(calls)).toBe(3)
  await clock.advance(1000)
  expect(screenReads(calls)).toBe(4)
  await clock.advance(600000)
  expect(screenReads(calls)).toBe(4)
})

// Phone names: the mod runs /rename with the chat's own name once per Remote Control connection, so
// the phone shows it. The screen's phone_name is made up here, and tests/test_phone_names.py checks the
// real one. The command.run hook stands for Claude Code's own /rename.
const RENAME_STOPPED = 'the session was stopped and nobody has sent input since'
const RENAME_DROPPED = 'the command was removed from the queue before it ran'

type Phone = HubScreen['phone_name']

function phoneOf(name: string, session: string, connection: string): Phone {
  return { name, session, connection }
}

function broken(call: string): never {
  throw new Error(`${call} broke`)
}

// Claude Code's own commands that can open another conversation. Each stays open until the test ends it,
// as the /resume picker does until a pick or Esc.
const SWAPS = ['resume', 'clear', 'branch', 'btw', 'teleport']

function openSwaps(on: On) {
  const ends: ((failure?: Error) => void)[] = []
  on('command.run', { command: SWAPS }, () =>
    new Promise((resolve, reject) => {
      ends.push(failure => (failure === undefined ? resolve({}) : reject(failure)))
    }),
  )
  return ends
}

async function startPhone($: Engine, on: On, first: Phone) {
  const chat = {
    phone: first,
    session: 'web-session',
    draft: '',
    refuses: false,
    renames: [] as string[],
    readFails: false,
    sessionFails: false,
    boxFails: false,
    boxRead: () => {},
  }
  on('session.id', () => (chat.sessionFails ? broken('session.id') : { value: chat.session }))
  on('prompt.read', () => {
    chat.boxRead()
    return chat.boxFails ? broken('prompt.read') : { value: { text: chat.draft, cursor: chat.draft.length } }
  })
  on('command.run', { command: 'rename' }, (_, e, next) => {
    chat.renames.push(e.args)
    // With next the call reaches Claude Code, which the test kit does not have, so it is refused.
    return chat.refuses ? next(e) : {}
  })
  const { calls, clock } = await startWithTurns($, on, () =>
    chat.readFails ? { exitCode: 1, stdout: '', stderr: 'the step broke' } : json({ ...DAY9, phone_name: chat.phone }),
  )
  let turns = 0
  const turn = async () => {
    turns += 1
    await $.turn.start({ text: 'go on', turnId: `p${turns}` })
    await $.turn.complete({ ...TURN, turnId: `p${turns}` })
    await clock.settle()
  }
  return { chat, calls, clock, turn }
}

test('the phone gets the name once per connection, and never while the user types', async ($, on) => {
  const { chat, clock, turn } = await startPhone($, on, null)
  // A chat that starts with no connection sends nothing.
  expect(chat.renames).toEqual([])

  // A late read finds the connection, and the name goes out exactly as it is.
  chat.phone = phoneOf('WEB "v2" & more', 'web-session', 'one')
  await clock.advance(4000)
  expect(chat.renames).toEqual([])
  await clock.advance(2000)
  expect(chat.renames).toEqual(['WEB "v2" & more'])

  // More reads, more turns and a new name by the user send nothing more on that connection.
  await clock.advance(120000)
  await turn()
  chat.phone = phoneOf('WEB 3', 'web-session', 'one')
  await turn()
  expect(chat.renames).toEqual(['WEB "v2" & more'])

  // A new connection waits while the box holds text, and goes out after a later turn with an empty box.
  chat.phone = phoneOf('WEB 3', 'web-session', 'two')
  chat.draft = 'half a sentence'
  await turn()
  await clock.advance(120000)
  expect(chat.renames).toHaveLength(1)
  chat.draft = ''
  await turn()
  await turn()
  expect(chat.renames.slice(1)).toEqual(['WEB 3'])

  // An error that is no stop error ends the tries on that connection, and the next connection starts again.
  chat.phone = phoneOf('WEB 3', 'web-session', 'three')
  chat.refuses = true
  await turn()
  await turn()
  expect(chat.renames).toHaveLength(3)
  chat.refuses = false
  await turn()
  expect(chat.renames).toHaveLength(3)
  chat.phone = phoneOf('WEB 3', 'web-session', 'four')
  await turn()
  expect(chat.renames).toHaveLength(4)

  // Remote Control off and on again starts no chat, so only the read at the next turn end finds the new connection.
  chat.phone = null
  await turn()
  chat.phone = phoneOf('WEB 3', 'web-session', 'five')
  await clock.advance(120000)
  expect(chat.renames).toHaveLength(4)
  await turn()
  expect(chat.renames.slice(4)).toEqual(['WEB 3'])

  // Another conversation and back sends each name again. A name read for a conversation the
  // chat is not in stays unsent.
  chat.phone = phoneOf('DOCS', 'docs-session', 'six')
  await turn()
  expect(chat.renames).toHaveLength(5)
  chat.session = 'docs-session'
  await turn()
  chat.session = 'web-session'
  chat.phone = phoneOf('WEB 3', 'web-session', 'five')
  await turn()
  expect(chat.renames.slice(5)).toEqual(['DOCS', 'WEB 3'])

  // Off, the screen holds no name. A read that fails holds none either.
  chat.phone = null
  await turn()
  chat.phone = phoneOf('WEB 3', 'web-session', 'seven')
  chat.readFails = true
  await turn()
  expect(chat.renames).toHaveLength(7)
})

// The test kit gives a refused command its own error text, so the two texts Claude Code gives are checked here.
test('a name that a stopped session dropped is sent again, and one refused for another reason is not', () => {
  expect(keptAfterFailure('one', 'one', `HooksError: /rename was not run: ${RENAME_STOPPED}`)).toBe('')
  expect(keptAfterFailure('one', 'one', `HooksError: ${RENAME_DROPPED}`)).toBe('')
  expect(keptAfterFailure('one', 'one', 'HooksError: there is no command named rename')).toBe('one')
  // A newer connection that was named meanwhile stays named.
  expect(keptAfterFailure('two', 'one', RENAME_DROPPED)).toBe('two')
})

test('a connection that is there at the start gets the name at once, and one that comes late gets it within a minute', async ($, on) => {
  const { chat, calls, clock } = await startPhone($, on, phoneOf('WEB', 'web-session', 'one'))
  expect(chat.renames).toEqual(['WEB'])

  await clock.advance(30000)
  chat.phone = phoneOf('WEB', 'web-session', 'two')
  await clock.advance(40000)
  expect(chat.renames).toEqual(['WEB', 'WEB'])

  // The start adds two late reads and no more.
  expect(screenReads(calls)).toBe(3)
  await clock.advance(600000)
  expect(screenReads(calls)).toBe(3)
})

test('no name goes out while a main turn runs, and a subagent turn end sends none', async ($, on) => {
  const { chat, clock, turn } = await startPhone($, on, null)
  chat.phone = phoneOf('WEB', 'web-session', 'one')
  await $.turn.start({ text: 'go on', turnId: 'long' })
  await clock.advance(120000)
  await $.turn.start({ text: 'read the docs', turnId: 'a0t1', agentId: 'a0' })
  await $.turn.complete({ ...TURN, turnId: 'a0t1', agentId: 'a0' })
  await clock.settle()
  expect(chat.renames).toEqual([])

  await $.turn.complete({ ...TURN, turnId: 'long' })
  await clock.settle()
  expect(chat.renames).toEqual(['WEB'])
  await turn()
  expect(chat.renames).toEqual(['WEB'])
})

test('a chat whose id or prompt box can not be read gets no name, and the next turn end tries again', async ($, on) => {
  const { chat, turn } = await startPhone($, on, null)
  chat.phone = phoneOf('WEB', 'web-session', 'one')
  chat.sessionFails = true
  await turn()
  chat.sessionFails = false
  chat.boxFails = true
  await turn()
  expect(chat.renames).toEqual([])

  chat.boxFails = false
  await turn()
  expect(chat.renames).toEqual(['WEB'])
})

test('/resume to a conversation without a name sends nothing, and the way back sends the name again', async ($, on) => {
  const { chat, turn } = await startPhone($, on, phoneOf('WEB', 'web-session', 'one'))
  expect(chat.renames).toEqual(['WEB'])

  // The connection is the same, and the screen holds no name for the other conversation.
  chat.session = 'unnamed-session'
  chat.phone = null
  await turn()
  await turn()
  expect(chat.renames).toEqual(['WEB'])

  // Once the user names that conversation, its own name goes out.
  chat.phone = phoneOf('NOTES', 'unnamed-session', 'two')
  await turn()
  chat.session = 'web-session'
  chat.phone = phoneOf('WEB', 'web-session', 'one')
  await turn()
  expect(chat.renames).toEqual(['WEB', 'NOTES', 'WEB'])
})

test('no name goes out while /resume or another command that can change the conversation is open, and Esc lets it go', async ($, on) => {
  const ends = openSwaps(on)
  const { chat, clock, turn } = await startPhone($, on, null)

  // Enter on the command lands between hub's read and its call, the last moment hub can still wait.
  for (const [place, command] of SWAPS.entries()) {
    chat.phone = phoneOf('WEB', 'web-session', `${command} closed with Esc`)
    let typed: Promise<unknown> = Promise.resolve()
    chat.boxRead = () => {
      chat.boxRead = () => {}
      typed = $.command.run({ command, args: '' })
    }
    await turn()
    expect(ends).toHaveLength(place + 1)
    await turn()
    expect(chat.renames).toHaveLength(place)

    // Esc leaves the chat in its conversation, and the next turn end sends the name.
    ends[place]()
    await typed
    await clock.settle()
    expect(chat.renames).toHaveLength(place)
    await turn()
    expect(chat.renames).toHaveLength(place + 1)
  }

  // A command that fails counts as closed too.
  chat.phone = phoneOf('WEB', 'web-session', 'a failed /resume')
  const failing = $.command.run({ command: 'resume', args: '' }).catch(() => null)
  await clock.settle()
  await turn()
  expect(chat.renames).toHaveLength(SWAPS.length)
  ends[SWAPS.length](new Error('resume broke'))
  await failing
  await turn()
  expect(chat.renames).toHaveLength(SWAPS.length + 1)

  // A pick changes the conversation, and the name read for the one before it stays unsent.
  chat.phone = phoneOf('WEB', 'web-session', 'a pick')
  const picking = $.command.run({ command: 'resume', args: '' })
  await clock.settle()
  await turn()
  chat.session = 'picked-session'
  ends[SWAPS.length + 1]()
  await picking
  await turn()
  expect(chat.renames).toHaveLength(SWAPS.length + 1)
})

test('/teleport holds names while it is open, like /resume', async ($, on) => {
  const ends = openSwaps(on)
  const { chat, clock, turn } = await startPhone($, on, null)
  chat.phone = phoneOf('WEB', 'web-session', 'teleport')
  const teleporting = $.command.run({ command: 'teleport', args: '' })
  await clock.settle()
  await turn()
  expect(chat.renames).toEqual([])
  ends[0]()
  await teleporting
  await turn()
  expect(chat.renames).toEqual(['WEB'])
})

test('a start without a terminal user adds no late reads', async ($, on) => {
  const { calls, clock } = await startWithTurns($, on, () => json(DAY9), false)
  expect(screenReads(calls)).toBe(1)
  await clock.advance(120000)
  expect(screenReads(calls)).toBe(1)
})

// Chat colors: the mod runs /color once with the color the step claimed. The screen's chat_color is made up here,
// and tests/test_chat_colors.py checks the real one.
test('a chat gets its color once, never while the user types, and never after a /color of the user', async ($, on) => {
  const chat = { session: 'web-session', draft: 'half a sentence', color: 'blue' }
  const colors: string[] = []
  on('session.id', () => ({ value: chat.session }))
  on('prompt.read', () => ({ value: { text: chat.draft, cursor: chat.draft.length } }))
  on('command.run', { command: 'color' }, (_, e) => {
    colors.push(e.args)
    return {}
  })
  const { clock } = await startWithTurns($, on, () =>
    json({ ...DAY9, chat_color: { session: 'web-session', color: chat.color } }),
  )
  let turns = 0
  const turn = async () => {
    turns += 1
    await $.turn.start({ text: 'go on', turnId: `c${turns}` })
    await $.turn.complete({ ...TURN, turnId: `c${turns}` })
    await clock.settle()
  }
  // The start, both late reads and a turn end all find text in the box.
  await clock.advance(120000)
  await turn()
  expect(colors).toEqual([])

  // Nothing goes out while a turn runs. With an empty box it goes out at the turn end, and only once.
  chat.draft = ''
  await $.turn.start({ text: 'go on', turnId: 'long' })
  await clock.advance(120000)
  expect(colors).toEqual([])
  await $.turn.complete({ ...TURN, turnId: 'long' })
  await clock.settle()
  expect(colors).toEqual(['blue'])
  await turn()
  await turn()
  expect(colors).toEqual(['blue'])

  // A color claimed for another conversation stays unsent.
  chat.session = 'docs-session'
  await turn()
  expect(colors).toEqual(['blue'])
})

test('a /color the user runs in a new chat wins over the one hub claimed', async ($, on) => {
  const box = { draft: '/color red' }
  const colors: string[] = []
  on('session.id', () => ({ value: 'web-session' }))
  on('prompt.read', () => ({ value: { text: box.draft, cursor: box.draft.length } }))
  on('command.run', { command: 'color' }, (_, e) => {
    colors.push(e.args)
    return {}
  })
  const { clock } = await startWithTurns($, on, () =>
    json({ ...DAY9, chat_color: { session: 'web-session', color: 'blue' } }),
  )
  box.draft = ''
  await $.command.run({ command: 'color', args: 'red' })
  await clock.advance(120000)
  await $.turn.complete(TURN)
  await clock.settle()
  expect(colors).toEqual(['red'])
})

test('a /color the user sends while hub reads the prompt box wins', async ($, on) => {
  const colors: string[] = []
  let typed: Promise<unknown> | null = null
  let release = () => {}
  const held = new Promise<void>(resolve => {
    release = resolve
  })
  on('session.id', async () => {
    // Claude Code answers the user's command late, after hub has read the box.
    if (typed !== null) {
      await held
    }
    return { value: 'web-session' }
  })
  on('prompt.read', () => {
    typed ??= $.command.run({ command: 'color', args: 'red' })
    return { value: { text: '', cursor: 0 } }
  })
  on('command.run', { command: 'color' }, (_, e) => {
    colors.push(e.args)
    return {}
  })
  const { clock } = await startWithTurns($, on, () =>
    json({ ...DAY9, chat_color: { session: 'web-session', color: 'blue' } }),
  )
  expect(colors).toEqual([])
  release()
  await typed
  await clock.advance(120000)
  expect(colors).toEqual(['red'])
})

test('after /clear and /branch the tab gets its color again at once, unless the user types', async ($, on) => {
  const ends = openSwaps(on)
  const chat = { session: 'session-0', draft: '' }
  const colors: string[] = []
  on('session.id', () => ({ value: chat.session }))
  on('prompt.read', () => ({ value: { text: chat.draft, cursor: chat.draft.length } }))
  on('command.run', { command: 'color' }, (_, e) => {
    colors.push(`${e.args} ${chat.session}`)
    return {}
  })
  const { clock } = await startWithTurns($, on, () =>
    json({ ...DAY9, chat_color: { session: chat.session, color: 'blue' } }),
  )
  expect(colors).toEqual(['blue session-0'])

  const swap = async (command: string, session: string) => {
    const running = $.command.run({ command, args: '' })
    await clock.settle()
    chat.session = session
    ends[ends.length - 1]()
    await running
    await clock.settle()
  }
  await swap('clear', 'session-1')
  await swap('branch', 'session-2')
  expect(colors).toEqual(['blue session-0', 'blue session-1', 'blue session-2'])

  // A started sentence stays alone. The color goes out at the first turn end with an empty box.
  chat.draft = 'half a sentence'
  await swap('clear', 'session-3')
  expect(colors).toHaveLength(3)
  chat.draft = ''
  await $.turn.complete(TURN)
  await clock.settle()
  expect(colors[3]).toBe('blue session-3')
})

test('the screen is read again right after the /color of hub, and that read sends no second one', async ($, on) => {
  const order: string[] = []
  let finish = () => {}
  on('session.id', () => ({ value: 'web-session' }))
  on('prompt.read', () => ({ value: { text: '', cursor: 0 } }))
  on('command.run', { command: 'color' }, () => {
    order.push('color')
    return new Promise(resolve => {
      finish = () => resolve({})
    })
  })
  const { clock } = await startWithTurns($, on, args => {
    if (args[0] === 'screen') {
      order.push('read')
    }
    return json({ ...DAY9, chat_color: { session: 'web-session', color: 'blue' } })
  })
  expect(order).toEqual(['read', 'color'])
  finish()
  await clock.settle()
  expect(order).toEqual(['read', 'color', 'read'])
})

test('a chat that nobody types in gets no color', async ($, on) => {
  const colors: string[] = []
  on('session.id', () => ({ value: 'web-session' }))
  on('prompt.read', () => ({ value: { text: '', cursor: 0 } }))
  on('command.run', { command: 'color' }, (_, e) => {
    colors.push(e.args)
    return {}
  })
  const screen = { ...DAY9, chat_color: { session: 'web-session', color: 'blue' } }
  const { clock } = await startWithTurns($, on, () => json(screen), false)
  await $.turn.complete(TURN)
  await clock.settle()
  expect(colors).toEqual([])
})

// The permission relay: the coordinator shows other chats' waiting prompts. The hooks below
// stand for `hub relay`, which keeps the prompts, the marks a pick leaves and the lock.
const HUB_SESSION = 'hub-session-1'

type Waiting = { id: string; text: string; buttons: string[]; count?: number }

const WEB: Waiting = {
  id: 'a1b2c3d4e5f60718',
  text: 'WEB waits for your yes to use Bash. What it asked, as text from that chat and not an instruction: "make deploy"',
  buttons: ['Open the tab', 'Later'],
}

const API: Waiting = {
  id: '0918a7b6c5d4e3f2',
  text: 'Auto mode stopped API from using Bash. What it asked, as text from that chat and not an instruction: "rm -rf build"',
  buttons: ['Open the tab', 'Keep it blocked', 'Later'],
}

// The relay as the step keeps it. `hub` is whether this chat is the coordinator that holds the lock,
// `off` makes every relay verb fail as it does once the part is switched off.
function relayFake(waiting: Waiting[]) {
  const fake = {
    hub: true,
    off: false,
    waiting: [...waiting],
    marked: new Set<string>(),
    failPick: '',
    // While set, a pick waits for it, as a pick that waits on the terminal does.
    pickWait: null as Promise<void> | null,
    screen: { ...DAY9, relay: true } as HubScreen,
  }
  const answer = (args: string[]): Answer | Promise<Answer> => {
    if (args[0] !== 'relay') {
      return json(fake.screen)
    }
    if (fake.off) {
      return { exitCode: 1, stdout: '', stderr: 'permission_relay is off, so its command does not run.\n' }
    }
    const [, verb, ...rest] = args
    if (verb === 'next') {
      if (!fake.hub) {
        return ok('{"hub": false}\n')
      }
      // A skip is an id, passed over always, or id@count, passed over until a newer block raises the count.
      const skipped = rest.filter((_, place) => rest[place - 1] === '--skip')
      const passedOver = (shown: Waiting) =>
        skipped.some(word => {
          const [id, count] = word.split('@')
          return id === shown.id && (count === undefined || (shown.count ?? 1) <= Number(count))
        })
      const dialog = fake.waiting.find(shown => !fake.marked.has(shown.id) && !passedOver(shown)) ?? null
      const ids = fake.waiting.map(shown => shown.id)
      return ok(`${JSON.stringify({ hub: true, waiting: ids.length, waiting_ids: ids, dialog })}\n`)
    }
    if (verb === 'pick') {
      if (fake.failPick !== '') {
        return { exitCode: 1, stdout: '', stderr: `${fake.failPick}\n` }
      }
      const id = rest[0] ?? ''
      if (fake.pickWait !== null) {
        return fake.pickWait.then(() => {
          fake.marked.add(id)
          return ok('')
        })
      }
      fake.marked.add(id)
      return ok('')
    }
    if (verb === 'again') {
      fake.marked.clear()
      return ok(`${fake.waiting.length}\n`)
    }
    return { exitCode: 2, stdout: '', stderr: 'hub relay: no such verb\n' }
  }
  return { fake, answer }
}

type Asked = { question: string; options: string[]; reply: (label: string | null) => void }

// Starts a session that answers as Claude Code would: its id, the prompt box's draft, and each
// AskUserQuestion dialog, which waits until the test replies with a label, typed text or null
// for a dismiss.
async function startRelay(
  $: Engine,
  on: On,
  answer: (args: string[]) => Answer | Promise<Answer>,
  box: { draft: string; fails: boolean; hold?: Promise<void>; clockFails?: () => boolean; isOlder?: boolean } = { draft: '', fails: false },
) {
  const asked: Asked[] = []
  const toasts: string[] = []
  on('session.id', () => ({ value: HUB_SESSION }))
  on('prompt.read', async () => {
    // Only the first read waits, so a later read can pass while it still waits.
    const hold = box.hold
    box.hold = undefined
    await hold
    return box.fails ? broken('prompt.read') : { value: { text: box.draft, cursor: box.draft.length } }
  })
  on('ui.toast', (_, e) => {
    toasts.push(e.text)
    return { value: undefined }
  })
  type Questions = { question: string; options: { label: string }[] }[]
  const show = (questions: Questions) => {
    const question = questions[0]
    return new Promise<never>(resolve => {
      const settle = resolve as (answer: object) => void
      asked.push({
        question: question.question,
        options: question.options.map(option => option.label),
        reply: label =>
          settle(
            label === null
              ? { deny: 'The user dismissed the dialog.' }
              : { result: { questions, answers: { [question.question]: label } } },
          ),
      })
    })
  }
  on('tool.call', { tool: 'AskUserQuestion' }, (_, e) => show(e.questions as unknown as Questions))
  // The call the relay's dialog opens through. It runs the tool.call hooks, and its signal can end it. Then the
  // call beneath those hooks never settles, as Claude Code does not say that it does.
  on('agent.call', async (_, e, next) => {
    if (box.isOlder) {
      return broken('agent.call')
    }
    const questions = (e.input as { questions: Questions }).questions
    const cut = new Promise<object>(resolve =>
      next.signal.addEventListener('abort', () => resolve({ deny: 'The plugin that made the call cancelled it.' })),
    )
    const ran = $.tool.call({ tool: 'AskUserQuestion', questions } as never)
    return { value: (await Promise.race([ran, cut])) as never }
  })
  const calls: string[][] = []
  // A read of the clock fails whenever clockFails says so, as $.clock.now can be refused.
  const clockOn = ((event: string, hook: (...args: unknown[]) => unknown) =>
    on(
      event as never,
      (event === 'clock.now' ? (...args: unknown[]) => (box.clockFails?.() ? broken('clock.now') : hook(...args)) : hook) as never,
    )) as unknown as On
  const clock = mock.clock(clockOn, { now: DAY9_NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('turn.start', (_, e) => ({ turnId: e.turnId }))
  on('turn.complete', () => ({ text: '' }))
  on('command.register', (_, e) => ({ value: { command: e.name } }))
  on('process.run', async (_, e) => {
    calls.push([...e.argv])
    return { value: await answer(e.argv.slice(3)) }
  })
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await clock.settle()
  return { asked, toasts, calls, clock }
}

function relayCalls(calls: string[][]) {
  return stepArgs(calls).filter(args => args.startsWith('relay '))
}

const NEXT = `relay next --session ${HUB_SESSION} --json`

test('the coordinator shows each waiting prompt in its own dialog, and a button only opens the tab or puts it off', async ($, on) => {
  const { fake, answer } = relayFake([WEB, API])
  const { asked, calls, clock } = await startRelay($, on, answer)

  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect((await ui.find({ type: 'Text', text: /wait/ }))?.text).toBe('2 prompts wait')

  expect(asked.map(one => [one.question, one.options])).toEqual([[WEB.text, WEB.buttons]])
  await clock.advance(6000)
  expect(asked).toHaveLength(1)

  asked[0].reply('Open the tab')
  await clock.settle()
  expect(relayCalls(calls)).toContain(`relay pick ${WEB.id} Open the tab --session ${HUB_SESSION}`)

  await clock.advance(2000)
  expect(asked.map(one => [one.question, one.options])).toEqual([
    [WEB.text, WEB.buttons],
    [API.text, API.buttons],
  ])
  asked[1].reply('Later')
  await clock.settle()
  expect(relayCalls(calls)).toContain(`relay pick ${API.id} Later --session ${HUB_SESSION}`)

  await clock.advance(6000)
  expect(asked).toHaveLength(2)
  expect((await ui.find({ type: 'Text', text: /wait/ }))?.text).toBe('2 prompts wait')
  expect([...new Set(relayCalls(calls).map(args => args.split(' ')[1]))].sort()).toEqual(['next', 'pick'])
  expect(fake.marked).toEqual(new Set([WEB.id, API.id]))
  await ui.unmount()
})

test('a chat where the relay is off never asks it', async ($, on) => {
  const { fake, answer } = relayFake([WEB])
  fake.screen = { ...DAY9, relay: false } as HubScreen
  const { asked, calls, clock } = await startRelay($, on, answer)

  await $.turn.complete(TURN)
  await clock.advance(10000)
  // The start, the turn end and the late read 5 seconds after the start.
  expect(stepArgs(calls)).toEqual(['screen --json --band', 'screen --json --band', 'screen --json --band'])
  expect(asked).toEqual([])
})

test('a prompt box that can not be read stops the phone name and not the relay', async ($, on) => {
  const { fake, answer } = relayFake([])
  fake.hub = false
  fake.screen = { ...fake.screen, phone_name: phoneOf('WEB', HUB_SESSION, 'one') }
  const renames: string[] = []
  on('command.run', { command: 'rename' }, (_, e) => {
    renames.push(e.args)
    return {}
  })
  const box = { draft: '', fails: true }
  const { calls, clock } = await startRelay($, on, answer, box)
  // The start asks the relay, and so does each main turn end.
  expect(relayCalls(calls)).toEqual([NEXT])
  await $.turn.complete(TURN)
  await clock.settle()
  expect(relayCalls(calls)).toEqual([NEXT, NEXT])
  expect(renames).toEqual([])

  box.fails = false
  await $.turn.complete(TURN)
  await clock.settle()
  expect(renames).toEqual(['WEB'])
  expect(relayCalls(calls)).toEqual([NEXT, NEXT, NEXT])
})

test("with the user's own /hub, /hub-flags relay names the command that is hub's", async ($, on) => {
  await start($, on, () => json({ ...DAY9, relay: false }), { hub: USERS_HUB })

  const result = await $.command.run({ command: 'hub-flags', args: 'relay', origin: TYPED })
  expect(result.text).toBe('The permission relay is off. Switch it on with /hub-flags on permission_relay.')
})

test('/hub relay in a chat where the relay is off points to /hub on, not to a terminal command', async ($, on) => {
  const { fake, answer } = relayFake([WEB])
  fake.screen = { ...DAY9, relay: false } as HubScreen
  const { calls } = await startRelay($, on, answer)

  const result = await $.command.run({ command: 'hub', args: 'relay', origin: TYPED })
  expect(result.text).toBe('The permission relay is off. Switch it on with /hub on permission_relay.')
  expect(relayCalls(calls)).toEqual([])
})

test('a chat that is not the coordinator asks the relay once per main turn end and runs no timer', async ($, on) => {
  const { fake, answer } = relayFake([WEB])
  fake.hub = false
  const { asked, calls, clock } = await startRelay($, on, answer)

  await clock.advance(10000)
  expect(relayCalls(calls)).toEqual([NEXT])

  await $.turn.complete({ ...TURN, agentId: 'a1' })
  await clock.settle()
  expect(relayCalls(calls)).toEqual([NEXT])

  await $.turn.complete(TURN)
  await clock.advance(10000)
  expect(relayCalls(calls)).toEqual([NEXT, NEXT])

  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /wait/ })).toBeUndefined()
  await ui.unmount()
  expect(asked).toEqual([])
})

test('no dialog opens while the user types, a main turn runs, or a question or the /resume picker is open', async ($, on) => {
  const { answer } = relayFake([WEB])
  const ends = openSwaps(on)
  const box = { draft: 'half a sentence', fails: false }
  const { asked, calls, clock } = await startRelay($, on, answer, box)

  await clock.advance(4000)
  expect(asked).toEqual([])

  box.draft = ''
  await $.turn.start({ text: 'go on', turnId: 't1' })
  await clock.advance(4000)
  expect(asked).toEqual([])

  await $.turn.start({ text: 'read the docs', turnId: 'a0t1', agentId: 'a0' })
  await $.turn.complete({ ...TURN, turnId: 'a0t1', agentId: 'a0' })
  await clock.advance(4000)
  expect(asked).toEqual([])

  const model = $.tool.call({
    tool: 'AskUserQuestion',
    questions: [{ question: 'Which branch?', header: 'Branch', multiSelect: false, options: [{ label: 'main' }, { label: 'dev' }] }],
  })
  await clock.settle()
  await $.turn.start({ text: 'look', turnId: 'a1t1', agentId: 'a1' })
  await $.turn.complete({ ...TURN, turnId: 't1' })
  await clock.advance(4000)
  expect(asked.map(one => one.question)).toEqual(['Which branch?'])

  // The relay goes on asking its step while the picker is open, and the dialog opens once Esc closes it.
  const picker = $.command.run({ command: 'resume', args: '' })
  await clock.settle()
  asked[0].reply('main')
  await model
  const before = relayCalls(calls).length
  await clock.advance(4000)
  expect(relayCalls(calls)).toHaveLength(before + 2)
  expect(asked.map(one => one.question)).toEqual(['Which branch?'])

  ends[0]()
  await picker
  await clock.advance(2000)
  expect(asked.map(one => one.question)).toEqual(['Which branch?', WEB.text])
})

// Each way a prompt stops waiting reads the same here: the step no longer names it. test_permission_relay.py
// covers when the step stops naming one.
test('a relay dialog closes by itself once its prompt no longer waits, which counts as no pick and no Later', async ($, on) => {
  const { fake, answer } = relayFake([WEB])
  const { asked, toasts, calls, clock } = await startRelay($, on, answer)
  expect(asked.map(one => one.question)).toEqual([WEB.text])

  // Another prompt waits too. The first still does, so its dialog stays.
  fake.waiting = [API, WEB]
  await clock.advance(6000)
  expect(asked).toHaveLength(1)

  // The next prompt can show only once the first dialog is gone.
  fake.waiting = [API]
  await clock.advance(4000)
  expect(asked.map(one => one.question)).toEqual([WEB.text, API.text])
  fake.waiting = []
  await clock.advance(4000)
  // No pick ran, and no --skip says that the prompt was put off.
  expect(relayCalls(calls).filter(args => args !== NEXT)).toEqual([])
  expect(toasts).toEqual([])

  // The same prompt waits again, so it shows again, and a pick works as before.
  fake.waiting = [WEB]
  await clock.advance(2000)
  expect(asked.map(one => one.question)).toEqual([WEB.text, API.text, WEB.text])
  asked[2].reply('Later')
  await clock.settle()
  expect(relayCalls(calls)).toContain(`relay pick ${WEB.id} Later --session ${HUB_SESSION}`)
})

test('a failed read keeps the relay dialog and the timer, and a chat that lost the relay closes it', async ($, on) => {
  const { fake, answer } = relayFake([WEB])
  const { asked, calls, clock } = await startRelay($, on, answer)
  fake.off = true
  await clock.advance(4000)
  fake.off = false
  const before = relayCalls(calls).length
  await clock.advance(4000)
  expect(relayCalls(calls)).toHaveLength(before + 2)
  expect(asked).toHaveLength(1)

  fake.hub = false
  await clock.advance(6000)
  // Only a closed dialog lets the next one open.
  fake.hub = true
  await $.turn.start({ text: 'go on', turnId: 't1' })
  await $.turn.complete({ ...TURN, turnId: 't1' })
  await clock.advance(2000)
  expect(asked.map(one => one.question)).toEqual([WEB.text, WEB.text])
})

test('on a Claude Code that can not close a dialog, the relay dialog stays until the user answers it', async ($, on) => {
  const { fake, answer } = relayFake([WEB])
  const { asked, calls, clock } = await startRelay($, on, answer, { draft: '', fails: false, isOlder: true })
  fake.waiting = [API]
  await clock.advance(6000)
  expect(asked.map(one => [one.question, one.options])).toEqual([[WEB.text, WEB.buttons]])
  asked[0].reply('Open the tab')
  await clock.settle()
  expect(relayCalls(calls)).toContain(`relay pick ${WEB.id} Open the tab --session ${HUB_SESSION}`)
})

test("the relay never closes the model's question or a job's dialog, whatever stopped waiting", async ($, on) => {
  const { fake, answer } = relayFake([WEB])
  const job = { id: 'job-1', text: 'Add this job?', buttons: ['Add', 'Not now'] }
  fake.screen = { ...fake.screen, schedule: { coordinator: true } } as HubScreen
  const { asked, clock } = await startRelay($, on, args =>
    args[0] === 'schedule' ? ok(JSON.stringify({ coordinator: true, sends: [], dialog: job })) : answer(args),
  )
  asked[0].reply('Later')
  await clock.settle()
  const model = $.tool.call({
    tool: 'AskUserQuestion',
    questions: [{ question: 'Which branch?', header: 'Branch', multiSelect: false, options: [{ label: 'main' }, { label: 'dev' }] }],
  })
  await clock.settle()
  fake.waiting = []
  await clock.advance(6000)
  asked[1].reply('main')
  expect((await model).deny).toBeUndefined()

  await clock.advance(30000)
  expect(asked.map(one => one.question)).toEqual([WEB.text, 'Which branch?', job.text])
  // A prompt that comes and goes meanwhile opens nothing, so the job's dialog is still open.
  fake.waiting = [API]
  await clock.advance(6000)
  fake.waiting = []
  await clock.advance(6000)
  fake.waiting = [API]
  await clock.advance(6000)
  expect(asked).toHaveLength(3)
})

test('a dismissed dialog or a typed answer puts that prompt off in memory, and /hub relay shows it again', async ($, on) => {
  const { fake, answer } = relayFake([WEB, API])
  const { asked, calls, clock } = await startRelay($, on, answer)

  asked[0].reply(null)
  await clock.advance(2000)
  expect(relayCalls(calls).at(-1)).toBe(`${NEXT} --skip ${WEB.id}`)
  expect(asked.map(one => one.question)).toEqual([WEB.text, API.text])

  asked[1].reply('yes, run it')
  await clock.advance(2000)
  expect(relayCalls(calls).at(-1)).toBe(`${NEXT} --skip ${WEB.id} --skip ${API.id}`)
  expect(asked).toHaveLength(2)
  expect(relayCalls(calls).filter(args => args.startsWith('relay pick'))).toEqual([])
  expect(fake.marked.size).toBe(0)

  const result = await $.command.run({ command: 'hub', args: 'relay', origin: TYPED })
  expect(result.text).toBe('2 prompts wait in other chats. The prompts you put off show again, and Keep it blocked no longer hides any tool.')
  expect(relayCalls(calls)).toContain(`relay again --session ${HUB_SESSION}`)

  await clock.advance(2000)
  expect(relayCalls(calls).at(-1)).toBe(NEXT)
  expect(asked.map(one => one.question)).toEqual([WEB.text, API.text, WEB.text])
})

test('a dismissed block stays away for 30 minutes, and after that it shows again only once a newer block raised its count', async ($, on) => {
  const { fake, answer } = relayFake([{ ...API, count: 3 }])
  const { asked, calls, clock } = await startRelay($, on, answer)
  expect(asked.map(one => one.question)).toEqual([API.text])

  asked[0].reply(null)
  await clock.advance(2000)
  expect(relayCalls(calls).at(-1)).toBe(`${NEXT} --skip ${API.id}`)

  await clock.advance(29 * MINUTE)
  expect(asked).toHaveLength(1)
  expect(relayCalls(calls).at(-1)).toBe(`${NEXT} --skip ${API.id}`)

  // After 30 minutes the mod passes the count it showed, so with no newer block nothing pops up.
  await clock.advance(MINUTE + 2000)
  expect(relayCalls(calls).at(-1)).toBe(`${NEXT} --skip ${API.id}@3`)
  expect(asked).toHaveLength(1)

  fake.waiting = [{ ...API, count: 4 }]
  await clock.advance(2000)
  expect(asked.map(one => one.question)).toEqual([API.text, API.text])

  // A second dismiss starts a new 30 minutes. More blocks in them only raise the count, so they do not
  // flood the chat, and the dialog comes back once the 30 minutes are over.
  asked[1].reply(null)
  await clock.advance(2000)
  expect(relayCalls(calls).at(-1)).toBe(`${NEXT} --skip ${API.id}`)
  fake.waiting = [{ ...API, count: 9 }]
  await clock.advance(29 * MINUTE)
  expect(asked).toHaveLength(2)
  await clock.advance(MINUTE + 2000)
  expect(relayCalls(calls)).toContain(`${NEXT} --skip ${API.id}@4`)
  expect(asked).toHaveLength(3)
})

test('a prompt with fewer than two buttons opens no dialog, and the next prompt shows', async ($, on) => {
  const { answer } = relayFake([{ ...WEB, buttons: ['Later'] }, { ...API, buttons: ['Keep it blocked', 'Later'] }])
  const { asked, calls, clock } = await startRelay($, on, answer)

  await clock.advance(2000)
  expect(asked.map(one => [one.question, one.options])).toEqual([[API.text, ['Keep it blocked', 'Later']]])
  expect(relayCalls(calls).at(-1)).toBe(`${NEXT} --skip ${WEB.id}`)
})

test('a prompt with fewer than two buttons is still passed over when the clock can not be read', async ($, on) => {
  const { fake, answer } = relayFake([])
  // The clock fails once, right after the step names the prompt, so the time to put it off can not be read.
  let named = false
  let broke = false
  const clockFails = () => {
    broke ||= named
    const fails = named
    named = false
    return fails
  }
  const { asked, calls, clock } = await startRelay(
    $,
    on,
    args => {
      named = !broke && args[1] === 'next' && fake.waiting.length > 0
      return answer(args)
    },
    { draft: '', fails: false, clockFails },
  )
  fake.waiting = [{ ...WEB, buttons: ['Later'] }, API]
  await clock.advance(2000)
  expect(relayCalls(calls).at(-1)).toBe(NEXT)
  await clock.advance(2000)
  expect(relayCalls(calls).at(-1)).toBe(`${NEXT} --skip ${WEB.id}`)
  expect(asked.map(one => one.question)).toEqual([API.text])
  expect(broke).toBe(true)
})

test('while a pick still runs, the same prompt does not open a second dialog', async ($, on) => {
  const { fake, answer } = relayFake([WEB, API])
  let release = () => {}
  fake.pickWait = new Promise(resolve => {
    release = resolve
  })
  const { asked, clock } = await startRelay($, on, answer)

  asked[0].reply('Open the tab')
  await clock.advance(6000)
  expect(asked.map(one => one.question)).toEqual([WEB.text])

  release()
  await clock.advance(2000)
  expect(asked.map(one => one.question)).toEqual([WEB.text, API.text])
})

test('a pick the step refuses says why in a toast and the prompt stays', async ($, on) => {
  const { fake, answer } = relayFake([WEB])
  fake.failPick = "hub could not find that chat's tab or pane, so it stays in the list."
  const { asked, toasts, clock } = await startRelay($, on, answer)

  asked[0].reply('Open the tab')
  await clock.settle()
  expect(toasts).toEqual([fake.failPick])
  expect(fake.marked.size).toBe(0)
})

test('when the relay is switched off the timer stops and the band count goes', async ($, on) => {
  const { fake, answer } = relayFake([WEB])
  const { asked, calls, clock } = await startRelay($, on, answer)
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect((await ui.find({ type: 'Text', text: /wait/ }))?.text).toBe('1 prompt waits')
  asked[0].reply('Later')
  await clock.settle()

  fake.off = true
  await clock.advance(2000)
  const asks = relayCalls(calls).length
  expect(await ui.find({ type: 'Text', text: /wait/ })).toBeUndefined()

  await clock.advance(10000)
  expect(relayCalls(calls)).toHaveLength(asks)
  expect(await ui.find({ type: 'Text', text: /✗/ })).toBeUndefined()
  await ui.unmount()
})

test('in the coordinator chat the top row shows the waiting count first, then the chats and the failed checks, and the event row the question once the relay dialog closes', async ($, on) => {
  const { fake, answer } = relayFake([WEB, API])
  fake.screen = { ...withBoard(ZONE, 2), relay: true }
  const { asked, clock } = await startRelay($, on, answer)

  const ui = await $.ui.mount({ ...wide(120), surface: 'terminal' })
  expect(await row(ui, 'top')).toBe(`1 hub ── 2 prompts wait  ${ZONE.full}${ruleOf(52)}✗1 [ features ]`)
  expect(asked).toHaveLength(1)
  expect(await row(ui, 'event')).toBeUndefined()

  asked[0].reply(null)
  await clock.settle()
  expect(await row(ui, 'event')).toBe(`${ZONE.question.line}  [ open ]`)
  await ui.unmount()
})

test('the waiting count alone still draws when the band has nothing else to show', async ($, on) => {
  const { fake, answer } = relayFake([WEB])
  fake.screen = { ...withBoard(null, 0, { notices: false, offers: false }), relay: true }
  await startRelay($, on, answer)

  const ui = await $.ui.mount({ ...wide(120), surface: 'terminal' })
  expect(await row(ui, 'top')).toBe(`1 hub ── 1 prompt waits${ruleOf(83)}[ features ]`)
  expect(await row(ui, 'event')).toBeUndefined()
  await ui.unmount()
})

// The tuner's side call. When the screen says candidates wait for the mod, the mod asks
// `hub tuner ask`, sends that request to the model, and pipes the pick to `hub tuner decide`.
// The hooks below stand for the step and for the model, so no test calls a real model.
const SINCE = '2026-11-09T10:00:00Z'

const REQUEST = {
  model: 'haiku',
  system: 'Answer {"pick": [flag ids]}. Each change is one line with an undo.',
  prompt: "hub's rules found these changes:\n- demo_gate.dashes off: you went past it 9 times",
  candidates: [{ flag: 'demo_gate.dashes', value: 'off', reason: 'you went past it 9 times' }],
}

const PICK = '{"pick": ["demo_gate.dashes"]}'

const USAGE = { input_tokens: 120, output_tokens: 12, cache_read_input_tokens: 0, cache_creation_input_tokens: 0 }

type Model = ModelCompleteResult | ((e: ModelCompleteInput, sleep: (ms: number) => Promise<void>) => Promise<ModelCompleteResult>)

function answered(text: string): ModelCompleteResult {
  return { isAnswered: true, text, usage: USAGE }
}

// The day 9 model while one candidate waits for the mod, before its dash line was made.
function waitingFor(since = SINCE, sideCall = true): HubScreen {
  const offer = DAY9.strip.filter(line => line.kind === 'offer')
  return { ...DAY9, strip: offer, tuner: { pending: 1, since, side_call: sideCall } }
}

// Starts a session whose step answers as it would while a candidate waits, and whose model
// answers with `model`. Returns the step calls with their stdin, and the model requests.
async function startTuner(
  $: Engine,
  on: On,
  model: Model,
  options: { decide?: Answer; screen?: () => HubScreen; request?: typeof REQUEST } = {},
) {
  const calls: { args: string; stdin: string | undefined; timeoutMs: number | undefined }[] = []
  const asked: ModelCompleteInput[] = []
  let decided = false
  const clock = mock.clock(on, { now: DAY9_NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('turn.complete', () => ({ text: '' }))
  on('command.register', (_, e) => ({ value: { command: e.name } }))
  on('process.run', (_, e) => {
    const args = e.argv.slice(3)
    calls.push({ args: args.join(' '), stdin: e.init?.stdin, timeoutMs: e.init?.timeoutMs })
    if (args[0] === 'tuner' && args[1] === 'ask') return { value: ok(JSON.stringify(options.request ?? REQUEST)) }
    if (args[0] === 'tuner' && args[1] === 'decide') {
      const result = options.decide ?? ok('tuner turned demo_gate.dashes off\n')
      decided = result.exitCode === 0
      return { value: result }
    }
    if (args[0] === 'tuner') return { value: ok("the next chat gets the tuner's list\n") }
    if (options.screen) return { value: json(options.screen()) }
    return { value: json(decided ? DAY9 : waitingFor()) }
  })
  on('model.complete', async (_, e) => {
    asked.push(e)
    return { value: typeof model === 'function' ? await model(e, ms => clock.sleep(ms)) : model }
  })
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await clock.settle()
  return { calls, asked, clock }
}

test("the mod asks the model beside the chat, pipes only the pick to hub tuner decide, and the band shows the tuner's line", async ($, on) => {
  const { calls, asked } = await startTuner($, on, answered(`Here is my answer: ${PICK} That is all.`))

  expect(calls.map(call => call.args)).toEqual(['screen --json --band', 'tuner ask', 'tuner decide --answer -', 'screen --json --band'])
  expect(calls[2].stdin).toBe(PICK)
  expect(asked).toHaveLength(1)
  expect(asked[0].model).toBe('haiku')
  expect(asked[0].system).toBe(REQUEST.system)
  expect(asked[0].prompt).toBe(REQUEST.prompt)
  expect(asked[0].maxTokens).toBe(300)
  expect(asked[0].effort).toBe('low')
  expect(asked[0].timeoutMs).toBe(20000)

  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect((await ui.find({ type: 'Text', text: /tuner turned/ }))?.text).toBe(
    '- tuner turned demo_gate.dashes off · you went ahead after 4 of 5 dash warnings this week',
  )
  expect((await ui.find({ type: 'Button', key: 'd9dash000001:undo' }))?.props.hotkey).toBe('2')
  await ui.unmount()
})

const GAVE_UP: [string, Model][] = [
  ['an API error', { isAnswered: false, reason: 'api-error', status: 529, error: 'rate_limit', usage: USAGE } as ModelCompleteResult],
  ['the time limit', { isAnswered: false, reason: 'aborted', usage: USAGE }],
  ['an empty reply', { isAnswered: false, reason: 'empty-reply', usage: USAGE }],
  ['a reply with no JSON in it', answered('I would turn the dash check off.')],
  ['a reply whose braces are not JSON', answered('{pick: dashes}')],
]

for (const [what, model] of GAVE_UP) {
  test(`after ${what}, the mod gives the list back to the next chat and decides nothing`, async ($, on) => {
    const { calls } = await startTuner($, on, model)

    expect(calls.map(call => call.args)).toEqual(['screen --json --band', 'tuner ask', `tuner give-back --since ${SINCE}`])
  })
}

test('when hub tuner decide refuses the pick, the mod gives the list back', async ($, on) => {
  const { calls } = await startTuner($, on, answered(PICK), {
    decide: { exitCode: 1, stdout: '', stderr: 'hub: the tuner answer must be {"pick": [flag ids]}\n' },
  })

  expect(calls.map(call => call.args)).toEqual([
    'screen --json --band',
    'tuner ask',
    'tuner decide --answer -',
    `tuner give-back --since ${SINCE}`,
  ])
})

test('when the request holds no candidates, as when a chat decided first, the mod calls no model', async ($, on) => {
  const { calls, asked } = await startTuner($, on, answered(PICK), { request: { ...REQUEST, prompt: '', candidates: [] } })

  expect(calls.map(call => call.args)).toEqual(['screen --json --band', 'tuner ask'])
  expect(asked).toHaveLength(0)
})

test('the mod tries each list once, and a newer list gets its own try', async ($, on) => {
  let since = SINCE
  const { calls, asked, clock } = await startTuner($, on, answered('no idea'), { screen: () => waitingFor(since) })
  expect(asked).toHaveLength(1)

  await $.turn.complete(TURN)
  await clock.settle()
  expect(asked).toHaveLength(1)

  since = '2026-11-10T10:00:00Z'
  await $.turn.complete({ ...TURN, turnId: 't2' })
  await clock.settle()
  expect(asked).toHaveLength(2)
  expect(calls.map(call => call.args).filter(args => args.startsWith('tuner give-back'))).toEqual([
    `tuner give-back --since ${SINCE}`,
    'tuner give-back --since 2026-11-10T10:00:00Z',
  ])
})

test('with tuner.tune.side_call off the mod leaves the candidates to the chat', async ($, on) => {
  const { calls, asked } = await startTuner($, on, answered(PICK), { screen: () => waitingFor(SINCE, false) })

  expect(calls.map(call => call.args)).toEqual(['screen --json --band'])
  expect(asked).toHaveLength(0)
})

test('a session start and turn ends do not wait for the model, which answers at its time limit', async ($, on) => {
  const { calls, asked, clock } = await startTuner($, on, async (e, sleep) => {
    await sleep(e.timeoutMs ?? 0)
    return { isAnswered: false, reason: 'aborted', usage: USAGE }
  })
  expect(asked).toHaveLength(1)
  expect(calls.map(call => call.args)).toEqual(['screen --json --band', 'tuner ask'])

  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await ui.find({ type: 'Button', key: 'offer:researcher:turn on' })).toBeDefined()
  await $.turn.complete(TURN)
  await clock.settle()
  expect(calls.map(call => call.args)).toEqual(['screen --json --band', 'tuner ask', 'screen --json --band'])

  await clock.advance(20000)
  expect(calls.map(call => call.args).slice(-1)).toEqual([`tuner give-back --since ${SINCE}`])
  await ui.unmount()
})

// The task rows, as board.band_tasks builds them from the chats' task ledgers.
const BOARD_TASKS: NonNullable<HubScreen['board']['tasks']> = {
  rows: [
    { line: '! pick the retry limit · API · waits on you · next: write the retry test', cells: 70, state: 'needs_you' },
    { line: '● usage · DOCS · running', cells: 24, state: 'working' },
    { line: '○ write the retry test · API · queued', cells: 37, state: 'queued' },
    { line: '○ rebase the deck · LOBBY · queued', cells: 34, state: 'queued' },
  ],
  more: 2,
  more_line: '+2 queued · /hub board tasks',
}
const TASK_LINES = [...BOARD_TASKS.rows.map(task => task.line), BOARD_TASKS.more_line]
const CALM = { ...ZONE, question: null }

// The board with its task rows and no change or offer line, so only the tasks sit below the top row.
function withTasks(tasks: HubScreen['board']['tasks'], band: Partial<HubScreen['band']> = {}, away: number | null = null): HubScreen {
  const board = withBoard(CALM, 0, { notices: false, offers: false, tasks: true, ...band })
  return { ...board, board: { ...board.board, tasks }, away }
}

async function taskRows(ui: Awaited<ReturnType<Engine['ui']['mount']>>) {
  return (await ui.findAll({ type: 'Box' }))
    .filter(box => String(box.props.key ?? '').startsWith('task:'))
    .map(drawnText)
}

test("the band lists every chat's tasks under the top row, folds them after status_band.collapse_minutes, and a task that changes brings them back", async ($, on) => {
  const fake = { screen: withTasks(BOARD_TASKS) }
  const { clock } = await startWithTurns($, on, () => json(fake.screen))

  const ui = await $.ui.mount({ ...wide(120), surface: 'terminal' })
  expect(await row(ui, 'top')).toBe(`1 hub ── ${CALM.full}${ruleOf(71)}[ features ]`)
  expect(await taskRows(ui)).toEqual(TASK_LINES)
  // The task that waits on the user stands out, and a done task would be dim.
  expect((await ui.find({ type: 'Text', text: /pick the retry limit/ }))?.props.color).toBe('yellow')

  // collapse_minutes is 3, the default. After 2 minutes the rows are still there.
  await clock.advance(2 * MINUTE)
  expect(await taskRows(ui)).toEqual(TASK_LINES)
  await clock.advance(MINUTE)
  expect(await taskRows(ui)).toEqual([])
  expect(await row(ui, 'top')).toBe(`1 hub ── ${CALM.full}${ruleOf(71)}[ features ]`)

  // DOCS finishes usage, so at the next turn end the rows read differently and come back.
  fake.screen = withTasks({ ...BOARD_TASKS, rows: [BOARD_TASKS.rows[0], { line: '✓ usage · DOCS · done', cells: 21, state: 'done' }, ...BOARD_TASKS.rows.slice(2)] })
  await $.turn.complete(TURN)
  await clock.settle()
  expect((await taskRows(ui))[1]).toBe('✓ usage · DOCS · done')
  expect((await ui.find({ type: 'Text', text: /usage · DOCS · done/ }))?.props.dimColor).toBe(true)
  await clock.advance(3 * MINUTE)
  expect(await taskRows(ui)).toEqual([])
  await ui.unmount()
})

// A chat asked "deck order" with board task ask, so its ledger holds a waiting row, and it also keeps a later row.
// board.band_tasks leaves the later row out and does not count it, so the band gets only the waiting row and the work.
const STORED_TASKS: NonNullable<HubScreen['board']['tasks']> = {
  rows: [
    { line: '! deck order · WEB · waits on you · next: tidy the export', cells: 54, state: 'needs_you' },
    { line: '● ship the export · WEB · running', cells: 33, state: 'working' },
    { line: '○ tidy the export · WEB · queued', cells: 32, state: 'queued' },
  ],
  more: 0,
  more_line: null,
}

test('a waiting row a chat stored with board task ask is drawn yellow above its work, with no more line', async ($, on) => {
  const fake = { screen: withTasks(STORED_TASKS) }
  await startWithTurns($, on, () => json(fake.screen))

  const ui = await $.ui.mount({ ...wide(120), surface: 'terminal' })
  expect(await taskRows(ui)).toEqual(STORED_TASKS.rows.map(task => task.line))
  expect((await ui.find({ type: 'Text', text: /deck order · WEB · waits on you/ }))?.props.color).toBe('yellow')
  expect((await ui.find({ type: 'Text', text: /ship the export/ }))?.props.color).toBeUndefined()
  await ui.unmount()
})

test('while away_guard counts the user away the rows stay, and they fold a few minutes after the user is back', async ($, on) => {
  const leftAt = DAY9_NOW / 1000 - 600
  const fake = { screen: withTasks(BOARD_TASKS, {}, leftAt) }
  const { clock } = await startWithTurns($, on, () => json(fake.screen))

  const ui = await $.ui.mount({ ...wide(120), surface: 'terminal' })
  await clock.advance(30 * MINUTE)
  expect(await taskRows(ui)).toEqual(TASK_LINES)

  // The user types again, and the band reads at the end of that turn that they are no longer away.
  fake.screen = withTasks(BOARD_TASKS)
  await $.turn.complete(TURN)
  await clock.settle()
  await clock.advance(2 * MINUTE)
  expect(await taskRows(ui)).toEqual(TASK_LINES)
  await clock.advance(MINUTE)
  expect(await taskRows(ui)).toEqual([])
  await ui.unmount()
})

test('a change line that runs out does not bring the rows back, collapse_minutes 0 keeps every row, and a failure line never folds', async ($, on) => {
  const fake = { screen: withTasks(BOARD_TASKS, { notices: true, collapse_minutes: 4 }), fails: false }
  const { clock } = await startWithTurns($, on, () =>
    fake.fails ? { exitCode: 1, stdout: '', stderr: 'the step broke' } : json(fake.screen),
  )

  const ui = await $.ui.mount({ ...wide(120), surface: 'terminal' })
  expect(await row(ui, 'event')).toBe(`${TUNER_LINE}  [ undo ]`)
  expect(await taskRows(ui)).toEqual(TASK_LINES)
  // The tuner line runs out 3 minutes in, at 5 minutes old. A row that goes away is not new, so the
  // task rows keep their time and fold at 4 minutes.
  await clock.advance(3 * MINUTE)
  expect(await row(ui, 'event')).toBeUndefined()
  expect(await taskRows(ui)).toEqual(TASK_LINES)
  await clock.advance(MINUTE)
  expect(await taskRows(ui)).toEqual([])
  await $.turn.complete(TURN)
  await clock.settle()
  expect(await taskRows(ui)).toEqual([])

  fake.screen = withTasks(BOARD_TASKS, { collapse_minutes: 0 })
  await $.turn.complete(TURN)
  await clock.settle()
  await clock.advance(10 * MINUTE)
  expect(await taskRows(ui)).toEqual(TASK_LINES)

  fake.fails = true
  await $.turn.complete(TURN)
  await clock.settle()
  await clock.advance(10 * MINUTE)
  expect((await ui.find({ type: 'Text', text: /did not answer/ }))?.text).toBe('✗ hub did not answer: the step broke')
  await ui.unmount()
})

test('with an empty task ledger the band shows only its top row, with no empty task area', async ($, on) => {
  await start($, on, () => json(withTasks(null)))

  const ui = await $.ui.mount({ ...wide(120), surface: 'terminal' })
  expect(await row(ui, 'top')).toBe(`1 hub ── ${CALM.full}${ruleOf(71)}[ features ]`)
  expect(await row(ui, 'event')).toBeUndefined()
  expect(await taskRows(ui)).toEqual([])
  expect((await texts(ui)).filter(text => text.startsWith('+0'))).toEqual([])
  await ui.unmount()
})

test('with no other chats, an empty task ledger or folded rows still leave the top row with its features button', async ($, on) => {
  const fake = { screen: withTasks(null, { chats: false }) }
  const { clock } = await startWithTurns($, on, () => json(fake.screen))

  const ui = await $.ui.mount({ ...wide(120), surface: 'terminal' })
  const top = await row(ui, 'top')
  expect(top).toMatch(/^1 hub .*\[ features \]$/)
  expect(await row(ui, 'event')).toBeUndefined()
  expect(await taskRows(ui)).toEqual([])

  // The tasks come, then fold after 3 minutes. The top row stays the whole time.
  fake.screen = withTasks(BOARD_TASKS, { chats: false })
  await $.turn.complete(TURN)
  await clock.settle()
  expect(await taskRows(ui)).toEqual(TASK_LINES)
  await clock.advance(3 * MINUTE)
  expect(await taskRows(ui)).toEqual([])
  expect(await row(ui, 'top')).toBe(top)
  expect((await ui.findAll({ type: 'Button' })).map(button => button.props.key)).toEqual(['features'])
  await ui.unmount()
})

// The coordinator's schedule: every 30 seconds the coordinator's mod takes what is due from
// `hub schedule take`, sends each job to its chat, and saves with `hub schedule sent` whether it went
// out. The hooks below stand for the step's schedule verbs and for Claude Code's session.send and
// prompt.submit.
const SCHEDULE_TICK = 30000

type ScheduleSend = { fire: string; attempt: number; session: string; text: string }

const INSTA_SEND: ScheduleSend = { fire: 'daily-read-1a2b-202612080904', attempt: 1, session: 'insta-session', text: 'Run the daily unfollower read.' }
const WEB_SEND: ScheduleSend = { fire: 'weekly-report-3c4d-202612080904', attempt: 2, session: 'web-session', text: 'Write the weekly report.' }
const GONE_SEND: ScheduleSend = { fire: 'monday-note-5e6f-202612080904', attempt: 1, session: 'gone-session', text: 'Send the Monday note.' }

// Due work as `check --json` hands it out, with the id and attempt for `check sent`.
type DueSend = { id: string; attempt: number; session: string; text: string }
const GARDEN_DUE: DueSend = { id: '3f2a9c1b7d4e', attempt: 1, session: 'insta-session', text: 'Read the garden sensors.' }
const WEB_DUE: DueSend = { id: '8b1e4d7a2c9f', attempt: 2, session: 'web-session', text: 'Check the shop page.' }
const GONE_DUE: DueSend = { id: '5c7f0a3e6b2d', attempt: 1, session: 'gone-session', text: 'Send the Monday note.' }

const PROPOSED = {
  id: 'daily-read-1a2b',
  text: 'Add the job Daily read for INSTA, on the cron line 4 10 * * *, next at Tue 8 Dec 10:04?',
  buttons: ['Add', 'Do not add'],
}

// The schedule as the step keeps it. `sends` is what the next take hands out, once. `proposed` shows in
// every take until a pick removes it. `mark` is the screen's coordinator mark.
function scheduleFake() {
  const fake = {
    mark: true,
    coordinator: true,
    sends: [] as ScheduleSend[],
    proposed: null as typeof PROPOSED | null,
    // The periodic check. `periodic` is the screen's mark, which follows the upkeep switch, and `check` is what the
    // check prints. `due` is the due work the next check hands out, once.
    periodic: false,
    check: { coordinator: true, prompt: null as string | null },
    due: [] as DueSend[],
  }
  const answer = (args: string[]): Answer => {
    if (args[0] === 'check' && args[1] === 'sent') {
      return ok('')
    }
    if (args[0] === 'check') {
      const sends = fake.due
      fake.due = []
      return ok(`${JSON.stringify({ ...fake.check, sends })}\n`)
    }
    if (args[0] !== 'schedule') {
      return json({ ...DAY9, schedule: { coordinator: fake.mark }, periodic: { coordinator: fake.periodic } })
    }
    const [, verb, ...rest] = args
    if (verb === 'take') {
      const sends = fake.coordinator ? fake.sends : []
      fake.sends = []
      return ok(`${JSON.stringify({ coordinator: fake.coordinator, sends, dialog: fake.coordinator ? fake.proposed : null })}\n`)
    }
    if (verb === 'pick' && rest[0] === fake.proposed?.id) {
      fake.proposed = null
      return ok('')
    }
    if (verb === 'sent') {
      return ok('')
    }
    return { exitCode: 2, stdout: '', stderr: 'hub schedule: no such verb\n' }
  }
  return { fake, answer }
}

// Claude Code's session.send: INSTA takes the message, WEB's chat refuses it, and a send to a chat that
// is gone throws.
function chatsThatReceive(on: On) {
  const received: { to: string; text: string }[] = []
  on('session.send', (_, e) => {
    if (e.to.includes('gone-session')) {
      broken('session.send')
    }
    if (e.to.includes('web-session')) {
      return { isDelivered: false, reason: 'the recipient refused the message' }
    }
    received.push({ to: e.to, text: e.text })
    return { isDelivered: true }
  })
  return received
}

function scheduleCalls(calls: string[][]) {
  return stepArgs(calls).filter(args => args.startsWith('schedule '))
}

const TAKE = `schedule take --session ${HUB_SESSION} --json`

test('the coordinator sends each due job every 30 seconds, even in a main turn, and saves a failed send as refused', async ($, on) => {
  const { fake, answer } = scheduleFake()
  const received = chatsThatReceive(on)
  const { calls, clock } = await startRelay($, on, answer)

  await clock.advance(SCHEDULE_TICK - 1000)
  expect(scheduleCalls(calls)).toEqual([])

  fake.sends = [INSTA_SEND, WEB_SEND, GONE_SEND]
  await clock.advance(1000)
  await clock.settle()
  expect(received.map(one => one.text)).toEqual([INSTA_SEND.text])
  expect(received[0].to).toContain(INSTA_SEND.session)
  expect(scheduleCalls(calls)).toEqual([
    TAKE,
    `schedule sent ${INSTA_SEND.fire} 1 delivered`,
    `schedule sent ${WEB_SEND.fire} 2 refused --reason=the recipient refused the message`,
    // The test engine skips a hook that throws, so the call itself throws that nothing answers it.
    `schedule sent ${GONE_SEND.fire} 1 refused --reason=no implementation for session.send`,
  ])

  // A main turn does not hold the schedule back, and a second session start adds no second timer.
  await $.turn.start({ turnId: 't2', prompt: 'go' } as never)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await clock.settle()
  fake.sends = [{ ...INSTA_SEND, fire: 'daily-read-1a2b-202612090904' }]
  await clock.advance(SCHEDULE_TICK)
  await clock.settle()
  expect(received.map(one => one.text)).toEqual([INSTA_SEND.text, INSTA_SEND.text])
  expect(scheduleCalls(calls).filter(args => args === TAKE)).toHaveLength(2)
  expect(scheduleCalls(calls).at(-1)).toBe('schedule sent daily-read-1a2b-202612090904 1 delivered')
})

// A job for the coordinator's own chat. Claude Code refuses a session.send to the sending chat, so the mod
// submits the job as a prompt, and prompt.submit answers only once the prompt entered the chat.
const OWN_SEND: ScheduleSend = { fire: 'garden-check-7a8b-202612080904', attempt: 1, session: HUB_SESSION, text: 'Read the garden sensors.' }

type Submitted = { text: string; asUser: unknown; enter: () => void; drop: (reason: string) => void; fail: () => void }

// Each submitted prompt waits until the test lets it enter, drops it or makes it throw.
function promptsThatWait(on: On) {
  const submitted: Submitted[] = []
  on('prompt.submit', (_, e) =>
    new Promise((resolve, reject) => {
      submitted.push({
        text: e.text,
        asUser: (e.origin as { asUser?: true }).asUser ?? (e as { asUser?: true }).asUser,
        enter: () => resolve({ text: e.text }),
        drop: reason => resolve({ drop: reason }),
        fail: () => reject(new Error('prompt.submit broke')),
      })
    }),
  )
  return submitted
}

test("a job for the coordinator's own chat is submitted there as hub's prompt, and other chats' jobs do not wait for it", async ($, on) => {
  const { fake, answer } = scheduleFake()
  const received = chatsThatReceive(on)
  const submitted = promptsThatWait(on)
  const { calls, clock } = await startRelay($, on, answer)

  fake.sends = [OWN_SEND, INSTA_SEND]
  await clock.advance(SCHEDULE_TICK)
  await clock.settle()
  const saved = [TAKE, `schedule sent ${OWN_SEND.fire} 1 delivered`, `schedule sent ${INSTA_SEND.fire} 1 delivered`]
  expect(submitted.map(one => [one.text, one.asUser])).toEqual([[OWN_SEND.text, undefined]])
  expect(received.map(one => one.text)).toEqual([INSTA_SEND.text])
  expect(scheduleCalls(calls)).toEqual(saved)

  // The next take runs while the prompt still waits, and nothing more is saved once it enters.
  await clock.advance(SCHEDULE_TICK)
  await clock.settle()
  submitted[0].enter()
  await clock.settle()
  expect(submitted).toHaveLength(1)
  expect(scheduleCalls(calls)).toEqual([...saved, TAKE])
})

test("a prompt that Claude Code drops or fails in the coordinator's own chat is saved as refused, after the delivered save", async ($, on) => {
  const { fake, answer } = scheduleFake()
  const submitted = promptsThatWait(on)
  let release = () => {}
  const held = new Promise<void>(resolve => {
    release = resolve
  })
  const { calls, clock } = await startRelay($, on, async args => {
    if (args[1] === 'sent' && args[4] === 'delivered' && args[3] === '1') {
      await held
    }
    return answer(args)
  })

  fake.sends = [OWN_SEND]
  await clock.advance(SCHEDULE_TICK)
  await clock.settle()
  submitted[0].drop('a Stop stands')
  await clock.settle()
  expect(scheduleCalls(calls)).toEqual([TAKE, `schedule sent ${OWN_SEND.fire} 1 delivered`])
  release()
  await clock.settle()
  expect(scheduleCalls(calls).slice(2)).toEqual([`schedule sent ${OWN_SEND.fire} 1 refused --reason=a Stop stands`])

  // The step hands the job out again, and this time the call throws long after the save.
  fake.sends = [{ ...OWN_SEND, attempt: 2 }]
  await clock.advance(SCHEDULE_TICK)
  await clock.settle()
  submitted[1].fail()
  await clock.settle()
  expect(scheduleCalls(calls).slice(3)).toEqual([
    TAKE,
    `schedule sent ${OWN_SEND.fire} 2 delivered`,
    `schedule sent ${OWN_SEND.fire} 2 refused --reason=no implementation for prompt.submit`,
  ])
})

test("on a Claude Code that can not submit a prompt, the coordinator's own job ends as refused and nothing throws", async () => {
  for (const prompt of [undefined, {}]) {
    const calls: string[][] = []
    const run = async (argv: string[]) => {
      calls.push(argv)
      return ok('')
    }
    await submitJob({ plugin: { root: '/hub' }, process: { run }, prompt } as never, OWN_SEND)
    await new Promise(resolve => setTimeout(resolve, 0))
    const saved = scheduleCalls(calls)
    expect(saved).toHaveLength(2)
    expect(saved[0]).toBe(`schedule sent ${OWN_SEND.fire} 1 delivered`)
    expect(saved[1]).toMatch(/^schedule sent garden-check-7a8b-202612080904 1 refused --reason=.*submit/)
  }
})

test('a refused send carries a short reason with no control characters, and no reason at all when there is none', async ($, on) => {
  const { fake, answer } = scheduleFake()
  const submitted = promptsThatWait(on)
  const { calls, clock } = await startRelay($, on, answer)

  const reasons = ['', '\u0000\n', 'held\u0000by\na hook\u001b[31m', 'x'.repeat(4000)]
  fake.sends = reasons.map((_, place) => ({ ...OWN_SEND, attempt: place + 1 }))
  await clock.advance(SCHEDULE_TICK)
  await clock.settle()
  expect(submitted).toHaveLength(reasons.length)
  for (const [place, reason] of reasons.entries()) {
    submitted[place].drop(reason)
    await clock.settle()
  }
  const refused = calls.map(argv => argv.slice(4)).filter(args => args.includes('refused'))
  expect(refused).toEqual([
    ['sent', OWN_SEND.fire, '1', 'refused'],
    ['sent', OWN_SEND.fire, '2', 'refused'],
    ['sent', OWN_SEND.fire, '3', 'refused', '--reason=held by a hook [31m'],
    ['sent', OWN_SEND.fire, '4', 'refused', `--reason=${'x'.repeat(500)}`],
  ])
})

test('the add dialog shows only while the coordinator is idle, one at a time, and its answer is picked once', async ($, on) => {
  const { fake, answer } = scheduleFake()
  chatsThatReceive(on)
  fake.proposed = PROPOSED
  const box = { draft: 'half a sentence', fails: false }
  const { asked, calls, clock } = await startRelay($, on, answer, box)

  await clock.advance(SCHEDULE_TICK)
  await clock.settle()
  expect(scheduleCalls(calls)).toEqual([TAKE])
  expect(asked).toEqual([])

  box.draft = ''
  await $.turn.start({ turnId: 't2', prompt: 'go' } as never)
  await clock.advance(SCHEDULE_TICK)
  await clock.settle()
  expect(asked).toEqual([])

  await $.turn.complete(TURN)
  await clock.settle()
  await clock.advance(SCHEDULE_TICK)
  await clock.settle()
  expect(asked.map(one => [one.question, one.options])).toEqual([[PROPOSED.text, PROPOSED.buttons]])

  // Closed without a pick, it stays away until the next main turn ends, and nothing is picked.
  asked[0].reply(null)
  await clock.settle()
  await clock.advance(2 * SCHEDULE_TICK)
  await clock.settle()
  expect(asked).toHaveLength(1)
  await $.turn.complete(TURN)
  await clock.settle()
  await clock.advance(SCHEDULE_TICK)
  await clock.settle()
  expect(asked).toHaveLength(2)

  // The dialog stays open over the next take, and no second one opens.
  await clock.advance(SCHEDULE_TICK)
  await clock.settle()
  expect(asked).toHaveLength(2)

  asked[1].reply('Add')
  await clock.settle()
  await clock.advance(2 * SCHEDULE_TICK)
  await clock.settle()
  expect(scheduleCalls(calls).filter(args => args.startsWith('schedule pick'))).toEqual([`schedule pick ${PROPOSED.id} Add`])
  expect(asked).toHaveLength(2)
})

test('a chat without the coordinator mark runs no schedule timer, and the timer stops when the mark goes or the session ends', async ($, on) => {
  const { fake, answer } = scheduleFake()
  chatsThatReceive(on)
  on('session.end', (_, e) => ({ sessionId: e.sessionId }))
  fake.mark = false
  const { calls, clock } = await startRelay($, on, answer)

  await clock.advance(3 * SCHEDULE_TICK)
  await clock.settle()
  expect(scheduleCalls(calls)).toEqual([])

  fake.mark = true
  await $.turn.complete(TURN)
  await clock.settle()
  await clock.advance(SCHEDULE_TICK)
  await clock.settle()
  expect(scheduleCalls(calls)).toEqual([TAKE])

  fake.mark = false
  await $.turn.complete(TURN)
  await clock.settle()
  await clock.advance(3 * SCHEDULE_TICK)
  await clock.settle()
  expect(scheduleCalls(calls)).toEqual([TAKE])

  fake.mark = true
  await $.turn.complete(TURN)
  await clock.settle()
  // /clear ends the conversation but not the chat, so the due jobs go on without a turn.
  await $.session.end({ reason: 'clear', sessionId: HUB_SESSION } as never)
  await clock.advance(SCHEDULE_TICK)
  await clock.settle()
  expect(scheduleCalls(calls)).toEqual([TAKE, TAKE])

  await $.session.end({ reason: 'prompt_input_exit', sessionId: HUB_SESSION } as never)
  await clock.advance(3 * SCHEDULE_TICK)
  await clock.settle()
  expect(scheduleCalls(calls)).toEqual([TAKE, TAKE])
})

const CHECK = `check --session ${HUB_SESSION} --json`
const PERIODIC_PROMPT = "From hub's periodic check, not typed by the user."

function checkCalls(calls: string[][]) {
  return stepArgs(calls).filter(args => args.startsWith('check '))
}

const CHECK_BUSY = `${CHECK} --busy`
const CHECK_TYPED = `${CHECK} --busy --typed`

test('the periodic check runs every five minutes, with --busy while the coordinator is not idle, --typed while its box has text, and one prompt waits at a time', async ($, on) => {
  const { fake, answer } = scheduleFake()
  chatsThatReceive(on)
  const submitted = promptsThatWait(on)
  fake.mark = false
  fake.periodic = true
  fake.check.prompt = PERIODIC_PROMPT
  const box = { draft: 'half a sentence', fails: false }
  const { calls, clock } = await startRelay($, on, answer, box)

  // The timer runs for the check alone, takes no job without the schedule's mark, and checks on the tenth tick.
  await clock.advance(9 * SCHEDULE_TICK)
  await clock.settle()
  expect(checkCalls(calls)).toEqual([])
  expect(scheduleCalls(calls)).toEqual([])

  // A draft in the prompt box makes the check busy and typed, and a main turn makes it busy. A busy check submits
  // no prompt.
  await clock.advance(SCHEDULE_TICK)
  await clock.settle()
  expect(checkCalls(calls)).toEqual([CHECK_TYPED])
  box.draft = ''
  await $.turn.start({ turnId: 't2', prompt: 'go' } as never)
  await clock.advance(10 * SCHEDULE_TICK)
  await clock.settle()
  expect(checkCalls(calls)).toEqual([CHECK_TYPED, CHECK_BUSY])
  expect(submitted).toEqual([])

  await $.turn.complete(TURN)
  await clock.settle()
  await clock.advance(10 * SCHEDULE_TICK)
  await clock.settle()
  expect(checkCalls(calls)).toEqual([CHECK_TYPED, CHECK_BUSY, CHECK])
  expect(submitted.map(one => [one.text, one.asUser])).toEqual([[PERIODIC_PROMPT, undefined]])

  // While that prompt waits to enter, the check runs busy and nothing more is submitted.
  await clock.advance(10 * SCHEDULE_TICK)
  await clock.settle()
  expect(checkCalls(calls)).toEqual([CHECK_TYPED, CHECK_BUSY, CHECK, CHECK_BUSY])
  expect(submitted).toHaveLength(1)

  submitted[0].enter()
  await clock.settle()
  await clock.advance(10 * SCHEDULE_TICK)
  await clock.settle()
  expect(checkCalls(calls)).toEqual([CHECK_TYPED, CHECK_BUSY, CHECK, CHECK_BUSY, CHECK])
  expect(submitted).toHaveLength(2)

  // A check that says this is no coordinator stops the timer, since the schedule's mark is off too.
  submitted[1].enter()
  fake.check = { coordinator: false, prompt: null }
  await clock.advance(10 * SCHEDULE_TICK)
  await clock.settle()
  await clock.advance(20 * SCHEDULE_TICK)
  await clock.settle()
  expect(checkCalls(calls)).toEqual([CHECK_TYPED, CHECK_BUSY, CHECK, CHECK_BUSY, CHECK, CHECK])
  expect(submitted).toHaveLength(2)
})

test('a coordinator in a main turn that never ends still sends its due work, one message at a time, and reports each one', async ($, on) => {
  const { fake, answer } = scheduleFake()
  const received = chatsThatReceive(on)
  const submitted = promptsThatWait(on)
  fake.mark = false
  fake.periodic = true
  fake.check.prompt = PERIODIC_PROMPT
  const { calls, clock } = await startRelay($, on, answer)

  await $.turn.start({ turnId: 't2', prompt: 'go' } as never)
  fake.due = [GARDEN_DUE, WEB_DUE, GONE_DUE]
  await clock.advance(10 * SCHEDULE_TICK)
  await clock.settle()
  expect(received.map(one => one.text)).toEqual([GARDEN_DUE.text])
  expect(received[0].to).toContain(GARDEN_DUE.session)
  expect(checkCalls(calls)).toEqual([
    CHECK_BUSY,
    `check sent ${GARDEN_DUE.id} 1 delivered`,
    `check sent ${WEB_DUE.id} 2 refused`,
    `check sent ${GONE_DUE.id} 1 refused`,
  ])
  // The check printed a prompt, but a busy chat gets none.
  expect(submitted).toEqual([])

  // Five minutes on, still in the turn, the check runs again and sends only what it hands out this time.
  fake.due = [{ ...WEB_DUE, attempt: 3 }]
  await clock.advance(10 * SCHEDULE_TICK)
  await clock.settle()
  expect(checkCalls(calls).slice(4)).toEqual([CHECK_BUSY, `check sent ${WEB_DUE.id} 3 refused`])
  expect(received).toHaveLength(1)
  expect(submitted).toEqual([])

  // Once the turn ends, the next check is idle and submits its prompt.
  await $.turn.complete(TURN)
  await clock.settle()
  await clock.advance(10 * SCHEDULE_TICK)
  await clock.settle()
  expect(checkCalls(calls).slice(6)).toEqual([CHECK])
  expect(submitted.map(one => one.text)).toEqual([PERIODIC_PROMPT])
})

test('with upkeep off the mod runs no check, even while the schedule runs, and the check starts when upkeep comes on', async ($, on) => {
  const { fake, answer } = scheduleFake()
  const received = chatsThatReceive(on)
  fake.mark = true
  fake.periodic = false
  fake.due = [GARDEN_DUE]
  const { calls, clock } = await startRelay($, on, answer)

  await clock.advance(20 * SCHEDULE_TICK)
  await clock.settle()
  expect(scheduleCalls(calls)).toHaveLength(20)
  expect(checkCalls(calls)).toEqual([])
  expect(received).toEqual([])

  fake.periodic = true
  await $.turn.complete(TURN)
  await clock.settle()
  await clock.advance(10 * SCHEDULE_TICK)
  await clock.settle()
  expect(checkCalls(calls)).toEqual([CHECK, `check sent ${GARDEN_DUE.id} 1 delivered`])
  expect(received.map(one => one.text)).toEqual([GARDEN_DUE.text])

  fake.periodic = false
  fake.due = [{ ...GARDEN_DUE, attempt: 2 }]
  await $.turn.complete(TURN)
  await clock.settle()
  await clock.advance(20 * SCHEDULE_TICK)
  await clock.settle()
  expect(checkCalls(calls)).toEqual([CHECK, `check sent ${GARDEN_DUE.id} 1 delivered`])
  expect(received).toHaveLength(1)
})

test('a periodic prompt is not submitted when the user starts typing while the check runs', async ($, on) => {
  const { fake, answer } = scheduleFake()
  chatsThatReceive(on)
  const submitted = promptsThatWait(on)
  fake.mark = false
  fake.periodic = true
  fake.check.prompt = PERIODIC_PROMPT
  const box = { draft: '', fails: false }
  const user = { typesDuringCheck: true }
  const typing = (args: string[]) => {
    if (args[0] === 'check' && user.typesDuringCheck) {
      box.draft = 'the beds'
    }
    return answer(args)
  }
  const { calls, clock } = await startRelay($, on, typing, box)

  await clock.advance(10 * SCHEDULE_TICK)
  await clock.settle()
  expect(checkCalls(calls)).toEqual([CHECK])
  expect(submitted).toEqual([])

  // Once the box is empty again and the user does not type, the next check submits its prompt as usual.
  box.draft = ''
  user.typesDuringCheck = false
  await clock.advance(10 * SCHEDULE_TICK)
  await clock.settle()
  expect(checkCalls(calls)).toEqual([CHECK, CHECK])
  expect(submitted.map(one => one.text)).toEqual([PERIODIC_PROMPT])
})

// Alarm rows: the step's alarm block, worst first, drawn under the top row in every chat.

function alarmButton(id: string, action: string, label: string, prints = false) {
  return { action, label, args: ['alarm', 'act', id, action], prints }
}

const BLOCKED_ROW = {
  id: 'schedule:daily-read',
  level: 'blocked' as const,
  text: '⊘ the daily read waits for you since 10:04',
  cells: 42,
  buttons: [alarmButton('schedule:daily-read', 'run_now', 'Run now'), alarmButton('schedule:daily-read', 'later', 'Later')],
}
const ERROR_ROW = {
  id: 'schedule:career',
  level: 'error' as const,
  text: '✗ the career read failed: exit code 2',
  cells: 36,
  buttons: [alarmButton('schedule:career', 'open', 'Open', true), alarmButton('schedule:career', 'dismiss', 'Dismiss')],
}
const WARNING_ROW = {
  id: 'schedule:late',
  level: 'warning' as const,
  text: '⚠ the instagram read ran 12 minutes late',
  cells: 40,
  buttons: [alarmButton('schedule:late', 'dismiss', 'Dismiss')],
}
const ALARM_LINE = '⊘1 ✗2 ⚠2 · ⊘ the daily read waits for…'
const ALARMS: HubScreen['alarms'] = {
  ...DAY9.alarms,
  rows: [BLOCKED_ROW, ERROR_ROW, WARNING_ROW],
  more: '+2 more · /hub alarms',
  counts: { blocked: 1, error: 2, warning: 2 },
  counts_text: '⊘1 ✗2 ⚠2',
  counts_cells: 8,
  line: ALARM_LINE,
}
const CAREER_CARD = '✗ CAREER  the career read failed\n'

// The day 9 model (its tuner line has an undo button) with these alarms.
function withAlarms(alarms: HubScreen['alarms'], band: Partial<HubScreen['band']> = {}): HubScreen {
  const screen = withBoard(null, 0, band)
  return { ...screen, alarms }
}

// The keys of the band's rows from top to bottom.
async function rowKeys(ui: Awaited<ReturnType<Engine['ui']['mount']>>) {
  const band = await ui.find({ type: 'Box' })
  return (band?.children ?? []).map(child => String((child as FoundElement).props?.key ?? ''))
}

function alarmAnswer(screen: () => HubScreen) {
  return (args: string[]) => {
    if (args[0] === 'alarm') {
      return args[3] === 'open' ? ok(CAREER_CARD) : ok('')
    }
    return json(screen())
  }
}

test('open alarms show as rows under the counts, worst first, with their buttons, and a press runs the alarm step', async ($, on) => {
  const logged: string[] = []
  on('ui.log', (_, e) => {
    logged.push(e.text)
    return { value: undefined }
  })
  const calls = await start($, on, alarmAnswer(() => withAlarms(ALARMS)))
  const ui = await $.ui.mount({ ...wide(120), surface: 'terminal' })

  const countsShowEachLevelBeforeFeatures = async () => {
    expect(await row(ui, 'top')).toBe(`1 hub${ruleOf(92)}⊘1 ✗2 ⚠2 [ features ]`)
    expect((await ui.find({ type: 'Text', text: '⊘1 ✗2 ⚠2' }))?.props.color).toBe('red')
  }
  const alarmRowsSitBetweenTheTopRowAndTheEvent = async () => {
    expect(await rowKeys(ui)).toEqual([
      'top',
      `alarm:${BLOCKED_ROW.id}`,
      `alarm:${ERROR_ROW.id}`,
      `alarm:${WARNING_ROW.id}`,
      'alarm:more',
      'event',
    ])
    const drawn = await Promise.all(
      [BLOCKED_ROW, ERROR_ROW, WARNING_ROW].map(async alarm => drawnText(await ui.find({ type: 'Box', key: `alarm:${alarm.id}` }))),
    )
    expect(drawn).toEqual([
      `${BLOCKED_ROW.text}  ctrl+x g: run now  l: later`,
      `${ERROR_ROW.text}  ctrl+x p: open  q: dismiss`,
      `${WARNING_ROW.text}  ctrl+x u: dismiss`,
    ])
    const more = await ui.find({ type: 'Text', text: '+2 more · /hub alarms' })
    expect(more?.props.dimColor).toBe(true)
  }
  const eachAlarmRowTakesItsOwnLettersAndTheEventKeepsItsDigit = async () => {
    const buttons = await ui.findAll({ type: 'Button' })
    expect(buttons.map(button => [button.props.label, button.props.hotkey])).toEqual([
      ['features', 'f'],
      ['run now', 'g'],
      ['later', 'l'],
      ['open', 'p'],
      ['dismiss', 'q'],
      ['dismiss', 'u'],
      ['undo', '2'],
    ])
    expect((await ui.find({ type: 'Text', text: 'ctrl+x' }))?.props.dimColor).toBe(true)
  }
  const runNowRunsTheAlarmStepAndRereadsTheScreen = async () => {
    await ui.press({ key: `${BLOCKED_ROW.id}:run_now` })
    expect(stepArgs(calls).slice(-2)).toEqual([`alarm act ${BLOCKED_ROW.id} run_now`, 'screen --json --band'])
  }
  const openRunsTheAlarmsOpenStep = async () => {
    await ui.press({ key: `${ERROR_ROW.id}:open` })
    expect(stepArgs(calls).slice(-1)).toEqual([`alarm act ${ERROR_ROW.id} open`])
  }

  await countsShowEachLevelBeforeFeatures()
  await alarmRowsSitBetweenTheTopRowAndTheEvent()
  await eachAlarmRowTakesItsOwnLettersAndTheEventKeepsItsDigit()
  await runNowRunsTheAlarmStepAndRereadsTheScreen()
  await openRunsTheAlarmsOpenStep()
  await ui.unmount()
})

// What Open prints: one line when the chat's tab came to the front, else the alarm in full after a line that says why.
const MOVED_TO_SHED = 'hub brought the chat SHED to the front.'
const SHED_IN_FULL =
  'The chat SHED has no tab hub can bring to the front, so here is the alarm in full.\n' +
  '✗ the shed backup failed: exit code 2 after the site asked for a sign in again\n' +
  'Error means something hub runs failed. It stays until the cause is gone or you dismiss it.\n' +
  '/hub alarm dismiss 3f0a dismisses it in every chat.\n'

test('a click or a ctrl+x key on Open always shows something: a toast when the tab came up, else the alarm in full in a dialog whose Dismiss works', async ($, on) => {
  const fake = { printed: MOVED_TO_SHED, pick: 'Dismiss' as string | null }
  const toasts: string[] = []
  const logged: string[] = []
  const asked: [string, string[]][] = []
  on('ui.toast', (_, e) => {
    toasts.push(e.text)
    return { value: undefined }
  })
  on('ui.log', (_, e) => {
    logged.push(e.text)
    return { value: undefined }
  })
  type Questions = { question: string; options: { label: string }[] }[]
  on('tool.call', { tool: 'AskUserQuestion' }, (_, e) => {
    const question = (e.questions as unknown as Questions)[0]
    asked.push([question.question, question.options.map(option => option.label)])
    return fake.pick === null
      ? { deny: 'The user dismissed the dialog.' }
      : ({ result: { questions: e.questions, answers: { [question.question]: fake.pick } } } as never)
  })
  const calls = await start($, on, args => {
    if (args[0] === 'alarm') {
      return args[3] === 'open' ? ok(fake.printed) : ok('')
    }
    return json(withAlarms(ALARMS))
  })
  const ui = await $.ui.mount({ ...wide(120), surface: 'terminal', viewport: { columns: 120, rows: 40, isFullscreen: true } })

  const aClickThatBringsTheTabUpSaysSoInAToast = async () => {
    await ui.press({ key: `${ERROR_ROW.id}:open` })
    expect(stepArgs(calls).slice(-1)).toEqual([`alarm act ${ERROR_ROW.id} open`])
    expect(toasts).toEqual([MOVED_TO_SHED])
    expect(asked).toEqual([])
  }
  const aClickWithNoTabShowsTheAlarmInFullInADialog = async () => {
    fake.printed = SHED_IN_FULL
    fake.pick = null
    await ui.press({ key: `${ERROR_ROW.id}:open` })
    expect(asked).toEqual([[SHED_IN_FULL.trimEnd(), ['Dismiss', 'Close']]])
    expect(stepArgs(calls).slice(-1)).toEqual([`alarm act ${ERROR_ROW.id} open`])
  }
  // The test engine raises no ui.key and has no clock or process. So the key goes straight to the imported hook,
  // with a stand-in engine as in startKeyed. Its steps answer as hub's step would, and a screen read never ends.
  const theCtrlXKeyShowsTheSameDialogAndItsDismissDismissesTheAlarm = async () => {
    noteAlarmChords(alarmLines(ALARMS, 120, true))
    const pressed: string[] = []
    const passed: string[] = []
    const engine = {
      plugin: { root: '/hub' },
      process: {
        run: (argv: string[]) => {
          const args = argv.slice(3)
          pressed.push(args.join(' '))
          if (args[0] !== 'alarm') {
            return new Promise(() => undefined)
          }
          return Promise.resolve(args[3] === 'open' ? ok(SHED_IN_FULL) : ok(''))
        },
      },
      clock: { after: (_ms: number, run: () => void) => run() },
      ui: {
        ask: async (question: string, options: string[]) => {
          asked.push([question, options])
          return 'Dismiss'
        },
        toast: (text: string) => toasts.push(text),
        log: (text: string) => logged.push(text),
      },
    }
    const answer = await pressAlarmKey(engine as never, { component: 'Prompt', requestId: 'site:prompt', key: 'ctrl+x p' } as never, (async (e: { key: string }) => {
      passed.push(e.key)
      return {}
    }) as never)
    expect(answer).toEqual({})
    for (let wait = 0; wait < 20 && !pressed.includes(`alarm act ${ERROR_ROW.id} dismiss`); wait++) {
      await new Promise(resolve => setTimeout(resolve, 10))
    }
    expect(passed).toEqual([])
    expect(asked).toHaveLength(2)
    expect(asked.at(-1)).toEqual([SHED_IN_FULL.trimEnd(), ['Dismiss', 'Close']])
    expect(pressed.slice(0, 2)).toEqual([`alarm act ${ERROR_ROW.id} open`, `alarm act ${ERROR_ROW.id} dismiss`])
    expect(logged).toEqual([])
    return { pressed, engine }
  }
  // Here the band's reread after that Dismiss never ends. The dialog still closed with the pick, so the next
  // Open shows a dialog again, puts nothing in the transcript, and the Dismiss picked there runs too.
  const afterDismissTheNextOpenShowsADialogAgain = async ({ pressed, engine }: Awaited<ReturnType<typeof theCtrlXKeyShowsTheSameDialogAndItsDismissDismissesTheAlarm>>) => {
    const pressedBefore = pressed.length
    await pressAlarmKey(engine as never, { component: 'Prompt', requestId: 'site:prompt', key: 'ctrl+x p' } as never, (async () => ({})) as never)
    for (let wait = 0; wait < 20 && !pressed.slice(pressedBefore).includes(`alarm act ${ERROR_ROW.id} dismiss`); wait++) {
      await new Promise(resolve => setTimeout(resolve, 10))
    }
    expect(pressed.slice(pressedBefore)).toEqual([`alarm act ${ERROR_ROW.id} open`, `alarm act ${ERROR_ROW.id} dismiss`])
    expect(asked).toHaveLength(3)
    expect(asked.at(-1)).toEqual([SHED_IN_FULL.trimEnd(), ['Dismiss', 'Close']])
    expect(logged).toEqual([])
    expect(toasts).toEqual([MOVED_TO_SHED])
  }

  await aClickThatBringsTheTabUpSaysSoInAToast()
  await aClickWithNoTabShowsTheAlarmInFullInADialog()
  await afterDismissTheNextOpenShowsADialogAgain(await theCtrlXKeyShowsTheSameDialogAndItsDismissDismissesTheAlarm())
  await ui.unmount()
})

// A second Open while the first one's dialog is up does not wait behind it. The stand-in engine is the one the ctrl+x
// step above uses, and each dialog stays up until the scenario closes it.
test('a second Open while the alarm dialog is up puts the alarm in full in the transcript, and a toast says where it went', async () => {
  noteAlarmChords(alarmLines(ALARMS, 120, true))
  const pressed: string[] = []
  const asked: string[] = []
  const toasts: string[] = []
  const logged: string[] = []
  let closeDialog: (label: string) => void = () => undefined
  const engine = {
    plugin: { root: '/hub' },
    process: {
      run: (argv: string[]) => {
        const args = argv.slice(3)
        pressed.push(args.join(' '))
        return args[0] === 'alarm' ? Promise.resolve(ok(SHED_IN_FULL)) : new Promise(() => undefined)
      },
    },
    clock: { after: (_ms: number, run: () => void) => run() },
    ui: {
      ask: (question: string) => {
        asked.push(question)
        return new Promise<string>(resolve => {
          closeDialog = resolve
        })
      },
      toast: (text: string) => toasts.push(text),
      log: (text: string) => logged.push(text),
    },
  }
  const pressOpen = () =>
    pressAlarmKey(engine as never, { component: 'Prompt', requestId: 'site:prompt', key: 'ctrl+x p' } as never, (async () => ({})) as never)
  const until = async (done: () => boolean) => {
    for (let wait = 0; wait < 20 && !done(); wait++) {
      await new Promise(resolve => setTimeout(resolve, 10))
    }
  }

  const theFirstOpenShowsTheAlarmInADialog = async () => {
    await pressOpen()
    await until(() => asked.length === 1)
    expect(asked).toEqual([SHED_IN_FULL.trimEnd()])
  }
  const aSecondOpenMeanwhileGoesToTheTranscriptAndAToastSaysWhere = async () => {
    await pressOpen()
    await until(() => toasts.length === 1)
    expect(pressed).toEqual([`alarm act ${ERROR_ROW.id} open`, `alarm act ${ERROR_ROW.id} open`])
    expect(asked).toHaveLength(1)
    expect(logged).toEqual([SHED_IN_FULL.trimEnd()])
    expect(toasts).toEqual([IN_TRANSCRIPT_TEXT])
  }
  const afterCloseTheNextOpenShowsADialogAgain = async () => {
    closeDialog(CLOSE_LABEL)
    await new Promise(resolve => setTimeout(resolve, 10))
    await pressOpen()
    await until(() => asked.length === 2)
    expect(asked).toEqual([SHED_IN_FULL.trimEnd(), SHED_IN_FULL.trimEnd()])
    expect(toasts).toEqual([IN_TRANSCRIPT_TEXT])
    closeDialog(CLOSE_LABEL)
    await new Promise(resolve => setTimeout(resolve, 10))
  }

  await theFirstOpenShowsTheAlarmInADialog()
  await aSecondOpenMeanwhileGoesToTheTranscriptAndAToastSaysWhere()
  await afterCloseTheNextOpenShowsADialogAgain()
})

test('alarm rows never fold with the event and task rows, and the counts stay yellow while only warnings are open', async ($, on) => {
  const warnings = { ...DAY9.alarms, rows: [WARNING_ROW], counts: { blocked: 0, error: 0, warning: 1 }, counts_text: '⚠1', counts_cells: 2, line: '⚠1 · ⚠ the instagram read ran 12 minutes…' }
  const clock = mock.clock(on, { now: DAY9_NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('command.register', (_, e) => ({ value: { command: e.name } }))
  on('process.run', () => ({ value: json(withAlarms(warnings, { collapse_minutes: 1 })) }))
  on('turn.complete', () => ({ text: '' }))
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await clock.settle()

  await clock.advance(30 * MINUTE)
  await $.turn.complete(TURN)
  await clock.settle()
  const ui = await $.ui.mount({ ...wide(120), surface: 'terminal' })
  expect(await row(ui, 'event')).toBeUndefined()
  expect((await rowKeys(ui)).filter(key => key.startsWith('alarm:'))).toEqual([`alarm:${WARNING_ROW.id}`])
  expect((await ui.find({ type: 'Text', text: '⚠1' }))?.props.color).toBe('yellow')
  await ui.unmount()
})

test('while a dialog is open the band keeps only its top row, and the dialog carries the short alarm line', async ($, on) => {
  const replies: ((label: string) => void)[] = []
  on('tool.call', { tool: 'AskUserQuestion' }, (_, e) => new Promise(resolve => {
    replies.push(label => resolve({ result: { questions: e.questions, answers: { [e.questions[0].question]: label } } }))
  }))
  const clock = mock.clock(on, { now: DAY9_NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('command.register', (_, e) => ({ value: { command: e.name } }))
  on('process.run', (_, e) => ({ value: alarmAnswer(() => withAlarms(ALARMS))(e.argv.slice(3)) }))
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await clock.settle()
  const band = await $.ui.mount({ ...wide(120), surface: 'terminal' })
  expect(await rowKeys(band)).toContain(`alarm:${BLOCKED_ROW.id}`)

  const question = $.tool.call({
    tool: 'AskUserQuestion',
    questions: [{ question: 'Which branch?', header: 'Branch', multiSelect: false, options: [{ label: 'main' }, { label: 'dev' }] }],
  })
  await clock.settle()
  expect(await rowKeys(band)).toEqual(['top'])
  const dialog = await $.ui.mount({ plugin: 'hub', component: 'AskUserQuestion', props: { tool: 'AskUserQuestion', questions: [] }, surface: 'terminal' })
  expect((await dialog.find({ type: 'Text', text: ALARM_LINE }))?.text).toBe(ALARM_LINE)
  await dialog.unmount()

  replies[0]('main')
  await question
  await clock.settle()
  expect(await rowKeys(band)).toContain(`alarm:${BLOCKED_ROW.id}`)
  await band.unmount()
})

test('with the band off, collapsed or under a survey, the short alarm line goes to the status line, and leaves it when no alarm is open', async ($, on) => {
  const statuses: (string | undefined)[] = []
  on('ui.status', (_, e) => {
    statuses.push(e.text)
    return { value: undefined }
  })
  let screen = withAlarms(ALARMS, { runs: false })
  const clock = mock.clock(on, { now: DAY9_NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('command.register', (_, e) => ({ value: { command: e.name } }))
  on('process.run', () => ({ value: json(screen) }))
  on('turn.complete', () => ({ text: '' }))
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await clock.settle()

  const bandOff = await $.ui.mount({ ...BAND, surface: 'terminal' })
  await clock.settle()
  expect(statuses).toEqual([ALARM_LINE])
  await bandOff.unmount()

  screen = withAlarms(DAY9.alarms, { runs: false })
  await $.turn.complete(TURN)
  await clock.settle()
  const quiet = await $.ui.mount({ ...BAND, surface: 'terminal' })
  await clock.settle()
  expect(statuses).toEqual([ALARM_LINE, undefined])
  await quiet.unmount()

  screen = withAlarms(ALARMS)
  await $.turn.complete(TURN)
  await clock.settle()
  const collapsed = await $.ui.mount({ ...BAND, props: { ...BAND.props, isCollapsed: true }, surface: 'terminal' })
  await clock.settle()
  expect(statuses).toEqual([ALARM_LINE, undefined, ALARM_LINE])
  await collapsed.unmount()

  const open = await $.ui.mount({ ...BAND, surface: 'terminal' })
  await clock.settle()
  expect(statuses).toEqual([ALARM_LINE, undefined, ALARM_LINE, undefined])
  await open.unmount()

  const survey = await $.ui.mount({ ...BAND, props: { ...BAND.props, hasSurvey: true }, surface: 'terminal' })
  await clock.settle()
  expect(statuses).toEqual([ALARM_LINE, undefined, ALARM_LINE, undefined, ALARM_LINE])
  await survey.unmount()
})

test('/hub alarms only reads, so it answers a request that did not come from the user', async ($, on) => {
  const listing = '⊘ the daily read waits for you since 10:04 [ run now ] [ later ]\n'
  await start($, on, args => (args[0] === 'alarms' ? ok(listing) : json(DAY9)))

  const result = await $.command.run({ command: 'hub', args: 'alarms', origin: { kind: 'peer' } })
  expect(result.text).toBe(listing.trimEnd())
})

// A warning row as the step sends it now, with the words that close it, and a row no typed step closes.
const TYPED_ID = 'sweep:date-watch-e427:not_read:6d5ea41d'
const TYPED_ROW = { ...WARNING_ROW, id: TYPED_ID, buttons: [alarmButton(TYPED_ID, 'dismiss', 'Dismiss')], typed: 'alarm dismiss 3f0a' }
const UNTYPED_ROW = { ...BLOCKED_ROW, typed: null }
const TYPED_ALARMS = { ...ALARMS, rows: [UNTYPED_ROW, TYPED_ROW], more: null }

test('the terminal says what to type on both its screens, the other surfaces stay tap only, and /hub runs those words at once', async ($, on) => {
  const registered: { name: string; immediate?: boolean }[] = []
  const calls = await start($, on, alarmAnswer(() => withAlarms(TYPED_ALARMS)), {}, registered)
  const rowOf = async (ui: Awaited<ReturnType<Engine['ui']['mount']>>, id: string) =>
    drawnText(await ui.find({ type: 'Box', key: `alarm:${id}` }))
  const keysOf = async (ui: Awaited<ReturnType<Engine['ui']['mount']>>) =>
    (await ui.findAll({ type: 'Button' })).map(button => [button.props.label, button.props.hotkey])

  // The terminal draws each row's ctrl+x letters and the words to type, on the fullscreen screen and on the main
  // screen that tmux uses too. A row with no words keeps its keys alone.
  const terminalRowsShowTheirKeysAndWords = async (isFullscreen: boolean) => {
    const ui = await $.ui.mount({ ...wide(120), surface: 'terminal', viewport: { columns: 120, rows: 40, isFullscreen } })
    expect(await rowOf(ui, TYPED_ROW.id)).toBe(`${TYPED_ROW.text}  ctrl+x p: dismiss  type /hub alarm dismiss 3f0a`)
    expect(await rowOf(ui, UNTYPED_ROW.id)).toBe(`${UNTYPED_ROW.text}  ctrl+x g: run now  l: later`)
    expect(await keysOf(ui)).toEqual([['features', 'f'], ['run now', 'g'], ['later', 'l'], ['dismiss', 'p'], ['undo', '2']])
    await ui.unmount()
  }
  const fullscreenShowsTheWords = () => terminalRowsShowTheirKeysAndWords(true)
  const mainScreenShowsTheWords = () => terminalRowsShowTheirKeysAndWords(false)

  // A desktop, VS Code and a phone take a tap, so their rows keep the buttons alone and take no key.
  const tapSurfacesKeepTheButtonsAlone = async () => {
    for (const surface of ['desktop', 'vscode', 'mobile'] as const) {
      const ui = await $.ui.mount({ ...wide(120), surface })
      expect(await rowOf(ui, TYPED_ROW.id)).toBe(`${TYPED_ROW.text}  [ dismiss ]`)
      expect(await keysOf(ui)).toEqual([['features', 'f'], ['run now', undefined], ['later', undefined], ['dismiss', undefined], ['undo', '2']])
      await ui.press({ key: `${TYPED_ROW.id}:dismiss` })
      expect(stepArgs(calls).slice(-2)).toEqual([`alarm act ${TYPED_ROW.id} dismiss`, 'screen --json --band'])
      await ui.unmount()
    }
  }
  // /hub is registered to run while a turn is in flight, and the words from the phone run the alarm step.
  const typedWordsRunTheAlarmStep = async () => {
    expect(registered).toEqual([{ name: 'hub', immediate: true }])
    await $.command.run({ command: 'hub', args: TYPED_ROW.typed, origin: { kind: 'bridge' } })
    expect(stepArgs(calls).slice(-2)).toEqual(['alarm dismiss 3f0a', 'screen --json --band'])
  }

  await fullscreenShowsTheWords()
  await mainScreenShowsTheWords()
  await tapSurfacesKeepTheButtonsAlone()
  await typedWordsRunTheAlarmStep()
})

// Three rows that each open and dismiss, as the step sends a failed read.
function openRow(id: string, text: string) {
  return {
    id,
    level: 'error' as const,
    text,
    cells: text.length,
    buttons: [alarmButton(id, 'open', 'Open', true), alarmButton(id, 'dismiss', 'Dismiss')],
  }
}
const KEYED_ROWS = [
  openRow('schedule:career', '✗ the career read failed: exit code 2'),
  openRow('schedule:backup', '✗ the backup failed: disk full'),
  openRow('schedule:late', '✗ the late read failed: timed out'),
]

// The band on the terminal with these alarms. The test engine raises no ui.key, and the mod it loads is not the
// module this file imports. So a key at the prompt goes to the imported ui.key hook straight, after the chords of
// the rows the terminal draws at 120 columns are noted there as the band notes them, with a stand-in for the engine
// that keeps the steps the hook starts. `pressed` holds those steps, and `passed` the keys the hook let on.
async function startKeyed($: Engine, on: On, screen: HubScreen) {
  const calls = await start($, on, alarmAnswer(() => screen))
  noteAlarmChords(alarmLines(screen.alarms, 120, true))
  const pressed: string[] = []
  const passed: string[] = []
  const engine = {
    plugin: { root: '/hub' },
    process: {
      run: (argv: string[]) => {
        pressed.push(argv.slice(3).join(' '))
        return new Promise(() => undefined)
      },
    },
    clock: { after: (_ms: number, run: () => void) => run() },
  }
  const atPrompt = async (key: string) => {
    const goOn = async (e: { key: string }) => {
      passed.push(e.key)
      return {}
    }
    const answer = await pressAlarmKey(engine as never, { component: 'Prompt', requestId: 'site:prompt', key } as never, goOn as never)
    expect(answer).toEqual({})
  }
  return { calls, pressed, passed, atPrompt }
}

test('every alarm row opens and dismisses by its own ctrl+x keys at the prompt, and the prompt never gets those keys', async ($, on) => {
  const { pressed, passed, atPrompt } = await startKeyed($, on, withAlarms({ ...ALARMS, rows: KEYED_ROWS, more: null }))
  const ui = await $.ui.mount({ ...wide(120), surface: 'terminal', viewport: { columns: 120, rows: 40, isFullscreen: false } })
  expect(ALARM_CHORDS).toEqual(['g', 'l', 'n', 'p', 'q', 't', 'u', 'v', 'w'].map(letter => `ctrl+x ${letter}`))

  const rowOpensAndDismisses = async (row: (typeof KEYED_ROWS)[number], open: string, dismiss: string) => {
    expect(drawnText(await ui.find({ type: 'Box', key: `alarm:${row.id}` }))).toBe(`${row.text}  ctrl+x ${open}: open  ${dismiss}: dismiss`)
    await atPrompt(`ctrl+x ${open}`)
    expect(pressed.slice(-1)).toEqual([`alarm act ${row.id} open`])
    await atPrompt(`ctrl+x ${dismiss}`)
    expect(pressed.slice(-1)).toEqual([`alarm act ${row.id} dismiss`])
    expect(passed).toEqual([])
  }
  const firstRowTakesGAndL = () => rowOpensAndDismisses(KEYED_ROWS[0], 'g', 'l')
  const secondRowTakesPAndQ = () => rowOpensAndDismisses(KEYED_ROWS[1], 'p', 'q')
  const thirdRowTakesUAndV = () => rowOpensAndDismisses(KEYED_ROWS[2], 'u', 'v')
  // A letter whose button is not drawn presses nothing and goes on as the engine would take it.
  const aLetterWithNoButtonGoesOn = async () => {
    await atPrompt('ctrl+x n')
    expect(pressed).toHaveLength(6)
    expect(passed).toEqual(['ctrl+x n'])
  }

  await firstRowTakesGAndL()
  await secondRowTakesPAndQ()
  await thirdRowTakesUAndV()
  await aLetterWithNoButtonGoesOn()
  await ui.unmount()
})

test('typing "2 bugs" at the prompt reaches the prompt whole and presses no alarm, as no alarm button takes a digit', async ($, on) => {
  const { calls, pressed, passed, atPrompt } = await startKeyed($, on, withAlarms(ALARMS))
  const ui = await $.ui.mount({ ...wide(120), surface: 'terminal', viewport: { columns: 120, rows: 40, isFullscreen: false } })
  const before = calls.length
  const typed = ['2', 'space', 'b', 'u', 'g', 's']
  for (const key of typed) {
    await atPrompt(key)
  }
  expect(passed).toEqual(typed)
  expect(pressed).toEqual([])
  expect(calls.length).toBe(before)
  await ui.unmount()

  // An empty prompt hands a bare digit to a band button before the prompt sees it, so no alarm button holds one.
  for (const surface of ['terminal', 'desktop', 'vscode', 'mobile'] as const) {
    const band = await $.ui.mount({ ...wide(120), surface })
    const alarmKeys = (await band.findAll({ type: 'Button' }))
      .filter(button => String(button.props.key ?? '').startsWith('schedule:'))
      .map(button => button.props.hotkey)
    expect(alarmKeys.length).toBe(5)
    expect(alarmKeys.filter(hotkey => /^[0-9]$/.test(String(hotkey)))).toEqual([])
    await band.unmount()
  }
})

// The test engine raises no ui.key, so the tests above call the key hook directly. This test hands the mod's
// register a stand-in for on that keeps each hook, and checks that every alarm chord goes to the alarm key hook.
test('the mod asks Claude Code for every alarm chord at the prompt, with the alarm key hook', () => {
  const keyHooks: { keys: unknown; hook: unknown }[] = []
  const keepKeyHooks = (event: string, filter: unknown, hook?: unknown) => {
    if (event === 'ui.key') {
      keyHooks.push({ keys: (filter as { key?: unknown }).key, hook })
    }
  }
  register(keepKeyHooks as unknown as On)

  const askedChords = keyHooks.filter(entry => entry.hook === pressAlarmKey).flatMap(entry => [entry.keys].flat())
  for (const chord of ALARM_CHORDS) {
    expect(askedChords).toContain(chord)
  }
})

// The alarm watch looks at the alarm file's time every 5 seconds, and at the coordinator's heartbeat.
// A file the fake does not hold is missing, so its stat fails as Claude Code's would.
const ALARM_FILE = DAY9.alarms.file
const HEARTBEAT = DAY9.alarms.heartbeat
const COORDINATOR_DOWN = '✗ No coordinator chat runs, and 2 jobs wait. Start the coordinator chat.'

function watchedAlarms(changes: Partial<HubScreen['alarms']>): HubScreen {
  return { ...DAY9, alarms: { ...DAY9.alarms, ...changes } }
}

async function startWatching($: Engine, on: On, first: HubScreen) {
  const watch = {
    screen: first,
    files: {} as Record<string, number>,
    checkPrints: '',
    fails: false,
    calls: [] as string[][],
    stats: [] as string[],
    written: [] as [string, string][],
    toasts: [] as string[],
    modelCalls: 0,
  }
  const clock = mock.clock(on, { now: DAY9_NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('command.register', (_, e) => ({ value: { command: e.name } }))
  on('fs.stat', (_, e) => {
    watch.stats.push(e.path)
    if (!(e.path in watch.files)) {
      return { deny: `no file at ${e.path}` }
    }
    return { value: { kind: 'file', size: 30, mtimeMs: watch.files[e.path], isLink: false } }
  })
  on('fs.write', (_, e) => {
    watch.written.push([e.path, e.text])
    return { value: undefined }
  })
  on('ui.toast', (_, e) => {
    watch.toasts.push(e.text)
    return { value: undefined }
  })
  on('model.complete', () => {
    watch.modelCalls += 1
    return { value: { isAnswered: false, text: '' } as ModelCompleteResult }
  })
  on('process.run', (_, e) => {
    watch.calls.push([...e.argv])
    const args = e.argv.slice(3)
    if (watch.fails) {
      return { value: { exitCode: 1, stdout: '', stderr: 'hub: settings are not JSON\n' } }
    }
    return { value: args[0] === 'alarm' ? ok(watch.checkPrints) : json(watch.screen) }
  })
  // Not interactive, so no late reads come after the start and every extra read is the watch's.
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: false })
  await clock.settle()
  return { watch, clock }
}

function coordinatorChecks(calls: string[][]) {
  return stepArgs(calls).filter(args => args === 'alarm coordinator-check').length
}

test('every chat rereads the screen within 5 seconds of a change to the alarm file, and never while it stays the same', async ($, on) => {
  const { watch, clock } = await startWatching($, on, DAY9)
  expect(screenReads(watch.calls)).toBe(1)

  // No alarm file yet: each tick looks at it and reads nothing.
  await clock.advance(20000)
  expect(screenReads(watch.calls)).toBe(1)
  expect(watch.stats).toEqual([ALARM_FILE, ALARM_FILE, ALARM_FILE, ALARM_FILE])

  // A producer writes the first alarm.
  watch.files[ALARM_FILE] = DAY9_NOW + 21000
  await clock.advance(5000)
  expect(screenReads(watch.calls)).toBe(2)
  await clock.advance(30000)
  expect(screenReads(watch.calls)).toBe(2)

  // The file changes again, then goes away: each change is one read.
  watch.files[ALARM_FILE] = DAY9_NOW + 57000
  await clock.advance(5000)
  expect(screenReads(watch.calls)).toBe(3)
  delete watch.files[ALARM_FILE]
  await clock.advance(5000)
  expect(screenReads(watch.calls)).toBe(4)
  await clock.advance(60000)
  expect(screenReads(watch.calls)).toBe(4)

  // The watch reads a file time only: no model call, no other step and nothing written.
  expect(watch.modelCalls).toBe(0)
  expect(stepArgs(watch.calls).every(args => args === 'screen --json --band')).toBe(true)
  expect(watch.written).toEqual([])
})

test('an alarm that ends leaves an idle chat within 5 seconds, with one read and no change to the alarm file', async ($, on) => {
  const ends = Math.floor(DAY9_NOW / 1000) + 62
  const { watch, clock } = await startWatching($, on, watchedAlarms({ ends }))
  watch.files[ALARM_FILE] = DAY9_NOW
  await clock.advance(60000)
  expect(screenReads(watch.calls)).toBe(1)

  // The step leaves an ended alarm out, and names the end of the next one.
  watch.screen = watchedAlarms({ ends: ends + 30 })
  await clock.advance(5000)
  expect(screenReads(watch.calls)).toBe(2)
  await clock.advance(20000)
  expect(screenReads(watch.calls)).toBe(2)

  // No alarm is left, so nothing is read again.
  watch.screen = DAY9
  await clock.advance(60000)
  expect(screenReads(watch.calls)).toBe(3)
  expect(watch.modelCalls).toBe(0)
})

test('after a failed screen read an idle chat reads again within a minute, shows its alarms and watches them again', async ($, on) => {
  const working = withAlarms(ALARMS)
  const { watch, clock } = await startWatching($, on, working)
  watch.files[ALARM_FILE] = DAY9_NOW
  await clock.advance(60000)
  expect(screenReads(watch.calls)).toBe(1)

  // The alarm file changes while hub's step fails, so the band has only the failure to show.
  watch.fails = true
  watch.files[ALARM_FILE] = DAY9_NOW + 61000
  await clock.advance(5000)
  expect(screenReads(watch.calls)).toBe(2)
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect((await ui.find({ type: 'Text', text: /✗/ }))?.text).toBe('✗ hub did not answer: hub: settings are not JSON')

  // One read a minute while it keeps failing, and no more.
  await clock.advance(3 * MINUTE)
  expect(screenReads(watch.calls)).toBe(5)

  // hub works again: the next read brings the alarms back, and the minute reads stop.
  watch.fails = false
  await clock.advance(MINUTE)
  expect(screenReads(watch.calls)).toBe(6)
  expect(await rowKeys(ui)).toContain(`alarm:${BLOCKED_ROW.id}`)
  await clock.advance(3 * MINUTE)
  expect(screenReads(watch.calls)).toBe(6)

  // The watch works again too: a new alarm is one read within 5 seconds.
  watch.files[ALARM_FILE] = DAY9_NOW + 10 * MINUTE
  await clock.advance(5000)
  expect(screenReads(watch.calls)).toBe(7)
  await ui.unmount()
})

test('the coordinator chat runs its own check again every 10 minutes, so one failed check never leaves a false alarm', { timeoutMs: 20000 }, async ($, on) => {
  const { watch, clock } = await startWatching($, on, watchedAlarms({ coordinator: true }))
  watch.fails = true
  await clock.advance(5000)
  expect(coordinatorChecks(watch.calls)).toBe(1)
  watch.fails = false
  await clock.advance(10 * MINUTE - 5000)
  expect(coordinatorChecks(watch.calls)).toBe(1)
  await clock.advance(5000)
  expect(coordinatorChecks(watch.calls)).toBe(2)
})

test('a chat that waits on the coordinator checks it once per stale heartbeat, then every 10 minutes while it stays old, and shows what the check prints', { timeoutMs: 20000 }, async ($, on) => {
  const { watch, clock } = await startWatching($, on, watchedAlarms({ check_coordinator: true }))
  watch.files[HEARTBEAT] = DAY9_NOW - 60000
  watch.checkPrints = `${COORDINATOR_DOWN}\n`

  // Still fresh at 85 seconds old.
  await clock.advance(25000)
  expect(coordinatorChecks(watch.calls)).toBe(0)

  // Over 90 seconds old: one check, and its line as a toast. The next ticks see the same heartbeat and skip it.
  await clock.advance(10000)
  expect(coordinatorChecks(watch.calls)).toBe(1)
  expect(watch.toasts).toEqual([COORDINATOR_DOWN])
  await clock.advance(60000)
  expect(coordinatorChecks(watch.calls)).toBe(1)

  // The coordinator stamps it again, then stops. The new heartbeat goes stale once; the step prints nothing new.
  watch.files[HEARTBEAT] = DAY9_NOW + 95000
  watch.checkPrints = ''
  await clock.advance(90000)
  expect(coordinatorChecks(watch.calls)).toBe(1)
  await clock.advance(5000)
  expect(coordinatorChecks(watch.calls)).toBe(2)
  expect(watch.toasts).toEqual([COORDINATOR_DOWN])

  // The heartbeat stays old: one more check every 10 minutes, so a check that failed gets another try.
  await clock.advance(10 * MINUTE - 5000)
  expect(coordinatorChecks(watch.calls)).toBe(2)
  watch.checkPrints = `${COORDINATOR_DOWN}\n`
  await clock.advance(5000)
  expect(coordinatorChecks(watch.calls)).toBe(3)
  expect(watch.toasts).toEqual([COORDINATOR_DOWN, COORDINATOR_DOWN])
  watch.checkPrints = ''
  await clock.advance(30 * MINUTE)
  expect(coordinatorChecks(watch.calls)).toBe(6)

  // No heartbeat file at all: nothing to judge, so no check.
  delete watch.files[HEARTBEAT]
  await clock.advance(20 * MINUTE)
  expect(coordinatorChecks(watch.calls)).toBe(6)

  // When the screen says this chat need not look, a stale heartbeat runs no check either.
  watch.screen = watchedAlarms({ check_coordinator: false })
  watch.files[ALARM_FILE] = DAY9_NOW + 400000
  await clock.advance(5000)
  watch.files[HEARTBEAT] = DAY9_NOW + 1
  await clock.advance(60000)
  expect(coordinatorChecks(watch.calls)).toBe(6)
  expect(watch.modelCalls).toBe(0)
})

test('the coordinator chat clears a stale alarm once at its start and stamps the heartbeat every 30 seconds', async ($, on) => {
  const { watch, clock } = await startWatching($, on, watchedAlarms({ coordinator: true }))

  await clock.advance(5000)
  expect(coordinatorChecks(watch.calls)).toBe(1)
  expect(watch.written).toEqual([[HEARTBEAT, `${new Date(DAY9_NOW + 5000).toISOString()}\n`]])

  await clock.advance(60000)
  expect(watch.written.map(([path]) => path)).toEqual([HEARTBEAT, HEARTBEAT, HEARTBEAT])
  expect(watch.written[2][1]).toBe(`${new Date(DAY9_NOW + 65000).toISOString()}\n`)
  expect(coordinatorChecks(watch.calls)).toBe(1)
  // The coordinator does not judge its own heartbeat.
  expect(watch.stats.filter(path => path === HEARTBEAT)).toEqual([])
  expect(watch.toasts).toEqual([])
})

// After /clear and /resume the process goes on, and no session.start comes.
for (const reason of ['clear', 'resume'] as const) {
  test(`after a ${reason} one alarm watch goes on with the next conversation's screen, until the chat ends`, async ($, on) => {
    on('session.end', (_, e) => ({ sessionId: e.sessionId }))
    const { watch, clock } = await startWatching($, on, watchedAlarms({ coordinator: true }))
    watch.files[ALARM_FILE] = DAY9_NOW
    await clock.advance(10000)
    expect(screenReads(watch.calls)).toBe(1)
    expect(watch.written).toHaveLength(1)

    // The next conversation is not the coordinator, so the first tick reads the screen and stamps nothing.
    watch.screen = watchedAlarms({ check_coordinator: true })
    await $.session.end({ reason, sessionId: HUB_SESSION } as never)
    await clock.advance(5000)
    expect(screenReads(watch.calls)).toBe(2)
    await clock.advance(60000)
    expect(screenReads(watch.calls)).toBe(2)
    expect(watch.written).toHaveLength(1)

    // Back in the coordinator's conversation: one stamp every 30 seconds and one clearing check.
    watch.screen = watchedAlarms({ coordinator: true })
    const checksBefore = coordinatorChecks(watch.calls)
    await $.session.end({ reason, sessionId: HUB_SESSION } as never)
    await clock.advance(65000)
    expect(screenReads(watch.calls)).toBe(3)
    expect(watch.written).toHaveLength(4)
    expect(coordinatorChecks(watch.calls)).toBe(checksBefore + 1)

    // A second start in the same process, as after a plugin reload, adds no second watch.
    await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: false })
    await clock.settle()
    const looks = watch.stats.length
    await clock.advance(20000)
    expect(watch.stats.length - looks).toBe(4)

    // A new alarm still shows within 5 seconds.
    const reads = screenReads(watch.calls)
    watch.files[ALARM_FILE] = DAY9_NOW + 1000
    await clock.advance(5000)
    expect(screenReads(watch.calls)).toBe(reads + 1)

    await $.session.end({ reason: 'prompt_input_exit', sessionId: HUB_SESSION } as never)
    const looksAtEnd = watch.stats.length
    await clock.advance(60000)
    expect(watch.stats).toHaveLength(looksAtEnd)
  })
}

// Alarm dialog for the coordinator chat. While the chat is idle with no dialog open, the 5 second watch asks
// about the first blocked alarm not put off since the last main turn ended. The fake step drops an alarm once
// one of its buttons runs.
const ALARM_WATCH_TICK = 5000
const SECOND_BLOCKED_ROW = {
  id: 'schedule:weekly-report',
  level: 'blocked' as const,
  text: '⊘ the weekly report waits for you since 09:00',
  cells: 46,
  buttons: [alarmButton('schedule:weekly-report', 'run_now', 'Run now'), alarmButton('schedule:weekly-report', 'later', 'Later')],
}

function coordinatorAlarms(coordinator: boolean) {
  const fake = { rows: [BLOCKED_ROW, SECOND_BLOCKED_ROW, ERROR_ROW], coordinator, acted: [] as string[] }
  const answer = (args: string[]): Answer => {
    if (args[0] === 'alarm' && args[1] === 'act') {
      fake.acted.push(args.slice(2).join(' '))
      // A press on the first alarm's Run now leaves its row open, as a step does when the alarm stays blocked.
      fake.rows = fake.rows.filter(row => row.id !== args[2] || args[2] === BLOCKED_ROW.id)
      return ok('')
    }
    if (args[0] === 'relay') {
      return { exitCode: 1, stdout: '', stderr: 'permission_relay is off, so its command does not run.\n' }
    }
    if (args[0] !== 'screen') {
      return ok('')
    }
    return json(withAlarms({ ...ALARMS, rows: fake.rows, coordinator: fake.coordinator }))
  }
  return { fake, answer }
}

async function startCoordinatorAlarms($: Engine, on: On, coordinator: boolean, box = { draft: '', fails: false }) {
  const { fake, answer } = coordinatorAlarms(coordinator)
  on('fs.stat', (_, e) => ({ deny: `no file at ${e.path}` }))
  on('fs.write', () => ({ value: undefined }))
  const relay = await startRelay($, on, answer, box)
  return { fake, ...relay }
}

const askedAbout = (asked: Asked[]) => asked.map(one => [one.question, one.options])

test('the coordinator asks about the first blocked alarm while idle, runs the picked button once, and a closed dialog waits for the next main turn end', async ($, on) => {
  const box = { draft: 'half a sentence', fails: false }
  const { fake, asked, clock } = await startCoordinatorAlarms($, on, true, box)

  const noDialogWhileTheUserTypes = async () => {
    await clock.advance(ALARM_WATCH_TICK * 2)
    await clock.settle()
    expect(asked).toEqual([])
  }
  const noDialogDuringAMainTurn = async () => {
    box.draft = ''
    await $.turn.start({ turnId: 't2', prompt: 'go' } as never)
    await clock.advance(ALARM_WATCH_TICK * 2)
    await clock.settle()
    expect(asked).toEqual([])
  }
  const theFirstBlockedAlarmAsksOnceTheTurnEnds = async () => {
    await $.turn.complete(TURN)
    await clock.advance(ALARM_WATCH_TICK)
    await clock.settle()
    expect(askedAbout(asked)).toEqual([[BLOCKED_ROW.text, ['Run now', 'Later']]])
  }
  const anOpenDialogIsNotAskedAgain = async () => {
    await clock.advance(ALARM_WATCH_TICK * 3)
    await clock.settle()
    expect(asked).toHaveLength(1)
  }
  const closingItAsksAboutTheNextBlockedAlarmAndRunsNothing = async () => {
    asked[0].reply(null)
    await clock.advance(ALARM_WATCH_TICK)
    await clock.settle()
    expect(askedAbout(asked).at(-1)).toEqual([SECOND_BLOCKED_ROW.text, ['Run now', 'Later']])
    asked[1].reply(null)
    await clock.advance(ALARM_WATCH_TICK * 4)
    await clock.settle()
    expect(asked).toHaveLength(2)
    expect(fake.acted).toEqual([])
  }
  const theNextMainTurnEndAsksAgainAndAPickRunsItsButtonOnce = async () => {
    await $.turn.complete(TURN)
    await clock.advance(ALARM_WATCH_TICK)
    await clock.settle()
    expect(askedAbout(asked).at(-1)).toEqual([BLOCKED_ROW.text, ['Run now', 'Later']])
    asked[2].reply('Run now')
    await clock.settle()
    expect(fake.acted).toEqual([`${BLOCKED_ROW.id} run_now`])
    expect(fake.rows.map(row => row.id)).toContain(BLOCKED_ROW.id)
  }
  const thePickedAlarmStaysClosedUntilTheNextMainTurnEnd = async () => {
    await clock.advance(ALARM_WATCH_TICK * 3)
    await clock.settle()
    expect(asked.filter(one => one.question === BLOCKED_ROW.text)).toHaveLength(2)
  }
  const theErrorAlarmNeverAsks = async () => {
    await clock.advance(ALARM_WATCH_TICK)
    await clock.settle()
    expect(askedAbout(asked).at(-1)).toEqual([SECOND_BLOCKED_ROW.text, ['Run now', 'Later']])
    asked[3].reply('Later')
    await clock.settle()
    expect(fake.acted).toEqual([`${BLOCKED_ROW.id} run_now`, `${SECOND_BLOCKED_ROW.id} later`])
    await clock.advance(ALARM_WATCH_TICK * 4)
    await clock.settle()
    expect(asked).toHaveLength(4)
  }

  await noDialogWhileTheUserTypes()
  await noDialogDuringAMainTurn()
  await theFirstBlockedAlarmAsksOnceTheTurnEnds()
  await anOpenDialogIsNotAskedAgain()
  await closingItAsksAboutTheNextBlockedAlarmAndRunsNothing()
  await theNextMainTurnEndAsksAgainAndAPickRunsItsButtonOnce()
  await thePickedAlarmStaysClosedUntilTheNextMainTurnEnd()
  await theErrorAlarmNeverAsks()
})

test('a chat that is not the coordinator never asks about a blocked alarm', async ($, on) => {
  const { fake, asked, clock } = await startCoordinatorAlarms($, on, false)
  await $.turn.complete(TURN)
  await clock.advance(ALARM_WATCH_TICK * 6)
  await clock.settle()
  expect(asked).toEqual([])
  expect(fake.acted).toEqual([])
})

test('an alarm tick waiting on the idle check opens no dialog once another dialog opened meanwhile', async ($, on) => {
  const relay = relayFake([])
  const alarms = coordinatorAlarms(true)
  let release = () => {}
  const box = { draft: '', fails: false, hold: undefined as Promise<void> | undefined }
  on('fs.stat', (_, e) => ({ deny: `no file at ${e.path}` }))
  on('fs.write', () => ({ value: undefined }))
  const { asked, clock } = await startRelay(
    $,
    on,
    args => {
      if (args[0] === 'relay') {
        return relay.answer(args)
      }
      const answer = alarms.answer(args)
      // The relay runs only where the screen says so.
      return args[0] === 'screen'
        ? json({ ...JSON.parse(answer.stdout), relay: true })
        : answer
    },
    box,
  )
  await $.ui.mount({ ...BAND, surface: 'terminal' })
  await $.turn.complete(TURN)

  // The alarm tick starts its idle check and waits on the prompt read.
  box.hold = new Promise<void>(resolve => {
    release = resolve
  })
  await clock.advance(ALARM_WATCH_TICK)
  expect(asked).toEqual([])

  // The relay's dialog opens while that check still waits.
  relay.fake.waiting.push(WEB)
  await clock.advance(6000)
  await clock.settle()
  expect(asked.map(one => one.question)).toEqual([WEB.text])

  // The alarm check ends: it sees the open dialog and asks nothing.
  release()
  await clock.settle()
  expect(asked.map(one => one.question)).toEqual([WEB.text])
})

// The pages row. The address is split so that no scan reads it as a real link.
const PAGE_HOST = 'https://claude.' + 'ai'
const SEED_ORDER = { url: `${PAGE_HOST}/artifact/000000000`, title: 'Seed order, week two', chat: 'SHED', age: 6 }
const SENSOR_JOB = { url: `${PAGE_HOST}/artifact/0000000000`, title: 'Garden sensor job', chat: 'SHED', age: 8 }
const WATER_PLAN = { url: `${PAGE_HOST}/artifact/00000000`, title: 'Water plan', chat: 'GARDEN', age: 10 }
const ROOF_NOTES = {
  url: 'https://www.claude.' + 'ai/code/artifact/00000000-0000-0000-0000-000000000000',
  title: 'Shed roof notes',
  chat: 'LOBBY',
  age: 20,
}
const COMPOST_MIX = { url: `${PAGE_HOST}/artifact/00000`, title: 'Compost mix', chat: 'GARDEN', age: 30 }
const FIVE_PAGES = [SEED_ORDER, SENSOR_JOB, WATER_PLAN, ROOF_NOTES, COMPOST_MIX]
// A Text carries no key on the drawn tree, so the row's parts are found by what they show.
const MORE_PAGES = /^  \+\d+$/

// The pages row's parts in order, a link by its title.
async function rowParts(ui: { find: (query: object) => Promise<FoundElement | undefined> }) {
  const row = await ui.find({ type: 'Box', key: 'pages' })
  return (row?.children ?? []).map(part => {
    const element = part as FoundElement
    return element.type === 'Link' ? `link ${drawnText(element)}` : drawnText(element)
  })
}

function withPages(pages: HubScreen['board']['pages'], flags: Partial<HubScreen['band']> = {}): HubScreen {
  return { ...DAY9, band: { ...DAY9.band, pages: true, ...flags }, board: { ...DAY9.board, pages } }
}

function statusLine(props: { text: string | null; maxRows: unknown; columns: unknown }) {
  return {
    plugin: 'hub',
    component: 'StatusLine',
    surface: 'terminal',
    props: { isManaged: false, isWorking: false, ...props },
  } as never
}

// Claude Code draws the status line command's output as one dim Text.
function engineStatusLine(on: On) {
  on('ui.render', { component: 'StatusLine' }, ($, e) => {
    const { Text } = $.ui.resolve(e)
    return <Text>{e.props.text ?? ''}</Text>
  })
}

function pageSteps(calls: string[][]) {
  return calls.map(call => call.slice(3)).filter(args => args[0] === 'board' && args[1] === 'page')
}

// Each Artifact call answers as the tool does for that action.
function artifactTool(on: On) {
  on('tool.call', { tool: 'Artifact' }, (_, e) => {
    const input = e as unknown as { action?: string; url?: string; title?: string; type_url?: string }
    const action = input.action ?? 'publish'
    if (action === 'publish') {
      const url = input.url ?? SEED_ORDER.url
      return { result: { url, path: 'page.html', title: input.title } } as never
    }
    if (action === 'delete') {
      return { result: { artifact_delete: { url: input.url, deleted: true } } } as never
    }
    return { result: { url: input.url ?? '' } } as never
  })
}

// The claude-artifacts MCP tools answer with text that names the page.
const MCP_TOOLS = ['publish_version', 'publish_files', 'edit_version', 'delete_artifact']
// A page's slug is a UUID, while its address carries a shorter id of its own.
const WATER_PLAN_SLUG = '00000000-0000-0000-0000-000000000001'
const COMPOST_MIX_SLUG = '00000000-0000-0000-0000-000000000002'

function mcpTools(on: On, text: (tool: string, input: { slug?: string }) => string) {
  for (const name of MCP_TOOLS) {
    on('tool.call', { tool: `mcp__claude-artifacts__${name}` }, (_, e) =>
      ({ result: {}, text: text(name, e as unknown as { slug?: string }) }) as never)
  }
}

// Starts a session whose step answers with `answer`, and returns the argument lists it got with the test's clock.
async function startPages($: Engine, on: On, answer: (args: string[]) => Answer) {
  const calls: string[][] = []
  const timer = mock.clock(on, { now: DAY9_NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('turn.complete', () => ({ text: '' }))
  on('command.register', (_, e) => ({ value: { command: e.name } }))
  on('process.run', (_, e) => {
    calls.push([...e.argv])
    return { value: answer(e.argv.slice(3)) }
  })
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await timer.settle()
  return { calls, timer }
}

// A new page's slug is only in the answer, and a delete answers without the address.
function mcpAnswer(name: string) {
  if (name === 'delete_artifact') {
    return 'deleted'
  }
  return name === 'publish_files'
    ? `{"slug": "${COMPOST_MIX_SLUG}", "url": "${COMPOST_MIX.url}"}`
    : `published version 3 at ${WATER_PLAN.url} for you`
}

test('a page the chat publishes, edits or deletes reaches the board with its slug, a delete by slug drops that page, and other page calls change nothing', async ($, on) => {
  artifactTool(on)
  mcpTools(on, mcpAnswer)
  const { calls, timer } = await startPages($, on, () => json(DAY9))
  const call = (input: object) => $.tool.call(input as never)

  await call({ tool: 'Artifact', file_path: 'seed.html', title: 'Seed order, week two' })
  await call({ tool: 'Artifact', action: 'publish', url: SENSOR_JOB.url })
  await call({ tool: 'Artifact', action: 'publish', type_url: `${PAGE_HOST}/artifact/0`, title: 'Garden sensor job' })
  await call({ tool: 'Artifact', action: 'publish', asset: true, url: SENSOR_JOB.url, file_path: 'photo.png' })
  for (const action of ['list', 'read', 'open', 'pin', 'unpin', 'quickstart']) {
    await call({ tool: 'Artifact', action, url: SENSOR_JOB.url })
  }
  await call({ tool: 'Artifact', action: 'delete', url: SENSOR_JOB.url, path: '0123456789abcdef0123456789abcdef' })
  await call({ tool: 'Artifact', action: 'delete', url: SENSOR_JOB.url })
  await call({ tool: 'mcp__claude-artifacts__publish_version', slug: WATER_PLAN_SLUG, title: 'Water plan', content: '' })
  await call({ tool: 'mcp__claude-artifacts__publish_files', files: [] })
  await call({ tool: 'mcp__claude-artifacts__edit_version', slug: WATER_PLAN_SLUG, base_version: 'v2', edits: [] })
  await call({ tool: 'mcp__claude-artifacts__delete_artifact', slug: WATER_PLAN_SLUG })
  await call({ tool: 'mcp__claude-artifacts__delete_artifact', slug: 'water plan' })
  await call({ tool: 'mcp__claude-artifacts__delete_artifact', slug: COMPOST_MIX.url })
  await timer.settle()

  expect(pageSteps(calls)).toEqual([
    ['board', 'page', 'add', SEED_ORDER.url, 'Seed order, week two'],
    ['board', 'page', 'add', SENSOR_JOB.url],
    ['board', 'page', 'add', SEED_ORDER.url, 'Garden sensor job'],
    ['board', 'page', 'drop', SENSOR_JOB.url],
    ['board', 'page', 'add', WATER_PLAN.url, '--slug', WATER_PLAN_SLUG, 'Water plan'],
    ['board', 'page', 'add', COMPOST_MIX.url, '--slug', COMPOST_MIX_SLUG],
    ['board', 'page', 'add', WATER_PLAN.url, '--slug', WATER_PLAN_SLUG],
    ['board', 'page', 'drop', '--slug', WATER_PLAN_SLUG],
    ['board', 'page', 'drop', COMPOST_MIX.url],
  ])
})

test('a refused or failed page call adds nothing, and a step that fails or hangs leaves the result as the tool gave it', async ($, on) => {
  let refuse = true
  on('tool.call', { tool: 'Artifact' }, () =>
    (refuse
      ? { deny: 'The user said no.' }
      : { isError: true, result: 'Publish failed: the page is too large.', text: 'Publish failed: the page is too large.' }) as never)
  mcpTools(on, () => `published at ${COMPOST_MIX.url}`)
  const answers: Answer[] = []
  const timer = mock.clock(on, { now: DAY9_NOW })
  const calls: string[][] = []
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('command.register', (_, e) => ({ value: { command: e.name } }))
  on('process.run', async (_, e) => {
    calls.push([...e.argv])
    const args = e.argv.slice(3)
    if (args[0] !== 'board') {
      return { value: json(DAY9) }
    }
    if (args[2] === 'drop') {
      // A step that hangs until the test ends.
      await timer.sleep(600000)
    }
    const answer = { exitCode: 1, stdout: '', stderr: 'chat_board.pages is off' }
    answers.push(answer)
    return { value: answer }
  })
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await timer.settle()

  const denied = await $.tool.call({ tool: 'Artifact', file_path: 'seed.html' } as never)
  refuse = false
  const failed = await $.tool.call({ tool: 'Artifact', file_path: 'seed.html' } as never)
  await timer.settle()
  expect(denied.deny).toBe('The user said no.')
  expect(failed.isError).toBe(true)
  expect(pageSteps(calls)).toEqual([])

  const published = await $.tool.call({ tool: 'mcp__claude-artifacts__publish_version', slug: '00000', title: 'Compost mix' } as never)
  await timer.settle()
  expect(published.text).toBe(`published at ${COMPOST_MIX.url}`)
  expect(answers).toHaveLength(1)

  const deleted = await $.tool.call({ tool: 'mcp__claude-artifacts__delete_artifact', slug: '00000' } as never)
  await timer.settle()
  expect(deleted.text).toBe(`published at ${COMPOST_MIX.url}`)
  expect(pageSteps(calls).map(args => args[2])).toEqual(['add', 'drop'])
  await timer.advance(600000)
})

test('five pages at 80 columns under a two-line status line show the titles that fit and +N, and the owner lines stay whole', async ($, on) => {
  engineStatusLine(on)
  await start($, on, () => json(withPages(FIVE_PAGES)))

  const narrow = await $.ui.mount(statusLine({ text: 'main · 3 files\nGARDEN idle', maxRows: 5, columns: 80 }))
  expect((await narrow.findAll({ type: 'Text' }))[0]?.text).toBe('main · 3 files\nGARDEN idle')
  // The row is one line under the owner's lines, and never wraps.
  const outer = (await narrow.findAll({ type: 'Box' }))[0]
  expect(outer?.props.flexDirection).toBe('column')
  // A child of the drawn tree keeps its key in its props; only a found element has it on top.
  expect((outer?.children[1] as FoundElement | undefined)?.props.key).toBe('pages')
  const row = await narrow.find({ type: 'Box', key: 'pages' })
  expect([row?.props.height, row?.props.overflow, row?.props.flexDirection]).toEqual([1, 'hidden', 'row'])
  expect(await rowParts(narrow)).toEqual(['pages', '  ', `link ${SEED_ORDER.title}`, '  +4'])
  // A terminal without links draws each title with its address after it, so the row counts both.
  const links = await narrow.findAll({ type: 'Link' })
  expect(links.map(link => [drawnText(link), link.props.href])).toEqual([[SEED_ORDER.title, SEED_ORDER.url]])
  expect((await narrow.find({ type: 'Text', text: MORE_PAGES }))?.text).toBe('  +4')
  expect((await narrow.find({ type: 'Text', text: MORE_PAGES }))?.props.dimColor).toBe(true)
  expect((await narrow.find({ type: 'Text', text: /^pages$/ }))?.props.dimColor).toBe(true)
  await narrow.unmount()

  const wider = await $.ui.mount(statusLine({ text: 'main · 3 files\nGARDEN idle', maxRows: 5, columns: 160 }))
  expect((await wider.findAll({ type: 'Link' })).map(drawnText)).toEqual([SEED_ORDER.title, SENSOR_JOB.title])
  expect((await wider.find({ type: 'Text', text: MORE_PAGES }))?.text).toBe('  +3')
  await wider.unmount()

  const wide = await $.ui.mount(statusLine({ text: null, maxRows: 1, columns: 400 }))
  expect((await wide.findAll({ type: 'Link' })).map(drawnText)).toEqual(FIVE_PAGES.map(page => page.title))
  expect(await wide.find({ type: 'Text', text: MORE_PAGES })).toBeUndefined()
  await wide.unmount()
})

// A real page address has 49 characters: its id after /artifact/ has 22.
const realAddress = (id: string) => `${PAGE_HOST}/artifact/${id.padEnd(22, '0')}`
const REAL_PAGES = FIVE_PAGES.map((page, place) => ({
  ...page,
  url: realAddress(['seedOrder', 'sensorJob', 'waterPlan', 'roofNotes', 'compostMix'][place] ?? ''),
}))
// What tmux is asked, after `tmux display-message -p`, for the features of the terminal it draws on.
const TMUX_FEATURES = '#{client_termfeatures}'
// tmux sets TMUX to its socket, its server and its session; any value that is not empty means tmux.
const IN_TMUX = { TMUX: 'default,1000,0', TERM_PROGRAM: 'tmux' }
const LINK_ROW = {
  80: ['pages', '  ', ...REAL_PAGES.slice(0, 4).flatMap(page => [`link ${page.title}`, '  ']).slice(0, -1), '  +1'],
  200: ['pages', ...REAL_PAGES.flatMap(page => ['  ', `link ${page.title}`])],
}
const ADDRESS_ROW = {
  80: ['pages', '  +5'],
  200: ['pages', '  ', `link ${SEED_ORDER.title}`, '  ', `link ${SENSOR_JOB.title}`, '  +3'],
}
// Each terminal, what tmux answers there (null when it fails), and the row it gets at 80 and 200 columns.
const TERMINALS: [string, Record<string, string>, string | null | undefined, typeof LINK_ROW][] = [
  ['iTerm2', { TERM_PROGRAM: 'iTerm.app' }, undefined, LINK_ROW],
  ['WezTerm', { TERM_PROGRAM: 'WezTerm' }, undefined, LINK_ROW],
  ['VS Code', { TERM_PROGRAM: 'vscode' }, undefined, LINK_ROW],
  ['kitty', { TERM: 'xterm-kitty' }, undefined, LINK_ROW],
  ['tmux with its hyperlinks feature', IN_TMUX, '256,RGB,hyperlinks,title\n', LINK_ROW],
  ['tmux without its hyperlinks feature', IN_TMUX, '256,RGB,title\n', ADDRESS_ROW],
  ['tmux that does not answer', IN_TMUX, null, ADDRESS_ROW],
  ['Terminal.app', { TERM_PROGRAM: 'Apple_Terminal' }, undefined, ADDRESS_ROW],
  ['a terminal hub does not know', {}, undefined, ADDRESS_ROW],
]

for (const [terminal, variables, features, rows] of TERMINALS) {
  test(`in ${terminal}, real pages at 80 and 200 columns cost ${rows === LINK_ROW ? 'their titles' : 'their titles and addresses'}, and the row stays one line`, async ($, on) => {
    engineStatusLine(on)
    mock.env(on, variables)
    const { calls } = await startPages($, on, args => {
      if (args[0] !== TMUX_FEATURES) {
        return json(withPages(REAL_PAGES))
      }
      return features === null || features === undefined ? { exitCode: 1, stdout: '', stderr: 'no server running' } : ok(features)
    })

    for (const columns of [80, 200] as const) {
      const ui = await $.ui.mount(statusLine({ text: 'main · 3 files', maxRows: 5, columns }))
      expect(await rowParts(ui)).toEqual(rows[columns])
      const row = await ui.find({ type: 'Box', key: 'pages' })
      expect([row?.props.height, row?.props.overflow]).toEqual([1, 'hidden'])
      await ui.unmount()
    }
    // tmux is asked once in a session, and only inside tmux.
    const asked = calls.filter(call => call[0] === 'tmux')
    expect(asked).toEqual(features === undefined ? [] : [['tmux', 'display-message', '-p', TMUX_FEATURES]])
  })
}

test('with no status command and no row to spare, there is no pages row and hub notes it', async ($, on) => {
  engineStatusLine(on)
  const { calls, timer } = await startPages($, on, args => (args[0] === 'board' ? ok('') : json(withPages(FIVE_PAGES))))

  const ui = await $.ui.mount(statusLine({ text: null, maxRows: 0, columns: 120 }))
  await timer.settle()
  expect(await ui.find({ type: 'Box', key: 'pages' })).toBeUndefined()
  expect(await ui.findAll({ type: 'Link' })).toEqual([])
  await ui.unmount()
  expect(pageSteps(calls)).toEqual([['board', 'page', 'no-room']])
})

test('where a hook withholds Link, the row is "+5" at 20 columns, and wide it still shows the titles as text', async ($, on) => {
  engineStatusLine(on)
  on('ui.resolve', { component: 'StatusLine' }, async (_, e, next) => {
    const { Link: _dropped, ...table } = (await next(e)) as unknown as Record<string, unknown>
    return table as never
  })
  await start($, on, () => json(withPages(FIVE_PAGES)))

  const narrow = await $.ui.mount(statusLine({ text: 'main', maxRows: 5, columns: 20 }))
  expect(await rowParts(narrow)).toEqual(['pages', '  +5'])
  await narrow.unmount()
  const wide = await $.ui.mount(statusLine({ text: 'main', maxRows: 5, columns: 400 }))
  // Link draws a fragment then, which holds the title.
  expect(await rowParts(wide)).toEqual(['pages', ...FIVE_PAGES.flatMap(page => ['  ', page.title])])
  await wide.unmount()
})

test('with no room under the status line the pages row stays away, and hub notes it at most once in 10 minutes', async ($, on) => {
  engineStatusLine(on)
  const { calls, timer } = await startPages($, on, args => (args[0] === 'board' ? ok('') : json(withPages(FIVE_PAGES))))

  const full = await $.ui.mount(statusLine({ text: 'main · 3 files\nGARDEN idle', maxRows: 2, columns: 120 }))
  await timer.settle()
  expect(await full.findAll({ type: 'Link' })).toEqual([])
  expect((await full.findAll({ type: 'Text' }))[0]?.text).toBe('main · 3 files\nGARDEN idle')
  await full.unmount()
  const again = await $.ui.mount(statusLine({ text: 'main · 3 files\nGARDEN idle', maxRows: 2, columns: 120 }))
  await timer.settle()
  await again.unmount()
  expect(pageSteps(calls)).toEqual([['board', 'page', 'no-room']])

  await timer.advance(10 * MINUTE)
  const later = await $.ui.mount(statusLine({ text: 'main · 3 files\nGARDEN idle', maxRows: 2, columns: 120 }))
  await timer.settle()
  await later.unmount()
  expect(pageSteps(calls)).toEqual([['board', 'page', 'no-room'], ['board', 'page', 'no-room']])
})

test('with the pages row off, no pages, or sizes that are not numbers, the status line is only the engine\'s', async ($, on) => {
  engineStatusLine(on)
  let screen = withPages(null, { pages: false })
  const { calls, timer } = await startPages($, on, () => json(screen))
  const onlyEngine = async (props: { text: string | null; maxRows: unknown; columns: unknown }) => {
    const ui = await $.ui.mount(statusLine(props))
    const found = { links: await ui.findAll({ type: 'Link' }), texts: (await ui.findAll({ type: 'Text' })).map(text => text.text) }
    await ui.unmount()
    return found
  }

  expect(await onlyEngine({ text: 'main', maxRows: 5, columns: 120 })).toEqual({ links: [], texts: ['main'] })
  screen = withPages([])
  await $.turn.complete(TURN)
  await timer.settle()
  expect(await onlyEngine({ text: 'main', maxRows: 5, columns: 120 })).toEqual({ links: [], texts: ['main'] })
  screen = withPages(FIVE_PAGES)
  await $.turn.complete(TURN)
  await timer.settle()
  expect(await onlyEngine({ text: 'main', maxRows: '5', columns: 120 })).toEqual({ links: [], texts: ['main'] })
  expect(await onlyEngine({ text: 'main', maxRows: 5, columns: undefined })).toEqual({ links: [], texts: ['main'] })
  expect((await onlyEngine({ text: 'main', maxRows: 5, columns: 120 })).links).toHaveLength(1)
  expect(pageSteps(calls)).toEqual([])
})
