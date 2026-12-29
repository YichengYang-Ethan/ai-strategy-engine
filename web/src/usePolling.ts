import { useCallback, useEffect, useRef, useState } from 'react'

/** Loads now and then every few seconds. A slow answer to an old question is dropped. */
export function usePolling<T>(load: () => Promise<T>, every = 5000) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState('')
  const latest = useRef(0)

  const refresh = useCallback(async () => {
    const mine = ++latest.current
    try {
      const value = await load()
      if (mine === latest.current) {
        setData(value)
        setError('')
      }
    } catch (e) {
      if (mine === latest.current) setError((e as Error).message)
    }
  }, [load])

  useEffect(() => {
    void refresh()
    const timer = setInterval(refresh, every)
    return () => {
      clearInterval(timer)
      latest.current++
    }
  }, [refresh, every])

  return { data, error, refresh }
}
