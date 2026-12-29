import { useCallback, useState } from 'react'
import { api, type Detail } from './api/client'
import { Chat } from './Chat'
import { money, plural, tone } from './format'
import { StrategyPanel, type Job } from './StrategyPanel'
import { usePolling } from './usePolling'

export function App() {
  const [id, setId] = useState<number | null>(null)
  const [chat, setChat] = useState(0) // a new value starts a fresh chat box
  const [job, setJob] = useState<Job | null>(null) // work the chat asked the panel to do
  const list = usePolling(api.strategies)
  const worker = usePolling(api.worker)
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
    setChat((n) => n + 1)
  }
  const refresh = async () => {
    await Promise.all([list.refresh(), detail.refresh(), worker.refresh()])
  }

  return (
    <div className={`app ${id === null ? 'no-panel' : ''}`}>
      <nav aria-label="Strategies">
        <div className="brand">AI Strategy Engine</div>
        <p className="sub">
          Simulated orders only.
          <br />
          Worker {worker.data ? (worker.data.running ? 'running' : 'stopped') : 'unknown'}
        </p>
        <button className="new" aria-current={id === null} onClick={() => open(null)}>
          New strategy
        </button>
        {list.data?.map((s) => (
          <button key={s.id} className="item" aria-current={s.id === id} onClick={() => open(s.id)}>
            <span className="line">
              <span className="title">{s.name}</span>
              <span className={`num ${tone(s.total_pnl)}`}>{s.live_version ? money(s.total_pnl) : ''}</span>
            </span>
            <span className="sub">
              {s.venue === 'kalshi' ? 'Kalshi' : 'Polymarket'}, {s.status}
              {s.open_positions > 0 && `, ${plural(s.open_positions, 'open position')}`}
              {s.draft_version && ', edit waiting'}
            </span>
          </button>
        ))}
        {list.error && <p className="error">{list.error}</p>}
      </nav>
      <Chat
        key={chat}
        id={id}
        name={id === null ? undefined : (shown?.draft ?? shown?.live)?.name}
        onReply={(next, action) => {
          setId(next)
          if (action === 'draft') ask('test')
          if (action === 'preview' || action === 'backtest') ask(action)
          void refresh()
        }}
      />
      {shown && <StrategyPanel key={shown.summary.id} detail={shown} job={job} onChange={refresh} />}
    </div>
  )
}
