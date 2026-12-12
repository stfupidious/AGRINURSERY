import type { Reading, SettingsData } from './types'

export type EnvironmentTone =
  | 'cold' | 'critical-cold' | 'normal' | 'warm' | 'hot'
  | 'very-dry' | 'dry' | 'moderate' | 'optimal' | 'wet' | 'very-wet'
  | 'air-dry' | 'humid' | 'very-humid' | 'unavailable'

export type SensorCondition = {
  tone: EnvironmentTone
  label: string
  color: string
  indicator: number | null
  available: boolean
}

export type EnvironmentalStatus = {
  temperature: SensorCondition
  humidity: SensorCondition
  soil: SensorCondition
  overall: { tone: EnvironmentTone; label: string; detail: string }
  plant: { tone: EnvironmentTone; label: string }
  isLive: boolean
}

const colors: Record<EnvironmentTone, string> = {
  cold: 'var(--status-water)',
  'critical-cold': 'var(--status-water)',
  normal: 'var(--status-normal)',
  warm: 'var(--status-soil-dry)',
  hot: 'var(--status-hot)',
  'very-dry': 'var(--status-soil-dry)',
  dry: 'var(--status-soil-dry)',
  moderate: 'var(--status-normal)',
  optimal: 'var(--status-normal)',
  wet: 'var(--status-water)',
  'very-wet': 'var(--status-water)',
  'air-dry': 'var(--status-soil-dry)',
  humid: 'var(--status-water)',
  'very-humid': 'var(--status-water)',
  unavailable: 'var(--status-neutral)',
}

const clamp = (value: number, low: number, high: number) => Math.max(low, Math.min(high, value))
const condition = (tone: EnvironmentTone, label: string, indicator: number | null): SensorCondition => ({
  tone, label, color: colors[tone], indicator, available: indicator !== null,
})
const missing = (label = 'Unavailable') => condition('unavailable', label, null)

export function soilStateLabel(state: string | null | undefined): string {
  const normalized = state?.trim().toLowerCase().replaceAll(' ', '_')
  if (normalized === 'dry') return 'DRY'
  if (normalized === 'moderate' || normalized === 'moderately_moist' || normalized === 'normal') return 'MODERATELY MOIST'
  if (normalized === 'wet') return 'WET'
  return 'UNKNOWN'
}

export function soilStateTone(state: string | null | undefined): EnvironmentTone {
  const normalized = state?.trim().toLowerCase().replaceAll(' ', '_')
  if (normalized === 'dry') return 'dry'
  if (normalized === 'moderate' || normalized === 'moderately_moist' || normalized === 'normal') return 'moderate'
  if (normalized === 'wet') return 'wet'
  return 'unavailable'
}

function finiteSetting(value: number | undefined, fallback: number) {
  return typeof value === 'number' && Number.isFinite(value) ? value : fallback
}

export function temperatureCondition(value: number | null | undefined, live: boolean, settings: SettingsData | null): SensorCondition {
  if (!live || value == null || !Number.isFinite(value)) return missing()
  const warningLow = finiteSetting(settings?.temperature_warning_min, 18)
  const warningHigh = finiteSetting(settings?.temperature_warning_max, 35)
  const criticalLow = finiteSetting(settings?.temperature_critical_min, 12)
  const criticalHigh = finiteSetting(settings?.temperature_critical_max, 40)
  const tone: EnvironmentTone = value <= criticalLow ? 'critical-cold' : value < warningLow ? 'cold' : value <= warningHigh ? 'normal' : value <= criticalHigh ? 'warm' : 'hot'
  const label = tone === 'critical-cold' ? 'Critical cold' : tone === 'cold' ? 'Cold' : tone === 'normal' ? 'Normal' : tone === 'warm' ? 'Warm' : 'Hot'
  return condition(tone, label, clamp(((value + 10) / 60) * 100, 0, 100))
}

export function humidityCondition(value: number | null | undefined, live: boolean, settings: SettingsData | null): SensorCondition {
  if (!live || value == null || !Number.isFinite(value)) return missing()
  const low = finiteSetting(settings?.humidity_warning_min, 40)
  const high = finiteSetting(settings?.humidity_warning_max, 90)
  const midpoint = (low + high) / 2
  const tone: EnvironmentTone = value < low ? 'air-dry' : value <= midpoint ? 'normal' : value <= high ? 'humid' : 'very-humid'
  const label = tone === 'air-dry' ? 'Dry air' : tone === 'normal' ? 'Normal' : tone === 'humid' ? 'Humid' : 'Very humid'
  return condition(tone, label, clamp(value, 0, 100))
}

