// TypeScript shapes of the KATHAN API responses (mirrors backend/app/schemas).

export const emptyPosting: Posting = {
  state: '', district: '', station: '', department: '', rank: '', designation: '', reporting_officer: '',
}

export interface Posting {
  state: string
  district: string
  station: string
  department: string
  rank: string
  designation: string
  reporting_officer: string
}

export interface User {
  posting: Posting | null
  posting_status: 'legacy' | 'incomplete' | 'pending' | 'verified' | 'correction' | 'rejected'
  posting_note: string
  is_supervisor: boolean
  id: string
  email: string
  full_name: string
  role: string
  badge_id: string | null
  department: string | null
  is_demo: boolean
  last_login_at: string | null
  created_at: string
  /** False for accounts that still sign in only with an email code. */
  has_password: boolean
}

export interface OtpChallenge {
  challenge_id: string
  purpose: 'signup' | 'login' | 'pw_reset'
  email_masked: string
  expires_at: string
  resend_after_seconds: number
  /** "console" = email is not configured; the code was written to the backend log (development only). */
  delivery: 'email' | 'console'
}

export interface SignupDetails {
  posting: Posting
  investigator_id: string
  full_name: string
  email: string
  password: string
}

export interface TokenResponse {
  access_token: string
  expires_at: string
  user: User
}

export type CaseRole = 'viewer' | 'analyst' | 'editor' | 'owner'

export interface CaseMember {
  id: string
  user_id: string
  full_name: string
  investigator_id: string | null
  /** Only sent to the owner of the case. */
  email: string | null
  role: CaseRole
  added_by_name: string | null
  created_at: string
  updated_at: string
}

export interface CaseStats {
  statements: number
  claims: number
  claims_pending_review: number
  evidence_items: number
  evidence_records: number
  findings: number
  potential_contradictions: number
  findings_pending_review: number
  reports: number
  gaps_active: number
  last_analysis_at: string | null
}

export type CaseStatus = 'active' | 'under_review' | 'solved' | 'archived'
export type HoldType = 'legal' | 'investigation'

export interface CaseSummary {
  id: string
  case_number: string
  title: string
  category: string
  status: CaseStatus
  /** When the status was last changed by an investigator. */
  status_changed_at: string | null
  /** When the case was solved; kept while it is archived. */
  solved_at: string | null
  /** Marked urgent by hand by an investigator; never set automatically. */
  is_urgent: boolean
  /** A hold forbids permanent deletion. */
  hold_type: HoldType | null
  incident_date: string | null
  location: string | null
  timezone: string
  is_synthetic: boolean
  created_at: string
  updated_at: string
  last_accessed_at: string | null
  stats: CaseStats
  /** The signed-in investigator's role in this case. */
  my_role: CaseRole | null
}

export interface DeletionCheck {
  can_delete: boolean
  /** Why not; empty when can_delete. */
  reasons: string[]
  deletable_from: string | null
  retention_days: number
  /** Why the case cannot be deleted as "created by mistake"; empty when it can. */
  mistake_reasons: string[]
  has_password: boolean
}

/** What the final confirmation shows after the password check. Nothing has been deleted yet. */
export interface DeletionVerified {
  verification_token: string
  expires_at: string
  case_number: string
  title: string
  status: CaseStatus
  statements: number
  evidence_items: number
  /** count is null for views built from the other records. */
  affected: { label: string; count: number | null }[]
  warning: string
}

export interface Person {
  id: string
  case_id: string
  name: string
  role: string
  aliases: string[]
  phone_numbers: string[]
  device_ids: string[]
  notes: string
  /** Set when a photograph exists; fetch it from GET /persons/{id}/photo (signed in). */
  photo_updated_at: string | null
  has_photo: boolean
}

export interface CaseLocation {
  id: string
  case_id: string
  name: string
  kind: string
  latitude: number | null
  longitude: number | null
  radius_m: number
  associated_person_id: string | null
  wifi_ssids: string[]
  keywords: string[]
}

export interface CaseDetail extends CaseSummary {
  description: string
  created_by_name: string | null
  status_changed_by_name: string | null
  hold_reason: string | null
  hold_placed_at: string | null
  hold_placed_by_name: string | null
  persons: Person[]
  locations: CaseLocation[]
}

