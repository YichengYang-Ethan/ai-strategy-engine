import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { App } from './App'

const summary = {
  id: 7, name: 'Lakers dip', venue: 'kalshi', status: 'active', reason: null, live_version: 1, draft_version: 2,
  realized_today: 0, total_pnl: null, open_positions: 1,
}
const spec = (version: number) => ({ version, name: 'Lakers dip', rows: [{ label: 'Size', text: `$${100 / version}` }] })
const detail = { summary, live: spec(1), draft: spec(2), positions: [], events: [] }

let asked: string[]
let answers: Record<string, unknown>

beforeEach(() => {
  Element.prototype.scrollIntoView = () => Promise.resolve() // as in current Chrome
  asked = []
  answers = {
    'GET /api/strategies': [summary], 'GET /api/worker': { running: true }, 'GET /api/strategies/7': detail,
    'POST /api/strategies/7/activate?version=2': detail,
    'POST /api/strategies/7/preview': { markets: ['G-LAL'], sources: ['ESPN: start times'], would_buy: [], needs_live_history: false },
    'POST /api/strategies/7/backtest': [
      { version: 2, games: 3, quotes: 9, trades: [], winners: 0, pnl: 0, notes: [], explanation: 'Raised the spread limit.' },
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
  fireEvent.click(screen.getByText('New strategy'))
  expect(await screen.findByText('What do you want to trade?')).toBeTruthy()
})

test('an unknown value is not shown as zero', async () => {
  render(<App />)
  expect(await screen.findByText('not known')).toBeTruthy()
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
