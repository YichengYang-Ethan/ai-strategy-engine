import { useEffect, useRef, useState } from 'react'
import { api, type Backtest, type Detail, type Preview } from './api/client'
import { LineChart } from './Chart'
import { dollars, money, plural, time, tone, venueName, wholeDollars } from './format'
import { resultLine, Stats } from './Overview'
import { BacktestCard, PreviewCard } from './Results'
import { Rules } from './Rules'
import { Trades } from './Trades'

/** Something the chat started. A new number means a new job. */
export type Job = { what: 'test' | 'preview' | 'backtest'; number: number }

type Props = { detail: Detail; job: Job | null; realMoney: boolean; onChange: () => Promise<void> }

/** Markets that a limit held back share one line, so they don't bury the trades. */
function LogText({ entry }: { entry: Detail['events'][number] }) {
  const { detail, markets } = entry
  if (markets.length < 2) return <span>{markets.length ? `${markets[0]}: ${detail}` : detail}</span>
  return (
    <details>
      <summary>
        {plural(markets.length, 'market')}: {detail}
      </summary>
      {markets.join('; ')}
    </details>
  )
}

export function StrategyPanel({ detail, job, realMoney, onChange }: Props) {
  const { summary, live, draft, positions, events, curve } = detail
  const id = summary.id
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [preview, setPreview] = useState<Preview | null>(null)
  const [rounds, setRounds] = useState<Backtest[]>([])

  async function run(label: string, work: () => Promise<unknown>) {
    setBusy(label)
    setError('')
    try {
      await work()
      await onChange()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy('')
    }
  }

  const check = async () => setPreview(await api.preview(id))
  const replay = async () => setRounds(await api.backtest(id))
  const activate = async () => {
    await api.activate(id, draft!.version)
    setPreview(null) // it described the moment before the start
  }

  // Every new draft is matched to markets and tested without being asked.
  const done = useRef(0)
  useEffect(() => {
    if (!job || job.number === done.current) return
    done.current = job.number
    void (async () => {
      if (job.what !== 'backtest') await run('Finding markets', check)
      if (job.what !== 'preview') await run('Testing on finished games', replay)
    })()
  })

  const held = positions.filter((p) => p.open)
  const closed = positions.filter((p) => !p.open)
  const last = curve[curve.length - 1]
  return (
    <div className="page" role="region" aria-label="Strategy">
      <div className="head">
        <div>
          <h1>{(draft ?? live)?.name}</h1>
          <p className="sub">
            <b className={`pill ${summary.status}`}>{summary.status}</b> {venueName(summary.venue)}
            {summary.reason && `, ${summary.reason}`}
          </p>
        </div>
        <div className="actions">
          {draft && (
            <button className="go" disabled={!!busy} onClick={() => run('Starting', activate)}>
              Activate version {draft.version}
              {realMoney && ' with real money'}
            </button>
          )}
          {summary.status === 'active' && (
            <button disabled={!!busy} onClick={() => run('Pausing', () => api.pause(id))}>
              Pause
            </button>
          )}
          {summary.status === 'paused' && (
            <button disabled={!!busy} onClick={() => run('Resuming', () => api.resume(id))}>
              Resume
            </button>
          )}
          <button disabled={!!busy} onClick={() => run('Finding markets', check)}>
            Check now
          </button>
          <button disabled={!!busy} onClick={() => run('Testing on finished games', replay)}>
            Backtest
          </button>
        </div>
      </div>
      {busy && (
        <p className="busy" role="status">
          {busy}…
        </p>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {summary.status === 'paused' && <p className="sub">Paused. Open positions still follow their exits.</p>}

      {live && (
        <Stats
          items={[
            { label: 'Total P&L', value: money(summary.total_pnl), tone: tone(summary.total_pnl), note: 'after fees' },
            { label: 'Closed today', value: money(summary.realized_today), tone: tone(summary.realized_today) },
            {
              label: 'In open positions',
              value: dollars(held.reduce((sum, p) => sum + p.cost, 0)),
              note: plural(held.length, 'position'),
            },
            { label: 'Closed trades', value: `${closed.length}` },
          ]}
        />
      )}

      <section>
        <h2>Rules</h2>
        <div className="versions">
          {draft && <Rules spec={draft} title={`Version ${draft.version}, draft`} before={live} />}
          {live && <Rules spec={live} title={`Version ${live.version}, approved`} />}
        </div>
      </section>

      {preview && <PreviewCard result={preview} paused={summary.status === 'paused'} />}
      <BacktestCard rounds={rounds} sid={id} />

      {live && (
        <section>
          <h2>Positions</h2>
          {last && (
            <>
              <h3>{resultLine(last.value, closed.length, closed.filter((p) => (p.pnl ?? 0) > 0).length)}</h3>
              {curve.length > 1 && <LineChart points={curve} step format={money} axis={wholeDollars} label="Realized P&L, trade by trade" />}
            </>
          )}
          {positions.length ? (
            <Trades rows={positions} sid={id} />
          ) : (
            <p className="sub">None yet. The worker buys when the entry rule comes true.</p>
          )}
        </section>
      )}
      <section>
        <h2>Log</h2>
        <ul className="log">
          {events.map((e, i) => (
            <li key={i}>
              <time>{time(e.ts)}</time> <b>{e.kind}</b> <LogText entry={e} />
            </li>
          ))}
        </ul>
        {!events.length && <p className="sub">Nothing has happened yet.</p>}
      </section>
    </div>
  )
}
