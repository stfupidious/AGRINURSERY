import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { GerminationPrediction } from '../types'

const soilLevels: Record<string, number> = { DRY: 0, MODERATE: 1, 'MODERATELY MOIST': 1, MODERATELY_MOIST: 1, WET: 2, UNKNOWN: 3 }
const suitabilityLevels: Record<string, number> = { 'INSUFFICIENT DATA': 0, UNFAVORABLE: 1, MODERATE: 2, FAVORABLE: 3 }
const soilLabels = ['DRY', 'MODERATELY MOIST', 'WET', 'UNKNOWN']
const suitabilityLabels = ['INSUFFICIENT DATA', 'UNFAVORABLE', 'MODERATE', 'FAVORABLE']
const assessmentColor = (value: string | null | undefined, kind: 'temperature' | 'humidity' | 'soil' | 'suitability') => {
  const status = (value || '').toLowerCase().replaceAll('_', ' ')
  if (kind === 'temperature') {
    if (status.includes('cold')) return 'var(--status-water)'
    if (status.includes('hot') || status.includes('critical') || status.includes('high') || status.includes('unfavorable') || status.includes('error')) return 'var(--status-hot)'
    if (status.includes('warm') || status.includes('warning') || status.includes('review')) return 'var(--status-soil-dry)'
  }
  if (kind === 'humidity') {
    if (status.includes('humid') || status.includes('wet') || status.includes('high')) return 'var(--status-water)'
    if (status.includes('dry') || status.includes('low') || status.includes('warning') || status.includes('review')) return 'var(--status-soil-dry)'
  }
  if (kind === 'soil') {
    if (status.includes('wet')) return 'var(--status-water)'
    if (status.includes('dry')) return 'var(--status-soil-dry)'
  }
  if (kind === 'suitability') {
    if (status.includes('unfavorable') || status.includes('error')) return 'var(--status-hot)'
    if (status.includes('moderate')) return 'var(--status-soil-dry)'
  }
  if (status.includes('normal') || status.includes('moderate') || status.includes('optimal') || status.includes('favorable') || status.includes('within')) return 'var(--status-normal)'
  return 'var(--status-neutral)'
}

function SeriesChart({ data, title, dataKey, unit, levels, legend }: {
  data: Record<string, number | string | null>[]
  title: string
  dataKey: string
  unit?: string
  levels?: string[]
  legend: Array<[string, string]>
}) {
  const tick = (value: number) => levels ? levels[value] || '' : String(value)
  const format = (value: unknown) => levels ? levels[Number(value)] || 'UNKNOWN' : `${value}${unit ? ` ${unit}` : ''}`
  return <div className="plant-history-chart-card"><div className="chart-label"><i style={{ background: 'var(--chart-line)' }} />{title}{unit && <small>{unit}</small>}</div>
    {data.length ? <><div className="chart-wrap"><ResponsiveContainer width="100%" height="100%"><LineChart data={data} margin={{ top: 8, right: 10, left: -20, bottom: 0 }}>
      <CartesianGrid stroke="var(--line)" strokeDasharray="3 6" vertical={false} />
      <XAxis dataKey="time" tickLine={false} axisLine={false} tick={{ fill: 'var(--slate)', fontSize: 10 }} minTickGap={28} />
      <YAxis tickLine={false} axisLine={false} tick={{ fill: 'var(--slate)', fontSize: 9 }} width={levels ? 112 : 42} ticks={levels?.map((_, i) => i)} domain={levels ? [0, levels.length - 1] : ['auto', 'auto']} tickFormatter={tick} />
      <Tooltip formatter={(value) => [format(value), title]} contentStyle={{ border: '1px solid var(--line)', borderRadius: 9, color: 'var(--charcoal)' }} />
      <Line type={levels ? 'stepAfter' : 'monotone'} dataKey={dataKey} name={title} stroke="var(--chart-line)" strokeWidth={2.3} dot={(props: { cx?: number; cy?: number; payload?: Record<string, string | number | null> }) => <circle cx={props.cx ?? 0} cy={props.cy ?? 0} r={props.cx == null || props.cy == null ? 0 : 3} fill={String(props.payload?.[`${dataKey}Color`] || 'var(--status-neutral)')} stroke="white" strokeWidth={1.5} />} activeDot={(props: { cx?: number; cy?: number; payload?: Record<string, string | number | null> }) => <circle cx={props.cx ?? 0} cy={props.cy ?? 0} r={props.cx == null || props.cy == null ? 0 : 4} fill={String(props.payload?.[`${dataKey}Color`] || 'var(--status-neutral)')} stroke="white" strokeWidth={1.5} />} connectNulls={false} />
    </LineChart></ResponsiveContainer></div><div className="sensor-chart-legend">{legend.map(([tone, label]) => <span className={`legend-${tone}`} key={tone}><i />{label}</span>)}</div></> : <p className="muted-copy">No prediction history yet.</p>}
  </div>
}

export function PlantHistoryCharts({ predictions }: { predictions: GerminationPrediction[] }) {
  const data = [...predictions].reverse().map(item => ({
    time: item.observed_at ? new Date(item.observed_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : 'Unknown',
    temperature: item.temperature,
    temperatureColor: assessmentColor(item.temperature_assessment.condition || item.temperature_assessment.category || item.temperature_assessment.status, 'temperature'),
    humidity: item.humidity,
    humidityColor: assessmentColor(item.humidity_assessment.condition || item.humidity_assessment.category || item.humidity_assessment.status, 'humidity'),
    soil: soilLevels[String(item.soil_moisture_assessment.condition || '').replaceAll(' ', '_')] ?? null,
    soilColor: assessmentColor(item.soil_state, 'soil'),
    suitability: suitabilityLevels[item.suitability_category] ?? 0,
    suitabilityColor: assessmentColor(item.suitability_category, 'suitability'),
  }))
  return <div className="plant-history-chart-grid">
    <SeriesChart data={data} title="Temperature" dataKey="temperature" unit="°C" legend={[["cold", "Cold"], ["normal", "Moderate"], ["warm", "Warm"], ["hot", "Hot"]]} />
    <SeriesChart data={data} title="Humidity" dataKey="humidity" unit="%" legend={[["air-dry", "Low"], ["normal", "Moderate"], ["humid", "High"]]} />
    <SeriesChart data={data} title="Soil condition" dataKey="soil" levels={soilLabels} legend={[["dry", "Dry"], ["moderate", "Moderate"], ["wet", "Wet"]]} />
    <SeriesChart data={data} title="Germination suitability" dataKey="suitability" levels={suitabilityLabels} legend={[["pending", "Insufficient data"], ["hot", "Unfavorable"], ["air-dry", "Moderate"], ["normal", "Favorable"]]} />
  </div>
}