export interface Claim {
  id: string
  case_id: string
  statement_id: string
  claim_code: string
  sequence: number
  speaker: string
  original_sentence: string
  normalized_claim: string
  subject: string
  action: string
  event_type: string
  polarity: 'affirmed' | 'negated'
  location_text: string | null
  location_id: string | null
  counterpart_person_id: string | null
  claim_date: string | null
  time_text: string | null
  time_start: string | null
  time_end: string | null
  time_precision: string
  entities: { type: string; text: string }[]
  char_start: number | null
  char_end: number | null
  is_explicit: boolean
  inferred_fields: string[]
  extraction_method: string
  extraction_confidence: number | null
  review_status: 'pending' | 'accepted' | 'rejected' | 'edited'
  reviewed_at: string | null
  updated_at: string
}

export interface StatementSummary {
  id: string
  case_id: string
  person_id: string | null
  person_name: string | null
  title: string
  source_type: 'text' | 'txt' | 'pdf' | 'audio' | 'video'
  statement_date: string | null
  reference_date: string | null
  language: string | null
  original_filename: string | null
  file_size: number | null
  sha256: string | null
  text_status: string
  text_reviewed: boolean
  transcription_status: string
  transcription_provider: string | null
  extraction_status: string
  extraction_method: string | null
  extracted_at: string | null
  is_synthetic: boolean
  created_at: string
  claim_count: number
  language_source: 'manual' | 'detected' | null
  /** not_applicable | not_needed | needs_language | pending | processing | completed | failed | unavailable */
  translation_status: string
  translation_reviewed: boolean
}

export interface StatementDetail extends StatementSummary {
  text: string
  mime_type: string | null
  transcription_error: string | null
  transcript_segments: { start: number; end: number; text: string }[]
  extraction_error: string | null
  claims: Claim[]
  language_name: string | null
  language_confidence: number | null
  transcribed_at: string | null
  text_reviewed_at: string | null
  text_reviewed_by: string | null
  translation_text: string
  translation_provider: string | null
  translation_error: string | null
  translated_at: string | null
  translation_label: string | null
  translation_outdated: boolean
  translation_reviewed_at: string | null
  translation_reviewed_by: string | null
  processing: boolean
  text_warning: string | null
}

export interface StatementVersion {
  id: string
  kind: 'original' | 'translation'
  version: number
  text: string
  text_sha256: string
  language: string | null
  origin: string
  reviewed: boolean
  source_sha256: string | null
  note: string | null
  created_at: string
  created_by_id: string | null
  created_by: string | null
}

export interface LanguageOption {
  code: string
  name: string
}

export interface IntegrityResult {
  result: 'intact' | 'changed' | 'missing'
  recorded_sha256: string | null
  current_sha256: string | null
  checked_at: string
}

export interface ExtractionResult {
  statement_id: string
  method: string
  method_label: string
  claims_created: number
  warnings: string[]
  claims: Claim[]
}

export interface EvidenceItem {
  id: string
  case_id: string
  case_number: string | null
  evidence_code: string
  version: number
  approval_status: 'pending' | 'approved' | 'rejected'
  is_current: boolean
  category: string
  title: string
  source_description: string
  original_filename: string
  file_type: string
  mime_type: string | null
  file_size: number
  sha256: string
  processing_status: string
  processing_notes: string[]
  record_count: number
  rejected_row_count: number
  earliest_timestamp: string | null
  latest_timestamp: string | null
  period_from: string | null
  period_to: string | null
  is_synthetic: boolean
  created_at: string
  uploaded_by_name: string | null
  text_preview?: string | null
  /** Optional details of a video recording. */
  camera_id: string | null
  camera_location: string | null
  recording_started_at: string | null
}

/** A CCTV event record linked to a video through its video_filename column. */
export interface VideoEvent {
  record_id: string
  evidence_item_id: string
  evidence_code: string
  row_index: number
  timestamp: string | null
  /** Seconds into the video; null when neither offset_seconds nor the recording start is known. */
  offset_seconds: number | null
  event_id: string | null
  camera_id: string | null
  location: string | null
  description: string | null
}

export interface EvidenceRecord {
  id: string
  evidence_item_id: string
  case_id: string
  row_index: number
  record_type: string
  timestamp: string | null
  timestamp_text: string | null
  device_id: string | null
  phone_from: string | null
  phone_to: string | null
  direction: string | null
  duration_seconds: number | null
  latitude: number | null
  longitude: number | null
  accuracy_m: number | null
  location_label: string | null
  event: string | null
  description: string | null
  raw: Record<string, unknown>
  parse_warnings: string[]
}

