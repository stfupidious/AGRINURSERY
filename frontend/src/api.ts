
import type {
  Alert,
  Batch,
  BuzzerMode,
  CalibrationCondition,
  Crop,
  CropConditions,
  DeviceBuzzerMode,
  DeviceStatus,
  Growth,
  GerminationPrediction,
  Latest,
  ModelStatus,
  Prediction,
  Reading,
  SettingsData,
  SoilCalibration,
  PredictionReadiness,
  PlantRequirements,
  GerminationEstimate,
  AnalyticsSummary,
  GerminationReference,
  RegisteredSeed,
} from './types'

// Use an explicit deployment override when provided; otherwise use the same
// laptop hostname the browser used to reach Vite. This keeps phone access
// working when the hotspot assigns a different private IP address.
const configuredApiBase = import.meta.env.VITE_API_BASE_URL?.trim()
const browserApiBase = typeof window === 'undefined'
  ? 'http://127.0.0.1:8000'
  : `${window.location.protocol}//${window.location.hostname}:8000`
export const API_BASE = (configuredApiBase || browserApiBase).replace(/\/+$/, '').replace(/\/api$/i, '')

async function request<T>(
  path: string,
  init?: RequestInit
): Promise<T> {
  let response: Response

  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...init,
      cache: init?.cache ?? 'no-store',
      headers: {
        'Content-Type': 'application/json',
        ...(init?.headers || {}),
      },
    })
  } catch {
    throw new Error('The system is temporarily unavailable. Please try again.')
  }

  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: unknown } | null
    if ((response.status === 409 || response.status === 422) && typeof body?.detail === 'string') {
      throw new Error(body.detail)
    }
    const message = response.status === 404
      ? 'The requested information could not be found.'
      : response.status === 409
        ? 'This change could not be completed with the current information.'
        : response.status === 422
          ? 'Please review the information and try again.'
          : response.status === 503 || response.status >= 500
            ? 'The system is temporarily unavailable. Please try again.'
            : 'The request could not be completed. Please try again.'
    throw new Error(message)
  }

  return response.json() as Promise<T>
}

