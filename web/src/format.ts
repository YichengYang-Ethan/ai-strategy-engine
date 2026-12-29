export const money = (x: number | null) =>
  x === null ? 'not known' : `${x < 0 ? '-' : x > 0 ? '+' : ''}${dollars(Math.abs(x))}`

export const dollars = (x: number) =>
  `$${x.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`

/** 0.28 * 100 is 28.000000000000004, so round before deciding whether a decimal is needed. */
export const cents = (x: number) => `${Math.round(x * 1000) / 10}¢`

export const wholeDollars = (x: number) => `${x < 0 ? '-' : ''}$${Math.abs(x).toLocaleString('en-US')}`

export const tone = (x: number | null) => (x === null || x === 0 ? '' : x > 0 ? 'up' : 'down')

export const time = (ts: number) =>
  new Date(ts * 1000).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })

export const date = (ts: number) =>
  new Date(ts * 1000).toLocaleDateString([], { month: 'short', day: 'numeric' })

export const clock = (ts: number) =>
  new Date(ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })

export const ago = (seconds: number) =>
  seconds < 90 ? `${Math.max(0, seconds)} s ago` : seconds < 5400 ? `${Math.round(seconds / 60)} min ago` : `${Math.round(seconds / 3600)} h ago`

export const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`

export const venueName = (v: string) => (v === 'kalshi' ? 'Kalshi' : 'Polymarket')