export interface RecordWithSource extends EvidenceRecord {
  evidence_code: string
  evidence_title: string
  evidence_category: string
  original_filename: string
  is_synthetic: boolean
}

export interface MatchingAttribute {
  attribute: string
  claim_value: string
  evidence_value: string
  result: 'match' | 'mismatch' | 'partial' | 'info' | string
  detail: string
  /** CCTV sighting findings: where in the video the finding can be seen ("Play from …"). */
  video_moment?: VideoMoment
}

export interface VideoMoment {
  evidence_item_id: string
  evidence_code: string
  camera_id: string | null
  play_from_seconds: number
  play_from_at: string
  play_from_label: string
  seen_from_seconds: number
  seen_from_at: string
  seen_from_label: string
  last_seen_seconds: number
  last_seen_at: string
  last_seen_label: string
  claimed: string
  summary: string
}

export type FindingStatus = 'consistent' | 'potential_contradiction' | 'insufficient_evidence' | 'unverifiable'
export type ReviewStatus = 'pending' | 'reviewed' | 'accepted' | 'dismissed' | 'needs_more_evidence'

export interface ReviewAction {
  id: string
  action: string
  note: string | null
  created_at: string
  user_name: string | null
}

export interface Finding {
  id: string
  case_id: string
  run_id: string
  claim_id: string
  finding_code: string
  status: FindingStatus
  rule_id: string
  title: string
  explanation: string
  matching_attributes: MatchingAttribute[]
  time_difference_seconds: number | null
  confidence: 'low' | 'medium' | 'high'
  uncertainty: string
  limitations: string[]
  review_status: ReviewStatus
  review_note: string | null
  created_at: string
  case_number: string
  case_title: string
  case_timezone: string
  claim: Claim
  statement_id: string
  statement_title: string
  statement_text: string
  statement_person: string | null
  evidence: { role: 'primary' | 'supporting' | 'context'; note: string; record: RecordWithSource }[]
  review_actions: ReviewAction[]
}

export interface CorrelationParams {
  exact_tolerance_minutes: number
  approximate_tolerance_minutes: number
  open_window_hours: number
  location_radius_m: number
}

export interface CorrelationRun {
  id: string
  case_id: string
  engine_version: string
  parameters: CorrelationParams
  status: string
  claims_analyzed: number
  records_considered: number
  findings_count: number
  summary: Partial<Record<FindingStatus, number>>
  created_at: string
  finished_at: string | null
  triggered_by_name: string | null
}

export interface AnalysisOverview {
  run: CorrelationRun | null
  findings: Finding[]
}

export interface TimelineEvent {
  id: string
  kind: 'claim' | 'record'
  lane: string
  origin: 'statement_claim' | 'source_record' | 'video_recording'
  start: string
  end: string | null
  precision: string
  time_inferred: boolean
  label: string
  /** Short form of the label, shown beside the event. */
  title: string
  detail: string
  source_label: string
  /** The people it belongs to. Empty for cameras and unregistered devices. */
  person_ids: string[]
  source_ref: Record<string, string | number | null>
  finding_statuses: string[]
  extraction_method: string | null
  is_synthetic: boolean
}

export interface TimelineData {
  case_id: string
  timezone: string
  persons: { id: string; name: string }[]
  events: TimelineEvent[]
  excluded_without_time: { id: string; claim_code: string; label: string; reason: string; person_ids: string[]; statement_id: string }[]
  /** Videos with no recording start time: they cannot be placed on the clock. */
  videos_without_time: { id: string; evidence_code: string; label: string; camera: string | null; reason: string; person_ids: string[] }[]
}

export interface NetworkNode {
  id: string
  type: 'person' | 'statement' | 'claim' | 'evidence' | 'device' | 'phone' | 'location'
  label: string
  sublabel: string | null
  data: Record<string, string>
}

export interface NetworkEdge {
  id: string
  source: string
  target: string
  label: string
  basis: 'recorded' | 'investigator_confirmed' | 'system_derived' | 'ai_suggested'
  basis_detail: string
  /** A finding status, or "context" for a record that is only shown as background. */
  status: string | null
  /** Set on links that come from a finding. */
  data: { finding_id?: string; finding_code?: string; review_status?: ReviewStatus }
}

export interface NetworkData {
  nodes: NetworkNode[]
  edges: NetworkEdge[]
  /** False = no analysis has run, so no claim has been compared with records yet. */
  analysed: boolean
}

