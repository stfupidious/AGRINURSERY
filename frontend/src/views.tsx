import { lazy, Suspense, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { AlertTriangle, ArrowDownToLine, CalendarDays, Check, ChevronDown, CircleHelp, CloudSun, Cpu, Database, Droplets, ExternalLink, Eye, Leaf, Pencil, Plus, Radio, Sprout, Thermometer, Trash2, Volume2, VolumeX, X } from 'lucide-react'
import { api, downloadResearchCsv } from './api'
import { useResource } from './hooks'
import type { Batch, BuzzerMode, Crop, CropConditionMetric, CropConditions, GerminationPrediction, GerminationReference, Latest, PlantRequirements, Prediction, SettingsData } from './types'
import { Badge, Empty, EnvironmentalValue, EnvironmentStatusPanel, ErrorBox, IconButton, Loading, Metric, PageTitle, Panel, RefreshButton, SensorChart, SensorMetric, SoilGauge, SoilStateBadge } from './components/ui'
import { environmentalStatus, humidityCondition, soilStateLabel, soilStateTone, temperatureCondition } from './environment'
import { PlantHistoryCharts } from './components/PlantHistoryCharts'
import { AiCropEstimationDashboard } from './components/AiCropEstimationDashboard'

const NurseryScene = lazy(() => import('./components/NurseryScene'))
function SceneLoader({ latest, settings }: { latest: Latest | null; settings: SettingsData | null }) { return <Suspense fallback={<div className="scene-loading"><span className="spin">◌</span>Loading interactive 3D nursery…</div>}><NurseryScene latest={latest} settings={settings} /></Suspense> }

const latestForDisplay = (value: Latest | null, requestFailed: boolean) => requestFailed && value
  ? { ...value, status: value.available ? 'stale' as const : 'missing' as const, is_live: false, device_online: false, message: 'The system is temporarily unavailable. Please try again.' }
  : value
type LatestDisplayState = 'LIVE' | 'STALE' | 'OFFLINE' | 'WAITING' | 'UNAVAILABLE'
const latestDisplayState = (value: Latest | null, requestFailed = false): LatestDisplayState => {
  if (requestFailed) return 'UNAVAILABLE'
  if (!value || value.status === 'missing') return 'WAITING'
  if (value.is_live) return 'LIVE'
  return value.device_online ? 'STALE' : 'OFFLINE'
}
const latestDisplayClass = (state: LatestDisplayState) => state === 'LIVE' ? 'connected' : state === 'STALE' ? 'stale' : state === 'UNAVAILABLE' ? 'status-unavailable' : 'disconnected'
const todayManila = () => {
  const parts = new Intl.DateTimeFormat('en-US', { timeZone: 'Asia/Manila', year: 'numeric', month: '2-digit', day: '2-digit' }).formatToParts(new Date())
  const value = Object.fromEntries(parts.map(part => [part.type, part.value]))
  return `${value.year}-${value.month}-${value.day}`
}
const todayLocal = () => todayManila()
const dateLabel = (value?: string | null) => value ? new Date(value).toLocaleString('en-PH', { timeZone: 'Asia/Manila', dateStyle: 'medium', timeStyle: 'short' }) : 'Not yet available'
const finitePredictionNumber = (value: unknown): number | null => {
  if ((typeof value !== 'number' && typeof value !== 'string') || (typeof value === 'string' && !value.trim())) return null
  const numeric = Number(value)
  return Number.isFinite(numeric) ? numeric : null
}
const predictionTotalDays = (prediction: Prediction) =>
  finitePredictionNumber(prediction.predicted_total_days_to_germinate)
  ?? finitePredictionNumber(prediction.input_features?.predicted_total_days_to_germinate)
const predictionElapsedDays = (prediction: Prediction) =>
  finitePredictionNumber(prediction.days_since_planting)
  ?? finitePredictionNumber(prediction.input_features?.days_since_planting)
const formatDayCount = (days: number) => `${Number.isInteger(days) ? days : days.toFixed(1)} ${days === 1 ? 'day' : 'days'}`
const predictionEstimatedDuration = (prediction: Prediction) => {
  const totalDays = predictionTotalDays(prediction)
  return totalDays == null ? null : `Estimated germination time: ${formatDayCount(totalDays)} after planting`
}
const predictionTimingStatus = (prediction: Prediction) => {
  if (prediction.timing_status && prediction.timing_status !== 'unknown') return prediction.timing_status
  const total = predictionTotalDays(prediction)
  const elapsed = predictionElapsedDays(prediction)
  if (total != null && elapsed != null) return total > elapsed ? 'upcoming' : total === elapsed ? 'due_today' : 'window_passed'
  if ((prediction.predicted_remaining_days ?? 0) > 0) return 'upcoming'
  return prediction.estimated_germination_date < todayLocal() ? 'window_passed' : 'due_today'
}
const predictionTimingLabel = (prediction: Prediction) => {
  const status = predictionTimingStatus(prediction)
  if (status === 'window_passed') return 'Estimated window passed'
  if (status === 'due_today') return 'Estimated window is today'
  return `${Math.max(0, prediction.predicted_remaining_days ?? 0).toFixed(1)} days remaining`
}
function SyncStatus({ lastSuccessAt, refreshing, error }: { lastSuccessAt: string | null; refreshing: boolean; error: string | null }) {
  return <span className="muted-copy" role="status">{refreshing ? 'Refreshing website data… ' : error ? 'Refresh failed · last successful website refresh ' : 'Website data last refreshed '}{dateLabel(lastSuccessAt)}</span>
}
const calibrationStatusLabel = () => 'Official scale active'
const onlyLatest = (value: Latest | null): Latest | null => value
function SoilSensorDetails({ latest, settings, status }: { latest: Latest | null; settings: SettingsData | null; status: ReturnType<typeof latestDisplayState> }) {
  const lastReading = latest?.reading ?? null
  const reading = status === 'LIVE' ? lastReading : null
  const moistureStatus = latest?.soil_moisture_status
  const invalidSoilSample = reading?.soil_sensor_status === 'invalid'
  const moistureValue = status !== 'LIVE' && status !== 'WAITING' ? 'No current reading'
    : reading?.soil_moisture_percent != null
    ? `${reading.soil_moisture_percent.toFixed(1)}%`
    : invalidSoilSample ? 'Invalid sensor reading'
      : moistureStatus === 'sensor_unavailable' ? 'Sensor unavailable'
      : moistureStatus === 'reading_unavailable' || !reading ? 'Waiting for a sensor reading'
        : 'Unavailable'
  const sensorStatus = status === 'OFFLINE' ? 'Device offline; no current values shown'
    : status === 'STALE' ? 'No current reading; latest is stale'
      : !reading || moistureStatus === 'reading_unavailable' ? 'No reading received'
        : invalidSoilSample ? 'Invalid sensor reading'
          : moistureStatus === 'sensor_unavailable' ? 'Sensor unavailable'
            : 'Reading received'
  const calibrationNote = latest?.soil_calibration_note ?? settings?.soil_calibration_note
  const note = status === 'LIVE'
    ? 'FastAPI calculates the reference-based moisture percentage and classification from the actual raw ADC reading.'
      : status === 'WAITING'
      ? 'Waiting for a sensor reading. The fixed reference scale remains active while sensor values are unavailable.'
      : `The latest stored soil reading is ${status.toLowerCase()} and is hidden from current values.`
  return <Panel title="Soil sensor details" note={note}><div className="network-list"><div><span>Soil condition</span><code>{reading ? <SoilStateBadge state={reading.soil_state} /> : status === 'WAITING' ? 'Waiting for a reading' : '\u2014'}</code></div><div><span>Raw soil ADC</span><code>{reading?.soil_raw == null ? 'Unavailable' : `${reading.soil_raw} / 4095`}</code></div><div><span>Reference-based soil moisture</span><code>{moistureValue}</code></div><div><span>Sensor scale</span><code>{calibrationStatusLabel()}</code></div><div><span>Sensor reading status</span><code>{sensorStatus}</code></div><div><span>Observed</span><code>{dateLabel(lastReading?.observed_at)}</code></div><div><span>Last received</span><code>{dateLabel(lastReading?.received_at)}</code></div></div>{calibrationNote && <p className="muted-copy">{calibrationNote}</p>}</Panel>
}

function GerminationAssessmentRow({ label, assessment }: { label: string; assessment: GerminationPrediction['temperature_assessment'] | null | undefined }) {
  const category = assessment?.category || 'INSUFFICIENT DATA'
  const normalized = category.toUpperCase()
  const tone = normalized.includes('FAVORABLE') ? 'green' : normalized === 'MODERATE' ? 'amber' : normalized.includes('UNFAVORABLE') ? 'red' : 'neutral'
  return <div className="germination-assessment"><div><span>{label}</span><Badge tone={tone}>{category}</Badge></div><p>{assessment?.explanation || 'Waiting for sensor data.'}</p></div>
}

function PlantGerminationSection() {
  const plants = useResource(() => api.plants(), 30000)
  const settings = useResource(() => api.settings(), 30000)
  const [plantId, setPlantId] = useState<number | null>(null)
  const assessment = useResource(async () => {
    if (plantId == null) return null
    const [estimate, records] = await Promise.all([api.plantEstimate(plantId), api.plantHistory(plantId, 80)])
    return { prediction: estimate.assessment, history: records.items }
  }, plantId == null ? 0 : 15000, plantId)
  const prediction = assessment.data?.prediction || null
  const history = assessment.data?.history || []
  const plantItems = plants.data?.items || []

  useEffect(() => {
    if (plantItems.length && !plantItems.some(plant => plant.crop_id === plantId)) {
      const preferred = plantItems.find(plant => plant.requirements_configured) || plantItems[0]
      setPlantId(preferred.crop_id)
    }
  }, [plantItems, plantId])

  return <div className="page-stack">
    <Panel title="Plant germination assessment" note="Compares current conditions with saved crop settings first, then published references for fields left blank. It assesses suitability, not whether seeds germinated." action={<RefreshButton onClick={assessment.reload} />}>
      {plants.error && <ErrorBox message={plants.error} />}
      <Field label="Registered crop"><select value={plantId ?? ''} onChange={event => setPlantId(event.target.value ? Number(event.target.value) : null)}><option value="" disabled>Choose a crop</option>{plantItems.map(plant => <option key={plant.crop_id} value={plant.crop_id}>{plant.crop_name}</option>)}</select></Field>
      {assessment.error && <ErrorBox message={assessment.error} />}
      {assessment.loading && !prediction ? <Loading /> : prediction ? <>
        <div className={`germination-category germination-${prediction.suitability_category.toLowerCase().replaceAll(' ', '-')}`}><span>{prediction.plant_name} growing conditions</span><strong>{prediction.suitability_category}</strong><small>Assessment basis: {prediction.assessment_basis || 'crop profile'}</small></div>
        {prediction.environment_status && prediction.environment_status !== 'live' && <div className="warning-strip compact-warning"><AlertTriangle size={16} /><span>{prediction.environment_message || 'Current sensor conditions are unavailable.'}</span></div>}
        {prediction.assessment_basis === 'published crop reference' && <div className="germination-reference-note"><strong>Published fallback in use.</strong> Add custom values in the crop catalogue to override these reference ranges.</div>}
        <div className="germination-inputs"><strong>Environmental inputs used</strong><span>Temperature: <EnvironmentalValue condition={temperatureCondition(prediction.temperature, prediction.environment_status === 'live', settings.data)}>{prediction.temperature == null ? 'unavailable' : `${prediction.temperature.toFixed(2)} \u00b0C`}</EnvironmentalValue></span><span>Humidity: <EnvironmentalValue condition={humidityCondition(prediction.humidity, prediction.environment_status === 'live', settings.data)}>{prediction.humidity == null ? 'unavailable' : `${prediction.humidity.toFixed(2)}%`}</EnvironmentalValue></span><span>Soil status: <SoilStateBadge state={prediction.soil_state} /></span></div>
        <div className="germination-assessment-grid"><GerminationAssessmentRow label="Temperature" assessment={prediction.temperature_assessment} /><GerminationAssessmentRow label="Humidity" assessment={prediction.humidity_assessment} /><GerminationAssessmentRow label="Soil moisture" assessment={prediction.soil_moisture_assessment} /></div>
        <p className="muted-copy">{prediction.explanation}</p>
        {prediction.requirements_source && <p className="muted-copy">Requirement source: {prediction.requirements_source}</p>}
        {prediction.additional_requirements?.length ? <p className="muted-copy">Additional profile notes: {prediction.additional_requirements.join(', ')}</p> : null}
        <div className="germination-recommendations"><strong>Recommendations</strong><ul>{prediction.recommendations.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}</ul></div>
        <div className="germination-timestamp">Last assessment {dateLabel(prediction.prediction_created_at)} ? {prediction.historical_sample_count} recent readings considered</div>
      </> : <Empty icon={Sprout} title="No registered plant selected" detail="Register a plant and select it to view its environmental assessment." />}
    </Panel>
    <Panel title="Plant prediction history" note="This selected plant's stored temperature, humidity, soil condition, and suitability category.">
      {assessment.error ? <ErrorBox message={assessment.error} /> : plantId == null || !history.length ? <Empty title="No plant history yet" detail="History appears after sensor readings are assessed for the selected plant." /> : <PlantHistoryCharts predictions={history} />}
    </Panel>
  </div>
}

export function Dashboard({ onNavigate }: { onNavigate: (page: string) => void }) {
  const overview = useResource(() => api.overview(), 5000)
  const settings = useResource(() => api.settings())
  const latest = latestForDisplay(overview.data?.latest || null, Boolean(overview.error))
  const status = latestDisplayState(latest, Boolean(overview.error))
  const reading = latest?.is_live ? latest.reading : null
  const environment = environmentalStatus(latest?.reading ?? null, Boolean(latest?.is_live), settings.data, Boolean(latest?.device_online), latest?.status)
  const activeBatches = overview.data?.counts.active_batches
  const activeAlerts = overview.data?.counts.active_alerts
  const latestGrowth = overview.data?.growth[0]
  const latestPrediction = overview.data?.predictions[0]
  const receivedAt = reading?.received_at || latest?.reading?.received_at
  const monitoringMessage = status === 'LIVE'
    ? `Current readings received ${dateLabel(receivedAt)}.`
    : status === 'STALE'
      ? `The last reading was ${dateLabel(receivedAt)}. Stale values are hidden from the current metrics.`
      : status === 'OFFLINE'
        ? `The device is offline. Last reading: ${dateLabel(receivedAt)}.`
        : status === 'UNAVAILABLE'
          ? 'Sensor status could not be retrieved. No values are shown as current.'
          : 'Waiting for the device to send its first sensor reading.'

  if (overview.loading && !overview.data) return <Loading />

  return <div className="page-stack overview-page">
    <PageTitle eyebrow="NURSERY MONITORING" title="Nursery overview" description="Live conditions, active batches, recent growth and important alerts." action={<button className="button button-primary" onClick={() => onNavigate('growth')}><Sprout size={16} />Record a tray check</button>} />
    {overview.error && <ErrorBox message={overview.error} />}
    <div className="overview-status-row" role="status" aria-live="polite">
      <span className={`connection-pill ${latestDisplayClass(status)}`}><i />{status === 'LIVE' ? 'Live device' : status === 'STALE' ? 'Stale reading' : status === 'OFFLINE' ? 'Device offline' : status === 'UNAVAILABLE' ? 'Status unavailable' : 'Waiting for device'}</span>
      <span>{monitoringMessage}</span>
      <button className="text-button" onClick={() => onNavigate('device')}>Device details</button>
    </div>
    <div className="metric-grid three-col overview-sensors">
      <SensorMetric label="Temperature" value={reading?.temperature == null ? '\u2014' : reading.temperature.toFixed(1)} unit=" °C" icon={Thermometer} condition={environment.temperature} caption={reading ? `Current device reading | ${dateLabel(reading.received_at)}` : 'No current sensor reading'} />
      <SensorMetric label="Air humidity" value={reading?.humidity == null ? '\u2014' : reading.humidity.toFixed(1)} unit=" %" icon={CloudSun} condition={environment.humidity} caption={reading ? `Current device reading | ${dateLabel(reading.received_at)}` : 'No current sensor reading'} />
      <SensorMetric label="Soil moisture" value={reading?.soil_moisture_percent == null ? '\u2014' : reading.soil_moisture_percent.toFixed(1)} unit=" %" icon={Droplets} condition={environment.soil} caption={reading ? `${soilStateLabel(reading.soil_state)} | current device reading` : 'No current sensor reading'} />
    </div>
    <div className="overview-summary-grid">
      <Panel title="Seedlings in progress" action={<button className="text-button" onClick={() => onNavigate('batches')}>Manage batches</button>}>
        <div className="overview-count">{activeBatches == null ? '\u2014' : activeBatches}<span>active batches</span></div>
        {latestGrowth ? <div className="overview-record"><span>Latest growth check</span><strong>{latestGrowth.crop_name || 'Crop'} | {latestGrowth.seed_id || 'Seed ID unavailable'}</strong><small>{latestGrowth.measured_height == null ? 'Plant height not recorded' : `${latestGrowth.measured_height} cm measured`} | {dateLabel(latestGrowth.observation_date)}</small></div> : <p className="overview-secondary">{overview.data ? 'No growth check has been recorded yet.' : 'Batch and growth data are unavailable.'}</p>}
        <button className="text-button overview-link" onClick={() => onNavigate('growth')}>Open growth records</button>
      </Panel>
      <Panel title="Active alerts" action={<button className="text-button" onClick={() => onNavigate('alerts')}>View alerts</button>}>
        {overview.data ? overview.data.alerts.length ? <div className="overview-alert-list">{overview.data.alerts.slice(0, 2).map(alert => <div className="overview-alert" key={`${alert.alert_type}-${alert.created_at}`}><span className={`alert-mark ${alert.severity}`}><AlertTriangle size={15} /></span><div><strong>{alert.message}</strong><small>{dateLabel(alert.created_at)}</small></div><Badge tone={alert.severity}>{alert.severity}</Badge></div>)}</div> : <p className="overview-clear"><Check size={16} />No active alerts</p> : <p className="overview-secondary">Alert status is unavailable.</p>}
        {overview.data && activeAlerts != null && activeAlerts > overview.data.alerts.length && <small className="overview-secondary">{activeAlerts - overview.data.alerts.length} more active alerts</small>}
      </Panel>
      <Panel title="Latest batch estimate" action={<button className="text-button" onClick={() => onNavigate('ai')}>Batch predictions</button>}>
        {latestPrediction ? <div className="overview-prediction"><span className="small-cap">AI prediction | {latestPrediction.crop_name || 'Crop'} | {latestPrediction.seed_id || 'Seed ID unavailable'}</span><strong>{predictionEstimatedDuration(latestPrediction) || 'Estimated days unavailable'}</strong><span>Modelled date: {latestPrediction.estimated_germination_date}</span><Badge tone={predictionTimingStatus(latestPrediction) === 'window_passed' ? 'amber' : 'green'}>{predictionTimingLabel(latestPrediction)}</Badge><small>Actual sprouting: {latestPrediction.actual_germinated_count == null ? 'Not recorded' : `${latestPrediction.actual_germinated_count} seeds recorded`}</small></div> : <p className="overview-secondary">{overview.data?.ai.available ? 'No batch estimate has been saved.' : overview.data ? 'The prediction model is unavailable.' : 'Estimate data is unavailable.'}</p>}
        <button className="text-button overview-link" onClick={() => onNavigate('ai')}>{latestPrediction ? 'View estimate details' : 'Create a batch estimate'}</button>
      </Panel>
    </div>
  </div>
}

export function LiveMonitoring({ onNavigate }: { onNavigate: (page: string) => void }) {
  const latestR = useResource(() => api.latest(), 5000)
  const history = useResource(() => api.history(250), 30000)
  const settings = useResource(() => api.settings())
  const latest = latestForDisplay(latestR.data, Boolean(latestR.error))
  const status = latestDisplayState(latest, Boolean(latestR.error))
  const lastReading = latest?.reading ?? null
  const reading = latest?.is_live ? lastReading : null
  const current = reading
  const metricCaption = (value: number | null | undefined) => {
    if (value == null) return latest?.status === 'missing' ? 'Waiting for sensor data' : 'Sensor unavailable'
    const updatedAt = dateLabel(reading?.received_at)
    return latest?.is_live
      ? `Current reading · updated ${updatedAt}`
      : `Last stored reading · ${status.toLowerCase()} · updated ${updatedAt}`
  }
  const environment = environmentalStatus(latest?.reading ?? null, Boolean(latest?.is_live), settings.data, Boolean(latest?.device_online), latest?.status)
  return <div className="page-stack"><PageTitle eyebrow="NURSERY MONITORING" title="Live environment" description="Current conditions and the latest sensor readings from your monitoring device." action={<RefreshButton onClick={() => { latestR.reload(); history.reload() }} />} />
    <SyncStatus lastSuccessAt={latestR.lastSuccessAt} refreshing={latestR.refreshing} error={latestR.error} />
    {latestR.error && <ErrorBox message={latestR.error} />}
    <div className="status-line"><span className={`connection-pill ${latestDisplayClass(status)}`}><i />{status}</span><span>{reading ? `Last received ${dateLabel(reading.received_at)}` : latest?.status === 'missing' ? 'Waiting for sensor data.' : status === 'OFFLINE' ? `Device offline · last received ${dateLabel(lastReading?.received_at)}` : `Last received ${dateLabel(lastReading?.received_at)}`}</span></div>
    {latest?.status === 'stale' && <div className="warning-strip"><AlertTriangle size={17} /><span>No stale sensor values are shown as current. {latest.device_online ? 'The device is connected, but its latest reading is outside the freshness window.' : 'The ESP32 is offline.'} Last received: {dateLabel(lastReading?.received_at)}.</span></div>}
    {latest?.sensor_valid === false && <div className="warning-strip"><AlertTriangle size={17} /><span>{status === 'LIVE' ? 'One or more sensor measurements are unavailable. Other valid current readings remain visible.' : 'The latest stored record has unavailable measurements; no stale values are shown as current.'}</span></div>}
    {latest?.status === 'missing' && <div className="empty-connect"><Radio size={20} /><div><strong>Waiting for actual sensor data</strong><span>Check that the monitoring device has power and is connected to the nursery Wi-Fi.</span></div><button className="text-button" onClick={() => onNavigate('device')}>Device status →</button></div>}
    <div className="metric-grid three-col">
      <SensorMetric label="Temperature" value={reading?.temperature == null ? '\u2014' : reading.temperature.toFixed(1)} unit=" °C" icon={Thermometer} condition={environment.temperature} caption={metricCaption(reading?.temperature)} />
      <SensorMetric label="Humidity" value={reading?.humidity == null ? '\u2014' : reading.humidity.toFixed(2)} unit=" %" icon={CloudSun} condition={environment.humidity} caption={metricCaption(reading?.humidity)} />
      <SensorMetric label="Soil condition" value={reading ? soilStateLabel(reading.soil_state) : '\u2014'} icon={Droplets} condition={environment.soil} caption={status === 'LIVE' ? 'Current reading - LIVE' : reading ? `Last stored condition - ${status}` : 'No soil condition available'} />
    </div>
    <EnvironmentStatusPanel status={environment} />
    <SoilSensorDetails latest={latest} settings={settings.data || null} status={status} />
    {current?.soil_moisture_percent != null && <Panel><SoilGauge value={current.soil_moisture_percent} state={current.soil_state} /></Panel>}
    <div className="chart-grid"><Panel title="Temperature" note="Sensor readings · °C"><SensorChart readings={history.data?.items || []} metric="temperature" label="Temperature" unit="°C" settings={settings.data} /></Panel><Panel title="Air humidity" note="Relative humidity · %"><SensorChart readings={history.data?.items || []} metric="humidity" label="Humidity" unit="%" settings={settings.data} /></Panel><Panel title="Soil moisture" note={settings.data?.soil_moisture_available ? 'Reference-based percentage calculated by FastAPI' : 'Percentage is unavailable only when the raw ADC reading is missing or invalid'}><SensorChart readings={history.data?.items || []} metric="soil_moisture_percent" label="Soil moisture" unit="%" settings={settings.data} /></Panel></div>
    <Panel title="Nursery layout" note="Live state is shared with the 3D monitoring model" action={<button className="text-button" onClick={() => onNavigate('nursery3d')}>Expand model →</button>}><div className="monitor-model"><SceneLoader latest={onlyLatest(latestR.data)} settings={settings.data} /></div></Panel>
  </div>
}

export function Nursery3D() {
  const latestR = useResource(() => api.latest(), 5000)
  const settings = useResource(() => api.settings())
  const latest = latestForDisplay(latestR.data, Boolean(latestR.error))
  return <div className="page-stack"><PageTitle eyebrow="NURSERY MONITORING" title="Interactive 3D nursery" description="Explore the photo-referenced nursery, clear roof, planting tray, sensor locations and monitoring device. Drag, zoom, pan or select a component." />{latestR.error && <ErrorBox message={latestR.error} />}<Panel className="full-scene-panel"><SceneLoader latest={latest} settings={settings.data} /></Panel><div className="model-footnote"><CircleHelp size={16} /><span>The frame, clear panels, turf floor and covered roof are based on the supplied prototype photos. Exact dimensions and concealed construction details remain approximate.</span></div></div>
}

export function BatchManagement() {
  const batches = useResource(() => api.batches())
  const crops = useResource(() => api.crops())
  const registeredSeeds = useResource(() => api.registeredSeeds())
  const settings = useResource(() => api.settings())
  const [formOpen, setFormOpen] = useState(false), [saving, setSaving] = useState(false), [notice, setNotice] = useState(''), [formError, setFormError] = useState('')
  const savingRef = useRef(false)
  const [statusBusy, setStatusBusy] = useState<number | null>(null)
  const [editingBatch, setEditingBatch] = useState<Batch | null>(null)
  const [editBusy, setEditBusy] = useState(false)
  const [batchQuery, setBatchQuery] = useState('')
  const [batchLimit, setBatchLimit] = useState(10)
  const emptyForm = () => ({ seed_id: '', crop_id: '', seed_variety: '', planting_date: todayLocal(), monitoring_area: settings.data?.monitoring_area || '', tray_identifier: '', seeds_planted: '', seeds_germinated: '', notes: '' })
  const [form, setForm] = useState(emptyForm)
  const [editForm, setEditForm] = useState({ seed_variety: '', planting_date: '', monitoring_area: '', tray_identifier: '', seeds_planted: '', seeds_germinated: '', status: 'active', notes: '' })
  const filteredBatches = (batches.data?.items || []).filter(batch => {
    const query = batchQuery.trim().toLocaleLowerCase()
    return !query || [batch.seed_id, batch.crop_name, batch.seed_variety, batch.tray_identifier, batch.monitoring_area, batch.status].some(value => value?.toLocaleLowerCase().includes(query))
  })
  const visibleBatches = filteredBatches.slice(0, batchLimit)
  useEffect(() => { if (settings.data?.monitoring_area) setForm(v => ({ ...v, monitoring_area: v.monitoring_area || settings.data!.monitoring_area })) }, [settings.data])
  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (savingRef.current) return
    savingRef.current = true; setSaving(true); setNotice(''); setFormError('')
    const batchData = {
      ...form,
      seed_id: form.seed_id.trim(),
      crop_id: Number(form.crop_id),
      seed_variety: form.seed_variety.trim(),
      monitoring_area: form.monitoring_area.trim(),
      tray_identifier: form.tray_identifier.trim(),
      notes: form.notes.trim(),
      seeds_planted: Number(form.seeds_planted),
      seeds_germinated: form.seeds_germinated.trim() ? Number(form.seeds_germinated) : undefined,
      status: 'active',
    }
    try {
      await api.createBatch(batchData)
      setFormOpen(false); setForm(emptyForm()); batches.reload(); registeredSeeds.reload(); setNotice('Physical batch registered successfully.')
    } catch (error) {
      setFormError(error instanceof Error ? error.message : 'Could not register this batch. Check the entries and try again.')
    } finally { savingRef.current = false; setSaving(false) }
  }
  const openEdit = (batch: Batch) => {
    setEditingBatch(batch)
    setEditForm({ seed_variety: batch.seed_variety, planting_date: batch.planting_date, monitoring_area: batch.monitoring_area, tray_identifier: batch.tray_identifier, seeds_planted: batch.seeds_planted == null ? '' : String(batch.seeds_planted), seeds_germinated: batch.seeds_germinated == null ? '' : String(batch.seeds_germinated), status: batch.status, notes: batch.notes || '' })
  }
  const saveEdit = async (event: FormEvent) => {
    event.preventDefault(); if (!editingBatch) return
    setEditBusy(true); setNotice('')
    const update: Partial<Batch> = { seed_variety: editForm.seed_variety, planting_date: editForm.planting_date, monitoring_area: editForm.monitoring_area, tray_identifier: editForm.tray_identifier, status: editForm.status, notes: editForm.notes }
    if (editForm.seeds_planted.trim()) update.seeds_planted = Number(editForm.seeds_planted)
    if (editForm.seeds_germinated.trim()) update.seeds_germinated = Number(editForm.seeds_germinated)
    try { await api.updateBatch(editingBatch.batch_id, update); setEditingBatch(null); batches.reload(); setNotice('Batch details updated.') }
    catch (error) { setNotice(error instanceof Error ? error.message : 'Could not update this batch.') } finally { setEditBusy(false) }
  }
  const updateStatus = async (batchId: number, status: string) => {
    setStatusBusy(batchId); setNotice('')
    try { await api.updateBatch(batchId, { status }); batches.reload(); setNotice('Batch status updated.') }
    catch (error) { setNotice(error instanceof Error ? error.message : 'Could not update batch status.') }
    finally { setStatusBusy(null) }
  }
  return <div className="page-stack"><PageTitle eyebrow="CROP MANAGEMENT" title="Seedlings & batches" description="Track planting and observed germination counts, dates, trays and monitoring areas." action={<button className="button button-primary" onClick={() => { setFormError(''); setFormOpen(true) }}><Plus size={16} />Register batch</button>} />{notice && <div className="inline-notice"><Sprout size={17} /><span>{notice}</span></div>}{batches.error && <ErrorBox message={batches.error} />}
    <Panel title="Registered batches" note={batches.data ? `${batches.data.items.length} registered batch${batches.data.items.length === 1 ? '' : 'es'}` : 'Batch count unavailable'}>
      {batches.loading && !batches.data ? <Loading /> : !batches.data ? <Empty title="Batch data unavailable" detail="The service did not return registered batch records." action={<RefreshButton onClick={batches.reload} spinning={batches.refreshing} />} /> : batches.data.items.length ? <>
        <div className="batch-toolbar"><label className="batch-search"><span>Search batches</span><input type="search" value={batchQuery} onChange={event => { setBatchQuery(event.target.value); setBatchLimit(10) }} placeholder="Seed ID, crop, variety, tray, or area" /></label><span className="batch-result-count">{filteredBatches.length} found</span></div>
        {visibleBatches.length ? <div className="table-wrap"><table><thead><tr><th>Seed ID</th><th>Crop and variety</th><th>Germination progress</th><th>Planting</th><th>Tray and area</th><th>Status</th><th>Manage</th></tr></thead><tbody>{visibleBatches.map(batch => <tr key={batch.batch_id}><td><strong>{batch.seed_id}</strong></td><td>{batch.crop_name}<small>{batch.seed_variety}</small></td><td>{batch.seeds_germinated == null ? 'Not recorded' : `${batch.seeds_germinated.toLocaleString()} germinated`}<small>{batch.seeds_planted == null ? 'Total not recorded' : `${batch.seeds_planted.toLocaleString()} planted`}{batch.germination_percent == null ? '' : ` | ${batch.germination_percent.toFixed(1)}%`}</small></td><td>{batch.planting_date}<small>{batch.days_since_planting == null ? 'Age unavailable' : `${batch.days_since_planting} days growing`}</small></td><td>{batch.tray_identifier}<small>{batch.monitoring_area}</small></td><td><Badge tone={batch.status === 'active' || batch.status === 'completed' ? 'green' : 'neutral'}>{batch.status.replaceAll('_', ' ')}</Badge></td><td><div className="table-actions"><button type="button" className="button button-small button-secondary" onClick={() => openEdit(batch)}><Pencil size={13} />Edit</button><select aria-label={`Change status for ${batch.seed_id}`} className="table-select" disabled={statusBusy === batch.batch_id} value={batch.status} onChange={event => updateStatus(batch.batch_id, event.target.value)}><option value="active">Active</option><option value="completed">Completed</option><option value="archived">Archived</option></select></div></td></tr>)}</tbody></table></div> : <Empty title="No matching batches" detail="Try another seed ID, crop, variety, tray, or monitoring area." />}
        {filteredBatches.length > visibleBatches.length && <button type="button" className="button button-secondary batch-load-more" onClick={() => setBatchLimit(value => value + 10)}>Show 10 more batches</button>}
      </> : <Empty title="No seedling batches yet" detail="Register a batch to begin recording actual planting and growth observations." action={<button className="button button-primary" onClick={() => setFormOpen(true)}><Plus size={15} />Register first batch</button>} />}
    </Panel>
    {formOpen && <Modal title="Register a physical batch" close={() => setFormOpen(false)}><form className="form-grid" onSubmit={submit} onChange={() => { if (formError) setFormError('') }}><Field label="Seed ID"><input required maxLength={80} value={form.seed_id} onChange={e => setForm({ ...form, seed_id: e.target.value })} placeholder="e.g. 01" /><small>A new seed ID is registered when this batch is saved.</small></Field><Field label="Crop"><select required value={form.crop_id} onChange={e => setForm({ ...form, crop_id: e.target.value })}><option value="">Choose a crop</option>{(crops.data?.items || []).map(crop => <option key={crop.crop_id} value={crop.crop_id}>{crop.crop_name}</option>)}</select></Field><Field label="Seed variety"><input required maxLength={120} value={form.seed_variety} onChange={e => setForm({ ...form, seed_variety: e.target.value })} placeholder="Record the variety name" /></Field><Field label="Number of seeds planted"><input required type="number" min="1" max="1000000" step="1" value={form.seeds_planted} onChange={e => setForm({ ...form, seeds_planted: e.target.value })} /></Field><Field label="Seeds observed germinated"><input type="number" min="0" max={form.seeds_planted ? Number(form.seeds_planted) : 1000000} step="1" value={form.seeds_germinated} onChange={e => setForm({ ...form, seeds_germinated: e.target.value })} placeholder="Optional; leave blank if unknown" /></Field><Field label="Planting date"><input required type="date" max={todayLocal()} value={form.planting_date} onChange={e => setForm({ ...form, planting_date: e.target.value })} /></Field><Field label="Monitoring area"><input required maxLength={120} value={form.monitoring_area} onChange={e => setForm({ ...form, monitoring_area: e.target.value })} /></Field><Field label="Tray identifier"><input required maxLength={80} value={form.tray_identifier} onChange={e => setForm({ ...form, tray_identifier: e.target.value })} placeholder="e.g. Tray A1" /></Field><Field label="Notes" wide><textarea maxLength={2000} value={form.notes} onChange={e => setForm({ ...form, notes: e.target.value })} rows={3} /></Field>{formError && <div className="field-wide" role="alert"><ErrorBox message={formError} /></div>}<div className="modal-actions"><button type="button" className="button button-secondary" onClick={() => setFormOpen(false)}>Cancel</button><button className="button button-primary" disabled={saving}>{saving ? 'Saving…' : 'Save physical batch'}</button></div></form></Modal>}
    {editingBatch && <Modal title={`Edit ${editingBatch.seed_id}`} close={() => setEditingBatch(null)}><form className="form-grid" onSubmit={saveEdit}><Field label="Crop"><input value={editingBatch.crop_name} disabled /></Field><Field label="Seed variety"><input required maxLength={120} value={editForm.seed_variety} onChange={e => setEditForm({ ...editForm, seed_variety: e.target.value })} /></Field><Field label="Number of seeds planted"><input type="number" min="1" max="1000000" step="1" value={editForm.seeds_planted} onChange={e => setEditForm({ ...editForm, seeds_planted: e.target.value })} placeholder="Leave blank if not recorded" /></Field><Field label="Seeds observed germinated"><input type="number" min="0" max="1000000" step="1" value={editForm.seeds_germinated} onChange={e => setEditForm({ ...editForm, seeds_germinated: e.target.value })} placeholder="Leave blank if not recorded" /></Field><Field label="Planting date"><input required type="date" value={editForm.planting_date} onChange={e => setEditForm({ ...editForm, planting_date: e.target.value })} /></Field><Field label="Monitoring area"><input required maxLength={120} value={editForm.monitoring_area} onChange={e => setEditForm({ ...editForm, monitoring_area: e.target.value })} /></Field><Field label="Tray identifier"><input required maxLength={80} value={editForm.tray_identifier} onChange={e => setEditForm({ ...editForm, tray_identifier: e.target.value })} /></Field><Field label="Status"><select value={editForm.status} onChange={e => setEditForm({ ...editForm, status: e.target.value })}><option value="active">Active</option><option value="completed">Completed</option><option value="archived">Archived</option></select></Field><Field label="Notes" wide><textarea maxLength={2000} value={editForm.notes} onChange={e => setEditForm({ ...editForm, notes: e.target.value })} rows={3} /></Field><div className="modal-actions"><button type="button" className="button button-secondary" onClick={() => setEditingBatch(null)}>Cancel</button><button className="button button-primary" disabled={editBusy}>{editBusy ? 'Saving…' : 'Save changes'}</button></div></form></Modal>}
  </div>
}

