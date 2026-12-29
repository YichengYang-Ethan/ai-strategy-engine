import { useEffect, useRef, useState } from 'react'
import { api, type Backtest, type Detail, type Preview, type Spec } from './api/client'
import { time } from './format'
import { BacktestCard, Positions, PreviewCard } from './Results'

function SpecTable({ spec, title }: { spec: Spec; title: string }) {
  return (
    <div className="card">
      <h3>{title}</h3>
      <dl>
        {spec.rows.map((r, i) => (
          <div key={i}>
            <dt>{r.label === spec.rows[i - 1]?.label ? '' : r.label}</dt>
            <dd>{r.text}</dd>
          </div>
        ))}
      </dl>
    </div>
  )
}

/** Something the chat started. A new number means a new job. */
export type Job = { what: 'test' | 'preview' | 'backtest'; number: number }

type Props = { detail: Detail; job: Job | null; onChange: () => Promise<void> }

export function StrategyPanel({ detail, job, onChange }: Props) {
  const { summary, live, draft, positions, events } = detail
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

  return (
    <aside className="panel" aria-label="Strategy">
      <header>
        <h2>{(draft ?? live)?.name}</h2>
        <span className={`pill ${summary.status}`}>{summary.status}</span>
      </header>
      {summary.reason && <p className="sub">{summary.reason}</p>}
      <div className="actions">
        {draft && (
          <button
            className="primary"
            disabled={!!busy}
            onClick={() =>
              run('Starting', async () => {
                await api.activate(id, draft.version)
                setPreview(null) // it described the moment before the start
              })
            }
          >
            Activate version {draft.version}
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
        <button
          disabled={!!busy}
          onClick={() => run('Finding markets', check)}
        >
          Check now
        </button>
        <button
          disabled={!!busy}
          onClick={() => run('Testing on finished games', replay)}
        >
          Backtest
        </button>
      </div>
      {busy && <p className="sub">{busy}…</p>}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {summary.status === 'paused' && <p className="sub">Paused. Open positions still follow their exits.</p>}
      {preview && <PreviewCard result={preview} />}
      <BacktestCard rounds={rounds} />
      {draft && <SpecTable spec={draft} title={`Version ${draft.version}, draft`} />}
      {live && <SpecTable spec={live} title={`Version ${live.version}, approved`} />}
      <div className="card">
        <h3>Positions</h3>
        {positions.length ? <Positions rows={positions} /> : <p className="sub">None yet.</p>}
      </div>
      <div className="card">
        <h3>Log</h3>
        <ul className="log">
          {events.map((e, i) => (
            <li key={i}>
              <span className="sub">{time(e.ts)}</span> <b>{e.kind}</b> {e.detail}
            </li>
          ))}
        </ul>
        {!events.length && <p className="sub">Nothing has happened yet.</p>}
      </div>
    </aside>
  )
}