export interface Report {
  id: string
  case_id: string
  case_number: string | null
  case_title: string | null
  report_code: string
  file_size: number
  sha256: string
  created_at: string
  generated_by_name: string | null
}

/** One recorded handling event of an evidence file. */
export interface CustodyEvent {
  id: string
  evidence_id: string
  evidence_code: string
  case_id: string
  action: string
  actor_name: string
  investigator_id: string | null
  created_at: string
  result: string
  reason: string | null
  changes: { field: string; before: string | null; after: string | null }[]
  sha256: string | null
}

/** One version of an evidence item. Replacing a file adds a version; earlier ones are kept. */
export interface EvidenceVersion {
  id: string
  version: number
  approval_status: 'pending' | 'approved' | 'rejected'
  is_current: boolean
  original_filename: string
  category: string
  file_size: number
  sha256: string
  uploaded_at: string
  uploaded_by_name: string | null
  replaced_at: string | null
  replaced_by_name: string | null
  replaced_reason: string | null
}

export interface Custody {
  evidence_id: string
  evidence_code: string
  case_id: string
  last_check: CustodyEvent | null
  tracked_from_upload: boolean
  events: CustodyEvent[]
}

export interface AuditEntry {
  id: string
  case_id: string | null
  case_number: string | null
  user_id: string | null
  actor_name: string
  action: string
  entity_type: string | null
  entity_id: string | null
  summary: string
  details: Record<string, unknown>
  created_at: string
}

export interface Dashboard {
  metrics: {
    total_cases: number
    active_cases: number
    cases_awaiting_review: number
    evidence_items: number
    evidence_records: number
    statements_processed: number
    statements_total: number
    claims_extracted: number
    potential_contradictions_pending: number
    findings_pending_review: number
  }
  findings_by_status: Partial<Record<FindingStatus, number>>
  case_status: Record<CaseStatus, number>
  /** Open cases an investigator marked urgent. */
  urgent_cases: number
  evidence_distribution: Record<EvidenceKind, number>
  finding_review: { awaiting: number; reviewed: number; further_investigation: number }
  recent_cases: DashboardCase[]
  /** Active and under-review cases, urgent first. */
  open_cases: DashboardCase[]
  /** The latest key events (not the whole audit log). */
  recent_activity: AuditEntry[]
}

export type EvidenceKind = 'gps' | 'cctv' | 'wifi' | 'call' | 'device' | 'document' | 'audio_video' | 'other'

export type DashboardCase = Pick<
  CaseSummary,
  'id' | 'case_number' | 'title' | 'status' | 'is_urgent' | 'solved_at' | 'category' | 'is_synthetic' | 'last_accessed_at' | 'updated_at' | 'stats'
>

export interface SystemConfig {
  llm: { provider: string; configured: boolean; model: string | null; fallback: string }
  speech_to_text: { provider: string; configured: boolean; model: string | null }
  translation?: { provider: string; configured: boolean; model: string | null }
  correlation_engine: string
  max_upload_mb: number
  email_otp: { configured: boolean; sender: string | null; allowed_domains: string[]; signup_restricted: boolean }
  environment: string
}

// ---- Search across cases ----

export type CrossCaseKind = 'person' | 'face' | 'phone' | 'device' | 'other'
export type MatchClass = 'exact_identifier' | 'possible_identity' | 'name' | 'human_verified' | 'rejected' | 'needs_review'
export type MatchDecision = 'confirmed' | 'rejected' | 'needs_review'

export interface CrossCasePerson {
  id: string
  name: string
  role: string
  aliases: string[]
  phone_numbers: string[]
  device_ids: string[]
  photo_updated_at: string | null
}

/** Where a match was found: a case person, a statement or an evidence file. */
export interface MatchOccurrence {
  source_type: 'person' | 'statement' | 'evidence'
  source_id: string
  label: string
  detail: string
  matched_value: string
  excerpt: string | null
  category: string | null
  rows: number | null
  first_at: string | null
  last_at: string | null
  path: string
}

export interface CaseMatch {
  case_id: string
  case_number: string
  title: string
  category: string
  status: CaseStatus
  incident_date: string | null
  timezone: string
  lead: string | null
  people: CrossCasePerson[]
  occurrences: MatchOccurrence[]
}

/** Why two cases are connected. Each pair has its own match type; there is no combined score. */
export interface PairLink {
  case_a: string
  case_b: string
  person_a: string | null
  person_b: string | null
  match_type: 'exact_identifier' | 'possible_identity' | 'name'
  reasons: string[]
}

