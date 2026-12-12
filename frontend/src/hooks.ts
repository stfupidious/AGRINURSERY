import { useCallback, useEffect, useRef, useState } from 'react'

const DEFAULT_REFRESH_INTERVAL_MS = 15000
const isPageVisible = () => document.visibilityState === 'visible'

export function useResource<T>(loader: () => Promise<T>, interval = DEFAULT_REFRESH_INTERVAL_MS, key?: unknown) {
  const loaderRef = useRef(loader)
  loaderRef.current = loader
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [lastSuccessAt, setLastSuccessAt] = useState<string | null>(null)
  const [revision, setRevision] = useState(0)
  const dataRef = useRef<T | null>(null)
  const inFlightRef = useRef(false)
  const rerunRef = useRef(false)
  const mountedRef = useRef(false)
  const loadRef = useRef<(() => void) | null>(null)
  const keyRef = useRef(key)
  const reload = useCallback(() => setRevision(value => value + 1), [])
  useEffect(() => {
    if (!Object.is(keyRef.current, key)) {
      keyRef.current = key
      dataRef.current = null
      setData(null)
      setError(null)
      setLastSuccessAt(null)
      setLoading(true)
    }
    mountedRef.current = true
    const run = async () => {
      if (!isPageVisible() || loadRef.current !== load) return
      if (inFlightRef.current) { rerunRef.current = true; return }
      inFlightRef.current = true
      if (mountedRef.current && loadRef.current === load) {
        if (!dataRef.current) setLoading(true)
        else setRefreshing(true)
      }
      try {
        const next = await loaderRef.current()
        if (mountedRef.current && loadRef.current === load) {
          dataRef.current = next
          setData(next)
          setError(null)
          setLastSuccessAt(new Date().toISOString())
        }
      } catch (cause) {
        if (mountedRef.current && loadRef.current === load) setError(cause instanceof Error ? cause.message : 'Could not load this information.')
      } finally {
        inFlightRef.current = false
        if (mountedRef.current && loadRef.current === load) { setLoading(false); setRefreshing(false) }
        const rerun = rerunRef.current
        rerunRef.current = false
        if (rerun && isPageVisible()) loadRef.current?.()
      }
    }
    const load = () => { void run() }
    loadRef.current = load
    const onVisibilityChange = () => { if (document.visibilityState === 'visible') load() }
    void load()
    const timer = interval ? window.setInterval(load, interval) : undefined
    document.addEventListener('visibilitychange', onVisibilityChange)
    return () => {
      mountedRef.current = false
      if (loadRef.current === load) loadRef.current = null
      if (timer) window.clearInterval(timer)
      document.removeEventListener('visibilitychange', onVisibilityChange)
    }
  }, [interval, revision, key])
  return { data, error, loading, refreshing, lastSuccessAt, reload }
}