function Modal({ title, close, children }: { title: string; close: () => void; children: ReactNode }) { return <div className="modal-backdrop" onMouseDown={e => { if (e.target === e.currentTarget) close() }}><AccessibleDialog className="modal" labelledBy="batch-form-title" onClose={close}><header><div><span className="eyebrow">CROP MANAGEMENT</span><h2 id="batch-form-title">{title}</h2></div><button className="icon-button" aria-label="Close dialog" onClick={close}><X size={18} /></button></header>{children}</AccessibleDialog></div> }
function AccessibleDialog({ labelledBy, className, onClose, children }: { labelledBy: string; className: string; onClose: () => void; children: ReactNode }) {
  const dialogRef = useRef<HTMLElement>(null)
  const onCloseRef = useRef(onClose)
  onCloseRef.current = onClose
  useEffect(() => {
    const dialog = dialogRef.current
    if (!dialog) return
    const previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
    const getFocusable = () => Array.from(dialog.querySelectorAll<HTMLElement>('a[href], button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])')).filter(element => element.getClientRects().length > 0)
    const initial = dialog.querySelector<HTMLElement>('[data-dialog-autofocus], [autofocus]') || dialog.querySelector<HTMLElement>('input:not(:disabled), select:not(:disabled), textarea:not(:disabled)') || getFocusable()[0] || dialog
    initial.focus()
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        onCloseRef.current()
        return
      }
      if (event.key !== 'Tab') return
      const focusable = getFocusable()
      if (!focusable.length) {
        event.preventDefault()
        dialog.focus()
        return
      }
      const first = focusable[0]
      const last = focusable[focusable.length - 1]
      if (event.shiftKey && (document.activeElement === first || document.activeElement === dialog)) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && (document.activeElement === last || document.activeElement === dialog)) {
        event.preventDefault()
        first.focus()
      }
    }
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('keydown', handleKeyDown)
      if (previousFocus?.isConnected) previousFocus.focus()
    }
  }, [])
  return <section ref={dialogRef} className={className} role="dialog" aria-modal="true" aria-labelledby={labelledBy} tabIndex={-1}>{children}</section>
}