export interface MatchVerification {
  status: MatchDecision
  note: string
  actor_name: string
  created_at: string
  case_numbers: string[]
}

export interface CrossCaseEntity {
  key: string
  kind: CrossCaseKind
  label: string
  value: string
  photo_person_id: string | null
  photo_updated_at: string | null
  roles: string[]
  phone_numbers: string[]
  device_ids: string[]
  case_count: number
  statement_count: number
  evidence_count: number
  classifications: MatchClass[]
  insight: string
  links: PairLink[]
  cases: CaseMatch[]
  /** e.g. another person with the same name but no shared identifier. */
  warnings: string[]
  verification: MatchVerification | null
  history: MatchVerification[]
}

export interface CrossCaseSearch {
  kind: CrossCaseKind
  query: string
  normalized: string
  entities: CrossCaseEntity[]
  notes: string[]
}

export interface CrossCaseActivity {
  id: string
  case_id: string | null
  case_number: string | null
  action: string
  summary: string
  actor_name: string
  created_at: string
}

export interface PhotoChoice {
  person_id: string
  name: string
  role: string
  case_id: string
  case_number: string
  case_title: string
  photo_updated_at: string | null
}

// ---- AI Video Intelligence ----

export type VideoJobStatus = 'queued' | 'running' | 'completed' | 'failed' | 'cancelled'
export type VideoReviewStatus = 'unreviewed' | 'confirmed' | 'rejected' | 'needs_review'

export interface VideoInfo {
  container: string | null
  duration_seconds: number | null
  width: number | null
  height: number | null
  fps: number | null
  frame_count: number | null
  codec: string | null
  has_audio: boolean
  file_creation_time: string | null
}

export interface VideoWorker {
  online: boolean
  name: string | null
  last_seen: string | null
  details: {
    device?: string
    model?: string
    cpus?: number
    ultralytics?: string
    torch?: string
    sample_fps?: number
    recognition?: false | { plate_detector?: string; ocr?: string; embedder?: string; embedding_dim?: number }
  }
  queued_jobs: number
}

export interface VideoJobStats {
  frames_read?: number
  frames_analysed?: number
  frames_reused_identical?: number
  sample_every_n_frames?: number
  source_fps?: number | null
  processing_seconds?: number
  frames_analysed_per_second?: number | null
  frames_read_per_second?: number | null
  peak_memory_mb?: number
  tracking_ids?: number
  appearances?: number
  appearances_dropped_too_brief?: number
  timestamps_from_frame_index?: number
  playable_copy_seconds?: number
  recognition_seconds?: number
  appearances_recognised?: number
  plates_read?: number
  plates_seen?: number
  recognition?: { plate_detector?: string; ocr?: string; embedder?: string }
  model?: { weights?: string; tracker?: string; image_size?: number; device?: string; torch_threads?: number; ultralytics?: string; classes?: string[] }
}

export interface VideoJob {
  id: string
  case_id: string
  evidence_item_id: string
  kind: 'analysis' | 'clip'
  status: VideoJobStatus
  stage: string
  settings: {
    model?: string
    sample_fps?: number
    image_size?: number
    device?: string
    recognition?: { plates: boolean; samples_per_track: number; categories: string[] } | null
  }
  params: { start?: number; end?: number; appearance_id?: string; number?: number }
  cancel_requested: boolean
  video_info: VideoInfo | null
  frames_total: number | null
  frames_read: number
  frames_analysed: number
  attempts: number
  created_at: string
  started_at: string | null
  finished_at: string | null
  progress_at: string | null
  error: string | null
  source_sha256: string
  hash_before_ok: boolean | null
  hash_after_ok: boolean | null
  stats: VideoJobStats
  has_playable_copy: boolean
  has_output: boolean
  output_sha256: string | null
  requested_by_name: string | null
  percent: number | null
  seconds_remaining: number | null
  counts: Record<string, number>
}

export interface VideoItem {
  id: string
  evidence_code: string
  label: string
  title: string
  original_filename: string
  file_type: string
  file_size: number
  sha256: string
  camera_id: string | null
  camera_location: string | null
  recording_started_at: string | null
  created_at: string
  approval_status: string
  analysis: VideoJob | null
  active_job: VideoJob | null
}

