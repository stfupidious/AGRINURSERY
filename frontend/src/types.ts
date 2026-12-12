export type Reading = { temperature: number | null; humidity: number | null; soil_raw?: number | null; soil_moisture_percent?: number | null; soil_moisture: number | null; soil_state?: 'dry' | 'moderate' | 'normal' | 'moderately_moist' | 'wet' | 'unknown' | string; soil_reading_available?: boolean; soil_sensor_status?: 'valid' | 'sensor_unavailable' | 'invalid' | 'unknown' | string; soil_calibration_status?: SoilCalibrationStatus; soil_calibration_version?: number | null; buzzer_on?: boolean | null; observed_at: string; received_at: string; monitoring_area?: string; is_live?: boolean; freshness?: 'live' | 'stale' | 'historical' }
export type SoilCalibrationState = 'calibrated' | 'calibration_required'
export type SoilMoistureStatus = 'calibrated' | 'calibration_required' | 'calibration_mismatch' | 'sensor_unavailable' | 'reading_unavailable'
export type Latest = { available: boolean; status: 'missing' | 'stale' | 'live'; is_live: boolean; device_online?: boolean; sensor_valid?: boolean; calibration_required?: boolean; soil_reading_calibration_mismatch?: boolean; soil_calibration_state?: SoilCalibrationState; soil_calibration_method?: 'two_point' | 'official_adc_normalized' | 'fixed_reference_interpolation' | null; soil_calibration_version?: number; soil_calibration_reason?: string | null; soil_calibration_note?: string | null; soil_moisture_status?: SoilMoistureStatus; reading: Reading | null; message: string }
export type DeviceStatus = { online: boolean; last_communication: string | null; monitoring_area?: string }
export type BuzzerMode = 'auto' | 'force_off'
export type DeviceBuzzerMode = { buzzer_mode: BuzzerMode; updated_at: string | null }
export type TemperatureRequirements = { minimum_celsius?: number; maximum_celsius?: number; preferred_minimum_celsius?: number; preferred_maximum_celsius?: number }
export type HumidityRequirements = { minimum_percent: number; maximum_percent: number; required: boolean }
export type SoilMoistureRequirements = { preferred_condition: 'WET' | 'MODERATE' | 'MODERATELY MOIST' | 'DRY' | 'ANY' }
export type PlantRequirements = { temperature?: TemperatureRequirements; humidity?: HumidityRequirements; soil_moisture?: SoilMoistureRequirements; germination_days_min?: number; germination_days_max?: number; additional_requirements?: string[]; source_note?: string }
export type Crop = { crop_id: number; crop_name: string; description: string; supported_varieties: string[]; germination_requirements?: PlantRequirements | null; requirements_configured?: boolean; requirements_source?: string | null; requirements_updated_at?: string | null }
export type CropConditionMetric = { average: number | null; average_sample_count: number; latest_value: number | null; latest_timestamp: string | null; status: 'current' | 'stale' | 'invalid' | 'unavailable'; invalid_count: number; calibration_unverified_count: number }
export type CropConditions = { window_seconds: number; coverage_seconds: number; coverage_start: string | null; coverage_end: string | null; reading_count: number; latest_reading_at: string | null; status: 'current' | 'stale' | 'missing'; temperature: CropConditionMetric; humidity: CropConditionMetric; soil_moisture: CropConditionMetric }
export type Batch = { batch_id: number; seed_id: string; crop_id: number; crop_name: string; seed_variety: string; planting_date: string; monitoring_area: string; tray_identifier: string; seeds_planted?: number | null; seeds_germinated?: number | null; seeds_remaining_unrecorded?: number | null; germination_percent?: number | null; status: string; notes: string; days_since_planting?: number; data_source?: string; dataset_mode?: string }
export type RegisteredSeed = { seed_id: string; crop_id: number; crop_name?: string; seed_variety: string; registration_source: string; created_at: string; physical_batch_count?: number }
export type Growth = { seed_id?: string; crop_name?: string; observation_date: string; measured_height: number | null; actual_germination_date: string | null; notes: string; temperature: number | null; air_humidity: number | null; soil_moisture: number | null; soil_state?: string | null; soil_raw?: number | null; measurement_scope?: string; source_note: string }
export type Alert = { alert_id: number; alert_type: string; severity: string; message: string; created_at: string; status: string }
export type Prediction = { prediction_label?: string; batch_id?: number; seed_id?: string; crop_name?: string; predicted_remaining_days: number | null; predicted_total_days_to_germinate?: number | null; days_since_planting?: number | null; timing_status?: 'upcoming' | 'due_today' | 'window_passed' | 'unknown'; predicted_germination_status?: string | null; probability_germinated_by_observation_date?: number | null; range_warnings?: string[]; predicted_germination_count?: number | null; estimated_germination_percentage?: number | null; predicted_germination_count_available?: boolean; estimated_germination_percentage_available?: boolean; germination_estimate_basis?: string | null; germination_estimate_warning?: string | null; seeds_planted?: number | null; actual_germinated_count?: number | null; actual_germination_percentage?: number | null; estimated_germination_date: string; prediction_created_at: string; model_version?: string | null; sensor_reading_id?: number | null; sensor_observed_at?: string | null; sensor_monitoring_area?: string | null; input_features?: Record<string, string | number | boolean | null>; notice?: string; production_eligible?: boolean; real_world_validated?: boolean }
export type ModelStatus = { available: boolean; status: string; message: string; algorithm?: string; model_version?: string | null; timing_model_version?: string | null; count_model_version?: string | null; supported_crops?: string[]; prediction_target?: string | null; predicted_germination_count_available?: boolean; estimated_germination_percentage_available?: boolean }
export type SettingsData = { nursery_name: string; monitoring_area: string; device_batch_id?: string; buzzer_enabled: boolean; temperature_warning_min: number; temperature_warning_max: number; temperature_critical_min: number; temperature_critical_max: number; humidity_warning_min: number; humidity_warning_max: number; humidity_high_threshold: number; soil_moisture_warning_min: number; soil_moisture_warning_max: number; soil_moisture_critical_min: number; soil_moisture_critical_max: number; soil_moisture_reason?: string | null; soil_moisture_available?: boolean; soil_calibration_state?: SoilCalibrationState; soil_calibration_method?: 'two_point' | 'official_adc_normalized' | 'fixed_reference_interpolation' | null; soil_calibration_note?: string | null; soil_calibration_version?: number; soil_calibration_status: SoilCalibrationStatus; soil_calibration_updated_at: string | null }
export type SoilCalibrationStatus = 'not_configured' | 'capturing' | 'needs_review' | 'verified' | string
export type AnalyticsSummary = {
  period: { days: number }
  measurement_count: number
  environment: { temperature_celsius: { sample_count: number; average: number | null; minimum: number | null; maximum: number | null }; humidity_percent: { sample_count: number; average: number | null; minimum: number | null; maximum: number | null } }
  soil_distribution: { categories: Record<string, { count: number; percent: number | null }>; method: string }
  crops: Array<{ crop_name: string; batches_total: number; batches_active: number; growth_observations: number; observed_germinations: number }>
  germination_predictions: { batch_model_count: number; batch_model_average_remaining_days: number | null; reference_estimate_count: number; reference_estimates_by_crop: Record<string, { estimate_count: number; categories: Record<string, number>; average_suitability_score: number }>; note: string }
  device_availability: { current_status: 'online' | 'offline'; last_communication: string | null; note: string }
  alerts: Array<{ alert_type: string; severity: string; message: string; created_at: string; status: string }>
}
export type CalibrationCondition = 'dry' | 'normal' | 'wet'
export type SoilCalibrationReference = { value: number | null; min: number | null; max: number | null; percent?: number }
export type SoilCalibration = { monitoring_area: string; capture_window_seconds: number; required_samples_per_condition: number; soil_calibration_status: SoilCalibrationStatus; soil_calibration_state: SoilCalibrationState; soil_calibration_method?: 'two_point' | 'official_adc_normalized' | 'fixed_reference_interpolation' | null; soil_calibration_reason: string | null; soil_calibration_note?: string | null; soil_moisture_reason?: string | null; soil_moisture_available: boolean; soil_calibration_version: number; soil_calibration_references: Record<'dry' | 'moderate' | 'wet', SoilCalibrationReference>; soil_classification_thresholds: { dry_max_moisture_percent: number; normal_max_moisture_percent: number }; soil_calibration_updated_at: string | null; latest_observed_at: string | null; latest_is_recent: boolean; sample_counts: Record<CalibrationCondition, number>; warnings: string[] }
export type PredictionReadiness = { ready: boolean; environment_ready: boolean; readiness_status?: string; message: string; missing_requirements?: string[]; requirements?: Array<{ key: string; label: string; ready: boolean; message: string }>; sensor_reading?: { reading_id?: number | null; observed_at?: string | null; temperature?: number | null; humidity?: number | null; temperature_five_minute_average?: number | null; humidity_five_minute_average?: number | null; temperature_sample_count?: number; humidity_sample_count?: number; soil_raw?: number | null; soil_state?: string | null; five_minute_window_sample_count?: number }; model?: ModelStatus }