function Field({ label, children, wide = false }: { label: string; children: ReactNode; wide?: boolean }) { return <label className={`field ${wide ? 'field-wide' : ''}`}><span>{label}</span>{children}</label> }

export function GrowthRecords() {
  const growth = useResource(() => api.growth(100))
  const batches = useResource(() => api.batches())
  const settings = useResource(() => api.settings(), 30000)
  const [batchId, setBatchId] = useState('')
  const [notice, setNotice] = useState('')
  const [saving, setSaving] = useState(false)
  const savingRef = useRef(false)
  const [formMessage, setFormMessage] = useState<{ kind: 'success' | 'error'; text: string } | null>(null)
  const [sensorLookup, setSensorLookup] = useState<{ state: 'idle' | 'loading' | 'available' | 'unavailable' | 'error'; message: string; observedAt?: string }>({ state: 'idle', message: '' })
  const [sensorRefreshKey, setSensorRefreshKey] = useState(0)
  const [outcomeSaving, setOutcomeSaving] = useState(false)
  const [growthQuery, setGrowthQuery] = useState('')
  const [growthLimit, setGrowthLimit] = useState(15)
  const [form, setForm] = useState({ observation_date: todayManila(), measured_height: '', notes: '', temperature: '', air_humidity: '', soil_state: '', source_note: '' })
  const filteredGrowth = (growth.data?.items || []).filter(record => {
    const query = growthQuery.trim().toLocaleLowerCase()
    return !query || [record.crop_name, record.seed_id, record.notes, record.source_note, record.soil_state].some(value => value?.toLocaleLowerCase().includes(query))
  })
  const visibleGrowth = filteredGrowth.slice(0, growthLimit)
  useEffect(() => {
    if (!batchId) {
      setSensorLookup({ state: 'idle', message: '' })
      return
    }
    let current = true
    setForm(value => ({ ...value, observation_date: todayManila(), temperature: '', air_humidity: '' }))
    setSensorLookup({ state: 'loading', message: 'Checking this tray for sensor readings from the last 5 minutes…' })
    void api.trayReadingsRecent(Number(batchId)).then(reading => {
      if (!current) return
      if (reading.available) {
        setForm(value => ({
          ...value,
          temperature: value.temperature || reading.temperature == null ? value.temperature : String(reading.temperature),
          air_humidity: value.air_humidity || reading.humidity == null ? value.air_humidity : String(reading.humidity),
        }))
        setSensorLookup({ state: 'available', message: reading.message, observedAt: reading.observed_at || undefined })
      } else {
        setSensorLookup({ state: 'unavailable', message: `${reading.message} Enter the tray readings manually.` })
      }
    }).catch(error => {
      if (!current) return
      const detail = error instanceof Error ? error.message : 'Sensor readings could not be requested.'
      const reason = detail === 'The requested information could not be found.'
        ? 'This backend does not have the recent tray-reading route loaded. Restart the backend, then reload this page.'
        : detail
      setSensorLookup({ state: 'error', message: `${reason} Enter this tray’s readings manually.` })
    })
    return () => { current = false }
  }, [batchId, sensorRefreshKey])
  const [outcome, setOutcome] = useState({ batch_id: '', date: '', source_note: '', correction_reason: '', confirmed: false })
  const savedOutcome = useResource(
    () => outcome.batch_id ? api.germinationOutcome(Number(outcome.batch_id)) : Promise.resolve({ batch_id: 0, outcome: null }),
    0,
    outcome.batch_id,
  )
  const outcomeAudit = useResource(
    () => outcome.batch_id ? api.germinationOutcomeAudit(Number(outcome.batch_id)) : Promise.resolve({ batch_id: 0, items: [] }),
    0,
    outcome.batch_id,
  )
  const savedFirstGerminationDate = savedOutcome.data?.outcome?.actual_first_germination_date
  const isOutcomeCorrection = Boolean(savedFirstGerminationDate && outcome.date && outcome.date !== savedFirstGerminationDate)

  const save = async (event: FormEvent) => {
    event.preventDefault()
    if (savingRef.current) return
    const temperature = Number(form.temperature)
    const humidity = Number(form.air_humidity)
    const height = form.measured_height.trim() === '' ? null : Number(form.measured_height)
    if (!batchId || !form.observation_date || !form.temperature.trim() || !form.air_humidity.trim() || !form.soil_state || !form.source_note.trim()) {
      setFormMessage({ kind: 'error', text: 'Complete the tray, check date, temperature, humidity, soil condition, and measurement method.' })
      return
    }
    if (form.source_note.trim().length > 500 || form.notes.length > 2000) {
      setFormMessage({ kind: 'error', text: 'Keep the measurement method under 500 characters and notes under 2,000 characters.' })
      return
    }
    if (!Number.isFinite(temperature) || temperature < -40 || temperature > 80 || !Number.isFinite(humidity) || humidity < 0 || humidity > 100 || (height != null && (!Number.isFinite(height) || height < 0 || height > 1000))) {
      setFormMessage({ kind: 'error', text: 'Check the temperature, humidity, and optional height values are within the allowed ranges.' })
      return
    }
    savingRef.current = true
    setSaving(true); setNotice(''); setFormMessage(null)
    try {
      await api.createGrowth(Number(batchId), {
        observation_date: form.observation_date,
        measured_height: height,
        notes: form.notes.trim(),
        temperature,
        air_humidity: humidity,
        soil_raw: null,
        soil_moisture: null,
        soil_state: form.soil_state || null,
        measurement_scope: 'batch_specific',
        source_note: form.source_note.trim(),
      })
      setFormMessage({ kind: 'success', text: 'Tray check saved. The new record is now in Recent observations.' })
      setBatchId('')
      setForm({ observation_date: todayManila(), measured_height: '', notes: '', temperature: '', air_humidity: '', soil_state: '', source_note: '' })
      growth.reload()
    } catch (error) {
      setFormMessage({ kind: 'error', text: error instanceof Error ? error.message : 'Could not save the tray check. Please try again.' })
    } finally { savingRef.current = false; setSaving(false) }
  }

  const saveOutcome = async (event: FormEvent) => {
    event.preventDefault()
    if (!outcome.batch_id || !outcome.confirmed) return
    setOutcomeSaving(true); setNotice('')
    try {
      await api.recordGerminationOutcome(Number(outcome.batch_id), {
        actual_first_germination_date: outcome.date,
        source_note: outcome.source_note,
        correction_reason: outcome.correction_reason,
        confirmed_first_germination: outcome.confirmed,
      })
      setNotice('First sprout date saved in the record history.')
      setOutcome(value => ({ ...value, source_note: '', correction_reason: '', confirmed: false }))
      savedOutcome.reload()
      outcomeAudit.reload()
      growth.reload()
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not verify the germination outcome.')
    } finally { setOutcomeSaving(false) }
  }

  const exportCsv = async () => {
    try { await downloadResearchCsv(); setNotice('Research dataset CSV downloaded.') }
    catch (error) { setNotice(error instanceof Error ? error.message : 'CSV export failed.') }
  }

  return <div className="page-stack">
    <PageTitle eyebrow="CROP MANAGEMENT" title="Growth records" description="Save one check for a tray at a time. Record the readings you take, then confirm the first sprout when you see it." action={<button className="button button-secondary" onClick={exportCsv}><ArrowDownToLine size={16} />Export CSV</button>} />
    {notice && <div className="inline-notice"><Database size={17} /><span>{notice}</span></div>}
    {batches.error && <ErrorBox message={batches.error} />}{growth.error && <ErrorBox message={growth.error} />}
    <div className="two-col-layout growth-workflow-layout">
      <Panel title="Record a tray check" note="Use readings taken for this tray. Do not copy readings from another tray or shared nursery readings.">
        <form className="form-grid" onSubmit={save} noValidate>
          <div className="form-subhead field-wide"><span>1. Choose the tray and check date</span></div>
          <Field label="Tray"><select required value={batchId} onChange={event => { setBatchId(event.target.value); setFormMessage(null) }}><option value="">Choose a tray</option>{(batches.data?.items || []).map(item => <option key={item.batch_id} value={item.batch_id}>{item.tray_identifier} · {item.crop_name} · Seed {item.seed_id}</option>)}</select></Field>
          <Field label="Date checked"><input type="date" required max={todayManila()} value={form.observation_date} onChange={event => { const selectedDate = event.target.value; setForm(value => ({ ...value, observation_date: selectedDate, temperature: '', air_humidity: '' })); setFormMessage(null); if (batchId && selectedDate === todayManila()) setSensorRefreshKey(value => value + 1); else if (batchId) setSensorLookup({ state: 'unavailable', message: 'Automatic sensor readings are available for today only. Enter readings taken for the selected date.' }) }} /></Field>
          <div className="form-subhead field-wide"><span>2. Enter today's readings</span></div>
          {sensorLookup.state !== 'idle' && <div className={`field-wide sensor-lookup sensor-lookup-${sensorLookup.state}`} role={sensorLookup.state === 'error' ? 'alert' : 'status'}>{sensorLookup.state === 'loading' && <span className="spin" aria-hidden="true">◌</span>}<span>{sensorLookup.message}{sensorLookup.observedAt ? ` (${dateLabel(sensorLookup.observedAt)})` : ''}</span></div>}
          <Field label="Temperature"><div className="unit-input"><input required type="number" min="-40" max="80" step="0.1" value={form.temperature} onChange={event => setForm({ ...form, temperature: event.target.value })} placeholder="Enter reading" /><span>°C</span></div></Field>
          <Field label="Humidity"><div className="unit-input"><input required type="number" min="0" max="100" step="0.1" value={form.air_humidity} onChange={event => setForm({ ...form, air_humidity: event.target.value })} placeholder="Enter reading" /><span>%</span></div></Field>
          <Field label="Soil condition"><select required value={form.soil_state} onChange={event => { setForm({ ...form, soil_state: event.target.value }); setFormMessage(null) }}><option value="">Choose one</option><option value="wet">Wet</option><option value="moderate">Moderate</option><option value="dry">Dry</option></select></Field>
          <Field label="Plant height (optional)"><div className="unit-input"><input type="number" min="0" step="0.1" value={form.measured_height} onChange={event => setForm({ ...form, measured_height: event.target.value })} placeholder="Leave blank if not measured" /><span>cm</span></div></Field>
          <div className="form-subhead field-wide"><span>3. Tell us how you checked</span></div>
          <Field label="Measurement method / who checked" wide><input required maxLength={500} value={form.source_note} onChange={event => { setForm({ ...form, source_note: event.target.value }); setFormMessage(null) }} placeholder="Example: digital thermometer, checked by Ana" /></Field>
          <Field label="Notes (optional)" wide><textarea rows={2} maxLength={2000} value={form.notes} onChange={event => setForm({ ...form, notes: event.target.value })} placeholder="Anything else noticed about this tray" /></Field>
          <p className="muted-copy field-wide">Needed to save: tray, date, temperature, humidity, soil condition, and how you measured. Height and notes are optional.</p>
          {formMessage && <div className={`field-wide tray-form-message tray-form-message-${formMessage.kind}`} role={formMessage.kind === 'error' ? 'alert' : 'status'}>{formMessage.text}</div>}
          <button type="submit" className="button button-primary field-wide" disabled={saving || !batchId}>{saving ? 'Saving…' : 'Save Record'}</button>
        </form>
      </Panel>
      <details className="workflow-disclosure"><summary><span><strong>Confirm the first sprout</strong><small>Optional: record the first date you saw one.</small></span><span>{savedFirstGerminationDate ? `Saved: ${savedFirstGerminationDate}` : 'Not recorded'}</span></summary><div className="workflow-disclosure-body">
        {savedOutcome.data?.outcome && <div className="inline-notice"><Database size={16} /><span>Saved date: <strong>{savedOutcome.data.outcome.actual_first_germination_date}</strong> · {savedOutcome.data.outcome.verification_status}</span></div>}
        <form className="form-grid" onSubmit={saveOutcome}>
          <Field label="Tray"><select required value={outcome.batch_id} onChange={event => setOutcome({ ...outcome, batch_id: event.target.value, date: '', source_note: '', correction_reason: '', confirmed: false })}><option value="">Choose a tray</option>{(batches.data?.items || []).map(item => <option key={item.batch_id} value={item.batch_id}>{item.tray_identifier} · {item.crop_name} · Seed {item.seed_id}</option>)}</select></Field>
          <Field label="Date you first saw a sprout"><input required type="date" value={outcome.date} onChange={event => setOutcome({ ...outcome, date: event.target.value })} /></Field>
          <Field label="Who saw it and how?" wide><input required minLength={3} value={outcome.source_note} onChange={event => setOutcome({ ...outcome, source_note: event.target.value })} placeholder="Example: caretaker checked Tray A1 in the morning" /></Field>
          {isOutcomeCorrection && <Field label="Why are you changing the saved date?" wide><input required value={outcome.correction_reason} onChange={event => setOutcome({ ...outcome, correction_reason: event.target.value })} placeholder="Explain what was corrected" /></Field>}
          <label className="field-wide"><input required type="checkbox" checked={outcome.confirmed} onChange={event => setOutcome({ ...outcome, confirmed: event.target.checked })} /> I confirm this is the first sprout I saw in this tray.</label>
          <button className="button button-secondary field-wide" disabled={outcomeSaving || !outcome.batch_id || !outcome.confirmed}>{outcomeSaving ? 'Saving…' : 'Confirm first sprout date'}</button>
        </form>
        {outcomeAudit.data?.items.length ? <div className="compact-list"><h3>Outcome audit history</h3>{outcomeAudit.data.items.map((item, index) => <div className="compact-row" key={`${item.changed_at}-${index}`}><span className="activity-icon"><Database size={14} /></span><div><strong>{item.action}: {item.previous_date || 'no prior date'} → {item.new_date}</strong><small>{item.changed_at} · {item.changed_by} · {item.correction_reason || item.source_note}</small></div></div>)}</div> : null}
      </div></details>
    </div>
    <Panel title="Recent observations" note="Saved tray-specific checks and verified sprouting dates.">
      {growth.loading && !growth.data ? <Loading /> : !growth.data ? <Empty title="Observation data unavailable" detail="The monitoring service did not return saved growth records." action={<RefreshButton onClick={growth.reload} spinning={growth.refreshing} />} /> : growth.data.items.length ? <>
        <div className="record-toolbar"><label className="record-search"><span>Search observations</span><input type="search" value={growthQuery} onChange={event => { setGrowthQuery(event.target.value); setGrowthLimit(15) }} placeholder="Crop, seed ID, soil, or note" /></label><span>{filteredGrowth.length} found</span></div>
        {visibleGrowth.length ? <div className="compact-list">{visibleGrowth.map((record, index) => <article className="compact-row growth-record-row" key={`${record.seed_id}-${record.observation_date}-${index}`}><span className="activity-icon"><Sprout size={15} /></span><div><strong>{record.crop_name || 'Crop'} | {record.seed_id || 'Seed ID unavailable'}</strong><small>{record.observation_date}{record.measured_height == null ? '' : ` | ${record.measured_height} cm measured`}{record.actual_germination_date ? ` | First sprout ${record.actual_germination_date}` : ''}</small><details className="record-details"><summary>Readings and notes</summary><div className="record-environment-readings"><span>Temperature: <EnvironmentalValue condition={temperatureCondition(record.temperature, true, settings.data)}>{record.temperature == null ? 'Not recorded' : `${record.temperature.toFixed(1)} °C`}</EnvironmentalValue></span><span>Humidity: <EnvironmentalValue condition={humidityCondition(record.air_humidity, true, settings.data)}>{record.air_humidity == null ? 'Not recorded' : `${record.air_humidity.toFixed(1)}%`}</EnvironmentalValue></span><span>Soil: {record.soil_state ? <SoilStateBadge state={record.soil_state} /> : 'Not recorded'}</span></div><small>Measurement source: {record.source_note || 'Not provided'}</small>{record.notes && <small>Notes: {record.notes}</small>}</details></div><Badge tone="neutral">{record.measurement_scope || 'recorded'}</Badge></article>)}</div> : <Empty title="No matching observations" detail="Try a different crop, seed ID, soil condition, or note." />}
        {filteredGrowth.length > visibleGrowth.length && <button type="button" className="button button-secondary batch-load-more" onClick={() => setGrowthLimit(value => value + 15)}>Show 15 more records</button>}
      </> : <Empty title="No growth observations" detail="Saved, tray-specific measurements will appear here." />}
    </Panel>
  </div>
}