export interface VideoAppearance {
  id: string
  job_id: string
  evidence_item_id: string
  number: number
  track_id: number
  category: 'person' | 'vehicle'
  label: string
  start_seconds: number
  end_seconds: number
  start_frame: number
  end_frame: number
  detection_count: number
  max_confidence: number
  mean_confidence: number
  best_frame: number
  best_seconds: number
  best_box: number[]
  review_status: VideoReviewStatus
  reviewed_at: string | null
  review_note: string | null
  reviewed_by_name: string | null
  recorded_start: string | null
  recorded_end: string | null
  has_crop: boolean
  has_frame: boolean
  explanation: string
  plate_status: PlateStatus | null
  plate_text: string | null
  plate_partial: string | null
  plate_confidence: number | null
  plate_support: number | null
  plate_reads: number | null
  plate_corrections: number | null
  plate_alternatives: string[] | null
  plate_seconds: number | null
  has_plate_crop: boolean
  // Multi-frame plate evidence; null for analyses made before it existed.
  plate_evidence?: PlateEvidence | null
  plate_evidence_label?: string | null
  plate_masked?: string | null
  plate_frames?: number | null
  plate_frames_with_plate?: number | null
  plate_agreement?: number | null
  plate_characters?: PlateCharacter[] | null
  plate_detector_confidence?: number | null
  plate_recovered?: boolean | null
  colour: string | null
  colour_share: number | null
}

/** read: agreed by 2+ frames or one clean read · uncertain: weaker evidence · partial: fragments only · none: nothing legible */
export type PlateStatus = 'read' | 'uncertain' | 'partial' | 'none'

export interface VideoAppearancePage {
  total: number
  counts: Record<string, number>
  items: VideoAppearance[]
}

export interface VideoDetection {
  appearance_id: string
  track_id: number
  frame_number: number
  seconds: number
  label: string
  confidence: number
  box: number[]
}

export interface VideoReviewEntry {
  at: string
  by: string
  from: VideoReviewStatus | null
  to: VideoReviewStatus | null
  note: string | null
}

// ---- Target search (stage 2) ----

export type TargetKind = 'vehicle' | 'person' | 'object'
export type ReferenceStatus = 'none' | 'pending' | 'ready' | 'failed'

export interface VideoTarget {
  id: string
  case_id: string
  kind: TargetKind
  title: string
  registration: string | null
  registration_display: string | null
  colour: string | null
  make_model: string | null
  notes: string | null
  created_at: string
  updated_at: string | null
  created_by_name: string | null
  reference_status: ReferenceStatus
  reference_filename: string | null
  reference_sha256: string | null
  reference_error: string | null
  reference_label: string | null
  reference_box: number[] | null
  reference_plate: string | null
  reference_colour: string | null
  reference_processed_at: string | null
  has_reference: boolean
  has_reference_object: boolean
  confirmed: number
  rejected: number
}

export interface TargetVideoRef {
  id: string
  evidence_code: string
  label: string
  title: string
  camera_id: string | null
  camera_location: string | null
  job_id: string | null
  analysed: boolean
  recognition: boolean
  vehicles: number
  plates_read: number
}

export type TargetReviewStatus = 'confirmed' | 'rejected' | 'needs_review'

export interface TargetReview {
  status: TargetReviewStatus
  note: string | null
  reviewed_by_name: string | null
  reviewed_at: string
}

export interface TargetMatch {
  appearance: VideoAppearance
  video: TargetVideoRef
  plate_match: 'exact' | 'close' | 'partial' | null
  plate_detail: string | null
  plate_distance: number | null
  match_label?: string | null
  similarity: number | null
  similarity_band: 'high' | 'medium' | 'low' | null
  colour_agrees: boolean | null
  review: TargetReview | null
}

export interface TargetResults {
  target: VideoTarget
  videos: TargetVideoRef[]
  registration_searched: string | null
  registration_matches: TargetMatch[]
  visual_matches: TargetMatch[]
  confirmed: TargetMatch[]
  vehicles_compared: number
  notes: string[]
}

export interface PlateSearchResults {
  registration_searched: string
  videos: TargetVideoRef[]
  matches: TargetMatch[]
  vehicles_compared: number
  plates_read: number
  insufficient_evidence?: number
}

/* ---- Find in CCTV (faces of the case's own people) ---- */

export type FaceReviewStatus = 'confirmed' | 'rejected' | 'needs_review'

