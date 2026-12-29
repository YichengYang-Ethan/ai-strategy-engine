import { useCallback, useState } from 'react'
import { api, type Detail, type Strategy } from './api/client'
import { Chat } from './Chat'
import { money, plural, tone, venueName } from './format'
import { Header } from './Header'
import { Overview } from './Overview'
import { StrategyPanel, type Job } from './StrategyPanel'
import { usePolling } from './usePolling'

function Item({ s, current, onOpen }: { s: Strategy; current: boolean; onOpen: () => void }) {
  return (
    <button className="item" aria-current={current} onClick={onOpen}>
      <span className="title">{s.name}</span>
      <span className="sub">
        <i className={`light ${s.status}`} aria-hidden="true" />
        {venueName(s.venue)}, {s.status}
        {s.open_positions > 0 && `, ${plural(s.open_positions, 'open position')}`}
        {s.draft_version && ', edit waiting'}
      </span>
      {s.live_version && <span className={`num ${tone(s.total_pnl)}`}>{money(s.total_pnl)}</span>}
    </button>
  )
}

export function App() {
  const [id, setId] = useState<number | null>(null)
  const [chat, setChat] = useState(0) // a new value starts a fresh chat box
  const [text, setText] = useState('')
  const [job, setJob] = useState<Job | null>(null) // work the chat asked the panel to do
  const list = usePolling(api.strategies)
  const overview = usePolling(api.overview)
  const account = usePolling(api.account, 30_000)
  const board = usePolling(api.board, 15_000)
  const load = useCallback(
    (): Promise<Detail | null> => (id === null ? Promise.resolve(null) : api.strategy(id)),
    [id],
  )
  const detail = usePolling(load)
  const shown = detail.data?.summary.id === id ? detail.data : null

  const ask = (what: Job['what']) => setJob((j) => ({ what, number: (j?.number ?? 0) + 1 }))
  const open = (next: number | null) => {
    setId(next)
    setJob(null)
    setText('')
    setChat((n) => n + 1)
  }
  const refresh = async () => {
    await Promise.all([list.refresh(), detail.refresh(), overview.refresh()])
  }

  return (
    <div className="app">
      <Header
        account={account.data}
        overview={overview.data}
        onLock={() => void api.lock().finally(account.refresh)}
      />
      <nav aria-label="Strategies">
        <button className="item home" aria-current={id === null} onClick={() => open(null)}>
          <span className="title">Overview</span>
          <span className="sub">New strategy, portfolio, games</span>
        </button>
        {list.data?.map((s) => (
          <Item key={s.id} s={s} current={s.id === id} onOpen={() => open(s.id)} />
        ))}
        {list.error && <p className="error">{list.error}</p>}
      </nav>
      <main className={id === null ? 'home' : 'strategy'}>
        <Chat
          key={`chat ${chat}`}
          id={id}
          name={id === null ? undefined : (shown?.draft ?? shown?.live)?.name}
          text={text}
          onText={setText}
          onReply={(next, action) => {
            setId(next)
            if (action === 'draft') ask('test')
            if (action === 'preview' || action === 'backtest') ask(action)
            void refresh()
          }}
        />
        {id === null && (
          <Overview data={overview.data} board={board.data} boardError={board.error} onPick={setText} />
        )}
        {shown && (
          <StrategyPanel
            key={`strategy ${shown.summary.id}`}
            detail={shown}
            job={job}
            realMoney={account.data?.kind === 'live'}
            onChange={refresh}
          />
        )}
      </main>
    </div>
  )
}
