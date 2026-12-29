export const money = (x: number | null) =>
  x === null ? 'not known' : `${x < 0 ? '-' : x > 0 ? '+' : ''}$${Math.abs(x).toFixed(2)}`

export const cents = (x: number) => `${(x * 100).toFixed(x * 100 === Math.round(x * 100) ? 0 : 1)}¢`

export const tone = (x: number | null) => (x === null || x === 0 ? '' : x > 0 ? 'up' : 'down')

export const time = (ts: number) =>
  new Date(ts * 1000).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })

export const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`
