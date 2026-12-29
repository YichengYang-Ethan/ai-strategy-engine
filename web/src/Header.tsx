import type { Account, Overview } from './api/client'
import { ago, dollars, plural } from './format'

const ACCOUNTS = {
  paper: { name: 'Paper', about: 'Live prices, simulated fills. No money is used.' },
  demo: { name: 'Kalshi demo', about: "Orders go to Kalshi's test exchange, with mock funds." },
  live: { name: 'Real money', about: 'Orders go to Kalshi and spend real money.' },
}
const STALE = 60 // seconds without a finished pass before the worker counts as stuck

export function workerText(o: Overview | null): { state: 'ok' | 'bad' | 'idle'; text: string } {
  if (!o) return { state: 'idle', text: 'Worker unknown' }
  if (!o.worker_running) return { state: o.active ? 'bad' : 'idle', text: 'Worker stopped' }
  if (!o.worker_seen) return { state: 'idle', text: 'Worker starting' }
  const age = o.now - o.worker_seen
  return { state: age < STALE ? 'ok' : 'bad', text: `Worker checked ${plural(o.worker_markets, 'market')} ${ago(age)}` }
}

type Props = { account: Account | null; overview: Overview | null; onLock: () => void }

export function Header({ account, overview, onLock }: Props) {
  const worker = workerText(overview)
  const kind = account && ACCOUNTS[account.kind]
  return (
    <header className="top">
      <div className="brand">
        <i aria-hidden="true" /> AI Strategy Engine
      </div>
      {account && kind && (
        <div className="account">
          <b className={`mode ${account.kind}`}>{kind.name}</b>
          <span className="sub about">{kind.about}</span>
          {account.cash !== null && <span className="sub">Cash {dollars(account.cash)}</span>}
          {account.kind === 'live' && account.ready && (
            <button className="danger" onClick={onLock}>
              Stop new orders
            </button>
          )}
        </div>
      )}
      <div className={`worker ${worker.state}`} role="status">
        <i aria-hidden="true" /> {worker.text}
      </div>
      {account && !account.ready && (
        <p className="banner" role="alert">
          This account can’t trade yet: {account.problem}
        </p>
      )}
      {account && account.missing.length > 0 && (
        <p className="banner" role="alert">
          The exchange holds less than our records in {account.missing.join(', ')}. Check it on Kalshi.
        </p>
      )}
    </header>
  )
}
