import type { CaseStatus, FindingStatus, HoldType, ReviewStatus } from '@/types/api'

export const FINDING_STATUS: Record<FindingStatus, { label: string; short: string; tone: string; dot: string; description: string }> = {
  potential_contradiction: {
    label: 'Potential contradiction',
    short: 'Potential contradiction',
    tone: 'bg-warn-soft text-warn ring-warn/20',
    dot: 'bg-warn',
    description: 'A record may conflict with the claim. Requires investigator review — not a conclusion.',
  },
  consistent: {
    label: 'Consistent',
    short: 'Consistent',
    tone: 'bg-ok-soft text-ok ring-ok/20',
    dot: 'bg-ok',
    description: 'Records within the analysis window are potentially consistent with the claim.',
  },
  insufficient_evidence: {
    label: 'Insufficient evidence',
    short: 'Insufficient',
    tone: 'bg-subtle text-ink-2 ring-ink/10',
    dot: 'bg-faint',
    description: 'Relevant data types exist, but no records fall in the analysis window.',
  },
  unverifiable: {
    label: 'Unverifiable',
    short: 'Unverifiable',
    tone: 'bg-info-soft text-info ring-info/20',
    dot: 'bg-info',
    description: 'The claim cannot be compared automatically with the available records.',
  },
}

export const REVIEW_STATUS: Record<ReviewStatus, { label: string; tone: string }> = {
  pending: { label: 'Awaiting review', tone: 'bg-subtle text-muted' },
  reviewed: { label: 'Reviewed', tone: 'bg-info-soft text-info' },
  accepted: { label: 'Accepted for further investigation', tone: 'bg-brand-soft text-brand-strong' },
  dismissed: { label: 'Dismissed', tone: 'bg-subtle text-muted line-through decoration-1' },
  needs_more_evidence: { label: 'Requires additional evidence', tone: 'bg-warn-soft text-warn' },
}

export const EVENT_TYPE_LABEL: Record<string, string> = {
  arrival: 'Arrival',
  departure: 'Departure',
  presence: 'Presence',
  absence: 'Absence',
  device_off: 'Device switched off',
  device_on: 'Device switched on',
  communication: 'Communication',
  no_communication: 'No communication',
  other: 'Other',
}

export const PRECISION_LABEL: Record<string, string> = {
  exact: 'Exact',
  approximate: 'Approximate',
  after: 'After',
  before: 'Before',
  range: 'Range',
  unspecified: 'No time',
}

export const CATEGORY_LABEL: Record<string, string> = {
  gps: 'GPS / location',
  call: 'Call records',
  wifi: 'Wi-Fi logs',
  device: 'Device activity',
  cctv: 'CCTV metadata',
  video: 'CCTV / video',
  other: 'Other',
  statement: 'Statement claims',
}

export const PROCESSING_LABEL: Record<string, { label: string; tone: string }> = {
  processed: { label: 'Parsed', tone: 'bg-ok-soft text-ok' },
  partially_processed: { label: 'Partially parsed', tone: 'bg-warn-soft text-warn' },
  stored_only: { label: 'Stored', tone: 'bg-subtle text-ink-2' },
  failed: { label: 'Parsing failed', tone: 'bg-danger-soft text-danger' },
  pending: { label: 'Pending', tone: 'bg-subtle text-muted' },
}

export function methodInfo(method: string | null | undefined): { label: string; kind: 'ai' | 'fallback' | 'manual' | 'none' } {
  if (!method) return { label: 'Not extracted', kind: 'none' }
  if (method === 'llm:openai') return { label: 'AI · OpenAI', kind: 'ai' }
  if (method === 'llm:groq') return { label: 'AI · Groq', kind: 'ai' }
  if (method === 'llm:gemini') return { label: 'AI · Gemini', kind: 'ai' }
  if (method === 'demo_fallback') return { label: 'Rule-based fallback (no AI)', kind: 'fallback' }
  if (method === 'manual') return { label: 'Manual', kind: 'manual' }
  return { label: method, kind: 'none' }
}

/**
 * One colour per case status, used everywhere a case appears.
 * tone = badge, border = left accent on case cards, dot = charts and filters.
 */
export const CASE_STATUS: Record<CaseStatus, { label: string; tone: string; border: string; dot: string; description: string }> = {
  active: {
    label: 'Active',
    tone: 'bg-brand-soft text-brand-strong ring-brand/20',
    border: 'border-l-brand',
    dot: 'bg-brand',
    description: 'The investigation is ongoing.',
  },
  under_review: {
    label: 'Under review',
    tone: 'bg-warn-soft text-warn ring-warn/20',
    border: 'border-l-warn',
    dot: 'bg-warn',
    description: 'Findings or case information need an investigator’s review.',
  },
  solved: {
    label: 'Solved',
    tone: 'bg-ok-soft text-ok ring-ok/20',
    border: 'border-l-ok',
    dot: 'bg-ok',
    description: 'Formally closed by an authorised investigator.',
  },
  archived: {
    label: 'Archived',
    tone: 'bg-subtle text-ink-2 ring-ink/10',
    border: 'border-l-faint',
    dot: 'bg-faint',
    description: 'Put away with all its records. Read-only until it is restored.',
  },
}

export const CASE_STATUSES = Object.keys(CASE_STATUS) as CaseStatus[]

/** The statuses an investigator picks directly. A solved case becomes archived through "Archive case". */
export const SETTABLE_STATUSES: CaseStatus[] = ['active', 'under_review', 'solved']

export const HOLD: Record<HoldType, { label: string; description: string }> = {
  legal: { label: 'Legal hold', description: 'The records must be kept for a court, a legal request or an appeal.' },
  investigation: { label: 'Investigation hold', description: 'The records are still needed, for example by a related investigation.' },
}

export const PERSON_ROLES = ['complainant', 'victim', 'witness', 'person_of_interest', 'other'] as const

export const PERSON_ROLE: Record<string, { label: string; tone: string }> = {
  complainant: { label: 'Complainant', tone: 'bg-brand-soft text-brand-strong' },
  victim: { label: 'Victim', tone: 'bg-danger-soft text-danger' },
  witness: { label: 'Witness', tone: 'bg-info-soft text-info' },
  person_of_interest: { label: 'Person of interest', tone: 'bg-warn-soft text-warn' },
  other: { label: 'Other', tone: 'bg-subtle text-ink-2' },
}

export const personRoleLabel = (role: string) => PERSON_ROLE[role]?.label ?? role.replaceAll('_', ' ')