export interface FaceMomentBase {
  appearance_id: string
  evidence_id: string
  evidence_code: string
  video_title: string
  camera_id: string | null
  camera_location: string | null
  start_seconds: number
  end_seconds: number
  recorded_start: string | null
  recorded_end: string | null
}

export interface TrackBox {
  seconds: number
  box: number[]
}

/** Where one tracked person or vehicle is in each analysed frame. */
export interface AppearanceTrack {
  appearance_id: string
  number: number
  label: string
  start_seconds: number
  end_seconds: number
  width: number | null
  height: number | null
  tolerance: number
  boxes: TrackBox[]
  face: TrackBox | null
}

export interface FaceMoment extends FaceMomentBase {
  face_id: number
  face_seconds: number
  face_width_px: number
  score: number
  strength: 'possible' | 'weak'
  faces_used: number
  review: { status: FaceReviewStatus; note: string | null; reviewed_by_name: string | null; reviewed_at: string } | null
}

export interface NoFaceMoment extends FaceMomentBase {
  frames_checked: number
  faces_too_small: number
  largest_face_px: number
  reason: string
}

export interface SightingsEvidence {
  evidence_id: string
  evidence_code: string
  version: number
  records: number
  sha256: string
}

export interface FaceSearch {
  person_id: string
  person_name: string
  notice: string
  threshold: number
  min_face_px: number
  reference: { status: 'pending' | 'ready' | 'failed'; error: string | null; face_width_px: number | null; faces_in_photo: number | null } | null
  videos: {
    evidence_id: string
    evidence_code: string
    title: string
    camera_id: string | null
    camera_location: string | null
    has_recording_start: boolean
    status: 'ready' | 'not_analysed' | 'not_indexed' | 'indexing' | 'failed'
    message: string | null
    tracks: number
    tracks_without_face: number
  }[]
  moments: FaceMoment[]
  no_usable_face: NoFaceMoment[]
  sightings_evidence: SightingsEvidence | null
}

export type PlateEvidence = 'high' | 'possible' | 'uncertain' | 'insufficient'

export interface PlateCharacter {
  char: string
  share: number
  frames: number
  votes: Record<string, number>
  agreed: boolean
}

/** One frame's OCR reading of a vehicle's plate. */
export interface PlateRead {
  id: number
  frame_number: number
  seconds: number
  raw: string
  text: string | null
  corrections: number | null
  ocr_confidence: number
  detector_confidence: number
  sharpness: number | null
  contrast: number | null
  quality: number | null
  variant: string | null
  used: boolean | null
  has_crop: boolean
}

// ---- clothing descriptions (clothing match only – never an identification) ----

export interface ClothingDescription {
  id: string
  case_id: string
  statement_id: string | null
  statement_title: string | null
  person_id: string | null
  person_name: string
  top_colour: string | null
  bottom_colour: string | null
  headwear_colour: string | null
  carried: string[]
  quote: string | null
  created_by: string | null
  created_at: string
  updated_at: string | null
}

export interface ClothingOptions {
  colours: string[]
  notice: string
}

export type ClothingItemStatus = 'match' | 'partial' | 'no_match' | 'unclear' | 'not_measured'

export interface ClothingItemResult {
  part: 'top' | 'bottom' | 'head' | 'carried'
  label: string
  described: string
  measured: string
  status: ClothingItemStatus
  note: string | null
}

export interface ClothingPerson {
  appearance_id: string
  number: number
  evidence_id: string
  evidence_code: string
  video_title: string
  camera_id: string | null
  camera_location: string | null
  start_seconds: number
  end_seconds: number
  best_seconds: number
  recorded_start: string | null
  recorded_end: string | null
  items: ClothingItemResult[]
  matched: number
  partial: number
  no_match: number
  compared: number
  low_light: boolean
}

export interface ClothingMatches {
  description_id: string
  notice: string
  method: string
  videos: { evidence_id: string; evidence_code: string; title: string; people: number; message: string | null }[]
  people: ClothingPerson[]
}

export interface ClothingSuggestion {
  quote: string
  top_colour: string | null
  bottom_colour: string | null
  headwear_colour: string | null
  carried: string[]
  people: { person_id: string | null; name: string }[]
}

export interface ClothingSuggestions {
  statement_id: string
  source: 'original' | 'english_translation'
  suggestions: ClothingSuggestion[]
}

