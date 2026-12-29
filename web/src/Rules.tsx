import type { Spec } from './api/client'

const has = (spec: Spec | null, label: string, text: string) =>
  spec === null || spec.rows.some((r) => r.label === label && r.text === text)

/** The rules of one version. Lines the other version does not have are marked. */
export function Rules({ spec, title, before = null }: { spec: Spec; title: string; before?: Spec | null }) {
  return (
    <div className="rules">
      <h3>{title}</h3>
      <dl>
        {spec.rows.map((r, i) => (
          <div key={i} className={has(before, r.label, r.text) ? '' : 'new'}>
            <dt>{r.label === spec.rows[i - 1]?.label ? '' : r.label}</dt>
            <dd>
              {r.text}
              {!has(before, r.label, r.text) && <b className="tag">changed</b>}
            </dd>
          </div>
        ))}
      </dl>
    </div>
  )
}
