import { useMemo } from 'react'
import { ArrowDownRight, ArrowUpRight, CheckCircle2, ChevronRight, CircleHelp, Leaf, LoaderCircle, RefreshCw, WifiOff, AlertTriangle } from 'lucide-react'
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { Reading, SettingsData } from '../types'
import { humidityCondition, soilCondition, soilStateLabel, soilStateTone, temperatureCondition } from '../environment'
import type { EnvironmentalStatus, SensorCondition } from '../environment'

export function PageTitle({ eyebrow, title, description, action }: { eyebrow?: string; title: string; description?: string; action?: React.ReactNode }) {
  return <div className="page-title"><div><div className="eyebrow">{eyebrow}</div><h1>{title}</h1>{description && <p>{description}</p>}</div>{action && <div className="page-actions">{action}</div>}</div>
}
export function Panel({ title, note, action, children, className = '' }: { title?: string; note?: string; action?: React.ReactNode; children: React.ReactNode; className?: string }) {
  return <section className={`panel ${className}`}>{(title || note || action) && <header className="panel-heading"><div>{title && <h2>{title}</h2>}{note && <p>{note}</p>}</div>{action}</header>}{children}</section>
}
export function Metric({ label, value, unit, icon: Icon, tone = 'green', caption, status }: { label: string; value: string | number; unit?: string; icon: React.ElementType; tone?: string; caption?: string; status?: string }) {
  return <article className={`metric-card tone-${tone}`}><div className="metric-top">{status && <span className="mini-status"><i />{status}</span>}</div><div className="metric-label"><Icon className="metric-label-icon" size={16} strokeWidth={1.8} aria-hidden="true" /><span>{label}</span></div><div className="metric-value">{value}<small>{unit}</small></div>{caption && <div className="metric-caption">{caption}</div>}</article>
}
const ToneIcon = ({ tone }: { tone: SensorCondition['tone'] }) => {
  const Icon = tone === 'normal' || tone === 'optimal' ? CheckCircle2
    : ['cold', 'critical-cold', 'warm', 'hot', 'very-dry', 'dry', 'air-dry', 'wet', 'very-wet', 'humid', 'very-humid'].includes(tone) ? AlertTriangle
      : CircleHelp
  return <Icon size={13} aria-hidden="true" />
}
export function SensorMetric({ label, value, unit, icon: Icon, condition, caption }: { label: string; value: string | number; unit?: string; icon: React.ElementType; condition: SensorCondition; caption?: string }) {
  return <article className={`metric-card sensor-metric sensor-${condition.tone}`} aria-label={`${label}: ${value}${unit ? ` ${unit}` : ''}, ${condition.label}`}>
    <div className="metric-top"><span className="sensor-state"><ToneIcon tone={condition.tone} />{condition.label}</span></div>
    <div className="metric-label"><Icon className="metric-label-icon" size={16} strokeWidth={1.8} aria-hidden="true" /><span>{label}</span></div><div className="metric-value">{value}<small>{unit}</small></div>
    <div className="sensor-indicator" aria-hidden="true"><i style={{ width: condition.indicator === null ? '0%' : `${condition.indicator}%` }} /></div>
    {caption && <div className="metric-caption">{caption}</div>}
  </article>
}
export function EnvironmentStatusPanel({ status }: { status: EnvironmentalStatus }) {
  return <section className={`environment-panel environment-${status.overall.tone}`} aria-labelledby="environment-panel-title">
    <div className="environment-summary">
      <span className="environment-symbol"><ToneIcon tone={status.overall.tone} /></span>
      <div><span className="small-cap">LIVE ENVIRONMENT ASSESSMENT</span><h2 id="environment-panel-title">{status.overall.label}</h2><p>{status.overall.detail}</p></div>
      <span className={`environment-source ${status.isLive ? 'source-live' : 'source-offline'}`}><i />{status.isLive ? 'LIVE SENSORS' : 'NO LIVE DATA'}</span>
    </div>
    <div className="environment-metrics">
      {([['Temperature', status.temperature], ['Air humidity', status.humidity], ['Soil moisture', status.soil]] as const).map(([name, item]) => <div className="environment-metric" key={name}><span>{name}</span><strong><ToneIcon tone={item.tone} />{item.label}</strong></div>)}
      <div className="environment-metric plant-condition"><span>Plant condition</span><strong><ToneIcon tone={status.plant.tone} />{status.plant.label}</strong></div>
    </div>
    <p className="environment-footnote">Status bands use the thresholds configured in Settings. This is an operational display, not crop-specific agronomic advice.</p>
  </section>
}
export function Empty({ icon: Icon = Leaf, title, detail, action }: { icon?: React.ElementType; title: string; detail: string; action?: React.ReactNode }) {
  return <div className="empty-state"><span className="empty-icon"><Icon size={22} /></span><strong>{title}</strong><p>{detail}</p>{action}</div>
}
export function ErrorBox({ message }: { message: string }) { return <div className="error-box"><WifiOff size={18} /><span>{message}</span></div> }
export function Loading() { return <div className="loading"><LoaderCircle size={18} className="spin" /> Loading nursery data…</div> }
export function IconButton({ title, onClick, children, disabled = false }: { title: string; onClick: () => void; children: React.ReactNode; disabled?: boolean }) {
  return <button type="button" className="icon-button" aria-label={title} title={title} onClick={onClick} disabled={disabled}>{children}</button>
}
export function Badge({ children, tone = 'neutral' }: { children: React.ReactNode; tone?: string }) { return <span className={`badge badge-${tone}`}>{children}</span> }
export function EnvironmentalValue({ condition, children }: { condition: SensorCondition; children: React.ReactNode }) { return <span className={`environment-status-value sensor-${condition.tone}`}>{children}</span> }
export function SoilStateBadge({ state }: { state: string | null | undefined }) { return <span className={`environment-badge sensor-${soilStateTone(state)}`}>{soilStateLabel(state)}</span> }
export function SensorChart({ readings, metric, label, unit, settings = null }: { readings: Reading[]; metric: 'temperature' | 'humidity' | 'soil_moisture_percent'; label: string; unit: string; settings?: SettingsData | null }) {
  const data = useMemo(() => [...readings].reverse().map(reading => {
    const value = metric === 'soil_moisture_percent' ? reading.soil_moisture_percent : reading[metric]
    const condition = metric === 'temperature' ? temperatureCondition(value, true, settings)
      : metric === 'humidity' ? humidityCondition(value, true, settings)
        : soilCondition(value, reading.soil_state, true)
    return { reading, time: new Date(reading.observed_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }), value, conditionColor: condition.color }
  }).filter(item => item.value != null), [readings, metric, settings])
  const values = data.map(item => Number(item.value)).filter(Number.isFinite)
  const summary = values.length
    ? `${values.length} readings range from ${Math.min(...values).toFixed(1)} to ${Math.max(...values).toFixed(1)} ${unit}; values ${values[values.length - 1] > values[0] ? 'increased' : values[values.length - 1] < values[0] ? 'decreased' : 'stayed level'} from ${values[0].toFixed(1)} to ${values[values.length - 1].toFixed(1)} ${unit}.`
    : `${data.length} recorded measurements.`
  const seriesColor = 'var(--chart-line)'
  const legend = metric === 'temperature' ? [['cold', 'Cold'], ['normal', 'Moderate'], ['warm', 'Warm'], ['hot', 'Hot']]
    : metric === 'humidity' ? [['air-dry', 'Low'], ['normal', 'Moderate'], ['humid', 'High']]
      : [['dry', 'Dry'], ['moderate', 'Moderate'], ['wet', 'Wet']]
  if (!data.length) return <div className="chart-empty"><CircleHelp size={18} /><span>No {label.toLowerCase()} history has been received yet.</span></div>
  return <><div className="chart-wrap" role="img" aria-label={`${label} chart. ${summary}`}><ResponsiveContainer width="100%" height="100%"><LineChart data={data} margin={{ top: 8, right: 10, left: -20, bottom: 0 }}><CartesianGrid stroke="var(--line)" strokeDasharray="3 6" vertical={false} /><XAxis dataKey="time" tickLine={false} axisLine={false} tick={{ fill: 'var(--slate)', fontSize: 11 }} minTickGap={28} /><YAxis tickLine={false} axisLine={false} tick={{ fill: 'var(--slate)', fontSize: 11 }} width={40} /><Tooltip cursor={{ stroke: 'var(--accent-gold)', strokeDasharray: '4 4' }} contentStyle={{ border: '1px solid var(--line)', borderRadius: 10, color: 'var(--charcoal)', boxShadow: '0 8px 24px rgba(38, 51, 45, .10)' }} formatter={(value) => [`${value} ${unit}`, label]} /><Line type="monotone" dataKey="value" name={label} stroke={seriesColor} strokeWidth={2.5} dot={(props: { cx?: number; cy?: number; payload?: { conditionColor?: string } }) => <circle cx={props.cx ?? 0} cy={props.cy ?? 0} r={props.cx == null || props.cy == null ? 0 : 3} fill={props.payload?.conditionColor || 'var(--status-neutral)'} stroke="white" strokeWidth={1.5} />} activeDot={(props: { cx?: number; cy?: number; payload?: { conditionColor?: string } }) => <circle cx={props.cx ?? 0} cy={props.cy ?? 0} r={props.cx == null || props.cy == null ? 0 : 4} fill={props.payload?.conditionColor || 'var(--status-neutral)'} stroke="white" strokeWidth={2} />} connectNulls={false} /></LineChart></ResponsiveContainer></div><div className="sensor-chart-legend" aria-label={`${label} status legend`}>{legend.map(([tone, text]) => <span className={`legend-${tone}`} key={tone}><i />{text}</span>)}</div></>
}
export function SoilGauge({ value, state }: { value: number | null; state?: string | null }) {
  const width = value === null ? '0%' : `${Math.max(0, Math.min(100, value))}%`
  const condition = soilCondition(value, state, value !== null)
  return <div className={`soil-gauge sensor-${condition.tone}`}><div className="soil-gauge-top"><span>Reference-based soil moisture</span><span>{value === null ? 'Unavailable' : `${value.toFixed(1)}%`}</span></div><div className="soil-track"><i style={{ width, backgroundColor: condition.color }} /></div><small>Calculated by FastAPI from the fixed soil calibration references.</small></div>
}
export function Trend({ values }: { values: number[] }) {
  if (values.length < 2) return null
  const delta = values[values.length - 1] - values[values.length - 2]
  const Icon = delta >= 0 ? ArrowUpRight : ArrowDownRight
  return <span className={`trend ${delta >= 0 ? 'trend-up' : 'trend-down'}`}><Icon size={13} />{Math.abs(delta).toFixed(1)}</span>
}
export function RefreshButton({ onClick, spinning }: { onClick: () => void; spinning?: boolean }) { return <button className="button button-secondary" onClick={onClick}><RefreshCw size={15} className={spinning ? 'spin' : ''} />Refresh</button> }
export function Breadcrumb({ items }: { items: string[] }) { return <div className="breadcrumb">{items.map((item, i) => <span key={item}>{i > 0 && <ChevronRight size={12} />}{item}</span>)}</div> }
