import { Fragment, useMemo, useState } from 'react'
import { CalendarDays, Droplets, ExternalLink, Sprout, Thermometer } from 'lucide-react'
import { api } from '../api'
import { useResource } from '../hooks'
import type { GerminationEstimate, Prediction, PredictionReadiness } from '../types'
import { Badge, Empty, EnvironmentalValue, ErrorBox, Loading, PageTitle, Panel, SoilStateBadge } from './ui'
import { humidityCondition, soilStateLabel, temperatureCondition } from '../environment'

type EstimateDateRange = { start: number | null; end: number | null }

const finiteNumber = (value: unknown): number | null => {
  if ((typeof value !== 'number' && typeof value !== 'string') || (typeof value === 'string' && !value.trim())) return null
  const number = Number(value)
  return Number.isFinite(number) ? number : null
}
const totalDays = (prediction: Prediction) => finiteNumber(prediction.predicted_total_days_to_germinate) ?? finiteNumber(prediction.input_features?.predicted_total_days_to_germinate)
const elapsedDays = (prediction: Prediction) => finiteNumber(prediction.days_since_planting) ?? finiteNumber(prediction.input_features?.days_since_planting)
const formatDays = (days: number) => `${Number.isInteger(days) ? days : days.toFixed(1)} ${days === 1 ? 'day' : 'days'}`
const localToday = () => {
  const parts = new Intl.DateTimeFormat('en-US', { timeZone: 'Asia/Manila', year: 'numeric', month: '2-digit', day: '2-digit' }).formatToParts(new Date())
  const values = Object.fromEntries(parts.map(part => [part.type, part.value]))
  return `${values.year}-${values.month}-${values.day}`
}
const estimatedDuration = (prediction: Prediction) => {
  const days = totalDays(prediction)
  return days == null ? null : `Estimated germination time: ${formatDays(days)} after planting`
}
const expectedCountLabel = (prediction: Prediction) => {
  const count = finiteNumber(prediction.predicted_germination_count)
  if (count == null) return 'Count estimate unavailable'
  if (prediction.seeds_planted == null) return `${Number.isInteger(count) ? count : count.toFixed(1)} expected seeds; add planted total for percentage`
  return `${Number.isInteger(count) ? count : count.toFixed(1)} expected of ${prediction.seeds_planted.toLocaleString()} planted`
}
const observedGerminationLabel = (prediction: Prediction) => {
  if (prediction.actual_germinated_count == null) return 'No actual germination count recorded'
  return prediction.actual_germinated_count > 0
    ? `Germination recorded (${prediction.actual_germinated_count.toLocaleString()} seeds)`
    : 'No germinated seeds recorded'
}
const classifierConflictsWithObservation = (prediction: Prediction) => {
  if (prediction.actual_germinated_count == null || !prediction.predicted_germination_status) return false
  const status = prediction.predicted_germination_status.toLowerCase()
  return prediction.actual_germinated_count > 0
    ? status.includes('not yet germinated')
    : status.includes('germinated by observation date') && !status.includes('not yet germinated')
}
const timingStatus = (prediction: Prediction) => {
  if (prediction.timing_status && prediction.timing_status !== 'unknown') return prediction.timing_status
  const total = totalDays(prediction)
  const elapsed = elapsedDays(prediction)
  if (total != null && elapsed != null) return total > elapsed ? 'upcoming' : total === elapsed ? 'due_today' : 'window_passed'
  if ((prediction.predicted_remaining_days ?? 0) > 0) return 'upcoming'
  return prediction.estimated_germination_date < localToday() ? 'window_passed' : 'due_today'
}
const timingLabel = (prediction: Prediction) => {
  const status = timingStatus(prediction)
  if (status === 'window_passed') return 'Estimated window passed'
  if (status === 'due_today') return 'Estimated window is today'
  return `${Math.max(0, prediction.predicted_remaining_days ?? 0).toFixed(1)} days remaining`
}
const dateCaption = (prediction: Prediction) => timingStatus(prediction) === 'window_passed' ? 'Modelled date (past)' : 'Estimated date'
const passedExplanation = (prediction: Prediction) => {
  if (timingStatus(prediction) !== 'window_passed') return null
  const total = totalDays(prediction)
  const elapsed = elapsedDays(prediction)
  if (total != null && elapsed != null) return `The model estimated ${formatDays(total)} after planting; this batch is ${formatDays(elapsed)} from its recorded planting date. Record actual sprouting, or correct the planting date in Seedlings & batches if it is wrong.`
  return 'The modelled date has passed. Record actual sprouting, or correct the planting date in Seedlings & batches if it is wrong.'
}
const dateLabel = (value?: string | null) => value ? new Date(value).toLocaleString('en-PH', { timeZone: 'Asia/Manila', dateStyle: 'medium', timeStyle: 'short' }) : 'Not available'
const boundary = (date: string, time: string, end = false) => {
  if (!date) return null
  const [year, month, day] = date.split('-').map(Number)
  const [hour, minute, second] = (time || (end ? '23:59:59' : '00:00:00')).split(':').map(Number)
  if (![year, month, day, hour, minute].every(Number.isFinite)) return null
  // Asia/Manila has a fixed UTC+8 offset, so range inputs map consistently
  // to the timestamps returned by the backend on every user's device.
  const value = Date.UTC(year, month - 1, day, hour - 8, minute, second || 0)
  return Number.isFinite(value) ? value : null
}
const withinRange = (value: string, range: EstimateDateRange) => {
  const timestamp = Date.parse(value)
  return Number.isFinite(timestamp) && (range.start == null || timestamp >= range.start) && (range.end == null || timestamp <= range.end)
}
const configuredRange = (minimum?: number, maximum?: number, unit = '') => {
  if (minimum == null && maximum == null) return 'Not configured'
  if (minimum != null && maximum != null) return `${minimum}–${maximum}${unit}`
  return minimum != null ? `At least ${minimum}${unit}` : `Up to ${maximum}${unit}`
}
const numericCondition = (value: number | null, minimum?: number, maximum?: number) => {
  if (minimum == null && maximum == null) return 'No target set'
  if (value == null) return 'No reading'
  if ((minimum == null || value >= minimum) && (maximum == null || value <= maximum)) return 'Within target'
  return minimum != null && value < minimum ? 'Below target' : 'Above target'
}
const soilCondition = (current: string | null, target?: string) => {
  if (!target || target === 'ANY') return 'No target set'
  if (!current) return 'No reading'
  const normalize = (value: string) => {
    const normalized = value.toUpperCase().replaceAll('_', ' ').replaceAll('-', ' ').replaceAll(/\s+/g, ' ').trim()
    return normalized === 'MODERATE' || normalized === 'NORMAL' ? 'MODERATELY MOIST' : normalized
  }
  const currentLevel = normalize(current)
  const targetLevel = normalize(target)
  if (currentLevel === targetLevel) return 'Within target'
  const level = (value: string) => value === 'DRY' ? 0 : value === 'WET' ? 2 : 1
  return level(currentLevel) < level(targetLevel) ? 'Needs more moisture' : 'Needs less moisture'
}
const predictionNote = 'These estimates use supplied training data and have not been verified against nursery outcomes. The count model has no zero-count training examples; check the status and actual growth records alongside its estimate.'