export function AiPredictions() {
  return <AiCropEstimationDashboard />
}

export function GerminationEstimation() {
  return <div className="page-stack"><AiCropEstimationDashboard mode="germination" /><PlantGerminationSection /></div>
}

export function AlertsPage() {
  const alerts = useResource(() => api.alerts(), 15000)
  const [busyId, setBusyId] = useState<number | null>(null)
  const [message, setMessage] = useState('')

  const acknowledge = async (alertId: number) => {
    if (busyId != null) return
    setBusyId(alertId)
    setMessage('')
    try {
      await api.acknowledge(alertId)
      setMessage('Alert acknowledged.')
      alerts.reload()
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'The alert could not be acknowledged.')
    } finally {
      setBusyId(null)
    }
  }

  const items = alerts.data?.items || []
  const openCount = items.filter(item => item.status === 'open').length
  const unresolved = items.filter(item => item.status === 'open' || item.status === 'acknowledged')

  return <div className="page-stack">
    <PageTitle eyebrow="MONITOR" title="Alerts" description="Review nursery conditions that need attention." />
    <AlertBuzzerControl />
    {alerts.error && <ErrorBox message={alerts.error} />}
    {message && <div className="inline-notice" role="status">{message}</div>}
    <Panel title="Open alerts" note={`${openCount} need${openCount === 1 ? 's' : ''} acknowledgement; resolved alerts remain in monitoring history.`} action={<RefreshButton onClick={alerts.reload} spinning={alerts.refreshing} />}>
      {alerts.loading && !alerts.data ? <Loading /> : !alerts.data ? <Empty title="Alerts unavailable" detail="The monitoring service did not return alert records." action={<RefreshButton onClick={alerts.reload} spinning={alerts.refreshing} />} /> : unresolved.length ? <div className="compact-list">{unresolved.map(item => <article className="compact-row" key={item.alert_id}><span className={`alert-mark ${item.severity}`}><AlertTriangle size={15} /></span><div><strong>{item.alert_type.replaceAll('_', ' ')}</strong><small>{item.message}</small><small>{dateLabel(item.created_at)}</small></div><Badge tone={item.status === 'open' ? item.severity : 'neutral'}>{item.status}</Badge>{item.status === 'open' && <button type="button" className="button button-secondary button-small" disabled={busyId === item.alert_id} onClick={() => acknowledge(item.alert_id)}>{busyId === item.alert_id ? 'Saving…' : 'Acknowledge'}</button>}</article>)}</div> : <Empty icon={Check} title="No active alerts" detail="New alerts will appear here when conditions need attention." />}
    </Panel>
  </div>
}

