import type { Board, Game, Overview as Data } from './api/client'
import { LineChart } from './Chart'
import { cents, clock, dollars, money, plural, tone, venueName, wholeDollars } from './format'
import { Trades } from './Trades'

const VENUES = ['kalshi', 'polymarket']

export function Stats({ items }: { items: { label: string; value: string; tone?: string; note?: string }[] }) {
  return (
    <dl className="stats">
      {items.map((x) => (
        <div key={x.label}>
          <dt>{x.label}</dt>
          <dd className={x.tone}>{x.value}</dd>
          {x.note && <dd className="note">{x.note}</dd>}
        </div>
      ))}
    </dl>
  )
}

function when(g: Game): string {
  if (g.state === 'halftime') return 'Halftime'
  if (g.state === 'live') return 'Live'
  if (g.state === 'off') return 'Off'
  return g.start ? clock(g.start) : 'Time not known'
}

function day(g: Game): string {
  return new Date(`${g.day}T12:00`).toLocaleDateString([], { weekday: 'long', month: 'short', day: 'numeric' })
}

function GameRow({ g, venues, onPick }: { g: Game; venues: string[]; onPick: (text: string) => void }) {
  const price = (venue: string, team: string) => g.prices.find((p) => p.venue === venue && p.team === team)
  const playing = g.state === 'live' || g.state === 'halftime'
  return (
    <tbody className={playing ? 'playing' : ''}>
      {g.teams.map((team, i) => (
        <tr key={team}>
          {i === 0 && (
            <th rowSpan={g.teams.length} scope="rowgroup" className="when">
              {when(g)}
            </th>
          )}
          <td className="team">
            <button
              title={`Start a strategy on ${g.names[i]}`}
              onClick={() => onPick(`Buy $50 of ${g.names[i]} (${team}, ${g.league}) if their price drops below `)}
            >
              {g.names[i]}
            </button>
          </td>
          {playing && g.scores[i] !== null ? <td className="num score">{g.scores[i]}</td> : <td />}
          {venues.map((v) => {
            const p = price(v, team)
            return (
              <td key={v} className="num">
                {p?.bid != null && p.ask != null ? (
                  <>
                    <span className="chance" style={{ width: `${((p.bid + p.ask) / 2) * 56}px` }} />
                    {cents(p.bid)} <span className="sub">/ {cents(p.ask)}</span>
                  </>
                ) : (
                  <span className="sub">no quote</span>
                )}
              </td>
            )
          })}
        </tr>
      ))}
    </tbody>
  )
}

function Games({ board, onPick }: { board: Board; onPick: (text: string) => void }) {
  const venues = VENUES.filter((v) => board.games.some((g) => g.prices.some((p) => p.venue === v)))
  const groups = new Map<string, Game[]>()
  for (const g of board.games) {
    const key = `${g.league}, ${day(g)}`
    groups.set(key, [...(groups.get(key) ?? []), g])
  }
  return (
    <section>
      <h2>Games</h2>
      <p className="sub">
        Bid and ask for each team to win. Your local time. Choose a team to start a strategy on it.
        {board.missing.length > 0 && ` ${board.missing.map(venueName).join(' and ')} did not answer.`}
      </p>
      {[...groups].map(([title, games]) => (
        <div className="scroll" key={title}>
          <table className="games">
            <caption>{title}</caption>
            <thead>
              <tr>
                <th scope="col">Start</th>
                <th scope="col">Team</th>
                <th aria-label="Score" />
                {venues.map((v) => (
                  <th scope="col" className="num" key={v}>
                    {venueName(v)}
                  </th>
                ))}
              </tr>
            </thead>
            {games.map((g) => (
              <GameRow key={g.teams.join()} g={g} venues={venues} onPick={onPick} />
            ))}
          </table>
        </div>
      ))}
      {!board.games.length && <p className="sub">No open games right now.</p>}
    </section>
  )
}

/** The headline says what happened, so the chart only has to show how. */
export function resultLine(total: number, closed: number, winners: number): string {
  const way = total > 0 ? `Up ${dollars(total)}` : total < 0 ? `Down ${dollars(-total)}` : 'Even'
  return `${way} after ${plural(closed, 'closed trade')}, ${plural(winners, 'winner')}`
}

type Props = { data: Data | null; board: Board | null; boardError: string; onPick: (text: string) => void }

export function Overview({ data, board, boardError, onPick }: Props) {
  const last = data?.curve[data.curve.length - 1]
  return (
    <div className="page">
      {data && (
        <section>
          <h2>Portfolio</h2>
          <Stats
            items={[
              { label: 'Total P&L', value: money(data.total_pnl), tone: tone(data.total_pnl), note: 'after fees' },
              { label: 'Closed today', value: money(data.realized_today), tone: tone(data.realized_today) },
              { label: 'In open positions', value: dollars(data.at_risk), note: plural(data.holdings.length, 'position') },
              { label: 'Strategies running', value: `${data.active}` },
            ]}
          />
          {last ? (
            <>
              <h3>{resultLine(last.value, data.closed, data.winners)}</h3>
              <LineChart points={data.curve} step format={money} axis={wholeDollars} label="Realized P&L, trade by trade" />
            </>
          ) : (
            <p className="sub">No trade has closed yet. The P&L curve starts with the first one.</p>
          )}
        </section>
      )}
      {data && data.holdings.length > 0 && (
        <section>
          <h2>Open positions</h2>
          {data.holdings.map((h) => (
            <div key={`${h.strategy_id}-${h.position.market}`}>
              <p className="sub">
                {h.strategy}, {venueName(h.venue)}
              </p>
              <Trades rows={[h.position]} sid={h.strategy_id} />
            </div>
          ))}
        </section>
      )}
      {board ? (
        <Games board={board} onPick={onPick} />
      ) : (
        <p className="sub">{boardError || 'Loading games…'}</p>
      )}
    </div>
  )
}