function LabeledField({ label, children }: { label: string; children: React.ReactNode }) {
  return <label className="field"><span>{label}</span>{children}</label>
}

function DateTimeRangeFields({ values, onChange }: {
  values: { startDate: string; startTime: string; endDate: string; endTime: string }
  onChange: (key: keyof DateTimeRangeFieldsProps, value: string) => void
}) {
  return <div className="estimate-range-grid">
    <LabeledField label="Start date"><input type="date" value={values.startDate} onChange={event => onChange('startDate', event.target.value)} /></LabeledField>
    <LabeledField label="Start time"><input type="time" value={values.startTime} onChange={event => onChange('startTime', event.target.value)} /></LabeledField>
    <LabeledField label="End date"><input type="date" value={values.endDate} onChange={event => onChange('endDate', event.target.value)} /></LabeledField>
    <LabeledField label="End time"><input type="time" value={values.endTime} onChange={event => onChange('endTime', event.target.value)} /></LabeledField>
  </div>
}
type DateTimeRangeFieldsProps = { startDate: string; startTime: string; endDate: string; endTime: string }

function ConditionReadout({ label, current, target, status, icon: Icon, soilState }: { label: string; current: string; target: string; status: string; icon: typeof Thermometer; soilState?: string | null }) {
  const tone = status === 'Within target' ? 'green' : status === 'No target set' || status === 'No reading' ? 'neutral' : 'amber'
  return <div className={`estimation-condition condition-${tone}`}>
    <div className="estimation-condition-heading"><span className="estimation-condition-icon"><Icon size={16} aria-hidden="true" /></span><strong>{label}</strong><Badge tone={tone}>{status}</Badge></div>
    <div className="estimation-condition-target"><small>Recommended</small><strong>{target === 'Not configured' ? 'No crop target' : target}</strong></div>
    <div className="estimation-condition-current"><small>Current reading</small><strong>{soilState != null ? <SoilStateBadge state={soilState} /> : current}</strong></div>
  </div>
}

function ReadinessSummary({ readiness, loading, error }: { readiness: PredictionReadiness | null; loading: boolean; error: string | null }) {
  if (loading) return <Loading />
  if (error) return <ErrorBox message={error} />
  if (!readiness) return <p className="muted-copy">Select a batch to check whether its sensor window and model are ready.</p>
  return <div className="estimation-readiness-copy"><p>{readiness.message}</p><Badge tone={readiness.ready ? 'green' : 'amber'}>{(readiness.readiness_status || 'checking').replaceAll('_', ' ')}</Badge>{readiness.missing_requirements?.length ? <ul>{readiness.missing_requirements.map(item => <li key={item}>{item}</li>)}</ul> : null}<small>{readiness.sensor_reading?.five_minute_window_sample_count ? `Recent window: ${readiness.sensor_reading.five_minute_window_sample_count} sensor readings.` : 'Prediction timing uses the latest eligible sensor reading.'}</small></div>
}