export function soilCondition(_value: number | null | undefined, state: string | null | undefined, live: boolean): SensorCondition {
  if (!live) return missing()
  const label = soilStateLabel(state)
  if (label === 'DRY') return condition('dry', label, null)
  if (label === 'MODERATELY MOIST') return condition('moderate', label, null)
  if (label === 'WET') return condition('wet', label, null)
  return missing(label)
}

export function environmentalStatus(
  reading: Reading | null,
  live: boolean,
  settings: SettingsData | null,
  deviceOnline: boolean,
  latestStatus?: 'missing' | 'stale' | 'live',
): EnvironmentalStatus {
  const temperature = temperatureCondition(reading?.temperature, live, settings)
  const humidity = humidityCondition(reading?.humidity, live, settings)
  const soil = soilCondition(reading?.soil_moisture_percent, reading?.soil_state, live)

  if (!live) {
    const label = latestStatus === 'stale' ? 'Stale sensor reading' : latestStatus === 'missing' ? 'Waiting for sensor data' : deviceOnline ? 'Waiting for a fresh reading' : 'Device offline'
    const detail = latestStatus === 'stale' ? 'Stored values are not presented as current conditions.' : 'Condition assessment appears when a fresh sensor reading arrives.'
    return { temperature, humidity, soil, overall: { tone: 'unavailable', label, detail }, plant: { tone: 'unavailable', label: 'Assessment unavailable' }, isLive: false }
  }

  if (!reading || reading.temperature == null || reading.humidity == null || !['dry', 'moderate', 'moderately_moist', 'normal', 'wet'].includes(reading.soil_state || '')) {
    return { temperature, humidity, soil, overall: { tone: 'unavailable', label: 'Incomplete sensor data', detail: 'One or more required measurements are missing from the latest message.' }, plant: { tone: 'unavailable', label: 'Assessment incomplete' }, isLive: true }
  }

  let overall: EnvironmentalStatus['overall']
  let plant: EnvironmentalStatus['plant']

  if (temperature.tone === 'hot') {
    overall = { tone: 'hot', label: 'Heat stress', detail: 'Temperature is above the configured critical upper limit.' }
    plant = { tone: 'hot', label: 'Heat stress' }
  } else if (temperature.tone === 'critical-cold' || temperature.tone === 'cold') {
    overall = temperature.tone === 'critical-cold'
      ? { tone: 'critical-cold', label: 'Critical cold conditions', detail: 'Temperature is at or below the configured critical low limit.' }
      : { tone: 'cold', label: 'Cold conditions', detail: 'Temperature is below the configured warning range.' }
    plant = { tone: temperature.tone, label: temperature.tone === 'critical-cold' ? 'Critical cold stress' : 'Cold stress' }
  } else if (soil.tone === 'dry') {
    overall = { tone: 'dry', label: 'Dry soil condition', detail: 'The latest sensor reading indicates dry soil.' }
    plant = { tone: 'dry', label: 'Soil is dry' }
  } else if (soil.tone === 'wet') {
    overall = { tone: 'wet', label: 'Wet soil condition', detail: 'The latest sensor reading indicates wet soil; check that the medium drains well.' }
    plant = { tone: 'wet', label: 'Soil is wet' }
  } else if (humidity.tone === 'humid' || humidity.tone === 'very-humid') {
    overall = { tone: humidity.tone, label: humidity.tone === 'very-humid' ? 'Very humid environment' : 'Humid environment', detail: 'Air humidity is elevated relative to the configured display bands.' }
    plant = { tone: humidity.tone, label: 'High humidity' }
  } else {
    overall = { tone: 'normal', label: 'Moderately moist soil', detail: 'The latest sensor reading is within the MODERATELY MOIST range.' }
    plant = { tone: 'normal', label: 'Conditions recorded' }
  }

  return { temperature, humidity, soil, overall, plant, isLive: true }
}
