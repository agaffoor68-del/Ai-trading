import { Brain, Clock, RefreshCw, TrendingDown, TrendingUp } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'

/**
 * Grok AI Radar card.
 *
 * Reads /grok-radar/signal (blueprints/grok_radar.py) every 15 minutes and on
 * tab focus. The strategy writes the file; this component never triggers a run.
 *
 * Install: copy to frontend/src/components/GrokRadarCard.tsx, then render
 * <GrokRadarCard /> inside frontend/src/pages/Dashboard.tsx and rebuild the
 * frontend (`npm run build`).
 */

interface Consensus {
  bias?: string
  score?: number
  agreement?: number
  contributors?: number
  registry_size?: number
}

interface StageRow {
  name?: string
  ok?: boolean
  detail?: string
}

interface SignalRow {
  symbol?: string
  exchange?: string
  interval?: string
  action?: 'BUY' | 'SELL' | 'WAIT' | string
  confidence?: number
  predicted_spot?: number | null
  ltp?: number | null
  entry?: number | null
  stop_loss?: number | null
  targets?: number[]
  reasoning?: string
  invalidation?: string
  status?: string
  blocked_reason?: string
  mode?: string
  generated_at?: string
  valid_until?: string
  consensus?: Consensus
  stages?: StageRow[]
}

interface RadarResponse {
  status?: string
  message?: string
  updated_at?: string | null
  signals?: SignalRow[]
}

const POLL_MS = 15 * 60 * 1000

function money(value?: number | null): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—'
  return `₹${value.toLocaleString('en-IN', { maximumFractionDigits: 2 })}`
}

function actionStyles(action?: string): { label: string; className: string } {
  switch ((action || 'WAIT').toUpperCase()) {
    case 'BUY':
      return { label: 'BUY', className: 'bg-green-600 text-white hover:bg-green-600' }
    case 'SELL':
      return { label: 'SELL', className: 'bg-red-600 text-white hover:bg-red-600' }
    default:
      return { label: 'WAIT', className: 'bg-muted text-muted-foreground' }
  }
}

function minutesAgo(iso?: string): number | null {
  if (!iso) return null
  const then = new Date(iso).getTime()
  if (Number.isNaN(then)) return null
  return Math.max(0, Math.round((Date.now() - then) / 60000))
}