/** A source an Ask KATHAN answer cites as [S1], [S2]... */
export interface AssistantSource {
  ref: string
  kind: 'video' | 'claim' | 'statement' | 'evidence'
  label: string
  evidence_id?: string
  evidence_code?: string
  appearance_id?: string
  /** A second tracked person, for a meeting or collision: both are outlined in the player. */
  other_appearance_id?: string
  face_id?: number | null
  seconds?: number
  claim_id?: string
  claim_code?: string
  statement_id?: string
}

export interface AssistantAnswer {
  answer: string
  sources: AssistantSource[]
  method: string
  lookups: string[]
  warnings: string[]
  sent_to_ai: boolean
  conversation_id: string
  message_id: string
}

export interface AssistantMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  sources: AssistantSource[]
  method: string | null
  lookups: string[]
  warnings: string[]
  sent_to_ai: boolean
  created_at: string
}

/** A saved Ask KATHAN chat. Only the person who started it sees it. */
export interface AssistantConversation {
  id: string
  case_id: string
  title: string
  created_at: string
  updated_at: string
  messages: number | null
}

export interface AssistantConversationDetail extends AssistantConversation {
  items: AssistantMessage[]
}

// ---- evidence gaps ----------------------------------------------------------------

export type GapStatus = 'ai_suggested' | 'open' | 'reassess' | 'resolved' | 'rejected'
export type GapPriority = 'high' | 'medium' | 'low'
export type GapType = 'contradiction' | 'unsupported_claim' | 'missing_information' | 'policy_requirement'
export type PolicyAssessment = 'not_applicable' | 'possible_violation' | 'compliance_unverifiable'

export interface GapRun {
  id: string
  run_number: number
  provider: string
  status: 'running' | 'completed' | 'failed'
  error: string | null
  statements_count: number
  evidence_count: number
  claims_count: number
  findings_count: number
  requirements_count: number
  gaps_created: number
  validation_notes: string[]
  created_at: string
  finished_at: string | null
  triggered_by_name: string | null
}

export interface PolicyRequirementOut {
  id: string
  requirement_code: string
  requirement: string
  source_quote: string
  section: string | null
  applies_to: string | null
  evidence_of_compliance: string | null
  evidence_item_id: string
  evidence_code: string
  evidence_title: string
}

export interface GapClaim {
  id: string
  claim_code: string
  speaker: string
  statement_id: string
  statement_title: string
  paragraph: number | null
  original_sentence: string
  normalized_claim: string
  review_status: string
}

export interface GapRecord {
  id: string
  evidence_item_id: string
  evidence_code: string
  row_index: number
  record_type: string
  timestamp: string | null
  summary: string
  video_item_id: string | null
  video_offset_seconds: number | null
}

export interface GapEvent {
  id: string
  action: string
  summary: string
  actor_name: string
  details: Record<string, unknown>
  created_at: string
}

export interface EvidenceGap {
  id: string
  gap_code: string
  title: string
  description: string
  reason: string
  gap_type: GapType
  policy_assessment: PolicyAssessment
  priority: GapPriority
  status: GapStatus
  suggested_evidence: string
  source: 'ai' | 'manual'
  source_findings: { code: string; status: FindingStatus; title: string; claim_id: string }[]
  created_at: string
  updated_at: string
  run_number: number | null
  provider: string | null
  claims: GapClaim[]
  records: GapRecord[]
  items: { id: string; evidence_code: string; title: string; category: string }[]
  requirements: PolicyRequirementOut[]
  events: GapEvent[]
  task_generation_status: 'none' | 'completed' | 'failed'
  task_generation_error: string | null
  task_generation_notes: string[]
  tasks: FollowUpTask[]
}

export type TaskStatus = 'ai_suggested' | 'approved' | 'in_progress' | 'done' | 'rejected'

export interface FollowUpTask {
  id: string
  task_code: string
  gap_id: string
  gap_code: string
  title: string
  description: string
  steps: string[]
  evidence_to_collect: string
  status: TaskStatus
  source: 'ai' | 'manual'
  assigned_to_id: string | null
  assigned_to_name: string | null
  due_date: string | null
  claims: { id: string; claim_code: string }[]
  created_at: string
  updated_at: string
}

export interface GapsOverview {
  ai_configured: boolean
  provider: string | null
  last_run: GapRun | null
  counts: { awaiting_review: number; open: number; reassess: number; resolved: number; tasks_awaiting_review: number }
  gaps: EvidenceGap[]
  requirements: PolicyRequirementOut[]
  tasks: FollowUpTask[]
  assignees: { id: string; name: string; role: string }[]
  my_role: string | null
}