async function cropRequest<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...init,
      cache: init?.cache ?? 'no-store',
      headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
    })
  } catch {
    throw new Error('The crop catalogue is temporarily unavailable. Please try again.')
  }
  if (!response.ok) {
    if (response.status === 409) {
      const body = await response.json().catch(() => null) as { detail?: unknown } | null
      throw new Error(typeof body?.detail === 'string' ? body.detail : 'This crop is linked to saved nursery records and cannot be changed.')
    }
    if (response.status === 404) throw new Error('This crop could not be found. Refresh the catalogue and try again.')
    if (response.status === 422) throw new Error('Check the crop name and variety list, then try again.')
    throw new Error('The crop catalogue is temporarily unavailable. Please try again.')
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

export const api = {
  health: () =>
    request<{ status: 'ok' | 'unavailable'; service: string; database: 'ok' | 'unavailable' }>('/api/health'),

  overview: () =>
    request<{
      counts: {
        crops: number
        active_batches: number
        active_alerts: number
      }
      device: DeviceStatus
      latest: Latest
      growth: Growth[]
      predictions: Prediction[]
      alerts: Alert[]
      ai: ModelStatus
    }>('/api/overview'),

  analytics: (days = 7) =>
    request<AnalyticsSummary>(`/api/analytics/summary?days=${days}`),

  latest: () => request<Latest>('/api/telemetry/latest'),

  history: (limit = 500) =>
    request<{ count: number; items: Reading[] }>(
      `/api/telemetry/history?limit=${limit}`
    ),

  pechayPrediction: () =>
    request<{ available: boolean; prediction: GerminationPrediction | null }>(
      '/api/pechay/germination/latest'
    ),

  pechayHistory: (limit = 500) =>
    request<{ count: number; items: GerminationPrediction[] }>(
      `/api/pechay/germination/history?limit=${limit}`
    ),

  plants: () => request<{ items: Crop[] }>('/api/plants'),

  cropConditions: () => cropRequest<CropConditions>('/api/crops/recent-conditions'),

  updateCrop: (cropId: number, crop: { crop_name: string; supported_varieties: string[]; germination_requirements: PlantRequirements }) =>
    cropRequest<Crop>(`/api/crops/${cropId}`, { method: 'PUT', body: JSON.stringify(crop) }),

  deleteCrop: (cropId: number) =>
    cropRequest<void>(`/api/crops/${cropId}`, { method: 'DELETE' }),

  germinationReferences: () =>
    request<{ note: string; items: GerminationReference[] }>('/api/plants/germination-references'),

  plantAssessment: (plantId: number) =>
    request<{ plant: { plant_name: string }; requirements_configured: boolean; assessment: GerminationPrediction }>(
      `/api/plants/${plantId}/environmental-assessment`
    ),

  plantEstimate: (plantId: number) =>
    request<{ plant: { plant_name: string }; germination_estimate: NonNullable<GerminationPrediction['germination_estimate']>; assessment: GerminationPrediction }>(
      `/api/plants/${plantId}/germination-estimate`
    ),

  createGerminationEstimate: (plantId: number, variety: string, batchId?: number) =>
    request<{ plant: { plant_name: string }; estimate: GerminationEstimate }>(
      `/api/plants/${plantId}/germination-estimates`,
      { method: 'POST', body: JSON.stringify({ variety, batch_id: batchId }) }
    ),

  germinationEstimateHistory: (plantId: number, limit = 25) =>
    request<{ plant: { plant_name: string }; count: number; items: GerminationEstimate[] }>(
      `/api/plants/${plantId}/germination-estimates?limit=${limit}`
    ),

  plantHistory: (plantId: number, limit = 500) =>
    request<{ plant: { plant_name: string }; count: number; items: GerminationPrediction[] }>(
      `/api/plants/${plantId}/prediction-history?limit=${limit}`
    ),

  savePlantRequirements: (plantId: number, requirements: PlantRequirements) =>
    request<{ plant_name: string; requirements_configured: boolean; requirements: PlantRequirements | null; source_note: string | null; updated_at: string | null }>(
      `/api/plants/${plantId}/requirements`,
      { method: 'PUT', body: JSON.stringify(requirements) }
    ),

  device: () => request<DeviceStatus>('/api/device/status'),

  buzzerMode: () => request<DeviceBuzzerMode>('/api/device/buzzer-mode'),

  setBuzzerMode: (buzzer_mode: BuzzerMode) =>
    request<DeviceBuzzerMode & { saved: boolean }>('/api/device/buzzer-mode', {
      method: 'PUT',
      body: JSON.stringify({ buzzer_mode }),
    }),

  soilCalibration: () => request<SoilCalibration>('/api/soil-calibration'),

  captureCalibration: (condition: CalibrationCondition, operator_confirmed_in_medium: boolean) =>
    request<SoilCalibration>('/api/soil-calibration/capture', {
      method: 'POST',
      body: JSON.stringify({ condition, operator_confirmed_in_medium }),
    }),

  saveCalibration: () =>
    request<{ saved: boolean; soil_calibration_status: string; errors: string[]; warnings: string[]; calibration: SoilCalibration & { validation?: { errors: string[]; warnings: string[] } } }>('/api/soil-calibration/save', { method: 'POST' }),

  resetCalibration: () =>
    request<SoilCalibration>('/api/soil-calibration/reset', { method: 'POST' }),

  crops: () => request<{ items: Crop[] }>('/api/crops'),

  createCrop: (data: { crop_name: string; supported_varieties: string[]; germination_requirements: PlantRequirements }) =>
    cropRequest<Crop>('/api/crops', {
      method: 'POST',
      body: JSON.stringify({ ...data, description: '' }),
    }),

  batches: () => request<{ items: Batch[] }>('/api/batches'),

  registeredSeeds: () => request<{ items: RegisteredSeed[] }>('/api/seeds'),

  registerSeed: (data: { seed_id: string; crop_id: number; seed_variety: string }) =>
    request<RegisteredSeed>('/api/seeds', { method: 'POST', body: JSON.stringify(data) }),

  createBatch: (data: Partial<Batch>) =>
    request<Batch>('/api/batches', {
      method: 'POST',
      body: JSON.stringify(data),
    }),

  updateBatch: (id: number, data: Partial<Batch>) =>
    request<Batch>(`/api/batches/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    }),

  growth: (limit = 30) =>
    request<{ items: Growth[] }>(
      `/api/growth-records?limit=${limit}`
    ),

  batchGrowth: (id: number) =>
    request<{ items: Growth[] }>(`/api/batches/${id}/growth`),

  trayReadingsRecent: (id: number) =>
    request<{ batch_id: number; date: string; available: boolean; temperature: number | null; humidity: number | null; observed_at: string | null; message: string }>(
      `/api/batches/${id}/tray-readings/recent`
    ),

  createGrowth: (id: number, data: Record<string, unknown>) =>
    request<Growth>(`/api/batches/${id}/growth`, {
      method: 'POST',
      body: JSON.stringify(data),
    }),

  predictBatchGermination: (data: {
    seed_type: 'Tomato' | 'Lettuce' | 'Eggplant' | 'Pechay'; variety: string; planting_date: string
    temperature: number; air_humidity: number; soil_moisture: number; tray?: string; monitoring_area?: string
  }) => request<Record<string, unknown>>('/api/ai/dual-rf/predict-batch-germination', { method: 'POST', body: JSON.stringify(data) }),

  predictCropType: (data: {
    days_to_germinate: number; days_since_planting: number; temperature: number
    air_humidity: number; soil_moisture: number; data_status: string; tray?: string; monitoring_area?: string
  }) => request<Record<string, unknown>>('/api/ai/dual-rf/predict-crop-type', { method: 'POST', body: JSON.stringify(data) }),

  recordGerminationOutcome: (batchId: number, data: { actual_first_germination_date: string; source_note: string; confirmed_first_germination: boolean; correction_reason: string }) =>
    request<Record<string, unknown>>(`/api/batches/${batchId}/germination-outcome`, { method: 'PUT', body: JSON.stringify(data) }),

  germinationOutcome: (batchId: number) => request<{ batch_id: number; outcome: Record<string, string> | null }>(`/api/batches/${batchId}/germination-outcome`),

  germinationOutcomeAudit: (batchId: number) => request<{ batch_id: number; items: Array<Record<string, string | null>> }>(`/api/batches/${batchId}/germination-outcome/audit`),

  alerts: () => request<{ items: Alert[] }>('/api/alerts'),

  acknowledge: (id: number) =>
    request<Alert>(`/api/alerts/${id}/acknowledge`, {
      method: 'POST',
    }),

  model: () => request<ModelStatus>('/api/ai/status'),

  predictions: (limit = 20) =>
    request<{ items: Prediction[] }>(`/api/ai/predictions?limit=${limit}`),

  predict: (batch_id: number) =>
    request<Prediction>('/api/ai/predict-germination', {
      method: 'POST',
      body: JSON.stringify({ batch_id }),
    }),

  predictionReadiness: (batch_id: number) =>
    request<PredictionReadiness>(`/api/ai/prediction-readiness?batch_id=${batch_id}`),

  settings: () => request<SettingsData>('/api/settings'),

  saveSettings: (values: Record<string, string | number>) =>
    request<{
      saved: string[]
      settings: Record<string, string>
    }>('/api/settings', {
      method: 'PUT',
      body: JSON.stringify({ values }),
    }),

  setBuzzerEnabled: (enabled: boolean) =>
    request<{ saved: string[]; settings: Record<string, string> }>(
      '/api/settings',
      {
        method: 'PUT',
        body: JSON.stringify({ values: { buzzer_enabled: String(enabled) } }),
      }
    ),
}

export async function downloadResearchCsv() {
  const response = await fetch(
    `${API_BASE}/api/research/export.csv`
  )

  if (!response.ok) {
    throw new Error(`CSV export failed (${response.status})`)
  }

  const blob = await response.blob()
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')

  link.href = url
  link.download = 'agrinursery-observations.csv'
  link.click()

  URL.revokeObjectURL(url)
}
