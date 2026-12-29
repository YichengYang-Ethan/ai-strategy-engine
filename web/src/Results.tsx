import type { Backtest, Position, Preview } from './api/client'
import { cents, money, plural, time, tone } from './format'

export function Positions({ rows }: { rows: Position[] }) {
  return (
    <ul className="positions">
      {rows.map((p) => (
        <li key={`${p.market}-${p.opened_at}`}>
          <div className="line">
            <span className="market">{p.market}</span>
            <span className={`num ${tone(p.pnl)}`}>{money(p.pnl)}</span>
          </div>
          <div className="sub">
            {p.contracts} at {cents(p.entry_price)}, {time(p.opened_at)}. {p.entry_reason}
          </div>
          <div className="sub">
            {p.open
              ? p.bid !== null && p.bid_at !== null
                ? `Open. Bid ${cents(p.bid)} at ${time(p.bid_at)}`
                : 'Open. No bid seen yet'
              : `Closed. ${p.exit_reason}`}
          </div>
        </li>
      ))}
    </ul>
  )
}

export function PreviewCard({ result }: { result: Preview }) {
  return (
    <div className="card">
      <h3>Markets and data</h3>
      <p>
        Matches {plural(result.markets.length, 'open market')}. Would buy {result.would_buy.length} right now.
      </p>
      {result.markets.length > 0 && (
        <details>
          <summary>Show markets</summary>
          <p className="sub">{result.markets.join(', ')}</p>
        </details>
      )}
      <ul className="notes">
        {result.sources.map((x) => (
          <li key={x}>{x}</li>
        ))}
      </ul>
      <ul className="positions">
        {result.would_buy.map((p) => (
          <li key={p.market}>
            <div className="line">
              <span className="market">{p.market}</span>
              <span className="num">
                {p.contracts} at {cents(p.entry_price)}
              </span>
            </div>
            <div className="sub">{p.entry_reason}</div>
          </li>
        ))}
      </ul>
      {result.needs_live_history && (
        <p className="sub">Price changes need a few minutes of live quotes, so they never show up here.</p>
      )}
    </div>
  )
}

export function BacktestCard({ rounds }: { rounds: Backtest[] }) {
  return rounds.map((r) => (
    <div className="card" key={r.version}>
      <h3>
        Backtest of version {r.version}
        <span className={`num ${tone(r.pnl)}`}>{money(r.pnl)}</span>
      </h3>
      <p>
        {plural(r.games, 'finished game')}, {plural(r.trades.length, 'trade')}, {plural(r.winners, 'winner')}, after
        fees.
      </p>
      {r.explanation && <p className="changed">{r.explanation}</p>}
      {r.trades.length > 0 && (
        <details>
          <summary>Show trades</summary>
          <Positions rows={r.trades} />
        </details>
      )}
      <ul className="notes">
        {r.notes.map((n) => (
          <li key={n}>{n}</li>
        ))}
      </ul>
    </div>
  ))
}