export function GrokRadarCard() {
  const [data, setData] = useState<RadarResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const [refreshedAt, setRefreshedAt] = useState<Date | null>(null)

  const load = useCallback(async () => {
    try {
      const response = await fetch('/grok-radar/signal', {
        credentials: 'include',
        headers: { Accept: 'application/json' },
      })

      // A redirect to /login renders HTML, not JSON: treat it as signed out.
      const contentType = response.headers.get('content-type') || ''
      if (response.status === 401 || !contentType.includes('application/json')) {
        setError('Sign in to view the AI radar.')
        setData(null)
        return
      }
      if (!response.ok) {
        setError(`Signal endpoint returned ${response.status}`)
        return
      }

      const payload = (await response.json()) as RadarResponse
      setData(payload)
      setError(null)
      setRefreshedAt(new Date())
      setSelected((current) => {
        const rows = payload.signals || []
        if (current && rows.some((row) => row.symbol === current)) return current
        return rows[0]?.symbol ?? null
      })
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not reach the AI signal endpoint')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    load()
    const timer = window.setInterval(load, POLL_MS)
    const onFocus = () => {
      if (document.visibilityState === 'visible') load()
    }
    document.addEventListener('visibilitychange', onFocus)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', onFocus)
    }
  }, [load])

  const rows = data?.signals || []
  const signal = rows.find((row) => row.symbol === selected) || rows[0]
  const styles = actionStyles(signal?.action)
  const confidencePct = Math.round((signal?.confidence || 0) * 100)
  const age = minutesAgo(signal?.generated_at)
  const stale = signal?.valid_until ? new Date(signal.valid_until).getTime() < Date.now() : (age ?? 0) > 30
  const isDryRun = signal?.mode === 'dry_run'
  const blocked = signal?.status && signal.status !== 'ok'

  return (
    <Card className="col-span-full">
      <CardContent className="pt-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex items-center gap-2">
            <Brain className="h-5 w-5 text-primary" />
            <div>
              <p className="text-sm font-semibold">Grok AI Radar</p>
              <p className="text-xs text-muted-foreground">
                5-stage pipeline · news → indicators → Grok → execution
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            {isDryRun && <Badge variant="secondary">Dry run</Badge>}
            {stale && signal && (
              <Badge variant="destructive" className="gap-1">
                <Clock className="h-3 w-3" /> Stale
              </Badge>
            )}
            <Button
              type="button"
              size="icon"
              variant="ghost"
              onClick={() => load()}
              aria-label="Refresh AI radar"
            >
              <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
            </Button>
          </div>
        </div>

        {rows.length > 1 && (
          <div className="mt-4 flex flex-wrap gap-1.5">
            {rows.map((row) => (
              <Button
                key={row.symbol}
                type="button"
                size="sm"
                variant={row.symbol === signal?.symbol ? 'default' : 'outline'}
                onClick={() => setSelected(row.symbol ?? null)}
              >
                {row.symbol}
              </Button>
            ))}
          </div>
        )}

        {loading && !data && (
          <p className="mt-6 text-sm text-muted-foreground">Loading latest signal…</p>
        )}

        {!loading && error && <p className="mt-6 text-sm text-destructive">{error}</p>}

        {!loading && !error && !signal && (
          <p className="mt-6 text-sm text-muted-foreground">
            {data?.message || 'No signal yet. Start the AI strategy to populate the radar.'}
          </p>
        )}

        {signal && (
          <>
            <div className="mt-5 flex flex-wrap items-center gap-3">
              <Badge className={styles.className}>{styles.label}</Badge>
              <span className="text-sm font-medium">{signal.symbol}</span>
              <span className="text-xs text-muted-foreground">
                {signal.exchange} · {signal.interval} · LTP {money(signal.ltp)}
              </span>
              {signal.action === 'BUY' && <TrendingUp className="h-4 w-4 text-green-600" />}
              {signal.action === 'SELL' && <TrendingDown className="h-4 w-4 text-red-600" />}
            </div>

            {blocked && (
              <p className="mt-3 rounded-md bg-muted px-3 py-2 text-xs text-muted-foreground">
                Held back: {signal.blocked_reason || signal.status}
              </p>
            )}

            <div className="mt-5 grid grid-cols-2 gap-4 sm:grid-cols-4">
              <div>
                <p className="text-xs text-muted-foreground">Predicted Spot</p>
                <p className="text-lg font-semibold">{money(signal.predicted_spot)}</p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground">Entry</p>
                <p className="text-lg font-semibold">{money(signal.entry)}</p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground">Stop Loss</p>
                <p className="text-lg font-semibold text-red-600 dark:text-red-400">
                  {money(signal.stop_loss)}
                </p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground">Target</p>
                <p className="text-lg font-semibold text-green-600 dark:text-green-400">
                  {money(signal.targets?.[0])}
                </p>
              </div>
            </div>

            <div className="mt-5">
              <div className="flex items-center justify-between text-xs">
                <span className="text-muted-foreground">Confidence</span>
                <span className="font-medium">{confidencePct}%</span>
              </div>
              <div className="mt-1.5 h-2 w-full overflow-hidden rounded-full bg-muted">
                <div
                  className={`h-full rounded-full ${
                    confidencePct >= 70
                      ? 'bg-green-600'
                      : confidencePct >= 50
                        ? 'bg-amber-500'
                        : 'bg-red-500'
                  }`}
                  style={{ width: `${Math.min(100, Math.max(0, confidencePct))}%` }}
                />
              </div>
            </div>

            {signal.reasoning && (
              <div className="mt-4">
                <p className="text-xs font-medium text-muted-foreground">AI reasoning</p>
                <p className="mt-1 text-sm leading-relaxed">{signal.reasoning}</p>
              </div>
            )}

            <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
              {signal.consensus && (
                <span>
                  Consensus {signal.consensus.bias} ({signal.consensus.contributors ?? 0}/
                  {signal.consensus.registry_size ?? 0} indicators,{' '}
                  {Math.round((signal.consensus.agreement || 0) * 100)}% agreement)
                </span>
              )}
              <span>
                Updated {age === null ? '—' : age === 0 ? 'just now' : `${age} min ago`}
              </span>
              {refreshedAt && <span>Checked {refreshedAt.toLocaleTimeString('en-IN')}</span>}
            </div>
          </>
        )}
      </CardContent>
    </Card>
  )
}

export default GrokRadarCard
