import type { components } from './schema'

type Schemas = components['schemas']
export type Strategy = Schemas['StrategyView']
export type Detail = Schemas['StrategyDetail']
export type Spec = Schemas['SpecView']
export type Position = Schemas['PositionView']
export type Backtest = Schemas['BacktestView']
export type Preview = Schemas['PreviewView']
export type Reply = Schemas['ReplyView']
export type Turn = Schemas['Said']
export type Account = Schemas['AccountView']
export type Overview = Schemas['OverviewView']
export type Board = Schemas['BoardResponse']
export type Game = Schemas['GameView']
export type Point = Schemas['Point']

async function call<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
  let answer: Response
  try {
    answer = await fetch(`/api${path}`, {
      method,
      headers: body ? { 'Content-Type': 'application/json' } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    })
  } catch {
    throw new Error('The server is not running. Start it with: uv run se web')
  }
  const data = await answer.json().catch(() => null)
  if (!answer.ok) {
    throw new Error(typeof data?.detail === 'string' ? data.detail : `The server answered ${answer.status}`)
  }
  return data as T
}

export const api = {
  account: () => call<Account>('/account'),
  lock: () => call<Account>('/account/lock', 'POST'),
  overview: () => call<Overview>('/overview'),
  board: () => call<Board>('/board'),
  strategies: () => call<Strategy[]>('/strategies'),
  strategy: (id: number) => call<Detail>(`/strategies/${id}`),
  chart: (id: number, market: string, start: number, end: number) =>
    call<Point[]>(`/strategies/${id}/chart?${new URLSearchParams({ market, start: `${start}`, end: `${end}` })}`),
  chat: (turns: Turn[], id: number | null) =>
    call<Reply>('/chat', 'POST', { turns: turns.slice(-12), strategy_id: id }),
  preview: (id: number) => call<Preview>(`/strategies/${id}/preview`, 'POST'),
  backtest: (id: number) => call<Backtest[]>(`/strategies/${id}/backtest`, 'POST'),
  activate: (id: number, version: number) =>
    call<Detail>(`/strategies/${id}/activate?version=${version}`, 'POST'),
  pause: (id: number) => call<Detail>(`/strategies/${id}/pause`, 'POST'),
  resume: (id: number) => call<Detail>(`/strategies/${id}/resume`, 'POST'),
}
