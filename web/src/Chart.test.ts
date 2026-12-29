import { expect, test } from 'vitest'
import { ticks } from './Chart'
import { cents, wholeDollars } from './format'

test('axis ticks are round and stay inside the range', () => {
  expect(ticks(-260, 60)).toEqual([-200, -100, 0])
  expect(ticks(0.18, 0.66).map(cents)).toEqual(['20¢', '40¢', '60¢'])
  expect(ticks(5, 5).length).toBeGreaterThan(0)
})

test('prices and dollars read cleanly', () => {
  expect([0.28, 0.285, 0.07].map(cents)).toEqual(['28¢', '28.5¢', '7¢'])
  expect(wholeDollars(-200)).toBe('-$200')
})