export function HistoryPage() {
  const history = useResource(() => api.history(1000), 30000)
  const alertEvents = useResource(() => api.alerts(), 30000)
  const device = useResource(() => api.device(), 30000)
  const settings = useResource(() => api.settings(), 30000)
  const [days, setDays] = useState('7')
  const cutoff = Date.now() - Number(days) * 86400000
  const rows = useMemo(() => (history.data?.items || []).filter(r => new Date(r.observed_at).getTime() >= cutoff), [history.data, cutoff])
  const alertsInPeriod = (alertEvents.data?.items || []).filter(item => new Date(item.created_at).getTime() >= cutoff).slice(0, 12)
  return <div className="page-stack"><PageTitle eyebrow="OPERATIONS" title="Monitoring history" description="Review sensor readings and alerts recorded over time." action={<label className="filter-select"><CalendarDays size={15} /><select value={days} onChange={e => setDays(e.target.value)}><option value="1">Last 24 hours</option><option value="7">Last 7 days</option><option value="30">Last 30 days</option><option value="365">Last year</option></select><ChevronDown size={13} /></label>} />{history.error && <ErrorBox message={history.error} />}<div className="chart-grid"><Panel title="Temperature" note="°C"><SensorChart readings={rows} metric="temperature" label="Temperature" unit="°C" settings={settings.data} /></Panel><Panel title="Humidity" note="% relative humidity"><SensorChart readings={rows} metric="humidity" label="Humidity" unit="%" settings={settings.data} /></Panel><Panel title="Soil moisture" note="Reference-based percentage calculated by FastAPI"><SensorChart readings={rows} metric="soil_moisture_percent" label="Soil moisture" unit="%" settings={settings.data} /></Panel></div><Panel title="Sensor readings" note={`${rows.length} reading${rows.length === 1 ? '' : 's'} in the selected period`}>{history.loading && !history.data ? <Loading /> : !history.data ? <Empty title="Readings unavailable" detail="The monitoring service did not return historical sensor readings." action={<RefreshButton onClick={history.reload} spinning={history.refreshing} />} /> : rows.length ? <div className="table-wrap"><table><thead><tr><th>Status</th><th>Observed</th><th>Temperature</th><th>Humidity</th><th>Soil condition</th><th>Soil moisture</th></tr></thead><tbody>{rows.map(row => <tr key={`${row.observed_at}-${row.received_at}`}><td><Badge tone={row.freshness === 'live' ? 'green' : row.freshness === 'stale' ? 'amber' : 'neutral'}>{row.freshness === 'live' ? 'Current' : row.freshness === 'stale' ? 'Out of date' : 'Past reading'}</Badge></td><td>{dateLabel(row.observed_at)}</td><td className={`environment-cell sensor-${temperatureCondition(row.temperature, true, settings.data).tone}`}>{row.temperature == null ? '—' : `${row.temperature.toFixed(1)} °C`}</td><td className={`environment-cell sensor-${humidityCondition(row.humidity, true, settings.data).tone}`}>{row.humidity == null ? '—' : `${row.humidity.toFixed(1)}%`}</td><td><SoilStateBadge state={row.soil_state} /></td><td>{row.soil_moisture_percent == null ? '—' : `${row.soil_moisture_percent.toFixed(1)}%`}</td></tr>)}</tbody></table></div> : <Empty title="No readings in this period" detail="New readings will appear here after the monitoring device updates." />}</Panel><div className="two-col-layout"><Panel title="Device availability" note={device.data ? device.data.online ? 'The monitoring device is connected.' : 'The monitoring device is disconnected.' : 'Device status unavailable.'}>{device.error && <ErrorBox message={device.error} />}{device.data ? <div className="network-list"><div><span>Connection</span><code className={device.data.online ? 'system-status-online' : 'system-status-offline'}>{device.data.online ? 'Connected' : 'Disconnected'}</code></div><div><span>Last device update</span><code>{dateLabel(device.data.last_communication)}</code></div></div> : device.loading ? <Loading /> : <Empty title="Device status unavailable" detail="The service did not return device status." action={<RefreshButton onClick={device.reload} spinning={device.refreshing} />} />}</Panel><Panel title="Recent alerts" note="Warnings from nursery conditions">{alertEvents.error && <ErrorBox message={alertEvents.error} />}{alertEvents.loading && !alertEvents.data ? <Loading /> : !alertEvents.data ? <Empty title="Alert history unavailable" detail="The service did not return alert records." action={<RefreshButton onClick={alertEvents.reload} spinning={alertEvents.refreshing} />} /> : alertsInPeriod.length ? <div className="compact-list">{alertsInPeriod.map(item => <div className="compact-row" key={item.alert_id}><span className={`alert-mark ${item.severity}`}><AlertTriangle size={15} /></span><div><strong>{item.alert_type.replaceAll('_', ' ')}</strong><small>{item.message}</small></div><Badge tone={item.status === 'open' ? item.severity : 'neutral'}>{item.status}</Badge></div>)}</div> : <Empty icon={Check} title="No alerts in this period" detail="New warnings will appear here when nursery conditions need attention." />}</Panel></div></div>
}
export function DeviceNetwork() {
  const device = useResource(() => api.device(), 5000)
  const latest = useResource(() => api.latest(), 5000)
  const settings = useResource(() => api.settings(), 30000)
  const online = !device.error && Boolean(device.data?.online)
  const reading = latest.data?.reading
  const moisture = reading?.soil_moisture_percent != null ? `${reading.soil_moisture_percent.toFixed(1)}%`
    : latest.data?.soil_moisture_status === 'sensor_unavailable' ? 'Sensor unavailable'
      : latest.data?.soil_moisture_status === 'reading_unavailable' ? 'Invalid or unavailable'
        : 'Waiting for a sensor reading'
  return <div className="page-stack"><PageTitle eyebrow="NURSERY MONITORING" title="Device status" description="Check whether the nursery monitoring device is sending current readings." action={<RefreshButton onClick={() => { device.reload(); latest.reload() }} />} />
    {device.error && <ErrorBox message={device.error} />}{latest.error && <ErrorBox message={latest.error} />}
    <div className="metric-grid three-col device-status-grid"><Metric label="Connection" value={online ? 'Connected' : 'Disconnected'} icon={Cpu} tone={online ? 'green' : 'gray'} caption={device.data?.last_communication ? `Last update ${dateLabel(device.data.last_communication)}` : 'No device update received yet'} /><Metric label="Monitoring area" value={device.data?.monitoring_area || 'Not assigned'} icon={Sprout} tone="sage" caption="Area linked to this nursery" /><Metric label="Latest reading" value={latest.data?.is_live ? 'Current' : latest.data?.available ? 'Out of date' : 'Waiting'} icon={Radio} tone={latest.data?.is_live ? 'green' : latest.data?.available ? 'amber' : 'gray'} caption={dateLabel(reading?.observed_at)} /></div>
    <Panel title="Latest sensor readings" note={latest.data?.message || 'Waiting for a sensor update.'}><div className="network-list"><div><span>Temperature</span><code className={`environment-status-value sensor-${temperatureCondition(reading?.temperature, Boolean(latest.data?.is_live), settings.data).tone}`}>{reading?.temperature == null ? 'Unavailable' : `${reading.temperature.toFixed(1)} °C`}</code></div><div><span>Humidity</span><code className={`environment-status-value sensor-${humidityCondition(reading?.humidity, Boolean(latest.data?.is_live), settings.data).tone}`}>{reading?.humidity == null ? 'Unavailable' : `${reading.humidity.toFixed(1)}%`}</code></div><div><span>Soil condition</span><code className={`environment-status-value sensor-${soilStateTone(reading?.soil_state)}`}>{reading ? soilStateLabel(reading.soil_state) : latest.data?.soil_moisture_status === 'sensor_unavailable' ? 'Sensor unavailable' : 'Waiting for a reading'}</code></div><div><span>Reference-based soil moisture</span><code>{moisture}</code></div><div><span>Sensor scale</span><code>{calibrationStatusLabel()}</code></div><div><span>Last device update</span><code>{dateLabel(device.data?.last_communication)}</code></div></div>{latest.data?.soil_calibration_note && <p className="muted-copy">{latest.data.soil_calibration_note}</p>}</Panel>
    {!online && <div className="inline-notice status-neutral-notice"><AlertTriangle size={17} /><span>The nursery monitoring device is currently disconnected. Check its power and Wi-Fi connection.</span></div>}
  </div>
}

