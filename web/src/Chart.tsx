import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'
import type { Point } from './api/client'
import { date, time } from './format'

type Level = { value: number; label: string }
type Mark = Point & { label: string; kind: 'in' | 'out' }
type Props = {
  points: Point[]
  label: string // what the chart shows, for people who can't see it
  format: (x: number) => string
  axis?: (x: number) => string // shorter form for the axis, if there is one
  step?: boolean // one point per trade, evenly spaced, and the value holds until the next
  levels?: Level[]
  marks?: Mark[]
  height?: number
}

const DOTS = 40 // more points than this and the dots touch
const PAD = { top: 14, right: 104, bottom: 26, left: 52 }

/** Two to five round numbers that cover the range. */
export function ticks(low: number, high: number): number[] {
  const rough = (high - low) / 4 || 1
  const power = 10 ** Math.floor(Math.log10(rough))
  const step = [1, 2, 5, 10].map((m) => m * power).find((s) => s >= rough) ?? 10 * power
  const out = []
  for (let i = Math.ceil(low / step); i * step <= high + step / 1e6; i++) out.push(i * step)
  return out
}

function useWidth() {
  const box = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(640)
  useEffect(() => {
    if (!box.current || typeof ResizeObserver === 'undefined') return
    const watch = new ResizeObserver(([entry]) => entry && setWidth(Math.max(280, entry.contentRect.width)))
    watch.observe(box.current)
    return () => watch.disconnect()
  }, [])
  return { box, width }
}

export function LineChart({ points, label, format, axis = format, step = false, levels = [], marks = [], height = 200 }: Props) {
  const { box, width } = useWidth()
  const [at, setAt] = useState<number | null>(null)
  const first = points[0]
  const last = points[points.length - 1]
  if (!first || !last) return null

  const values = [...points, ...levels, ...marks].map((p) => p.value)
  const [low, high] = [Math.min(...values), Math.max(...values)]
  const room = (high - low || Math.abs(high) || 1) * 0.08
  const [bottom, top] = [low - room, high + room]
  const right = width - PAD.right
  const across = (share: number) => PAD.left + share * (right - PAD.left)
  const x = (ts: number) => across((ts - first.ts) / (last.ts - first.ts || 1))
  const xs = points.map((p, i) => (step ? across(i / (points.length - 1 || 1)) : x(p.ts)))
  const y = (v: number) => height - PAD.bottom - ((v - bottom) / (top - bottom)) * (height - PAD.top - PAD.bottom)

  const path = points
    .map((p, i) => {
      if (i === 0) return `M${xs[i]},${y(p.value)}`
      return step ? `H${xs[i]}V${y(p.value)}` : `L${xs[i]},${y(p.value)}`
    })
    .join('')
  const dates = (step || width < 520 ? [0, 1] : [0, 0.5, 1]).map((f) => ({ f, ts: first.ts + f * (last.ts - first.ts) }))
  const hover = at === null ? null : points[at]
  const hoverX = xs[at ?? 0] ?? 0

  const nearest = (e: PointerEvent<SVGSVGElement>) => {
    const px = ((e.clientX - e.currentTarget.getBoundingClientRect().left) / e.currentTarget.clientWidth) * width
    let best = 0
    xs.forEach((here, i) => {
      if (Math.abs(here - px) < Math.abs(xs[best]! - px)) best = i
    })
    setAt(best)
  }
  const onKey = (e: KeyboardEvent) => {
    const move = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0
    if (!move) return
    e.preventDefault()
    setAt((i) => Math.min(points.length - 1, Math.max(0, (i ?? points.length - 1) + move)))
  }

  return (
    <div className="chart" ref={box}>
      <svg
        viewBox={`0 0 ${width} ${height}`}
        height={height}
        role="img"
        aria-label={label}
        tabIndex={0}
        onPointerMove={nearest}
        onPointerLeave={() => setAt(null)}
        onBlur={() => setAt(null)}
        onKeyDown={onKey}
      >
        {ticks(bottom, top).map((t) => (
          <g key={t}>
            <line className={Math.abs(t) < 1e-9 ? 'zero' : 'grid'} x1={PAD.left} x2={right} y1={y(t)} y2={y(t)} />
            <text x={PAD.left - 8} y={y(t) + 4} textAnchor="end">
              {axis(t)}
            </text>
          </g>
        ))}
        {dates.map(({ f, ts }, i) => (
          <text
            key={f}
            x={across(f)}
            y={height - 6}
            textAnchor={i === 0 ? 'start' : i === dates.length - 1 ? 'end' : 'middle'}
          >
            {step ? date(ts) : time(ts)}
          </text>
        ))}
        {levels.map((l) => (
          <g key={l.label}>
            <line className="level" x1={PAD.left} x2={right} y1={y(l.value)} y2={y(l.value)} />
            <text x={right + 8} y={y(l.value) + 4}>
              {l.label}
            </text>
          </g>
        ))}
        <path className="line" d={path} />
        {step &&
          points.length <= DOTS &&
          points.map((p, i) => <circle key={i} className="dot" cx={xs[i]} cy={y(p.value)} r={4} />)}
        {marks.map((m) => (
          <circle key={m.label} className={`dot ${m.kind}`} cx={x(m.ts)} cy={y(m.value)} r={6} />
        ))}
        {step && (
          <text className="end" x={right + 8} y={y(last.value) + 4}>
            {format(last.value)}
          </text>
        )}
        {hover && (
          <g>
            <line className="cross" x1={hoverX} x2={hoverX} y1={PAD.top} y2={height - PAD.bottom} />
            <circle className="dot" cx={hoverX} cy={y(hover.value)} r={5} />
          </g>
        )}
      </svg>
      {hover && (
        <div
          className="tip"
          style={hoverX > width / 2 ? { right: width - hoverX + 10 } : { left: hoverX + 10 }}
        >
          <b>{format(hover.value)}</b> {time(hover.ts)}
        </div>
      )}
      {marks.length > 0 && (
        <ul className="key">
          {marks.map((m) => (
            <li key={m.label}>
              <i className={m.kind} /> {m.label}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
