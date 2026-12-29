import { useState } from 'react'
import { api, type Point, type Position } from './api/client'
import { LineChart } from './Chart'
import { cents, dollars, money, time, tone } from './format'

function PriceChart({ p, points }: { p: Position; points: Point[] }) {
  const levels = [
    ...(p.take_profit === null ? [] : [{ value: p.take_profit, label: `Profit ${cents(p.take_profit)}` }]),
    ...(p.stop_loss === null ? [] : [{ value: p.stop_loss, label: `Stop ${cents(p.stop_loss)}` }]),
  ]
  const near = (ts: number) =>
    points.reduce((a, b) => (Math.abs(b.ts - ts) < Math.abs(a.ts - ts) ? b : a)).value
  const marks = [
    { ts: p.opened_at, value: p.entry_price, label: `Bought at ${cents(p.entry_price)}`, kind: 'in' as const },
    ...(p.closed_at
      ? [{ ts: p.closed_at, value: near(p.closed_at), label: `Closed, ${p.exit_reason}`, kind: 'out' as const }]
      : []),
  ]
  const from = Math.min(points[0]!.ts, p.opened_at)
  const to = Math.max(points[points.length - 1]!.ts, p.closed_at ?? 0)
  const inside = marks.filter((m) => m.ts >= from && m.ts <= to)
  return <LineChart points={points} label={`Price of ${p.title}`} format={cents} levels={levels} marks={inside} />
}

function Trade({ p, sid }: { p: Position; sid: number }) {
  const [open, setOpen] = useState(false)
  const [points, setPoints] = useState<Point[] | null>(null)
  const [error, setError] = useState('')

  async function toggle() {
    setOpen(!open)
    if (open || points) return
    try {
      setPoints(await api.chart(sid, p.market, p.opened_at, p.closed_at ?? Math.floor(Date.now() / 1000)))
      setError('')
    } catch (e) {
      setError((e as Error).message)
    }
  }

  return (
    <li>
      <button className="trade" aria-expanded={open} onClick={toggle} title={p.market}>
        <span className="name">{p.title}</span>
        <span className="cell">
          {p.contracts} at {cents(p.entry_price)}
          <small>cost {dollars(p.cost)}</small>
        </span>
        <span className="cell">
          {p.open ? (p.bid === null ? 'No bid seen' : `Bid ${cents(p.bid)}`) : 'Closed'}
          <small>{p.open ? (p.bid_at ? `at ${time(p.bid_at)}` : 'open') : time(p.closed_at ?? 0)}</small>
        </span>
        <span className={`num ${tone(p.pnl)}`}>{money(p.pnl)}</span>
      </button>
      {open && (
        <div className="why">
          <p>
            {time(p.opened_at)}, bought because {p.entry_reason}.
            {p.exit_reason && p.closed_at && ` ${time(p.closed_at)}, closed because ${p.exit_reason}.`}
          </p>
          {error && <p className="error">{error}</p>}
          {!error && !points && <p className="sub">Loading the price…</p>}
          {points && (points.length > 1 ? <PriceChart p={p} points={points} /> : <p className="sub">No price history for this market.</p>)}
        </div>
      )}
    </li>
  )
}

/** One row per position. A row opens to show why it was made and what the price did. */
export function Trades({ rows, sid }: { rows: Position[]; sid: number }) {
  return (
    <ul className="trades">
      {rows.map((p) => (
        <Trade key={`${p.market}-${p.opened_at}`} p={p} sid={sid} />
      ))}
    </ul>
  )
}