function AlertBuzzerControl() {
  const buzzer = useResource(() => api.buzzerMode(), 15000)
  const [modeOverride, setModeOverride] = useState<BuzzerMode | null>(null)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState<{ kind: 'success' | 'error'; text: string } | null>(null)
  const mode = modeOverride ?? buzzer.data?.buzzer_mode ?? null
  const forceMuted = mode === 'force_off'

  useEffect(() => {
    if (buzzer.data) setModeOverride(buzzer.data.buzzer_mode)
  }, [buzzer.data?.buzzer_mode, buzzer.data?.updated_at])

  const changeMode = async () => {
    if (busy || !mode) return
    const nextMode: BuzzerMode = forceMuted ? 'auto' : 'force_off'
    setBusy(true)
    setMessage(null)
    try {
      const saved = await api.setBuzzerMode(nextMode)
      setModeOverride(saved.buzzer_mode)
      setMessage({ kind: 'success', text: nextMode === 'force_off' ? 'Force mute is saved.' : 'Automatic alert sound is restored.' })
      buzzer.reload()
    } catch (error) {
      setMessage({ kind: 'error', text: error instanceof Error ? error.message : 'The buzzer setting could not be saved.' })
    } finally {
      setBusy(false)
    }
  }

  return <Panel title="Alert buzzer" note="Force mute silences the ESP32 buzzer. On-screen alerts and alert history remain active.">
    {buzzer.loading && !buzzer.data ? <Loading /> : !buzzer.data ? <Empty title="Buzzer control unavailable" detail="The service did not return the ESP32 buzzer mode." action={<RefreshButton onClick={buzzer.reload} spinning={buzzer.refreshing} />} /> : <>
      {buzzer.error && <ErrorBox message={buzzer.error} />}
      <div className="buzzer-control">
        <span className={`buzzer-icon ${forceMuted ? '' : 'buzzer-enabled'}`} aria-hidden="true">{forceMuted ? <VolumeX size={19} /> : <Volume2 size={19} />}</span>
        <div className="buzzer-copy"><strong>{forceMuted ? 'Force mute is on' : 'Automatic alert sound'}</strong><p>{forceMuted ? 'The device buzzer is muted until automatic mode is restored.' : 'The buzzer can sound when nursery conditions trigger an alert.'}</p><small>The ESP32 applies saved changes the next time it checks its configuration.</small></div>
        <Badge tone={forceMuted ? 'amber' : 'green'}>{forceMuted ? 'Muted' : 'Automatic'}</Badge>
        <button type="button" className="button button-secondary buzzer-toggle" aria-pressed={forceMuted} disabled={busy || Boolean(buzzer.error)} onClick={changeMode}>{busy ? 'Saving…' : forceMuted ? 'Restore automatic alerts' : 'Force mute alerts'}</button>
      </div>
      {message && <div className={message.kind === 'error' ? 'tray-form-message tray-form-message-error' : 'inline-notice'} role={message.kind === 'error' ? 'alert' : 'status'}>{message.text}</div>}
    </>}
  </Panel>
}

function SoilCalibrationPanel() {
  const calibration = useResource(() => api.soilCalibration(), 30000)
  const data = calibration.data
  const archivedSamples = data ? Object.values(data.sample_counts).reduce((sum, count) => sum + count, 0) : 0
  return <Panel title="Official soil sensor scale" note="The fixed sensor scale is active. No recalibration is required.">
    {calibration.error && <ErrorBox message={calibration.error} />}
    {data && <>
      <div className="network-list">
        <div><span>DRY reference</span><code>{data.soil_calibration_references.dry.value} ADC = {data.soil_calibration_references.dry.percent}%</code></div>
        <div><span>Normal reference</span><code>{data.soil_calibration_references.moderate.value} ADC = {data.soil_calibration_references.moderate.percent}%</code></div>
        <div><span>WET reference</span><code>{data.soil_calibration_references.wet.value} ADC = {data.soil_calibration_references.wet.percent}%</code></div>
        <div><span>Classification</span><code>DRY ≤{data.soil_classification_thresholds.dry_max_moisture_percent}% · MODERATELY MOIST above that through {data.soil_classification_thresholds.normal_max_moisture_percent}% · WET above</code></div>
        <div><span>Percentage</span><code>Piecewise linear interpolation between references</code></div>
        <div><span>Configuration</span><code>Official scale active · version {data.soil_calibration_version}</code></div>
        <div><span>Archived calibration samples</span><code>{archivedSamples} retained</code></div>
      </div>
      {data.soil_calibration_note && <p className="muted-copy">{data.soil_calibration_note}</p>}
    </>}
    {!data && calibration.loading && <Loading />}
  </Panel>
}
export function SettingsPage() {
  // Do not poll while this form is open; refreshing its source could replace
  // values that the user is currently editing.
  const remote = useResource(() => api.settings(), 0)
  const batches = useResource(() => api.batches(), 0)
  const [values, setValues] = useState<Partial<SettingsData>>({}), [saving, setSaving] = useState(false), [message, setMessage] = useState('')
  useEffect(() => { if (remote.data) setValues(remote.data) }, [remote.data])
  const change = (key: keyof SettingsData, value: string) => setValues(prev => ({ ...prev, [key]: value as never }))
  const save = async (event: FormEvent) => { event.preventDefault(); setSaving(true); setMessage(''); const numeric = ['temperature_warning_min','temperature_warning_max','temperature_critical_min','temperature_critical_max','humidity_warning_min','humidity_warning_max','humidity_high_threshold'] as const
    const payload: Record<string, string | number> = { nursery_name: values.nursery_name || '', monitoring_area: values.monitoring_area || '', device_batch_id: values.device_batch_id || '' }
    for (const key of numeric) payload[key] = Number(values[key])
    try { await api.saveSettings(payload); setMessage('Settings saved. The new limits will apply to future readings.'); remote.reload() } catch (error) { setMessage(error instanceof Error ? error.message : 'Settings could not be saved.') } finally { setSaving(false) }
  }
  const field = (key: keyof SettingsData, label: string, unit = '') => <Field label={label}><div className="unit-input"><input type="number" step="any" required value={values[key] == null ? '' : String(values[key])} onChange={e => change(key, e.target.value)} />{unit && <span>{unit}</span>}</div></Field>
  return <div className="page-stack"><PageTitle eyebrow="CONFIGURATION" title="Nursery settings" description="Set alert limits and verify soil moisture readings." />{remote.error && <ErrorBox message={remote.error} />}{message && <div className="inline-notice"><Check size={17} /><span>{message}</span></div>}
    {remote.data && <form className="page-stack" onSubmit={save}><Panel title="Nursery identity" note="Set the nursery name and monitoring area."><div className="form-grid"><Field label="Nursery name"><input required value={values.nursery_name || ''} onChange={e => change('nursery_name', e.target.value)} /></Field><Field label="Primary monitoring area"><input required value={values.monitoring_area || ''} onChange={e => change('monitoring_area', e.target.value)} /></Field></div></Panel>
      <Panel title="Tray sensor assignment" note="Assign the ESP32 to the batch whose tray is physically connected to its sensors. New readings are linked to that batch when received; older shared readings are not backfilled."><div className="form-grid"><Field label="Tray connected to the ESP32" wide><select value={values.device_batch_id || ''} onChange={e => change('device_batch_id', e.target.value)}><option value="">No tray assigned - manual entry only</option>{(batches.data?.items || []).map(item => <option key={item.batch_id} value={item.batch_id}>{item.tray_identifier} · {item.crop_name} · Seed {item.seed_id}</option>)}</select></Field></div>{batches.error && <ErrorBox message={batches.error} />}</Panel>
      <Panel title="Temperature alert limits" note="Operational alert thresholds only; these are not validated crop optimum ranges"><div className="form-grid">{field('temperature_warning_min','Warning low','°C')}{field('temperature_warning_max','Warning high','°C')}{field('temperature_critical_min','Critical low','°C')}{field('temperature_critical_max','Critical high','°C')}</div></Panel>
      <Panel title="Humidity alert limits" note="Set the humidity range that should trigger an alert."><div className="form-grid">{field('humidity_warning_min','Warning low','%')}{field('humidity_warning_max','Warning high','%')}{field('humidity_high_threshold','Buzzer high humidity','%')}</div></Panel>
      <Panel title="Soil classification" note="Fixed thresholds are shared by the ESP32, backend, monitoring history, charts, and environmental alerts."><p>DRY is at or below the fixed lower threshold; MODERATELY MOIST is above it through the normal maximum; WET is above the normal maximum.</p></Panel>
      <SoilCalibrationPanel />
      <div className="settings-submit"><span>Changes apply to future readings.</span><button className="button button-primary" disabled={saving}>{saving ? 'Saving…' : 'Save settings'}</button></div>
    </form>}
    {!remote.data && remote.loading && <Loading />}
  </div>
}

