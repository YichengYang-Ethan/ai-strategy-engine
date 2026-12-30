import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { App } from './App'

const summary = {
  id: 7, name: 'Lakers dip', venue: 'kalshi', status: 'active', reason: null, live_version: 1, draft_version: 2,
  realized_today: 0, total_pnl: null, open_positions: 1,
}
const account = {
  kind: 'paper', ready: true, problem: '', cash: null, per_order: null, per_day: null, until: null, spent_today: 0,
  missing: [],
}
const overview = {
  now: 1000, worker_running: true, worker_seen: 996, worker_markets: 600, active: 1, total_pnl: null,
  realized_today: 0, at_risk: 0, closed: 0, winners: 0, curve: [], holdings: [],
}
const game = {
  league: 'NBA', day: '2026-12-29', start: 1798588800, state: 'live', teams: ['IND', 'LAC'],
  names: ['Indiana', 'Los Angeles C'], scores: [54, 61],
  prices: [{ venue: 'kalshi', team: 'IND', bid: 0.28, ask: 0.29 }],
}
const spec = (version: number) => ({ version, name: 'Lakers dip', rows: [{ label: 'Size', text: `$${100 / version}` }] })
const detail = { summary, live: spec(1), draft: spec(2), positions: [], curve: [], events: [] }

let asked: string[]
let answers: Record<string, unknown>