export type GerminationAssessment = { status: string; category: string; explanation: string; condition?: string }
export type GerminationPrediction = { plant_name?: string; observed_at: string | null; temperature: number | null; humidity: number | null; soil_state: string; suitability_category: 'FAVORABLE' | 'MODERATE' | 'UNFAVORABLE' | 'INSUFFICIENT DATA'; explanation?: string; assessment_basis?: string; environment_status?: 'live' | 'offline' | 'waiting_for_sensor' | 'area_mismatch'; environment_message?: string; temperature_assessment: GerminationAssessment; humidity_assessment: GerminationAssessment; soil_moisture_assessment: GerminationAssessment; recommendations: string[]; requirements_configured?: boolean; requirements?: PlantRequirements; requirements_source?: string | null; additional_requirements?: string[]; historical_sample_count: number; prediction_created_at: string; germination_estimate?: { status: string; category: string; prediction_timestamp: string; meaning: string } }

export type GerminationEstimate = {
  estimate_id?: number
  crop_name: string
  variety: string
  temperature_celsius: number
  humidity_percent: number
  evaluation_temperature_celsius: number
  evaluation_humidity_percent: number
  soil_state: 'wet' | 'moderately_moist' | 'dry'
  recent_sample_count: number
  duration_min_days: number
  duration_max_days: number
  estimated_date_start: string
  estimated_date_end: string
  suitability_score: number
  suitability_category: 'FAVORABLE' | 'MODERATE' | 'LIMITED' | 'INSUFFICIENT DATA'
  temperature_assessment: { status: string; explanation: string; score_points: number; score_maximum?: number }
  humidity_assessment: { status?: string; explanation: string; score_points?: number; score_maximum?: number }
  soil_assessment: { status: string; explanation: string; score_points: number; score_maximum?: number }
  limitations: string[]
  recommendations: string[]
  sources: {
    germination_days?: string
    temperature_range?: string
    broader_temperature_limits?: string
    moisture_guidance?: string
    assessment_basis?: string
    germination_days_basis?: string
    predicted_days?: number | null
    pattern_sample_count?: number
    pattern_matched_count?: number
    pattern_variety_basis?: string
    pattern_environment_basis?: string
    temperature_sample_count?: number
    humidity_sample_count?: number
    calibrated_soil_percent_basis?: string
    soil_calibration_note?: string | null
    profile_source_note?: string
    batch_id?: number | null
    seed_id?: string | null
    monitoring_area?: string | null
    date_basis?: string
  }
  created_at: string
  progress: { message: string }
}
export type GerminationReference = {
  crop_name: string
  duration_min_days: number
  duration_max_days: number
  preferred_soil_temperature_celsius: [number, number]
  broader_soil_temperature_celsius: [number, number]
  temperature_source: string
  germination_days_source: string
  delay_guidance: string
}