function cropTime(value: number | null, unit = '') {
  return value == null ? 'Unavailable' : `${Number.isInteger(value) ? value : value.toFixed(1)}${unit}`
}

function cropMetricState(metric: CropConditionMetric) {
  if (metric.status === 'current') return 'Current'
  if (metric.status === 'stale') return 'Stale'
  if (metric.status === 'invalid') return 'Invalid latest reading'
  return 'Unavailable'
}

function cropBadgeTone(status: string) {
  return status === 'current' ? 'green' : status === 'invalid' ? 'red' : status === 'stale' ? 'amber' : 'neutral'
}

function coverageLabel(seconds: number) {
  if (seconds < 60) return `${seconds} sec`
  const minutes = Math.floor(seconds / 60)
  const remaining = seconds % 60
  return remaining ? `${minutes} min ${remaining} sec` : `${minutes} min`
}

function CropConditionsPanel({ data, loading, error, lastSuccessAt, refreshing, reload, settings }: {
  data: CropConditions | null
  loading: boolean
  error: string | null
  lastSuccessAt: string | null
  refreshing: boolean
  reload: () => void
  settings: SettingsData | null
}) {
  const metrics: Array<{ key: keyof Pick<CropConditions, 'temperature' | 'humidity' | 'soil_moisture'>; label: string; unit: string; icon: typeof Thermometer }> = [
    { key: 'temperature', label: 'Temperature', unit: '°C', icon: Thermometer },
    { key: 'humidity', label: 'Air humidity', unit: '%', icon: Droplets },
    { key: 'soil_moisture', label: 'Reference-based soil moisture', unit: '%', icon: Sprout },
  ]
  const windowState = data?.status || 'missing'
  return <Panel title="Current nursery conditions" note="ESP32 readings from the last 5 minutes. Averages include valid readings only." action={<RefreshButton onClick={reload} spinning={refreshing} />}>
    {error && !data ? <ErrorBox message={error} /> : loading && !data ? <Loading /> : <>
      {error && <ErrorBox message={`${error} Showing the last successful sensor update.`} />}
      <div className="crop-condition-summary">
        <Badge tone={cropBadgeTone(windowState)}>{windowState === 'current' ? 'Recent device data' : windowState === 'stale' ? 'Stale device data' : 'No recent device data'}</Badge>
        <span>{data?.reading_count || 0} ESP32 {data?.reading_count === 1 ? 'reading' : 'readings'} in window</span>
        <span>Coverage: {coverageLabel(data?.coverage_seconds || 0)} of 5 min</span>
        <span>Latest record: {dateLabel(data?.latest_reading_at)}</span>
      </div>
      <div className="crop-condition-grid">
        {metrics.map(({ key, label, unit, icon: Icon }) => {
          const metric = data?.[key]
          const state = metric ? cropMetricState(metric) : 'Unavailable'
          const condition = key === 'temperature' ? temperatureCondition(metric?.average ?? null, metric?.average != null, settings)
            : key === 'humidity' ? humidityCondition(metric?.average ?? null, metric?.average != null, settings)
              : null
          return <article className="crop-condition-metric" key={key}>
            <div className="crop-condition-title"><span><Icon size={16} />{label}</span><Badge tone={cropBadgeTone(metric?.status || 'unavailable')}>{state}</Badge></div>
            <strong>{condition ? <EnvironmentalValue condition={condition}>{cropTime(metric?.average ?? null, unit)}</EnvironmentalValue> : cropTime(metric?.average ?? null, unit)}</strong>
            <p>Average from {metric?.average_sample_count || 0} valid readings</p>
            <small>Latest: {metric?.latest_value == null ? state === 'Invalid latest reading' ? 'Invalid' : 'Unavailable' : cropTime(metric.latest_value, unit)}{metric?.latest_timestamp ? ` · ${dateLabel(metric.latest_timestamp)}` : ''}</small>
          </article>
        })}
      </div>
      <div className="crop-condition-footnote">Air temperature is not seed-medium temperature. Missing or invalid readings are not replaced with estimates.</div>
      <div className="crop-condition-updated" role="status">{refreshing ? 'Refreshing sensor data…' : error ? 'Refresh failed · last updated' : 'Last updated'} {dateLabel(lastSuccessAt)}</div>
    </>}
  </Panel>
}

function cropReference(crop: Crop, references: GerminationReference[]) {
  return references.find(reference => reference.crop_name.trim().toLocaleLowerCase() === crop.crop_name.trim().toLocaleLowerCase())
}

function cropVarieties(crop: Crop) {
  return [...new Map((crop.supported_varieties || []).map(value => value.trim()).filter(Boolean).map(value => [value.toLocaleLowerCase(), value])).values()]
}