beforeEach(() => {
  Element.prototype.scrollIntoView = () => Promise.resolve() // as in current Chrome
  asked = []
  answers = {
    'GET /api/strategies': [summary], 'GET /api/account': account, 'GET /api/overview': overview,
    'GET /api/board': { ts: 1, games: [game], missing: [] }, 'GET /api/strategies/7': detail,
    'POST /api/strategies/7/activate?version=2': detail,
    'POST /api/strategies/7/preview': { markets: ['G-LAL'], sources: ['ESPN: start times'], holding: 5, would_buy: [], held_back: ['Held back in 28 market(s): too many open positions'], needs_live_history: false },
    'POST /api/strategies/7/backtest': [
      { version: 2, games: 3, quotes: 9, trades: [], winners: 0, pnl: 0, curve: [], notes: [], explanation: 'Raised the spread limit.' },
    ],
    'POST /api/chat': { strategy_id: 7, action: 'draft', message: 'Halved.', questions: [], assumptions: ['Same games'] },
  }
  vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? 'GET'} ${url}`
    asked.push(key)
    return key in answers
      ? new Response(JSON.stringify(answers[key]))
      : new Response(JSON.stringify({ detail: 'Could not do that' }), { status: 409 })
  })
})
afterEach(() => {
  cleanup()
  localStorage.clear()
})

test('activates the version that is on screen', async () => {
  render(<App />)
  fireEvent.click(await screen.findByText('Lakers dip'))
  fireEvent.click(await screen.findByText('Activate version 2'))
  await waitFor(() => expect(asked).toContain('POST /api/strategies/7/activate?version=2'))
})

test('moves between strategies and back', async () => {
  render(<App />)
  fireEvent.click(await screen.findByText('Lakers dip'))
  await screen.findByText('Version 2, draft')
  fireEvent.click(screen.getByText('Overview'))
  expect(await screen.findByText('What do you want to trade?')).toBeTruthy()
})

test('an unknown value is not shown as zero', async () => {
  render(<App />)
  expect((await screen.findAllByText('not known')).length).toBeGreaterThan(0)
})

test('a reply shows what was assumed and opens the strategy', async () => {
  render(<App />)
  fireEvent.change(screen.getByLabelText('Message'), { target: { value: 'half the size' } })
  fireEvent.click(screen.getByText('Send'))
  expect(await screen.findByText(/Same games/)).toBeTruthy()
  expect(await screen.findByText('Version 2, draft')).toBeTruthy()
})

test('a new draft is matched to markets and tested once, without being asked', async () => {
  render(<App />)
  fireEvent.change(screen.getByLabelText('Message'), { target: { value: 'half the size' } })
  fireEvent.click(screen.getByText('Send'))
  expect(await screen.findByText('Raised the spread limit.')).toBeTruthy()
  expect(screen.getByText('ESPN: start times')).toBeTruthy()
  expect(screen.getByText('Matches 1 open market, holds 5. Would buy 0 more right now.')).toBeTruthy()
  expect(screen.getByText('Held back in 28 market(s): too many open positions')).toBeTruthy()
  expect(asked.filter((x) => x.endsWith('/backtest'))).toHaveLength(1)
})

test('a failed message stays in the box so it can be sent again', async () => {
  delete answers['POST /api/chat']
  render(<App />)
  const box = screen.getByLabelText('Message') as HTMLTextAreaElement
  fireEvent.change(box, { target: { value: 'half the size' } })
  fireEvent.click(screen.getByText('Send'))
  expect((await screen.findByRole('alert')).textContent).toBe('Could not do that')
  expect(box.value).toBe('half the size')
})

test('the header says which account is in use and what the worker did', async () => {
  render(<App />)
  expect(await screen.findByText('Paper')).toBeTruthy()
  expect(await screen.findByText(/Worker checked 600 markets 4 s ago/)).toBeTruthy()
})

test('real money is named on the button that starts it, and can be stopped from the page', async () => {
  answers['GET /api/account'] = { ...account, kind: 'live', cash: 50, per_order: 5, per_day: 20 }
  answers['POST /api/account/lock'] = { ...account, kind: 'live', ready: false, problem: 'the account is locked' }
  render(<App />)
  fireEvent.click(await screen.findByText('Lakers dip'))
  expect(await screen.findByText('Activate version 2 with real money')).toBeTruthy()
  fireEvent.click(await screen.findByText('Stop new orders'))
  await waitFor(() => expect(asked).toContain('POST /api/account/lock'))
})

test('an account that can not trade says why', async () => {
  answers['GET /api/account'] = { ...account, kind: 'demo', ready: false, problem: 'put the key ID in a file' }
  render(<App />)
  expect((await screen.findByRole('alert')).textContent).toContain('put the key ID in a file')
})

test('a draft marks the lines that differ from the approved version', async () => {
  render(<App />)
  fireEvent.click(await screen.findByText('Lakers dip'))
  expect(await screen.findAllByText('changed')).toHaveLength(1)
})

test('choosing a team starts the message', async () => {
  render(<App />)
  expect(await screen.findByText('28¢')).toBeTruthy()
  fireEvent.click(screen.getByText('Indiana'))
  expect((screen.getByLabelText('Message') as HTMLTextAreaElement).value).toContain('Indiana (IND, NBA)')
})

test('a trade opens to its price chart', async () => {
  const trade = {
    market: 'G-LAL', title: 'LAL vs DEN, Dec 23', open: false, contracts: 10, entry_price: 0.34, cost: 3.5, pnl: 2.4,
    bid: null, bid_at: null, opened_at: 100, closed_at: 200, entry_reason: 'ask 0.34 below 0.35',
    exit_reason: 'take profit', take_profit: 0.6, stop_loss: 0.2,
  }
  answers['GET /api/strategies/7'] = { ...detail, positions: [trade], curve: [{ ts: 200, value: 2.4 }] }
  answers['GET /api/strategies/7/chart?market=G-LAL&start=100&end=200'] = [
    { ts: 90, value: 0.36 }, { ts: 100, value: 0.34 }, { ts: 200, value: 0.6 },
  ]
  render(<App />)
  fireEvent.click(await screen.findByText('Lakers dip'))
  fireEvent.click(await screen.findByText('LAL vs DEN, Dec 23'))
  expect(await screen.findByLabelText('Price of LAL vs DEN, Dec 23')).toBeTruthy()
  expect(screen.getByText('Stop 20¢')).toBeTruthy()
})

test('markets held back for one reason are one line in the log', async () => {
  answers['GET /api/strategies/7'] = {
    ...detail,
    events: [
      { ts: 2, kind: 'skipped', detail: 'too many open positions', markets: ['SAS vs CHA, Dec 31', 'MIN vs IND, Jan 2'] },
      { ts: 2, kind: 'skipped', detail: 'spread too wide', markets: ['WAS vs LAC, Jan 3'] },
      { ts: 1, kind: 'bought', detail: '123 DET', markets: [] },
    ],
  }
  render(<App />)
  fireEvent.click(await screen.findByText('Lakers dip'))
  expect(await screen.findByText('2 markets: too many open positions')).toBeTruthy()
  expect(screen.getByText('WAS vs LAC, Jan 3: spread too wide')).toBeTruthy()
  expect(screen.getByText('123 DET')).toBeTruthy()
})

test('there is always exactly one message box', async () => {
  answers['GET /api/strategies'] = [{ ...summary, id: 1 }]
  answers['GET /api/strategies/1'] = { ...detail, summary: { ...summary, id: 1 } }
  render(<App />)
  fireEvent.click(await screen.findByText('Lakers dip')) // the first chat box and strategy 1 share a number
  await screen.findByText('Version 2, draft')
  expect(screen.getAllByLabelText('Message')).toHaveLength(1)
  fireEvent.click(screen.getByText('Overview'))
  await screen.findByText('What do you want to trade?')
  expect(screen.getAllByLabelText('Message')).toHaveLength(1)
})