export function AiCropEstimationDashboard({ mode = 'dashboard' }: { mode?: 'dashboard' | 'germination' }) {
  const model = useResource(() => api.model())
  const batches = useResource(() => api.batches())
  const crops = useResource(() => api.plants(), 30000)
  const settings = useResource(() => api.settings(), 30000)
  const references = useResource(() => api.germinationReferences(), 30000)
  const predictions = useResource(() => api.predictions(200))
  const cropIds = [...new Set((batches.data?.items || []).map(batch => batch.crop_id))].sort((a, b) => a - b)
  const patternHistory = useResource<GerminationEstimate[]>(async () => {
    if (!cropIds.length) return []
    const histories = await Promise.all(cropIds.map(cropId => api.germinationEstimateHistory(cropId, 100)))
    return histories.flatMap(history => history.items).sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))
  }, 30000, cropIds.join(','))
  const [batchId, setBatchId] = useState('')
  const [prediction, setPrediction] = useState<Prediction | null>(null)
  const [patternEstimate, setPatternEstimate] = useState<GerminationEstimate | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [rangeValues, setRangeValues] = useState<DateTimeRangeFieldsProps>({ startDate: '', startTime: '', endDate: '', endTime: '' })
  const [historyRange, setHistoryRange] = useState<EstimateDateRange>({ start: null, end: null })
  const [rangeError, setRangeError] = useState('')
  const [visibleCount, setVisibleCount] = useState(10)
  const [expandedKey, setExpandedKey] = useState('')
  const readinessResource = useResource<PredictionReadiness | null>(() => batchId ? api.predictionReadiness(Number(batchId)) : Promise.resolve(null), 5000, batchId)
  const readiness = batchId ? readinessResource.data : null
  const batch = batches.data?.items.find(item => item.batch_id === Number(batchId))
  const crop = crops.data?.items.find(item => item.crop_id === batch?.crop_id)
  const requirements = crop?.germination_requirements
  const sensor = readiness?.sensor_reading
  const modelReady = Boolean(model.data?.available && readiness?.ready)
  const environmentReady = Boolean(readiness?.environment_ready)
  const temperature = sensor?.temperature_five_minute_average ?? sensor?.temperature ?? null
  const humidity = sensor?.humidity_five_minute_average ?? sensor?.humidity ?? null
  const minimumTemperature = requirements?.temperature?.preferred_minimum_celsius ?? requirements?.temperature?.minimum_celsius
  const maximumTemperature = requirements?.temperature?.preferred_maximum_celsius ?? requirements?.temperature?.maximum_celsius
  const minimumHumidity = requirements?.humidity?.minimum_percent
  const maximumHumidity = requirements?.humidity?.maximum_percent
  const soilTarget = requirements?.soil_moisture?.preferred_condition
  const hasTemperatureTarget = minimumTemperature != null || maximumTemperature != null
  const hasHumidityTarget = minimumHumidity != null || maximumHumidity != null
  const hasSoilTarget = Boolean(soilTarget && soilTarget !== 'ANY')
  const hasCropTargets = hasTemperatureTarget || hasHumidityTarget || hasSoilTarget
  const currentSoil = sensor?.soil_state ? soilStateLabel(sensor.soil_state) : null
  const filteredPredictions = useMemo(() => (predictions.data?.items || []).filter(item => withinRange(item.prediction_created_at, historyRange)), [predictions.data, historyRange])
  const filteredPatterns = useMemo(() => (patternHistory.data || []).filter(item => withinRange(item.created_at, historyRange)), [patternHistory.data, historyRange])
  const applyFilter = () => {
    const { startDate, startTime, endDate, endTime } = rangeValues
    if ((startTime && !startDate) || (endTime && !endDate)) { setRangeError('Choose a date for each time value.'); return }
    const start = boundary(startDate, startTime)
    const end = boundary(endDate, endTime, true)
    if (start != null && end != null && start > end) { setRangeError('The end of the range must be after its start.'); return }
    setRangeError(''); setHistoryRange({ start, end }); setVisibleCount(10)
  }
  const resetFilter = () => {
    setRangeValues({ startDate: '', startTime: '', endDate: '', endTime: '' })
    setHistoryRange({ start: null, end: null }); setRangeError(''); setVisibleCount(10)
  }
  const changeRange = (key: keyof DateTimeRangeFieldsProps, value: string) => setRangeValues(current => ({ ...current, [key]: value }))
  const runEstimate = async () => {
    if (!batch || busy) return
    setBusy(true); setError(''); setNotice(''); setPrediction(null); setPatternEstimate(null)
    try {
      if (modelReady) {
        setPrediction(await api.predict(batch.batch_id))
        predictions.reload()
        try {
          const pattern = await api.createGerminationEstimate(batch.crop_id, batch.seed_variety, batch.batch_id)
          setPatternEstimate(pattern.estimate)
          patternHistory.reload()
          setNotice('Both available timing sources are shown separately: the Random Forest and the completed-batch nursery pattern.')
        } catch (patternCause) {
          const noComparablePattern = patternCause instanceof Error && patternCause.message.includes('No timing estimate was created.')
          setNotice(noComparablePattern
            ? 'The Random Forest estimate is shown. No comparable completed-batch pattern was available for this crop.'
            : `The Random Forest estimate is shown. A nursery-pattern cross-check was unavailable: ${patternCause instanceof Error ? patternCause.message : 'service unavailable'}`)
        }
      } else {
        if (!environmentReady) throw new Error('Fresh readings from this batch\'s monitoring area are needed before estimating.')
        let response: Awaited<ReturnType<typeof api.createGerminationEstimate>>
        try {
          response = await api.createGerminationEstimate(batch.crop_id, batch.seed_variety, batch.batch_id)
        } catch (patternCause) {
          const noComparablePattern = patternCause instanceof Error && patternCause.message.includes('No timing estimate was created.')
          if (!noComparablePattern) throw patternCause
          throw new Error(`A nursery-pattern estimate needs at least three comparable completed batches. The Random Forest is not ready for this batch. ${readiness?.message || model.data?.message || 'Check model and batch readiness.'}`)
        }
        setPatternEstimate(response.estimate)
        patternHistory.reload()
      }
      readinessResource.reload()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Unable to create this germination estimate. Check the batch and current sensor readings.')
      readinessResource.reload()
    } finally { setBusy(false) }
  }
  const runPatternEstimate = async () => {
    if (!batch || busy || !environmentReady) return
    setBusy(true); setError(''); setNotice(''); setPrediction(null); setPatternEstimate(null)
    try {
      const response = await api.createGerminationEstimate(batch.crop_id, batch.seed_variety, batch.batch_id)
      setPatternEstimate(response.estimate); patternHistory.reload(); readinessResource.reload()
    } catch (cause) {
      const noComparablePattern = cause instanceof Error && cause.message.includes('No timing estimate was created.')
      if (noComparablePattern && modelReady) {
        try {
          setPrediction(await api.predict(batch.batch_id))
          predictions.reload()
          setNotice('No comparable completed batches were available, so the Random Forest used its saved training data to estimate germination timing. The estimate is not a verified nursery outcome.')
        } catch (fallbackCause) {
          setError(fallbackCause instanceof Error ? fallbackCause.message : 'No nursery pattern was available, and the Random Forest estimate could not be created.')
        }
      } else {
        setError(noComparablePattern
          ? `No comparable completed batches are available for this crop, and the Random Forest is not ready. ${readiness?.message || model.data?.message || 'Check model and sensor readiness.'}`
          : cause instanceof Error ? cause.message : 'Unable to create the nursery-pattern estimate.')
      }
      readinessResource.reload()
    } finally { setBusy(false) }
  }
  const changeBatch = (value: string) => { setBatchId(value); setPrediction(null); setPatternEstimate(null); setError(''); setNotice('') }

  return <div className="page-stack">
    <PageTitle eyebrow={mode === 'germination' ? 'CROP ESTIMATION' : 'AI ESTIMATION'} title={mode === 'germination' ? 'Germination Estimation' : 'AI Crop Estimation Dashboard'} description="Estimate germination timing for a selected batch, review current crop conditions, and find saved estimates. This model does not estimate harvest dates, crop stages, or development progress." />
    {model.error && <ErrorBox message={model.error} />}
    <div className="estimation-layout">
      <Panel className="estimation-batch-panel" title="Batch Estimation" note="Choose a registered batch. A new estimate uses its latest eligible sensor window and recorded planting date.">
        <LabeledField label="Crop batch"><select value={batchId} onChange={event => changeBatch(event.target.value)}><option value="">Choose a batch</option>{(batches.data?.items || []).map(item => <option key={item.batch_id} value={item.batch_id}>{item.seed_id} - {item.crop_name} - Tray {item.tray_identifier}</option>)}</select></LabeledField>
        {batch ? <div className="estimation-batch-facts" aria-label="Selected batch information">
          <div><span>Batch ID</span><strong>{batch.batch_id}</strong></div><div><span>Seed ID</span><strong>{batch.seed_id}</strong></div>
          <div><span>Crop</span><strong>{batch.crop_name}</strong></div><div><span>Planting date</span><strong>{batch.planting_date}</strong></div>
          <div><span>Tray and area</span><strong>{batch.tray_identifier} - {batch.monitoring_area}</strong></div><div><span>Batch status</span><Badge tone={batch.status.toLowerCase() === 'active' || batch.status.toLowerCase() === 'completed' ? 'green' : 'neutral'}>{batch.status.replaceAll('_', ' ')}</Badge></div>
        </div> : <p className="muted-copy">Select a batch to see its crop, planting date, and current status.</p>}
        <div className="estimation-availability"><span className={`state-dot ${environmentReady ? 'state-ok' : 'state-off'}`} /><div><strong>{modelReady ? 'Prediction Available' : environmentReady ? 'Current readings ready' : 'Waiting for current readings'}</strong><small>{readiness?.message || model.data?.message || 'Select a batch to check sensor and model readiness.'}</small></div></div>
        {error && <ErrorBox message={error} />}
        {notice && <div className="inline-notice" role="status">{notice}</div>}
        <div className="estimation-actions"><button className="button button-primary" onClick={runEstimate} disabled={!batch || busy || !environmentReady}><Sprout size={17} aria-hidden="true" />{busy ? 'Preparing estimate...' : 'Estimate Crop'}</button>{modelReady && <button className="button button-secondary" onClick={runPatternEstimate} disabled={busy || !environmentReady}>Review nursery pattern</button>}</div>
      </Panel>

      <Panel className="estimation-conditions-panel" title="Recommended Crop Conditions" note="Crop targets first, with current readings for comparison.">
        {!batch ? <p className="muted-copy">Choose a batch to see crop requirements and current sensor data.</p> : <>
          <div className="estimation-condition-grid" aria-label="Recommended crop targets and current readings">
            {hasTemperatureTarget && <ConditionReadout label="Temperature" icon={Thermometer} current={environmentReady && temperature != null ? `${temperature.toFixed(1)} °C` : 'No fresh reading'} target={configuredRange(minimumTemperature, maximumTemperature, ' °C')} status={numericCondition(environmentReady ? temperature : null, minimumTemperature, maximumTemperature)} />}
            {hasHumidityTarget && <ConditionReadout label="Humidity" icon={Droplets} current={environmentReady && humidity != null ? `${humidity.toFixed(1)}%` : 'No fresh reading'} target={configuredRange(minimumHumidity, maximumHumidity, '%')} status={environmentReady ? numericCondition(humidity, minimumHumidity, maximumHumidity) : 'No reading'} />}
            {hasSoilTarget && <ConditionReadout label="Soil moisture" icon={Sprout} current={environmentReady ? currentSoil || 'No fresh reading' : 'No fresh reading'} soilState={environmentReady ? sensor?.soil_state : null} target={soilTarget as string} status={environmentReady ? soilCondition(currentSoil, soilTarget) : 'No reading'} />}
          </div>
          {!hasCropTargets && <p className="muted-copy">No crop-specific recommendations have been set for this crop.</p>}
          {environmentReady && ((!hasTemperatureTarget && temperature != null) || (!hasHumidityTarget && humidity != null) || (!hasSoilTarget && currentSoil != null)) && <div className="estimation-secondary-readings"><span>Other readings</span>{!hasTemperatureTarget && temperature != null && <small>Temperature {temperature.toFixed(1)} °C · no crop target set</small>}{!hasHumidityTarget && humidity != null && <small>Humidity {humidity.toFixed(1)}% · no crop target set</small>}{!hasSoilTarget && currentSoil != null && <small>Soil {currentSoil} · no crop target set</small>}</div>}
          <p className="muted-copy estimation-reading-time">{sensor?.observed_at ? `Sensor reading: ${dateLabel(sensor.observed_at)}` : 'Waiting for a sensor reading'}</p>
        </>}
      </Panel>

      <Panel className="estimation-result-panel" title="AI Crop Prediction" note="The estimate is measured from the recorded planting date. Record actual sprouting separately.">
        {prediction ? <div className="prediction-result estimation-result">
          <span className="small-cap">AI Prediction - {batch?.seed_id || prediction.seed_id}</span>
          <div className="estimation-result-grid"><div className="estimation-highlight"><span>Estimated germination timing</span><strong>{timingLabel(prediction)}</strong><small>{estimatedDuration(prediction) || 'Total days after planting not provided'}</small></div><div className="estimation-highlight"><span>{dateCaption(prediction)}</span><strong>{prediction.estimated_germination_date}</strong><small>Status: {timingStatus(prediction).replaceAll('_', ' ')}</small></div></div>
          {passedExplanation(prediction) && <p className="estimation-passed-note">{passedExplanation(prediction)}</p>}
          <div className="prediction-evidence"><div><strong>Recorded germination status</strong><span>{observedGerminationLabel(prediction)}</span>{prediction.predicted_germination_status && <small>Classifier estimate: {prediction.predicted_germination_status}{prediction.probability_germinated_by_observation_date == null ? '' : ` (${(prediction.probability_germinated_by_observation_date * 100).toFixed(1)}% probability by observation date)`}</small>}</div><div><strong>Expected germinated count</strong><span>{expectedCountLabel(prediction)}</span><small>Count Random Forest estimate, limited to planted seeds. Estimated, not measured.</small></div><div><strong>Estimated germination percentage</strong><span>{prediction.estimated_germination_percentage == null ? 'Planted seed total required' : `${prediction.estimated_germination_percentage.toFixed(1)}% expected`}</span><small>Estimated count divided by the registered planted total.</small></div><div><strong>Actual germinated seeds</strong><span>{prediction.actual_germinated_count == null ? 'Not recorded' : `${prediction.actual_germinated_count.toLocaleString()} of ${(prediction.seeds_planted ?? 0).toLocaleString()} planted`}</span></div><div><strong>Actual germination percentage</strong><span>{prediction.actual_germination_percentage == null ? 'Not recorded' : `${prediction.actual_germination_percentage.toFixed(1)}%`}</span></div></div>
          {classifierConflictsWithObservation(prediction) && <p className="estimation-passed-note">The classifier estimate conflicts with the recorded germinated-seed count. The recorded count is the observed result; check the model input warnings before relying on the classifier.</p>}
          {prediction.probability_germinated_by_observation_date != null && <small className="muted-copy">The status probability and count estimate come from separate Random Forest targets. Actual results remain separate.</small>}
          {prediction.range_warnings && prediction.range_warnings.length > 0 && <div className="estimation-passed-note"><strong>Check the model inputs</strong><ul>{prediction.range_warnings.map((warning, index) => <li key={`range-${index}`}>{warning}</li>)}</ul></div>}
          {prediction.germination_estimate_warning && <p className="estimation-passed-note">{prediction.germination_estimate_warning}</p>}
          {patternEstimate && <div className="estimation-pattern-crosscheck"><strong>Completed-batch timing cross-check</strong><span>{patternEstimate.sources.predicted_days == null ? `${patternEstimate.duration_min_days}-${patternEstimate.duration_max_days} day observed range` : `${patternEstimate.sources.predicted_days} days from matched completed batches`}</span><span>Estimated window: {patternEstimate.estimated_date_start} to {patternEstimate.estimated_date_end}</span><small>{patternEstimate.sources.pattern_matched_count ?? 0} comparable batches - shown separately from the Random Forest estimate.</small></div>}
          <p>{predictionNote}</p>
        </div> : patternEstimate ? <div className="prediction-result estimation-result"><span className="small-cap">Nursery-pattern estimate - {batch?.seed_id}</span><div className="prediction-number">{patternEstimate.sources.predicted_days ?? `${patternEstimate.duration_min_days}-${patternEstimate.duration_max_days}`} <small>days from saved crop data</small></div><p>Estimated germination window: {patternEstimate.estimated_date_start} to {patternEstimate.estimated_date_end}</p><p>{patternEstimate.suitability_category} - suitability {patternEstimate.suitability_score}/100</p><p>Timing basis: {patternEstimate.sources.germination_days_basis || 'configured crop range'}{patternEstimate.sources.pattern_matched_count ? ` - ${patternEstimate.sources.pattern_matched_count} completed batches matched` : ''}</p><p className="muted-copy">This nursery-pattern result estimates timing only. Run the Random Forest prediction to see its expected count and percentage.</p><div className="prediction-evidence"><div><strong>Actual germinated seeds</strong><span>{batch?.seeds_germinated == null ? 'Not recorded' : batch.seeds_planted == null ? `${batch.seeds_germinated.toLocaleString()} seeds; planted total unavailable` : `${batch.seeds_germinated.toLocaleString()} of ${batch.seeds_planted.toLocaleString()} planted`}</span></div><div><strong>Actual germination percentage</strong><span>{batch?.germination_percent == null ? 'Not recorded' : `${batch.germination_percent.toFixed(1)}%`}</span></div></div>{patternEstimate.sources.profile_source_note && <p>{patternEstimate.sources.profile_source_note}</p>}{patternEstimate.recommendations.length > 0 && <ul>{patternEstimate.recommendations.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}</ul>}</div> : <Empty icon={Sprout} title="No estimate yet" detail="Select a batch with an eligible sensor window, then choose Estimate Crop. The Random Forest estimates timing and expected germination share." />}
      </Panel>

      <Panel className="estimation-readiness-panel" title="Prediction readiness" note="A fresh reading and an active supported batch are required by the Random Forest model.">
        <ReadinessSummary readiness={readiness} loading={Boolean(batchId && readinessResource.loading && !readiness)} error={readinessResource.error} />
      </Panel>
    </div>

    {mode === 'germination' && patternEstimate && <div className="page-stack germination-result-stack">
      <div className="germination-result-heading"><div><span className="small-cap">SAVED ESTIMATE - NOT AN OBSERVED GERMINATION</span><h2>{batch?.seed_id} - {patternEstimate.crop_name} - {patternEstimate.variety}</h2><small>Environmental suitability is separate from the germination timing estimate.</small></div><Badge tone={patternEstimate.suitability_category === 'FAVORABLE' ? 'green' : patternEstimate.suitability_category === 'MODERATE' ? 'amber' : 'red'}>{patternEstimate.suitability_category}</Badge></div>
      <div className="germination-result-grid">
        <Panel title="Environmental suitability" note="This score describes sensor conditions; it is not a germination probability."><div className="germination-big-value">{patternEstimate.suitability_score}<small>/100</small></div><div className="germination-score-bar"><i style={{ width: `${patternEstimate.suitability_score}%` }} /></div><p>Assessment basis: {patternEstimate.sources.assessment_basis || 'configured crop requirements'}.</p>{patternEstimate.sources.pattern_matched_count ? <p className="muted-copy">Timing matched {patternEstimate.sources.pattern_matched_count} completed batches with recorded germination outcomes.</p> : null}</Panel>
        <Panel title="Temperature assessment"><strong><EnvironmentalValue condition={temperatureCondition(patternEstimate.evaluation_temperature_celsius, true, settings.data)}>{String(patternEstimate.temperature_assessment.status)} - {patternEstimate.evaluation_temperature_celsius.toFixed(1)} °C average</EnvironmentalValue></strong><p>{patternEstimate.temperature_assessment.explanation}</p><small>{patternEstimate.sources.temperature_sample_count ?? patternEstimate.recent_sample_count} recent readings considered. Air temperature may differ from seed-medium temperature.</small></Panel>
        <Panel title="Humidity and soil assessment"><strong><EnvironmentalValue condition={humidityCondition(patternEstimate.evaluation_humidity_percent, true, settings.data)}>Humidity: {patternEstimate.humidity_assessment.status || 'INFORMATIONAL'} - {patternEstimate.evaluation_humidity_percent.toFixed(1)}%</EnvironmentalValue></strong><p>{patternEstimate.humidity_assessment.explanation}</p><strong>Soil: <SoilStateBadge state={patternEstimate.soil_state} /> - {patternEstimate.soil_assessment.status}</strong><p>{patternEstimate.soil_assessment.explanation}</p></Panel>
      </div>
      <div className="two-col-layout"><Panel title="Estimate limitations"><ul className="germination-list">{patternEstimate.limitations.map((item, index) => <li key={`limit-${index}`}>{item}</li>)}</ul>{patternEstimate.sources.profile_source_note && <p className="muted-copy">Profile note: {patternEstimate.sources.profile_source_note}</p>}</Panel><Panel title="Recommendation from configured conditions"><ul className="germination-list">{patternEstimate.recommendations.map((item, index) => <li key={`recommendation-${index}`}>{item}</li>)}</ul><div className="germination-progress-note"><strong>Growth progress: unobserved</strong><span>{patternEstimate.progress.message}</span></div></Panel></div>
      {(patternEstimate.sources.germination_days || patternEstimate.sources.temperature_range || patternEstimate.sources.broader_temperature_limits || patternEstimate.sources.moisture_guidance) && <Panel title="Assessment references"><div className="germination-source-links">{patternEstimate.sources.germination_days && <a href={patternEstimate.sources.germination_days} target="_blank" rel="noreferrer">Germination period source <ExternalLink size={12} /></a>}{patternEstimate.sources.temperature_range && <a href={patternEstimate.sources.temperature_range} target="_blank" rel="noreferrer">Temperature reference <ExternalLink size={12} /></a>}{patternEstimate.sources.broader_temperature_limits && <a href={patternEstimate.sources.broader_temperature_limits} target="_blank" rel="noreferrer">Temperature limits <ExternalLink size={12} /></a>}{patternEstimate.sources.moisture_guidance && <a href={patternEstimate.sources.moisture_guidance} target="_blank" rel="noreferrer">Seed-medium moisture guidance <ExternalLink size={12} /></a>}</div></Panel>}
    </div>}

    {mode === 'germination' && <Panel title="Published reference windows" note="Published day ranges are references only. They do not replace a saved estimate.">
      {references.error && <ErrorBox message={references.error} />}
      {references.data?.items.length ? <div className="table-wrap"><table><thead><tr><th>Crop</th><th>Reference germination period</th><th>Preferred seed-medium temperature</th><th>Sources</th></tr></thead><tbody>{references.data.items.map(item => <tr key={item.crop_name}><td>{item.crop_name}</td><td>{item.duration_min_days}-{item.duration_max_days} days</td><td>{item.preferred_soil_temperature_celsius[0]}-{item.preferred_soil_temperature_celsius[1]} C</td><td><a href={item.germination_days_source} target="_blank" rel="noreferrer">Days</a> - <a href={item.temperature_source} target="_blank" rel="noreferrer">Temperature</a></td></tr>)}</tbody></table></div> : references.loading ? <Loading /> : <Empty title="No published reference windows" detail="The crop-reference service did not return reference data." />}
    </Panel>}

    <Panel className="estimation-history-panel" title="Estimation History" note="Saved Random Forest and nursery-pattern estimates. Date filters apply to saved history only; new estimates use the current eligible sensor window.">
      <div className="estimation-history-filter">
        <div className="estimation-filter-heading"><CalendarDays size={17} aria-hidden="true" /><div><strong>Filter saved estimates</strong><small>Choose an optional start and end date/time.</small></div></div>
        <DateTimeRangeFields values={rangeValues} onChange={changeRange} />
        {rangeError && <p className="range-validation" role="alert">{rangeError}</p>}
        <div className="estimation-filter-actions"><button className="button button-primary" onClick={applyFilter}>Apply filter</button><button className="button button-secondary" onClick={resetFilter}>Reset filter</button></div>
      </div>
      {patternHistory.error && <ErrorBox message={patternHistory.error} />}{predictions.error && <ErrorBox message={predictions.error} />}
      {predictions.loading && !predictions.data && patternHistory.loading && !patternHistory.data ? <Loading /> : <>
        {filteredPredictions.length > 0 && <><h3>Random Forest predictions</h3><div className="table-wrap"><table><thead><tr><th>Batch ID</th><th>Crop</th><th>Estimation date</th><th>Estimated days</th><th>Modelled germination date</th><th>Prediction status</th><th>Action</th></tr></thead><tbody>{filteredPredictions.slice(0, visibleCount).map(item => { const key = `model-${item.batch_id}-${item.prediction_created_at}`; const expanded = expandedKey === key; return <Fragment key={key}><tr><td>{item.batch_id ?? item.seed_id ?? 'Unavailable'}</td><td>{item.crop_name || 'Unavailable'}<small>{item.seed_id}</small></td><td>{dateLabel(item.prediction_created_at)}</td><td>{estimatedDuration(item) || 'Not estimated'}</td><td>{dateCaption(item)}: {item.estimated_germination_date}</td><td><Badge tone={timingStatus(item) === 'window_passed' ? 'amber' : 'green'}>{timingLabel(item)}</Badge></td><td><button className="text-button estimation-detail-button" aria-expanded={expanded} onClick={() => setExpandedKey(expanded ? '' : key)}>{expanded ? 'Hide details' : 'View details'}</button></td></tr>{expanded && <tr className="estimation-detail-row"><td colSpan={7}><div><strong>Estimate details</strong><span>Elapsed since planting: {elapsedDays(item) == null ? 'Not available' : formatDays(elapsedDays(item) as number)}</span><span>Recorded germination: {observedGerminationLabel(item)}</span><span>Classifier output by observation date: {item.predicted_germination_status || 'Not available'}{item.probability_germinated_by_observation_date == null ? '' : ` (${(item.probability_germinated_by_observation_date * 100).toFixed(1)}% probability)`}</span>{classifierConflictsWithObservation(item) && <span>Classifier output conflicts with the recorded germination count; recorded observation is current.</span>}{(item.range_warnings || []).map((warning, index) => <span key={`warning-${index}`}>Input warning: {warning}</span>)}{item.germination_estimate_warning && <span>Count estimate note: {item.germination_estimate_warning}</span>}<span>Expected germinated count: {expectedCountLabel(item)}</span><span>Estimated germination percentage: {item.estimated_germination_percentage == null ? 'Planted seed total required' : `${item.estimated_germination_percentage.toFixed(1)}% expected`}</span><span>Actual germination: {item.actual_germinated_count == null ? 'Not recorded' : `${item.actual_germinated_count} seeds`}</span><span>Sensor reading: {dateLabel(item.sensor_observed_at)}</span>{passedExplanation(item) && <p>{passedExplanation(item)}</p>}</div></td></tr>}</Fragment> })}</tbody></table></div></>}
        {filteredPatterns.length > 0 && <><h3>Nursery-pattern estimates</h3><div className="table-wrap"><table><thead><tr><th>Batch ID</th><th>Crop</th><th>Estimation date</th><th>Estimated days</th><th>Germination window</th><th>Timing basis</th><th>Action</th></tr></thead><tbody>{filteredPatterns.slice(0, visibleCount).map(item => { const key = `pattern-${item.estimate_id ?? item.created_at}`; const expanded = expandedKey === key; return <Fragment key={key}><tr><td>{item.sources.batch_id ?? item.sources.seed_id ?? 'Unavailable'}</td><td>{item.crop_name}<small>{item.variety}</small></td><td>{dateLabel(item.created_at)}</td><td>{item.sources.predicted_days == null ? `${item.duration_min_days}-${item.duration_max_days} days` : formatDays(item.sources.predicted_days)}</td><td>{item.estimated_date_start} to {item.estimated_date_end}</td><td>{item.sources.germination_days_basis || 'Crop profile'}</td><td><button className="text-button estimation-detail-button" aria-expanded={expanded} onClick={() => setExpandedKey(expanded ? '' : key)}>{expanded ? 'Hide details' : 'View details'}</button></td></tr>{expanded && <tr className="estimation-detail-row"><td colSpan={7}><div><strong>Timing estimate details</strong><span>This nursery-pattern estimate predicts timing only. Run the Random Forest estimate for expected count and percentage.</span><span>Suitability: {item.suitability_category} ({item.suitability_score}/100)</span><span>Sensor snapshot: <EnvironmentalValue condition={temperatureCondition(item.temperature_celsius, true, settings.data)}>{item.temperature_celsius.toFixed(1)} {'\u00b0C'}</EnvironmentalValue>, <EnvironmentalValue condition={humidityCondition(item.humidity_percent, true, settings.data)}>{item.humidity_percent.toFixed(1)}% humidity</EnvironmentalValue>, soil <SoilStateBadge state={item.soil_state} /></span><span>Matched batches: {item.sources.pattern_matched_count ?? 0}</span>{item.sources.profile_source_note && <p>{item.sources.profile_source_note}</p>}{item.recommendations.length > 0 && <ul>{item.recommendations.map((recommendation, index) => <li key={`${key}-${index}`}>{recommendation}</li>)}</ul>}</div></td></tr>}</Fragment> })}</tbody></table></div></>}
        {!filteredPredictions.length && !filteredPatterns.length && <Empty title="No estimates in this date range" detail={historyRange.start != null || historyRange.end != null ? 'Adjust the dates or reset the filter to see saved estimates.' : 'A saved Random Forest or nursery-pattern estimate will appear here.'} />}
        {(filteredPredictions.length > visibleCount || filteredPatterns.length > visibleCount) && <button className="button button-secondary estimation-load-more" onClick={() => setVisibleCount(count => count + 10)}>Load 10 more estimates</button>}
      </>}
    </Panel>
  </div>
}