export function CropsPage() {
  const crops = useResource(() => api.plants())
  const conditions = useResource(() => api.cropConditions(), 15000)
  const settings = useResource(() => api.settings(), 30000)
  const referenceList = useResource(() => api.germinationReferences(), 0)
  const [formOpen, setFormOpen] = useState(false)
  const [editing, setEditing] = useState<Crop | null>(null)
  const [details, setDetails] = useState<Crop | null>(null)
  const [name, setName] = useState('')
  const [varieties, setVarieties] = useState('')
  const [profileForm, setProfileForm] = useState({
    daysMin: '', daysMax: '',
    temperatureMin: '', temperatureMax: '', preferredTemperatureMin: '', preferredTemperatureMax: '',
    humidityMin: '', humidityMax: '', humidityRequired: 'false',
    soilPreference: '', sourceNote: '',
  })
  const [message, setMessage] = useState('')
  const [formError, setFormError] = useState('')
  const [saving, setSaving] = useState(false)
  const [deleting, setDeleting] = useState<number | null>(null)

  const emptyProfileForm = () => ({
    daysMin: '', daysMax: '',
    temperatureMin: '', temperatureMax: '', preferredTemperatureMin: '', preferredTemperatureMax: '',
    humidityMin: '', humidityMax: '', humidityRequired: 'false',
    soilPreference: '', sourceNote: '',
  })
  const closeForm = () => { setFormOpen(false); setEditing(null); setName(''); setVarieties(''); setProfileForm(emptyProfileForm()); setFormError('') }
  const showForm = (crop?: Crop) => {
    setEditing(crop || null)
    setName(crop?.crop_name || '')
    setVarieties(crop ? cropVarieties(crop).join(', ') : '')
    const requirements = crop?.germination_requirements
    setProfileForm({
      daysMin: requirements?.germination_days_min == null ? '' : String(requirements.germination_days_min),
      daysMax: requirements?.germination_days_max == null ? '' : String(requirements.germination_days_max),
      temperatureMin: requirements?.temperature?.minimum_celsius == null ? '' : String(requirements.temperature.minimum_celsius),
      temperatureMax: requirements?.temperature?.maximum_celsius == null ? '' : String(requirements.temperature.maximum_celsius),
      preferredTemperatureMin: requirements?.temperature?.preferred_minimum_celsius == null ? '' : String(requirements.temperature.preferred_minimum_celsius),
      preferredTemperatureMax: requirements?.temperature?.preferred_maximum_celsius == null ? '' : String(requirements.temperature.preferred_maximum_celsius),
      humidityMin: requirements?.humidity?.minimum_percent == null ? '' : String(requirements.humidity.minimum_percent),
      humidityMax: requirements?.humidity?.maximum_percent == null ? '' : String(requirements.humidity.maximum_percent),
      humidityRequired: requirements?.humidity?.required ? 'true' : 'false',
      soilPreference: requirements?.soil_moisture?.preferred_condition === 'MODERATE' ? 'MODERATELY MOIST' : requirements?.soil_moisture?.preferred_condition || '',
      sourceNote: requirements?.source_note || crop?.requirements_source || '',
    })
    setFormError('')
    setMessage('')
    setFormOpen(true)
  }
  const save = async (event: FormEvent) => {
    event.preventDefault()
    setSaving(true); setFormError(''); setMessage('')
    const varietyList = [...new Map(varieties.split(',').map(value => value.trim()).filter(Boolean).map(value => [value.toLocaleLowerCase(), value])).values()]
    if (!name.trim()) { setFormError('Enter a crop name.'); setSaving(false); return }
    if (varietyList.length > 50 || varietyList.some(value => value.length > 120)) {
      setFormError('Enter up to 50 variety names, each no longer than 120 characters.')
      setSaving(false)
      return
    }
    const profilePairs: Array<[string, string, string]> = [
      [profileForm.daysMin, profileForm.daysMax, 'Germination days'],
      [profileForm.temperatureMin, profileForm.temperatureMax, 'Acceptable temperature'],
      [profileForm.preferredTemperatureMin, profileForm.preferredTemperatureMax, 'Preferred temperature'],
      [profileForm.humidityMin, profileForm.humidityMax, 'Humidity'],
    ]
    for (const [minimum, maximum, label] of profilePairs) {
      if (Boolean(minimum.trim()) !== Boolean(maximum.trim())) {
        setFormError(`Enter both minimum and maximum values for ${label}.`)
        setSaving(false)
        return
      }
      if (minimum.trim() && Number(minimum) >= Number(maximum)) {
        setFormError(`${label} minimum must be lower than its maximum.`)
        setSaving(false)
        return
      }
    }
    if (profileForm.preferredTemperatureMin && profileForm.temperatureMin &&
        (Number(profileForm.preferredTemperatureMin) < Number(profileForm.temperatureMin) ||
         Number(profileForm.preferredTemperatureMax) > Number(profileForm.temperatureMax))) {
      setFormError('Preferred temperature must be inside the acceptable temperature range.')
      setSaving(false)
      return
    }
    try {
      const numberIfSet = (value: string) => value.trim() ? Number(value) : undefined
      const requirements: PlantRequirements = { source_note: profileForm.sourceNote.trim() }
      const temperature = {
        minimum_celsius: numberIfSet(profileForm.temperatureMin),
        maximum_celsius: numberIfSet(profileForm.temperatureMax),
        preferred_minimum_celsius: numberIfSet(profileForm.preferredTemperatureMin),
        preferred_maximum_celsius: numberIfSet(profileForm.preferredTemperatureMax),
      }
      if (Object.values(temperature).some(value => value != null)) requirements.temperature = temperature
      if (profileForm.humidityMin && profileForm.humidityMax) {
        requirements.humidity = {
          minimum_percent: Number(profileForm.humidityMin),
          maximum_percent: Number(profileForm.humidityMax),
          required: profileForm.humidityRequired === 'true',
        }
      }
      if (profileForm.soilPreference) {
        requirements.soil_moisture = {
          preferred_condition: profileForm.soilPreference as NonNullable<PlantRequirements['soil_moisture']>['preferred_condition'],
        }
      }
      if (profileForm.daysMin && profileForm.daysMax) {
        requirements.germination_days_min = Number(profileForm.daysMin)
        requirements.germination_days_max = Number(profileForm.daysMax)
      }
      const payload = { crop_name: name.trim(), supported_varieties: varietyList, germination_requirements: requirements }
      if (editing) await api.updateCrop(editing.crop_id, payload)
      else await api.createCrop(payload)
      crops.reload(); closeForm()
      setMessage(editing ? 'Crop details saved.' : 'Crop added to the catalogue.')
    } catch (cause) {
      setFormError(cause instanceof Error ? cause.message : 'Crop details could not be saved.')
    } finally { setSaving(false) }
  }
  const remove = async (crop: Crop) => {
    if (!window.confirm(`Delete ${crop.crop_name} from the crop catalogue? Crops linked to saved nursery records cannot be deleted.`)) return
    setDeleting(crop.crop_id); setMessage('')
    try {
      await api.deleteCrop(crop.crop_id)
      crops.reload()
      setMessage(`${crop.crop_name} was deleted.`)
      if (details?.crop_id === crop.crop_id) setDetails(null)
    } catch (cause) {
      setMessage(cause instanceof Error ? cause.message : 'This crop could not be deleted.')
    } finally { setDeleting(null) }
  }

  const entries = crops.data?.items || []
  const references = referenceList.data?.items || []
  return <div className="page-stack crop-catalog-page">
    <PageTitle eyebrow="CROP MANAGEMENT" title="Crop catalogue" description="Crop details, sourced germination guidance, and current nursery conditions." action={<button className="button button-primary" onClick={() => showForm()}><Plus size={16} />Add crop</button>} />
    {message && <div className="inline-notice" role="status"><Leaf size={16} /><span>{message}</span></div>}
    {crops.error && !crops.data && <ErrorBox message={crops.error} />}
      <CropConditionsPanel data={conditions.data} loading={conditions.loading} error={conditions.error} lastSuccessAt={conditions.lastSuccessAt} refreshing={conditions.refreshing} reload={conditions.reload} settings={settings.data} />
    {referenceList.error && <div className="crop-reference-note">Germination references could not be loaded right now. Please refresh the catalogue later.</div>}
    {crops.loading && !crops.data ? <Loading /> : !crops.data ? <Empty title="Crop catalogue unavailable" detail="The service did not return crop records." action={<RefreshButton onClick={crops.reload} spinning={crops.refreshing} />} /> : entries.length ? <div className="crop-grid">
      {entries.map((crop: Crop, index: number) => {
        const reference = cropReference(crop, references)
        const varietyNames = cropVarieties(crop)
        const customProfileSaved = Boolean(
          crop.requirements_configured ||
          (crop.germination_requirements?.germination_days_min != null && crop.germination_requirements.germination_days_max != null),
        )
        return <article className="crop-card" key={crop.crop_id}>
          <div className="crop-card-top">
            <span className={`crop-emblem crop-emblem-${index % 4}`}><Sprout size={20} /></span>
            <div className="crop-card-heading"><span className="small-cap">CROP {String(index + 1).padStart(2, '0')}</span><h2>{crop.crop_name}</h2></div>
          </div>
          <div className="crop-card-facts">
            {reference ? <>
              <div><span>Typical germination</span><strong>{reference.duration_min_days}–{reference.duration_max_days} days</strong></div>
              <div><span>Preferred seed-medium temperature</span><strong>{reference.preferred_soil_temperature_celsius[0]}–{reference.preferred_soil_temperature_celsius[1]} °C</strong></div>
            </> : <p>Sourced germination guidance is not available for this crop.</p>}
            <div><span>Assessment profile</span><strong>{customProfileSaved ? 'Custom values saved' : reference ? 'Published defaults; editable' : 'No ranges saved'}</strong></div>
            <div><span>Germination window</span><strong>{crop.germination_requirements?.germination_days_min != null && crop.germination_requirements.germination_days_max != null ? `${crop.germination_requirements.germination_days_min}–${crop.germination_requirements.germination_days_max} custom days` : reference ? `${reference.duration_min_days}–${reference.duration_max_days} reference days` : 'Not set'}</strong></div>
            <div><span>Supported varieties</span><strong>{varietyNames.length ? varietyNames.join(', ') : 'Not listed'}</strong></div>
          </div>
          <div className="crop-card-actions">
            <button className="button button-secondary button-small" onClick={() => setDetails(crop)}><Eye size={14} />Details</button>
            <button className="button button-secondary button-small" onClick={() => showForm(crop)}><Pencil size={14} />Edit</button>
            <button className="button button-secondary button-small crop-delete-button" onClick={() => void remove(crop)} disabled={deleting === crop.crop_id}><Trash2 size={14} />{deleting === crop.crop_id ? 'Deleting…' : 'Delete'}</button>
          </div>
        </article>
      })}
    </div> : <Empty title="No crops in the catalogue" detail="Add a crop to organize its varieties and view crop-specific germination references." />}

    {formOpen && <div className="modal-backdrop" onMouseDown={event => { if (event.target === event.currentTarget) closeForm() }}>
      <AccessibleDialog className="modal crop-modal" labelledBy="crop-form-title" onClose={closeForm}>
        <header><div><span className="eyebrow">CROP CATALOGUE</span><h2 id="crop-form-title">{editing ? `Edit ${editing.crop_name}` : 'Add a crop'}</h2></div><IconButton title="Close" onClick={closeForm}><X size={17} /></IconButton></header>
        <form className="form-grid" onSubmit={save}>
          <Field label="Crop name"><input data-dialog-autofocus required maxLength={80} value={name} onChange={event => setName(event.target.value)} /></Field>
          <Field label="Supported varieties (optional)" wide><input maxLength={6000} value={varieties} onChange={event => setVarieties(event.target.value)} placeholder="Comma-separated variety names" /></Field>
          <div className="field-wide form-subhead"><span>Crop-specific germination profile <small>Saved profile values take priority in assessments. Leave a range blank to use its published reference when available.</small></span></div>
          <Field label="Custom germination minimum (days)"><input type="number" min="1" max="365" step="1" value={profileForm.daysMin} onChange={event => setProfileForm({ ...profileForm, daysMin: event.target.value })} placeholder="Optional" /></Field>
          <Field label="Custom germination maximum (days)"><input type="number" min="1" max="365" step="1" value={profileForm.daysMax} onChange={event => setProfileForm({ ...profileForm, daysMax: event.target.value })} placeholder="Optional" /></Field>
          <Field label="Acceptable temperature minimum (°C)"><input type="number" min="-40" max="80" step="0.1" value={profileForm.temperatureMin} onChange={event => setProfileForm({ ...profileForm, temperatureMin: event.target.value })} placeholder="Optional" /></Field>
          <Field label="Acceptable temperature maximum (°C)"><input type="number" min="-40" max="80" step="0.1" value={profileForm.temperatureMax} onChange={event => setProfileForm({ ...profileForm, temperatureMax: event.target.value })} placeholder="Optional" /></Field>
          <Field label="Preferred temperature minimum (°C)"><input type="number" min="-40" max="80" step="0.1" value={profileForm.preferredTemperatureMin} onChange={event => setProfileForm({ ...profileForm, preferredTemperatureMin: event.target.value })} placeholder="Optional" /></Field>
          <Field label="Preferred temperature maximum (°C)"><input type="number" min="-40" max="80" step="0.1" value={profileForm.preferredTemperatureMax} onChange={event => setProfileForm({ ...profileForm, preferredTemperatureMax: event.target.value })} placeholder="Optional" /></Field>
          <Field label="Humidity minimum (%)"><input type="number" min="0" max="100" step="0.1" value={profileForm.humidityMin} onChange={event => setProfileForm({ ...profileForm, humidityMin: event.target.value })} placeholder="Optional" /></Field>
          <Field label="Humidity maximum (%)"><input type="number" min="0" max="100" step="0.1" value={profileForm.humidityMax} onChange={event => setProfileForm({ ...profileForm, humidityMax: event.target.value })} placeholder="Optional" /></Field>
          <Field label="Use humidity in overall assessment"><select value={profileForm.humidityRequired} onChange={event => setProfileForm({ ...profileForm, humidityRequired: event.target.value })}><option value="false">No — context only</option><option value="true">Yes — required</option></select></Field>
          <Field label="Preferred soil condition"><select value={profileForm.soilPreference} onChange={event => setProfileForm({ ...profileForm, soilPreference: event.target.value })}><option value="">Use general soil guidance</option><option value="ANY">Any condition</option><option value="WET">Wet</option><option value="MODERATELY MOIST">MODERATELY MOIST</option><option value="DRY">Dry</option></select></Field>
          <Field label="Profile source / note" wide><input maxLength={1000} value={profileForm.sourceNote} onChange={event => setProfileForm({ ...profileForm, sourceNote: event.target.value })} placeholder="Optional source or growing note" /></Field>
          <p className="field-wide crop-form-help">The assessment uses this crop profile where set. Published references remain available as fallback for fields left blank.</p>
          {formError && <div className="field-wide crop-form-error" role="alert">{formError}</div>}
          <div className="modal-actions"><button type="button" className="button button-secondary" onClick={closeForm}>Cancel</button><button className="button button-primary" disabled={saving}>{saving ? 'Saving…' : editing ? 'Save changes' : 'Add crop'}</button></div>
        </form>
      </AccessibleDialog>
    </div>}

    {details && <div className="modal-backdrop" onMouseDown={event => { if (event.target === event.currentTarget) setDetails(null) }}>
      <AccessibleDialog className="modal crop-modal" labelledBy="crop-details-title" onClose={() => setDetails(null)}>
        <header><div><span className="eyebrow">CROP DETAILS</span><h2 id="crop-details-title">{details.crop_name}</h2></div><IconButton title="Close" onClick={() => setDetails(null)}><X size={17} /></IconButton></header>
        {(() => {
          const reference = cropReference(details, references)
          const customNote = details.description && !/^seedling batches for .+\.$/i.test(details.description) ? details.description : ''
          return <div className="crop-details-content">
            {reference ? <>
              <div className="crop-detail-fact"><span>Typical germination window</span><strong>{reference.duration_min_days}–{reference.duration_max_days} days</strong></div>
              <div className="crop-detail-fact"><span>Preferred seed-medium temperature</span><strong>{reference.preferred_soil_temperature_celsius[0]}–{reference.preferred_soil_temperature_celsius[1]} °C</strong></div>
              <div className="crop-detail-fact"><span>Broader reported range</span><strong>{reference.broader_soil_temperature_celsius[0]}–{reference.broader_soil_temperature_celsius[1]} °C</strong></div>
              <p>{reference.delay_guidance}</p>
              <div className="crop-reference-links"><a href={reference.germination_days_source} target="_blank" rel="noreferrer">Germination timing source <ExternalLink size={13} /></a><a href={reference.temperature_source} target="_blank" rel="noreferrer">Temperature source <ExternalLink size={13} /></a></div>
              <p className="crop-detail-note">These are crop-level references, not variety-specific guarantees. The nursery air sensor does not measure seed-medium temperature.</p>
            </> : <p>No sourced germination reference is available for this crop yet.</p>}
            <div className="crop-detail-fact"><span>Supported varieties</span><strong>{cropVarieties(details).length ? cropVarieties(details).join(', ') : 'Not listed'}</strong></div>
            {customNote && <div className="crop-detail-fact"><span>Crop note</span><strong>{customNote}</strong></div>}
          </div>
        })()}
        <div className="modal-actions"><button className="button button-secondary" onClick={() => setDetails(null)}>Close</button><button className="button button-primary" onClick={() => { const crop = details; setDetails(null); showForm(crop) }}><Pencil size={14} />Edit crop</button></div>
      </AccessibleDialog>
    </div>}
  </div>
}



