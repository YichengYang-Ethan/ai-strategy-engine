import type { Backtest, Preview } from './api/client'
import { LineChart } from './Chart'
import { cents, money, plural, wholeDollars } from './format'
import { resultLine } from './Overview'
import { Trades } from './Trades'

export function PreviewCard({ result, paused }: { result: Preview; paused: boolean }) {
  return (
    <section>
      <h2>Markets and data</h2>
      <p>
        Matches {plural(result.markets.length, 'open market')}
        {result.holding > 0 && `, holds ${result.holding}`}. Would buy {result.would_buy.length}{' '}
        {result.holding > 0 && 'more '}
        {paused ? 'if resumed' : 'right now'}.
      </p>
      {result.would_buy.length > 0 && (
        <ul className="plain">
          {result.would_buy.map((p) => (
            <li key={p.market}>
              <b>{p.title}</b>, {p.contracts} at {cents(p.entry_price)}. <span className="sub">{p.entry_reason}</span>
            </li>
          ))}
        </ul>
      )}
      <ul className="notes">
        {result.held_back.map((x) => (
          <li key={x}>{x}</li>
        ))}
        {result.sources.map((x) => (
          <li key={x}>{x}</li>
        ))}
        {result.needs_live_history && (
          <li>Price changes need a few minutes of live quotes, so they never show up here.</li>
        )}
      </ul>
      {result.markets.length > 0 && (
        <details>
          <summary>Show the markets</summary>
          <p className="ids">{result.markets.join(', ')}</p>
        </details>
      )}
    </section>
  )
}

export function BacktestCard({ rounds, sid }: { rounds: Backtest[]; sid: number }) {
  return rounds.map((r) => (
    <section key={r.version}>
      <h2>Backtest of version {r.version}</h2>
      <h3>{r.trades.length ? resultLine(r.pnl, r.trades.length, r.winners) : 'No trades'}</h3>
      <p className="sub">{plural(r.games, 'finished game')}, fees included.</p>
      {r.explanation && <p className="changed">{r.explanation}</p>}
      {r.curve.length > 1 && (
        <LineChart points={r.curve} step format={money} axis={wholeDollars} label={`P&L of the backtest of version ${r.version}`} />
      )}
      {r.trades.length > 0 && (
        <details>
          <summary>Show {plural(r.trades.length, 'trade')}</summary>
          <Trades rows={r.trades} sid={sid} />
        </details>
      )}
      <ul className="notes">
        {r.notes.map((n) => (
          <li key={n}>{n}</li>
        ))}
      </ul>
    </section>
  ))
}
